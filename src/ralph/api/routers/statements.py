"""API routes related to statements."""

import json
import logging
from datetime import datetime
from typing import Dict, List, Literal, Optional, Tuple, Union
from urllib.parse import ParseResult, urlencode
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    Security,
    status,
)
from fastapi.dependencies.models import Dependant
from pydantic import TypeAdapter, ValidationError
from typing_extensions import Annotated

import ralph.conf
from ralph.api.auth import get_authenticated_user
from ralph.api.auth.user import AuthenticatedUser
from ralph.api.forwarding import forward_xapi_statements, get_active_xapi_forwardings
from ralph.api.models import (
    ErrorDetail,
    LaxStatement,
    PartialSuccessError,
    PartialSuccessResponse,
)
from ralph.api.pagination import bind_pit_id, unbind_pit_id
from ralph.api.partial_success import (
    build_partial_success_response,
    partial_success_enabled,
    partition_statements,
    validate_strict_statements,
)
from ralph.backends.data.base import BaseOperationType
from ralph.backends.loader import get_lrs_backends
from ralph.backends.lrs.base import (
    AgentParameters,
    BaseAsyncLRSBackend,
    BaseLRSBackend,
    RalphStatementsQuery,
    validate_lrs_target,
)
from ralph.conf import settings
from ralph.exceptions import BackendException, BadFormatException
from ralph.models.xapi.base.agents import (
    BaseXapiAgent,
    BaseXapiAgentWithAccount,
    BaseXapiAgentWithMbox,
    BaseXapiAgentWithMboxSha1Sum,
    BaseXapiAgentWithOpenId,
)
from ralph.models.xapi.base.common import IRI, IRIStr
from ralph.utils import (
    await_if_coroutine,
    get_backend_class,
    now,
    statements_are_equivalent,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/xAPI/statements",
    dependencies=[Depends(get_authenticated_user)],
)


BACKEND_CLIENT: Union[BaseLRSBackend, BaseAsyncLRSBackend] = get_backend_class(
    backends=get_lrs_backends(), name=settings.RUNSERVER_BACKEND
)()

POST_PUT_RESPONSES = {
    400: {
        "model": ErrorDetail,
        "description": "The request was invalid.",
    },
    409: {
        "model": ErrorDetail,
        "description": "Statements had a conflict with existing statements.",
    },
    413: {
        "model": ErrorDetail,
        "description": "The request body was too large.",
    },
}

POST_RESPONSES = {
    **POST_PUT_RESPONSES,
    200: {
        "model": PartialSuccessResponse,
        "description": "Partial success report (only when partialSuccess=true).",
    },
}


def _enrich_statement_with_id(statement: dict) -> None:
    # id: Statement UUID identifier.
    # https://github.com/adlnet/xAPI-Spec/blob/master/xAPI-Data.md#24-statement-properties
    statement["id"] = str(statement.get("id", uuid4()))


def _enrich_statement_with_stored(statement: dict) -> None:
    # stored: The time at which a Statement is stored by the LRS.
    # https://github.com/adlnet/xAPI-Spec/blob/1.0.3/xAPI-Data.md#248-stored
    statement["stored"] = now()


def _enrich_statement_with_timestamp(statement: dict) -> None:
    # timestamp: Time of the action. If not provided, it takes the same value as stored.
    # https://github.com/adlnet/xAPI-Spec/blob/master/xAPI-Data.md#247-timestamp
    statement["timestamp"] = statement.get("timestamp", statement["stored"])


def _enrich_statement_with_authority(
    statement: dict, current_user: AuthenticatedUser
) -> None:
    # authority: Information about whom or what has asserted the statement is true.
    # https://github.com/adlnet/xAPI-Spec/blob/master/xAPI-Data.md#249-authority
    can_set_authority = current_user.scopes.is_authorized("authority/write")
    authority = None
    if can_set_authority and "authority" in statement:
        # If user is permitted to manually set authority,
        # extract it from the statement and validate it.
        try:
            agent = TypeAdapter(BaseXapiAgent).validate_python(statement["authority"])
            authority = agent.model_dump(exclude_none=True, mode="json")
        except ValidationError:
            logger.warning("Failed to set authority as requested, validation error.")
            authority = None
    if authority is None:
        authority = current_user.agent.model_dump(exclude_none=True, mode="json")
    statement["authority"] = authority


def _statements_to_dict(
    statements: List[LaxStatement],
    current_user: AuthenticatedUser,
    *,
    partial_success: bool = False,
) -> Dict[str, dict]:
    """Turn validated statements into an id-keyed dict (enriched)."""
    statements_dict: Dict[str, dict] = {}
    for statement in (
        x.model_dump(exclude_unset=True, mode="json") for x in statements
    ):
        _enrich_statement_with_id(statement)
        if statement["id"] in statements_dict:
            message = "Duplicate statement IDs in the list of statements"
            if partial_success:
                raise ValueError(message)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=message,
            )
        _enrich_statement_with_stored(statement)
        _enrich_statement_with_timestamp(statement)
        _enrich_statement_with_authority(statement, current_user)
        statements_dict[statement["id"]] = statement
    return statements_dict


async def _filter_existing_statements(
    statements_dict: Dict[str, dict],
    current_user: AuthenticatedUser,
    *,
    partial_success: bool = False,
) -> Dict[str, dict]:
    """Drop statements already stored; raise on conflicting duplicates."""
    try:
        if isinstance(BACKEND_CLIENT, BaseLRSBackend):
            existing_statements = list(
                BACKEND_CLIENT.query_statements_by_ids(
                    ids=list(statements_dict), target=current_user.target
                )
            )
        else:
            existing_statements = [
                x
                async for x in BACKEND_CLIENT.query_statements_by_ids(
                    ids=list(statements_dict), target=current_user.target
                )
            ]
    except BackendException as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="xAPI statements query failed",
        ) from error

    if not existing_statements:
        return statements_dict

    existing_ids = set()
    for existing in existing_statements:
        existing_ids.add(existing["id"])
        if not statements_are_equivalent(statements_dict[existing["id"]], existing):
            message = (
                "Differing statements already exist with the same ID: "
                f"{existing['id']}"
            )
            if partial_success:
                raise ValueError(message)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=message,
            )

    return {
        key: value for key, value in statements_dict.items() if key not in existing_ids
    }


def _is_create_conflict(exc: BaseException) -> bool:
    """Return True when a CREATE write lost a race on an existing statement id."""
    text = str(exc).lower()
    if any(
        token in text
        for token in (
            "version_conflict",
            "document already exists",
            "document_already_exists",
            "e11000",
            "duplicate key",
        )
    ):
        return True
    cause = exc.__cause__
    errors = getattr(cause, "errors", None) or getattr(exc, "errors", None)
    if not errors:
        return False
    blob = str(errors).lower()
    return "409" in blob or "version_conflict" in blob or "already exists" in blob


async def _write_statements(
    statements_dict: Dict[str, dict],
    current_user: AuthenticatedUser,
) -> int:
    """Persist statements and return the number of indexed documents.

    Uses CREATE so a concurrent insert of the same id cannot silently
    overwrite (Elasticsearch ``index``). A lost race is mapped to 409
    unless the stored statement is equivalent (204).
    """
    try:
        return await await_if_coroutine(
            BACKEND_CLIENT.write(
                data=statements_dict.values(),
                target=current_user.target,
                ignore_errors=False,
                operation_type=BaseOperationType.CREATE,
            )
        )
    except (BackendException, BadFormatException) as exc:
        if _is_create_conflict(exc):
            remaining = await _filter_existing_statements(statements_dict, current_user)
            if not remaining:
                return 0
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Differing statements already exist with the same ID",
            ) from exc
        logger.error("Failed to index submitted statements")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Statements bulk indexation failed",
        ) from exc


async def _write_statements_partial(
    statements_dict: Dict[str, dict],
    current_user: AuthenticatedUser,
    index_by_id: Dict[str, int],
) -> Tuple[List[str], List[PartialSuccessError]]:
    """Persist statements one-by-one, skipping Elasticsearch indexation failures.

    Used only in partial-success mode so a statement that passes Pydantic validation
    but is rejected by Elasticsearch does not fail the entire batch.
    """
    inserted_ids: List[str] = []
    errors: List[PartialSuccessError] = []
    for stmt_id, statement in statements_dict.items():
        body_index = index_by_id.get(stmt_id, -1)
        try:
            count = await await_if_coroutine(
                BACKEND_CLIENT.write(
                    data=[statement],
                    target=current_user.target,
                    ignore_errors=True,
                    operation_type=BaseOperationType.CREATE,
                )
            )
        except (BackendException, BadFormatException) as exc:
            logger.warning(
                "Partial success: failed to index statement %s: %s", stmt_id, exc
            )
            errors.append(
                PartialSuccessError(
                    index=body_index,
                    reason=f"elasticsearch indexation failed: {exc}",
                )
            )
            continue
        if count:
            inserted_ids.append(stmt_id)
        else:
            errors.append(
                PartialSuccessError(
                    index=body_index,
                    reason="elasticsearch indexation failed",
                )
            )
    return inserted_ids, errors


def _parse_agent_parameters(agent_obj: dict) -> AgentParameters:
    """Parse a dict and return an AgentParameters object to use in queries."""
    # Transform agent to `dict` as FastAPI cannot parse JSON (seen as string)

    adapter = TypeAdapter(BaseXapiAgent)
    agent = adapter.validate_python(agent_obj)

    agent_query_params = {}
    if isinstance(agent, BaseXapiAgentWithMbox):
        agent_query_params["mbox"] = agent.mbox
    elif isinstance(agent, BaseXapiAgentWithMboxSha1Sum):
        agent_query_params["mbox_sha1sum"] = agent.mbox_sha1sum
    elif isinstance(agent, BaseXapiAgentWithOpenId):
        agent_query_params["openid"] = agent.openid
    elif isinstance(agent, BaseXapiAgentWithAccount):
        agent_query_params["account__name"] = agent.account.name
        agent_query_params["account__home_page"] = agent.account.homePage

    # Overwrite `agent` field
    return AgentParameters.model_construct(**agent_query_params)


def _schedule_forward(
    background_tasks: BackgroundTasks,
    statements: Union[dict, List[dict]],
    method: Literal["post", "put"],
) -> None:
    """Queue forwarding only after a successful local write."""
    if get_active_xapi_forwardings():
        background_tasks.add_task(forward_xapi_statements, statements, method=method)


def _ensure_valid_target(current_user: AuthenticatedUser) -> None:
    """Reject user-controlled LRS targets that are not safe identifiers."""
    try:
        validate_lrs_target(current_user.target)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        ) from error


async def enforce_max_request_body(request: Request) -> None:
    """Reject POST/PUT bodies larger than RUNSERVER_MAX_REQUEST_BODY_BYTES.

    Zero disables the limit. Content-Length is checked before the body is
    buffered. Look up settings at call time: tests/api/test_cors.py reloads
    ralph.conf.
    """
    max_bytes = ralph.conf.settings.RUNSERVER_MAX_REQUEST_BODY_BYTES
    if max_bytes <= 0:
        return
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            declared = int(content_length)
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid Content-Length header",
            ) from error
        if declared > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Request body exceeds {max_bytes} bytes",
            )
    body = await request.body()
    if len(body) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Request body exceeds {max_bytes} bytes",
        )


def _reject_oversized_statement_batch(body: object) -> None:
    """Reject POST arrays larger than RUNSERVER_MAX_STATEMENTS_PER_POST.

    Zero disables the limit. A single statement object counts as one.
    """
    max_statements = ralph.conf.settings.RUNSERVER_MAX_STATEMENTS_PER_POST
    if max_statements <= 0:
        return
    if isinstance(body, list) and len(body) > max_statements:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Batch exceeds {max_statements} statements",
        )


def strict_query_params(request: Request) -> None:
    """Raise a 400 error when using extra query parameters."""
    dependant: Dependant = request.scope["route"].dependant
    allowed_params = [
        param.alias
        for dependency in dependant.dependencies
        for param in dependency.query_params
    ]
    allowed_params += [modelfield.alias for modelfield in dependant.query_params]
    for requested_param in request.query_params.keys():
        if requested_param not in allowed_params:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"The following parameter is not allowed: `{requested_param}`",
            )


@router.get("")
@router.get("/")
async def get(  # noqa: PLR0912, PLR0913
    request: Request,
    current_user: Annotated[
        AuthenticatedUser,
        Security(get_authenticated_user, scopes=["statements/read/mine"]),
    ],
    ###
    # Query string parameters defined by the LRS specification
    ###
    statement_id: Annotated[
        Optional[str],
        Query(description="Id of Statement to fetch", alias="statementId"),
    ] = None,
    voided_statement_id: Annotated[
        Optional[str],
        Query(
            description=(
                "Id of voided Statement to fetch. Not implemented: the LRS "
                "returns 501 if this parameter is present."
            ),
            alias="voidedStatementId",
        ),
    ] = None,
    agent: Annotated[
        Optional[str],
        Query(
            description=(
                "Filter, only return Statements for which the specified "
                "Agent or Group is the Actor or Object of the Statement. "
                "JSON-encoded xAPI Agent (query string)."
            ),
        ),
    ] = None,
    verb: Annotated[
        Optional[IRIStr],
        Query(
            description="Filter, only return Statements matching the specified Verb id",
        ),
    ] = None,
    activity: Annotated[
        Optional[IRIStr],
        Query(
            description=(
                "Filter, only return Statements for which the Object "
                "of the Statement is an Activity with the specified id"
            ),
        ),
    ] = None,
    registration: Annotated[
        Optional[UUID],
        Query(
            description=(
                "**Not implemented** "
                "Filter, only return Statements matching the specified registration id"
            ),
        ),
    ] = None,
    related_activities: Annotated[
        Optional[bool],
        Query(
            description=(
                "**Not implemented** "
                "Apply the Activity filter broadly. Include Statements for which "
                "the Object, any of the context Activities, or any of those properties "
                "in a contained SubStatement match the Activity parameter, "
                "instead of that parameter's normal behaviour"
            ),
        ),
    ] = False,
    related_agents: Annotated[
        Optional[bool],
        Query(
            description=(
                "Apply the Agent filter broadly. Include Statements for which "
                "the Actor, Object, Authority, Instructor, Team, or any of these "
                "properties in a contained SubStatement match the Agent parameter, "
                "instead of that parameter's normal behaviour."
            ),
        ),
    ] = False,
    since: Annotated[
        Optional[datetime],
        Query(
            description=(
                "Only Statements stored since the "
                "specified Timestamp (exclusive) are returned"
            ),
        ),
    ] = None,
    until: Annotated[
        Optional[datetime],
        Query(
            description=(
                "Only Statements stored at or "
                "before the specified Timestamp are returned"
            ),
        ),
    ] = None,
    limit: Annotated[
        Optional[int],
        Query(
            ge=0,
            description=(
                "Maximum number of Statements to return. "
                "0 indicates return the maximum the server will allow"
            ),
        ),
    ] = settings.RUNSERVER_MAX_SEARCH_HITS_COUNT,
    format: Annotated[
        Optional[Literal["ids", "exact", "canonical"]],
        Query(
            description=(
                "Not implemented except `exact` (default): other values return 501. "
                'If "ids", only include minimum information necessary in Agent, '
                "Activity, Verb and Group Objects to identify them. For Anonymous "
                "Groups this means including the minimum information needed to "
                'identify each member. If "exact", return Agent, Activity, Verb and '
                "Group Objects populated exactly as they were when the Statement was "
                "received. An LRS requesting Statements for the purpose of importing "
                'them would use a format of "exact" in order to maintain Statement '
                'Immutability. If "canonical", return Activity Objects and Verbs '
                "populated with the canonical definition of the Activity Objects and "
                "Display of the Verbs  as determined by the LRS, after applying the "
                "language filtering process  defined below, and return the original "
                'Agent and Group Objects as in "exact" mode.'
            ),
        ),
    ] = "exact",
    attachments: Annotated[
        Optional[bool],
        Query(
            description=(
                "Not implemented: `true` returns 501. "
                'If "true", the LRS uses the multipart response format and includes '
                'all attachments as described previously. If "false", the LRS sends '
                "the prescribed response with Content-Type application/json and "
                "does not send attachment data."
            ),
        ),
    ] = False,
    ascending: Annotated[
        Optional[bool],
        Query(
            description='If "true", return results in ascending order of stored time'
        ),
    ] = False,
    mine: Annotated[
        Optional[bool],
        Query(
            description=(
                'If "true", return only the results for which the authority matches '
                'the "agent" associated to the user that is making the query.'
            ),
        ),
    ] = False,
    ###
    # Private use query string parameters
    ###
    search_after: Annotated[
        Optional[str],
        Query(
            description=(
                "Sorting data to allow pagination through large number of search "
                "results."
                "NB: for internal use, not part of the LRS specification."
            ),
        ),
    ] = None,
    pit_id: Annotated[
        Optional[str],
        Query(
            description=(
                "Point-in-time ID to ensure consistency of search requests through "
                "multiple pages."
                "NB: for internal use, not part of the LRS specification."
            ),
        ),
    ] = None,
    _=Depends(strict_query_params),
) -> Dict:
    """Read a single xAPI Statement or multiple xAPI Statements.

    LRS Specification:
    https://github.com/adlnet/xAPI-Spec/blob/1.0.3/xAPI-Communication.md#213-get-statements
    """
    # xAPI: limit=0 means the server maximum. Never pass 0 to backends
    # (MongoDB/ClickHouse treat 0 as unlimited).
    max_hits = settings.RUNSERVER_MAX_SEARCH_HITS_COUNT
    if limit is None or limit == 0 or limit > max_hits:
        limit = max_hits

    _ensure_valid_target(current_user)

    if pit_id is not None:
        try:
            pit_id = unbind_pit_id(pit_id, current_user.target)
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(error),
            ) from error

    # 400 Bad Request for requests using both `statement_id` and `voided_statement_id`
    if (statement_id is not None) and (voided_statement_id is not None):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Query parameters cannot include both `statementId`"
                "and `voidedStatementId`"
            ),
        )

    # Honesty: do not silently ignore unimplemented GET parameters.
    if voided_statement_id is not None:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="The `voidedStatementId` query parameter is not implemented",
        )
    if attachments:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="The `attachments=true` query parameter is not implemented",
        )
    if format is not None and format != "exact":
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="The `format` query parameter only supports `exact`",
        )

    # 400 Bad Request for any request containing `statement_id` or
    # `voided_statement_id` and any other parameter besides `attachments` or `format`.
    # NB: `limit` and `ascending` are not handled to simplify implementation, and as it
    # has no incidence on UX, when fetching a single statement
    excluded_params = [
        agent,
        verb,
        activity,
        registration,
        related_activities,
        related_agents,
        since,
        until,
    ]
    # NB: bool(param) relies on all defaults being None, 0, or False
    if (statement_id or voided_statement_id) and any(
        bool(param) for param in excluded_params
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Querying by id only accepts `attachments` and `format` as extra "
                "parameters"
            ),
        )

    query_payload: Dict = {
        "statement_id": statement_id,
        "voided_statement_id": voided_statement_id,
        "verb": IRI(verb) if verb else None,
        "activity": IRI(activity) if activity else None,
        "registration": registration,
        "related_activities": related_activities,
        "related_agents": related_agents,
        "since": since,
        "until": until,
        "limit": limit,
        "format": format,
        "attachments": attachments,
        "ascending": ascending,
        "search_after": search_after,
        "pit_id": pit_id,
    }
    if agent is not None:
        try:
            parsed_agent = TypeAdapter(BaseXapiAgent).validate_json(agent)
        except ValidationError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid query parameters",
            ) from error
        query_payload["agent"] = _parse_agent_parameters(
            parsed_agent.model_dump(mode="json")
        )

    # mine: If using scopes, only restrict users with limited scopes
    if settings.LRS_RESTRICT_BY_SCOPES:
        if not current_user.scopes.is_authorized("statements/read"):
            mine = True
    # mine: If using only authority, always restrict (otherwise, use the default value)
    elif settings.LRS_RESTRICT_BY_AUTHORITY:
        mine = True

    if mine:
        query_payload["authority"] = _parse_agent_parameters(
            current_user.agent.model_dump(mode="json")
        )

    try:
        params = RalphStatementsQuery.model_validate(
            {key: value for key, value in query_payload.items() if value is not None}
        )
    except ValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid query parameters",
        ) from error

    # Query Database
    try:
        query_result = await await_if_coroutine(
            BACKEND_CLIENT.query_statements(
                params=params,
                target=current_user.target,
            )
        )
    except BackendException as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="xAPI statements query failed",
        ) from error

    # Prepare the link to get the next page of the request, while preserving the
    # consistency of search results.
    # NB: There is an unhandled edge case where the total number of results is
    # exactly a multiple of the "limit", in which case we'll offer an extra page
    # with 0 results.
    response = {}
    if len(query_result.statements) == limit:
        # Search after relies on sorting info located in the last hit
        path = request.url.path
        query = dict(request.query_params)

        query.update(
            {
                "pit_id": bind_pit_id(query_result.pit_id, current_user.target),
                "search_after": query_result.search_after,
            }
        )

        response.update(
            {
                "more": ParseResult(
                    scheme="",
                    netloc="",
                    path=path,
                    params="",
                    query=urlencode(query),
                    fragment="",
                ).geturl(),
            }
        )

    return {**response, "statements": query_result.statements}


@router.put("/", responses=POST_PUT_RESPONSES, status_code=status.HTTP_204_NO_CONTENT)
@router.put("", responses=POST_PUT_RESPONSES, status_code=status.HTTP_204_NO_CONTENT)
async def put(
    current_user: Annotated[
        AuthenticatedUser,
        Security(get_authenticated_user, scopes=["statements/write"]),
    ],
    statement: LaxStatement,
    background_tasks: BackgroundTasks,
    statement_id: UUID = Query(alias="statementId"),
    _=Depends(strict_query_params),
    __=Depends(enforce_max_request_body),
) -> None:
    """Store a single statement as a single member of a set.

    LRS Specification:
    https://github.com/adlnet/xAPI-Spec/blob/1.0.3/xAPI-Communication.md#211-put-statements
    """
    _ensure_valid_target(current_user)

    statement_as_dict = statement.model_dump(exclude_unset=True, mode="json")
    statement_id = str(statement_id)

    statement_as_dict.update(id=str(statement_as_dict.get("id", statement_id)))
    if statement_id != statement_as_dict["id"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="xAPI statement id does not match given statementId",
        )

    _enrich_statement_with_stored(statement_as_dict)
    _enrich_statement_with_timestamp(statement_as_dict)
    _enrich_statement_with_authority(statement_as_dict, current_user)

    try:
        if isinstance(BACKEND_CLIENT, BaseLRSBackend):
            existing_statements = list(
                BACKEND_CLIENT.query_statements_by_ids(
                    ids=[statement_id], target=current_user.target
                )
            )
        else:
            existing_statements = [
                x
                async for x in BACKEND_CLIENT.query_statements_by_ids(
                    ids=[statement_id], target=current_user.target
                )
            ]
    except BackendException as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="xAPI statements query failed",
        ) from error

    if existing_statements:
        # The LRS specification calls for deep comparison of duplicate statement ids.
        # In the case that the current statement is not equivalent to one found
        # in the database we return a 409, otherwise the usual 204.
        for existing in existing_statements:
            if not statements_are_equivalent(statement_as_dict, existing):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A different statement already exists with the same ID",
                )
        return

    # For valid requests, CREATE so a concurrent PUT cannot overwrite.
    try:
        success_count = await await_if_coroutine(
            BACKEND_CLIENT.write(
                data=[statement_as_dict],
                target=current_user.target,
                ignore_errors=False,
                operation_type=BaseOperationType.CREATE,
            )
        )
    except (BackendException, BadFormatException) as exc:
        if _is_create_conflict(exc):
            remaining = await _filter_existing_statements(
                {statement_id: statement_as_dict}, current_user
            )
            if not remaining:
                return
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A different statement already exists with the same ID",
            ) from exc
        logger.error("Failed to index submitted statement")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Statement indexation failed",
        ) from exc

    logger.info("Indexed %d statements with success", success_count)
    if success_count:
        _schedule_forward(background_tasks, statement_as_dict, "put")


async def _post_statements_standard(
    statements: List[LaxStatement],
    current_user: AuthenticatedUser,
    background_tasks: BackgroundTasks,
    response: Response,
) -> Union[List[str], None]:
    """Default xAPI POST behaviour (atomic batch)."""
    statements_dict = _statements_to_dict(statements, current_user)

    statements_dict = await _filter_existing_statements(statements_dict, current_user)
    if not statements_dict:
        response.status_code = status.HTTP_204_NO_CONTENT
        return None

    success_count = await _write_statements(statements_dict, current_user)
    logger.info("Indexed %d statements with success", success_count)
    if success_count:
        _schedule_forward(background_tasks, list(statements_dict.values()), "post")
    return list(statements_dict)


async def _post_statements_partial_success(
    body: object,
    current_user: AuthenticatedUser,
    background_tasks: BackgroundTasks,
    response: Response,
) -> PartialSuccessResponse:
    """Opt-in partial ingestion for bulk backfill (issue #622)."""
    valid_items, errors = partition_statements(body)
    inserted_ids: List[str] = []

    if not valid_items:
        payload = build_partial_success_response(
            inserted_ids=inserted_ids, errors=errors
        )
        response.status_code = status.HTTP_400_BAD_REQUEST
        return payload

    statements = [statement for _, statement in valid_items]
    statements_dict = _statements_to_dict(
        statements, current_user, partial_success=True
    )
    index_by_id = {
        stmt_id: body_index
        for (body_index, _), stmt_id in zip(valid_items, statements_dict.keys())
    }

    try:
        statements_dict = await _filter_existing_statements(
            statements_dict, current_user, partial_success=True
        )
    except ValueError as exc:
        payload = build_partial_success_response(inserted_ids=[], errors=errors)
        payload.errors.append(PartialSuccessError(index=-1, reason=str(exc)))
        response.status_code = status.HTTP_409_CONFLICT
        return payload

    index_by_id = {
        stmt_id: body_index
        for stmt_id, body_index in index_by_id.items()
        if stmt_id in statements_dict
    }

    if statements_dict:
        inserted_ids, es_errors = await _write_statements_partial(
            statements_dict, current_user, index_by_id
        )
        errors.extend(es_errors)
        logger.info(
            "Partial success: indexed %d statements (%d rejected)",
            len(inserted_ids),
            len(errors),
        )
        if inserted_ids:
            _schedule_forward(
                background_tasks,
                [statements_dict[stmt_id] for stmt_id in inserted_ids],
                "post",
            )

    payload = build_partial_success_response(inserted_ids=inserted_ids, errors=errors)
    if payload.inserted == 0:
        response.status_code = status.HTTP_400_BAD_REQUEST
    return payload


@router.post("/", responses=POST_RESPONSES)
@router.post("", responses=POST_RESPONSES)
async def post(  # noqa: PLR0913
    request: Request,
    current_user: Annotated[
        AuthenticatedUser,
        Security(get_authenticated_user, scopes=["statements/write"]),
    ],
    background_tasks: BackgroundTasks,
    response: Response,
    partial_success: Annotated[
        Optional[bool],
        Query(
            alias="partialSuccess",
            description="When true, valid statements are stored and invalid ones "
            "are reported without rejecting the whole batch. When false, forces "
            "xAPI-strict even if RALPH_LRS_PARTIAL_SUCCESS_DEFAULT is set. "
            "When omitted, the server default applies.",
        ),
    ] = None,
    ignore_invalid: Annotated[
        bool,
        Query(
            alias="ignoreInvalid",
            description="Alias of partialSuccess.",
        ),
    ] = False,
    _=Depends(strict_query_params),
    __=Depends(enforce_max_request_body),
) -> Union[List[str], PartialSuccessResponse, None]:
    """Store a set of statements (or a single statement as a single member of a set).

    By default the batch is atomic: one invalid statement rejects the entire request
    (xAPI-strict). Pass ``?partialSuccess=true`` (or ``?ignoreInvalid=true``) to
    index valid statements and return a per-index error report for invalid ones.
    Set ``RALPH_LRS_PARTIAL_SUCCESS_DEFAULT=true`` to enable partial ingestion
    for clients that do not send the query flag (e.g. Moodle logstore). Use
    ``?partialSuccess=false`` to force strict mode when the server default is on.

    NB: at this time, using POST to make a GET request, is not supported.
    LRS Specification:
    https://github.com/adlnet/xAPI-Spec/blob/1.0.3/xAPI-Communication.md#212-post-statements
    """
    _ensure_valid_target(current_user)
    try:
        body = await request.json()
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON body",
        ) from exc

    _reject_oversized_statement_batch(body)

    if partial_success_enabled(
        partial_success=partial_success,
        ignore_invalid=ignore_invalid,
        default_enabled=settings.LRS_PARTIAL_SUCCESS_DEFAULT,
    ):
        return await _post_statements_partial_success(
            body, current_user, background_tasks, response
        )

    statements = validate_strict_statements(body)
    return await _post_statements_standard(
        statements, current_user, background_tasks, response
    )
