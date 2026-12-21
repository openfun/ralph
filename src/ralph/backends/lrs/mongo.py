"""MongoDB LRS backend for Ralph."""

import logging
from io import IOBase
from typing import Iterable, Iterator, List, Optional, Union

from bson.objectid import ObjectId
from pydantic_settings import SettingsConfigDict
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError, OperationFailure

import ralph.conf
from ralph.backends.data.base import BaseOperationType
from ralph.backends.data.mongo import (
    MongoDataBackend,
    MongoDataBackendSettings,
    MongoQuery,
)
from ralph.backends.lrs.base import (
    RELATED_AGENTS_FIELDS,
    AgentParameters,
    BaseLRSBackend,
    BaseLRSBackendSettings,
    RalphStatementsQuery,
    StatementQueryResult,
)
from ralph.conf import BASE_SETTINGS_CONFIG
from ralph.exceptions import BackendException, BackendParameterException

logger = logging.getLogger(__name__)

UNIQUE_STATEMENT_ID_INDEX = "unique_statement_id"
STATEMENT_ID_INDEX = "statement_id"
STATEMENT_TIMESTAMP_INDEX = "statement_timestamp"
UNIQUE_STATEMENT_ID_DUPES_MSG = (
    "Cannot enable RALPH_LRS_MONGO_UNIQUE_STATEMENT_IDS: "
    "the collection already has duplicate _source.id values. "
    "Deduplicate then retry. See UPGRADE.md."
)


class MongoLRSBackendSettings(BaseLRSBackendSettings, MongoDataBackendSettings):
    """MongoDB LRS backend default configuration."""

    model_config = {
        **BASE_SETTINGS_CONFIG,
        **SettingsConfigDict(env_prefix="RALPH_BACKENDS__LRS__MONGO__"),
    }


class MongoLRSBackend(BaseLRSBackend[MongoLRSBackendSettings], MongoDataBackend):
    """MongoDB LRS backend."""

    def ensure_unique_statement_id_index(self, target: Optional[str] = None) -> None:
        """Create a unique index on ``_source.id`` or fail if duplicates exist."""
        collection = self._get_target_collection(target)
        try:
            collection.create_index(
                [("_source.id", ASCENDING)],
                name=UNIQUE_STATEMENT_ID_INDEX,
                unique=True,
            )
        except (DuplicateKeyError, OperationFailure) as error:
            logger.error(UNIQUE_STATEMENT_ID_DUPES_MSG)
            raise BackendException(UNIQUE_STATEMENT_ID_DUPES_MSG) from error

    def ensure_read_indexes(self, target: Optional[str] = None) -> None:
        """Create non-unique indexes used by LRS GET (id lookup and timestamp sort)."""
        collection = self._get_target_collection(target)
        names = {index["name"] for index in collection.list_indexes()}
        if UNIQUE_STATEMENT_ID_INDEX not in names and STATEMENT_ID_INDEX not in names:
            collection.create_index(
                [("_source.id", ASCENDING)],
                name=STATEMENT_ID_INDEX,
            )
        if STATEMENT_TIMESTAMP_INDEX not in names:
            collection.create_index(
                [("_source.timestamp", ASCENDING), ("_id", ASCENDING)],
                name=STATEMENT_TIMESTAMP_INDEX,
            )

    def write(
        self,
        data: Union[IOBase, Iterable[bytes], Iterable[dict]],
        target: Optional[str] = None,
        chunk_size: Optional[int] = None,
        ignore_errors: bool = False,
        operation_type: Optional[BaseOperationType] = None,
    ) -> int:
        """Write statements; optionally enforce unique ``_source.id`` first."""
        # Look up at call time: tests/api/test_cors.py reloads ralph.conf.
        if ralph.conf.settings.LRS_MONGO_UNIQUE_STATEMENT_IDS:
            self.ensure_unique_statement_id_index(target=target)
        self.ensure_read_indexes(target=target)
        return super().write(data, target, chunk_size, ignore_errors, operation_type)

    def query_statements(
        self, params: RalphStatementsQuery, target: Optional[str] = None
    ) -> StatementQueryResult:
        """Return the results of a statements query using xAPI parameters."""
        self.ensure_read_indexes(target=target)
        query = self.get_query(params)
        try:
            mongo_response = list(
                self.read(query=query, target=target, chunk_size=params.limit)
            )
        except (BackendException, BackendParameterException) as error:
            logger.error("Failed to read from MongoDB")
            raise error

        search_after = None
        if mongo_response:
            search_after = mongo_response[-1]["_id"]

        return StatementQueryResult(
            statements=[document["_source"] for document in mongo_response],
            pit_id=None,
            search_after=search_after,
        )

    def query_statements_by_ids(
        self, ids: List[str], target: Optional[str] = None
    ) -> Iterator[dict]:
        """Yield statements with matching ids from the backend."""
        self.ensure_read_indexes(target=target)
        query = self.query_class(filter={"_source.id": {"$in": ids}})
        try:
            mongo_response = self.read(query=query, target=target)
            yield from (document["_source"] for document in mongo_response)
        except (BackendException, BackendParameterException) as error:
            logger.error("Failed to read from MongoDB")
            raise error

    @staticmethod
    def get_query(params: RalphStatementsQuery) -> MongoQuery:
        """Construct query from statement parameters."""
        mongo_query_filters = {}

        if params.statement_id:
            mongo_query_filters.update({"_source.id": params.statement_id})

        if params.related_agents:
            MongoLRSBackend._add_related_agent_filters(
                mongo_query_filters, params.agent
            )
        else:
            MongoLRSBackend._add_agent_filters(
                mongo_query_filters, params.agent, "actor"
            )
        MongoLRSBackend._add_agent_filters(
            mongo_query_filters, params.authority, "authority"
        )

        if params.verb:
            mongo_query_filters.update({"_source.verb.id": params.verb})

        if params.activity:
            mongo_query_filters.update(
                {
                    "_source.object.id": params.activity,
                },
            )

        if params.since:
            mongo_query_filters.update({"_source.timestamp": {"$gt": params.since}})

        if params.until:
            if not params.since:
                mongo_query_filters["_source.timestamp"] = {}
            mongo_query_filters["_source.timestamp"].update({"$lte": params.until})

        if params.search_after:
            search_order = "$gt" if params.ascending else "$lt"
            mongo_query_filters.update(
                {"_id": {search_order: ObjectId(params.search_after)}}
            )

        mongo_sort_order = ASCENDING if params.ascending else DESCENDING
        mongo_query_sort = [
            ("_source.timestamp", mongo_sort_order),
            ("_id", mongo_sort_order),
        ]

        # Note: `params` fields are validated thus we skip MongoQuery validation.
        return MongoQuery.model_construct(
            filter=mongo_query_filters, limit=params.limit, sort=mongo_query_sort
        )

    @staticmethod
    def _add_one_agent_filter(
        mongo_query_filters: dict,
        agent_params: AgentParameters,
        target_field: Union[str, tuple[str, ...]],
    ) -> None:
        """Add filters for a single agent to mongo_query_filters."""
        if not agent_params:
            return

        if not isinstance(agent_params, dict):
            agent_params = agent_params.model_dump()

        if not isinstance(target_field, str):
            target_field = ".".join(target_field)

        if agent_params.get("mbox"):
            key = f"_source.{target_field}.mbox"
            mongo_query_filters.update({key: agent_params.get("mbox")})

        if agent_params.get("mbox_sha1sum"):
            key = f"_source.{target_field}.mbox_sha1sum"
            mongo_query_filters.update({key: agent_params.get("mbox_sha1sum")})

        if agent_params.get("openid"):
            key = f"_source.{target_field}.openid"
            mongo_query_filters.update({key: agent_params.get("openid")})

        if agent_params.get("account__name"):
            key_name = f"_source.{target_field}.account.name"
            key_homepage = f"_source.{target_field}.account.homePage"
            clauses = [
                {key_name: agent_params.get("account__name")},
                {key_homepage: agent_params.get("account__home_page")},
            ]
            if "$and" in mongo_query_filters:
                mongo_query_filters["$and"].extend(clauses)
            else:
                mongo_query_filters["$and"] = clauses

    @classmethod
    def _add_agent_filters(
        cls,
        mongo_query_filters: dict,
        agent_params: Union[AgentParameters, list[AgentParameters]],
        target_field: Union[str, tuple[str, ...]],
    ) -> None:
        """Add filters relative to agents to mongo_query_filters.

        Args:
            mongo_query_filters (dict): Filters passed to MongoDB query.
            agent_params (AgentParameters): Agent query parameters to search for.
            target_field (str): The target agent field name to perform the search.
        """
        if not agent_params:
            return

        if not isinstance(agent_params, list):
            cls._add_one_agent_filter(mongo_query_filters, agent_params, target_field)
            return

        filters = []
        for params in agent_params:
            if not params:
                continue
            one_filter: dict = {}
            cls._add_one_agent_filter(one_filter, params, target_field)
            if one_filter:
                filters.append(one_filter)
        if not filters:
            return
        # A related-agents clause may already occupy `$or`. Keep both.
        if "$or" in mongo_query_filters:
            clauses = [
                {"$or": mongo_query_filters.pop("$or")},
                {"$or": filters},
            ]
            if "$and" in mongo_query_filters:
                mongo_query_filters["$and"].extend(clauses)
            else:
                mongo_query_filters["$and"] = clauses
        else:
            mongo_query_filters["$or"] = filters

    @classmethod
    def _add_related_agent_filters(
        cls, mongo_query_filters: dict, agent_params: AgentParameters
    ) -> None:
        """Add filters relative to agents to `where`, including any 'related agents'."""
        if not agent_params:
            return

        related_filters = []
        for field in RELATED_AGENTS_FIELDS:
            field_filter = {}
            cls._add_agent_filters(
                mongo_query_filters=field_filter,
                agent_params=agent_params,
                target_field=field,
            )
            if len(field_filter) > 0:
                related_filters.append(field_filter)
        if len(related_filters) > 0:
            mongo_query_filters.update({"$or": related_filters})
