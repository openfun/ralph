"""Tests for the GET statements endpoint of the Ralph API."""

import json
from datetime import datetime, timedelta
from urllib.parse import parse_qs, quote_plus, urlparse

import pytest
import responses
from elasticsearch.helpers import bulk

from ralph.api.auth.basic import get_basic_auth_user
from ralph.backends.data.base import BaseOperationType
from ralph.backends.data.clickhouse import ClickHouseDataBackend
from ralph.backends.data.mongo import MongoDataBackend
from ralph.conf import AuthBackend
from ralph.exceptions import BackendException

from tests.fixtures.backends import (
    CLICKHOUSE_TEST_DATABASE,
    CLICKHOUSE_TEST_HOST,
    CLICKHOUSE_TEST_PORT,
    CLICKHOUSE_TEST_TABLE_NAME,
    ES_TEST_INDEX,
    MONGO_TEST_COLLECTION,
    MONGO_TEST_DATABASE,
    get_async_es_test_backend,
    get_async_mongo_test_backend,
    get_clickhouse_test_backend,
    get_es_test_backend,
    get_mongo_test_backend,
)

from ..fixtures.auth import (
    AUDIENCE,
    CLIENT_ID,
    CLIENT_SECRET,
    ISSUER_URI,
    TOKEN_ISS,
    mock_basic_auth_user,
    mock_oidc_user,
)
from ..helpers import mock_activity, mock_agent, mock_verb


def insert_es_statements(es_client, statements, index=ES_TEST_INDEX):
    """Insert a bunch of example statements into Elasticsearch for testing."""
    bulk(
        es_client,
        [
            {
                "_index": index,
                "_id": statement["id"],
                "_op_type": "index",
                "_source": statement,
            }
            for statement in statements
        ],
    )
    es_client.indices.refresh()


def insert_mongo_statements(mongo_client, statements, collection):
    """Insert a bunch of example statements into MongoDB for testing."""
    database = getattr(mongo_client, MONGO_TEST_DATABASE)
    collection = getattr(database, collection)
    collection.insert_many(
        list(
            MongoDataBackend.to_documents(
                data=statements,
                ignore_errors=True,
                operation_type=BaseOperationType.CREATE,
            )
        )
    )


def insert_clickhouse_statements(statements, table):
    """Insert a bunch of example statements into ClickHouse for testing."""
    settings = ClickHouseDataBackend.settings_class(
        HOST=CLICKHOUSE_TEST_HOST,
        PORT=CLICKHOUSE_TEST_PORT,
        DATABASE=CLICKHOUSE_TEST_DATABASE,
        EVENT_TABLE_NAME=CLICKHOUSE_TEST_TABLE_NAME,
    )
    backend = ClickHouseDataBackend(settings=settings)
    success = backend.write(statements, target=table)
    assert success == len(statements)


@pytest.fixture(params=["async_es", "async_mongo", "es", "mongo", "clickhouse"])
def insert_statements_and_monkeypatch_backend(
    request, es_custom, mongo_custom, clickhouse_custom, monkeypatch
):
    """(Security) Return a function that inserts statements into each backend."""

    def _insert_statements_and_monkeypatch_backend(statements, target=None):
        """Insert statements once into each backend."""
        backend_client_class_path = "ralph.api.routers.statements.BACKEND_CLIENT"
        if request.param == "async_es":
            target = target if target else ES_TEST_INDEX
            client = es_custom(index=target)
            insert_es_statements(client, statements, target)
            monkeypatch.setattr(backend_client_class_path, get_async_es_test_backend())
            return
        if request.param == "async_mongo":
            target = target if target else MONGO_TEST_COLLECTION
            client = mongo_custom(collection=target)
            insert_mongo_statements(client, statements, target)
            monkeypatch.setattr(
                backend_client_class_path, get_async_mongo_test_backend()
            )
            return
        if request.param == "es":
            target = target if target else ES_TEST_INDEX
            client = es_custom(index=target)
            insert_es_statements(client, statements, target)
            monkeypatch.setattr(backend_client_class_path, get_es_test_backend())
            return
        if request.param == "mongo":
            target = target if target else MONGO_TEST_COLLECTION
            client = mongo_custom(collection=target)
            insert_mongo_statements(client, statements, target)
            monkeypatch.setattr(backend_client_class_path, get_mongo_test_backend())
            return
        if request.param == "clickhouse":
            target = target if target else CLICKHOUSE_TEST_TABLE_NAME
            _ = clickhouse_custom(event_table_name=target)
            insert_clickhouse_statements(statements, target)
            monkeypatch.setattr(
                backend_client_class_path, get_clickhouse_test_backend()
            )
            return

    return _insert_statements_and_monkeypatch_backend


@pytest.mark.anyio
@pytest.mark.parametrize(
    "ifi",
    [
        "mbox",
        "mbox_sha1sum",
        "openid",
        "account_same_home_page",
        "account_different_home_page",
    ],
)
async def test_api_statements_get_mine(
    client, monkeypatch, fs, insert_statements_and_monkeypatch_backend, ifi
):
    """(Security) Test that the get statements API route, given a "mine=True"
    query parameter returns a list of statements filtered by authority.
    """

    # Create two distinct agents
    if ifi == "account_same_home_page":
        agent_1 = mock_agent("account", 1, home_page_id=1)
        agent_1_bis = mock_agent(
            "account", 1, home_page_id=1, name="myname", use_object_type=False
        )
        agent_2 = mock_agent("account", 2, home_page_id=1)
    elif ifi == "account_different_home_page":
        agent_1 = mock_agent("account", 1, home_page_id=1)
        agent_1_bis = mock_agent(
            "account", 1, home_page_id=1, name="myname", use_object_type=False
        )
        agent_2 = mock_agent("account", 1, home_page_id=2)
    else:
        agent_1 = mock_agent(ifi, 1)
        agent_1_bis = mock_agent(ifi, 1, name="myname", use_object_type=False)
        agent_2 = mock_agent(ifi, 2)

    username_1 = "jane"
    password_1 = "janepwd"
    scopes = ["statements/read/mine"]

    credentials_1_bis = mock_basic_auth_user(
        fs, username_1, password_1, scopes, agent_1_bis
    )

    # Clear cache before each test iteration
    get_basic_auth_user.cache_clear()

    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
            "actor": agent_1,
            "authority": agent_1,
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
            "actor": agent_1,
            "authority": agent_2,
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    # Default restrict-by-scopes: ``statements/read/mine`` implies mine=True
    response = await client.get(
        "/xAPI/statements/",
        headers={"Authorization": f"Basic {credentials_1_bis}"},
    )
    assert response.status_code == 200
    assert response.json() == {"statements": [statements[0]]}

    # Opt-out: unrestricted GET still returns every statement
    monkeypatch.setattr(
        "ralph.api.routers.statements.settings.LRS_RESTRICT_BY_AUTHORITY", False
    )
    monkeypatch.setattr(
        "ralph.api.routers.statements.settings.LRS_RESTRICT_BY_SCOPES", False
    )
    monkeypatch.setattr("ralph.api.auth.basic.settings.LRS_RESTRICT_BY_SCOPES", False)
    response = await client.get(
        "/xAPI/statements/",
        headers={"Authorization": f"Basic {credentials_1_bis}"},
    )
    assert response.status_code == 200
    assert response.json() == {"statements": [statements[1], statements[0]]}

    response = await client.get(
        "/xAPI/statements/?mine=False",
        headers={"Authorization": f"Basic {credentials_1_bis}"},
    )
    assert response.status_code == 200
    assert response.json() == {"statements": [statements[1], statements[0]]}

    # Only fetch mine (explicit) : Return filtered statements
    response = await client.get(
        "/xAPI/statements/?mine=True",
        headers={"Authorization": f"Basic {credentials_1_bis}"},
    )
    assert response.status_code == 200
    assert response.json() == {"statements": [statements[0]]}

    # Only fetch mine (implicit with RALPH_LRS_RESTRICT_BY_AUTHORITY=True): Return
    # filtered statements
    monkeypatch.setattr(
        "ralph.api.routers.statements.settings.LRS_RESTRICT_BY_AUTHORITY", True
    )
    response = await client.get(
        "/xAPI/statements/",
        headers={"Authorization": f"Basic {credentials_1_bis}"},
    )
    assert response.status_code == 200
    assert response.json() == {"statements": [statements[0]]}

    # Only fetch mine (implicit) with contradictory user request: Return filtered
    # statements
    response = await client.get(
        "/xAPI/statements/?mine=False",
        headers={"Authorization": f"Basic {credentials_1_bis}"},
    )
    assert response.status_code == 200
    assert response.json() == {"statements": [statements[0]]}

    # Fetch "mine" by id with a single forbidden statement : Return empty list
    response = await client.get(
        f"/xAPI/statements/?statementId={statements[1]['id']}&mine=True",
        headers={"Authorization": f"Basic {credentials_1_bis}"},
    )
    assert response.status_code == 200
    assert response.json() == {"statements": []}

    # Check that invalid parameters returns an error
    response = await client.get(
        "/xAPI/statements/?mine=BigBoat",
        headers={"Authorization": f"Basic {credentials_1_bis}"},
    )
    assert response.status_code == 422


@pytest.mark.anyio
async def test_api_statements_get_empty_scopes_unauthorized(client, fs):
    """With restrict-by-scopes, a user without scopes cannot GET statements."""
    credentials = mock_basic_auth_user(fs, scopes=[])
    get_basic_auth_user.cache_clear()
    response = await client.get(
        "/xAPI/statements/",
        headers={"Authorization": f"Basic {credentials}"},
    )
    assert response.status_code == 401


@pytest.mark.anyio
async def test_api_statements_get(
    client, insert_statements_and_monkeypatch_backend, basic_auth_credentials
):
    """Test the get statements API route without any filters set up."""

    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    # Confirm that calling this with and without the trailing slash both work
    for path in ("/xAPI/statements", "/xAPI/statements/"):
        response = await client.get(
            path, headers={"Authorization": f"Basic {basic_auth_credentials}"}
        )

        assert response.status_code == 200
        assert response.json() == {"statements": [statements[1], statements[0]]}


@pytest.mark.anyio
async def test_api_statements_get_from_target(
    fs, client, insert_statements_and_monkeypatch_backend
):
    """Test the get statements API route with a different target."""

    # Create one user with a specific target
    username = "jane"
    password = "janepwd"
    scopes = ["all"]
    target = "custom_target"
    agent = mock_agent("account", 1, home_page_id=1)

    credentials = mock_basic_auth_user(fs, username, password, scopes, agent, target)

    # Clear cache before each test iteration
    get_basic_auth_user.cache_clear()

    # Insert statements into the default target
    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    # Insert statements into the custom target
    custom_target = "custom_target"
    statements_custom = [
        {
            "id": "1267b160-d958-4f51-b8b8-1892002dba12",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
        {
            "id": "23c81e98-1763-4730-8cfc-f5ab34f1ba23",
            "timestamp": datetime.now().isoformat(),
        },
    ]
    insert_statements_and_monkeypatch_backend(statements_custom, custom_target)

    # Confirm that calling this for a user with a custom target works retrieved
    # statements from custom target only
    response = await client.get(
        "/xAPI/statements",
        headers={"Authorization": f"Basic {credentials}"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "statements": [statements_custom[1], statements_custom[0]]
    }


@pytest.mark.anyio
async def test_api_statements_get_ascending(
    client, insert_statements_and_monkeypatch_backend, basic_auth_credentials
):
    """Test the get statements API route, given an "ascending" query parameter, should
    return statements in ascending order by their timestamp.
    """

    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    response = await client.get(
        "/xAPI/statements/?ascending=true",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )

    assert response.status_code == 200
    assert response.json() == {"statements": [statements[0], statements[1]]}


@pytest.mark.anyio
async def test_api_statements_get_by_statement_id(
    client, insert_statements_and_monkeypatch_backend, basic_auth_credentials
):
    """Test the get statements API route, given a "statementId" query parameter, should
    return a list of statements matching the given statementId.
    """

    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    response = await client.get(
        f"/xAPI/statements/?statementId={statements[1]['id']}",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )

    assert response.status_code == 200
    assert response.json() == {"statements": [statements[1]]}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "ifi",
    [
        "mbox",
        "mbox_sha1sum",
        "openid",
        "account_same_home_page",
        "account_different_home_page",
    ],
)
async def test_api_statements_get_by_agent(
    client, ifi, insert_statements_and_monkeypatch_backend, basic_auth_credentials
):
    """Test the get statements API route, given an "agent" query parameter, should
    return a list of statements filtered by the given agent.
    """

    # Create two distinct agents
    if ifi == "account_same_home_page":
        agent_1 = mock_agent("account", 1, home_page_id=1)
        agent_2 = mock_agent("account", 2, home_page_id=1)
    elif ifi == "account_different_home_page":
        agent_1 = mock_agent("account", 1, home_page_id=1)
        agent_2 = mock_agent("account", 1, home_page_id=2)
    else:
        agent_1 = mock_agent(ifi, 1)
        agent_2 = mock_agent(ifi, 2)

    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": datetime.now().isoformat(),
            "actor": agent_1,
            "authority": agent_1,
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
            "actor": agent_2,
            "authority": agent_1,
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    response = await client.get(
        f"/xAPI/statements/?agent={quote_plus(json.dumps(agent_1))}",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )

    assert response.status_code == 200
    assert response.json() == {"statements": [statements[0]]}


@pytest.mark.anyio
async def test_api_statements_get_by_verb(
    client, insert_statements_and_monkeypatch_backend, basic_auth_credentials
):
    """Test the get statements API route, given a "verb" query parameter, should
    return a list of statements filtered by the given verb id.
    """

    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": datetime.now().isoformat(),
            "verb": {"id": "http://adlnet.gov/expapi/verbs/experienced"},
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
            "verb": {"id": "http://adlnet.gov/expapi/verbs/played"},
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    response = await client.get(
        "/xAPI/statements/?verb=" + quote_plus("http://adlnet.gov/expapi/verbs/played"),
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )

    assert response.status_code == 200
    assert response.json() == {"statements": [statements[1]]}


@pytest.mark.anyio
async def test_api_statements_get_by_activity(
    client, insert_statements_and_monkeypatch_backend, basic_auth_credentials
):
    """Test the get statements API route, given an "activity" query parameter, should
    return a list of statements filtered by the given activity id.
    """

    activity_0 = mock_activity(0)
    activity_1 = mock_activity(1)

    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": datetime.now().isoformat(),
            "object": activity_0,
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
            "object": activity_1,
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    response = await client.get(
        f"/xAPI/statements/?activity={activity_1['id']}",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )

    assert response.status_code == 200
    assert response.json() == {"statements": [statements[1]]}


@pytest.mark.anyio
async def test_api_statements_get_since_timestamp(
    client, insert_statements_and_monkeypatch_backend, basic_auth_credentials
):
    """Test the get statements API route, given a "since" query parameter, should
    return a list of statements filtered by the given timestamp.
    """

    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    since = (datetime.now() - timedelta(minutes=30)).isoformat()
    response = await client.get(
        f"/xAPI/statements/?since={since}",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )

    assert response.status_code == 200
    assert response.json() == {"statements": [statements[1]]}


@pytest.mark.anyio
async def test_api_statements_get_until_timestamp(
    client, insert_statements_and_monkeypatch_backend, basic_auth_credentials
):
    """Test the get statements API route, given an "until" query parameter,
    should return a list of statements filtered by the given timestamp.
    """

    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    until = (datetime.now() - timedelta(minutes=30)).isoformat()
    response = await client.get(
        f"/xAPI/statements/?until={until}",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )

    assert response.status_code == 200
    assert response.json() == {"statements": [statements[0]]}


@pytest.mark.anyio
async def test_api_statements_get_limit_zero_is_server_max(
    client,
    monkeypatch,
    insert_statements_and_monkeypatch_backend,
    basic_auth_credentials,
):
    """GET ?limit=0 must return at most RUNSERVER_MAX_SEARCH_HITS_COUNT statements.

    xAPI treats 0 as the server maximum. Passing 0 to MongoDB or ClickHouse
    would otherwise mean unlimited.
    """
    monkeypatch.setattr(
        "ralph.api.routers.statements.settings.RUNSERVER_MAX_SEARCH_HITS_COUNT", 2
    )
    statements = [
        {
            "id": "5d345b99-517c-4b54-848e-45010904b177",
            "timestamp": (datetime.now() - timedelta(hours=4)).isoformat(),
        },
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=3)).isoformat(),
        },
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac5",
            "timestamp": (datetime.now() - timedelta(hours=2)).isoformat(),
        },
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac4",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    response = await client.get(
        "/xAPI/statements/?limit=0",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )
    assert response.status_code == 200
    assert len(response.json()["statements"]) == 2


@pytest.mark.anyio
async def test_api_statements_get_with_pagination(
    client,
    monkeypatch,
    insert_statements_and_monkeypatch_backend,
    basic_auth_credentials,
):
    """Test the get statements API route, given a request leading to more results than
    can fit on the first page, should return a list of statements non-exceeding the page
    limit and include a "more" property with a link to get the next page of results.
    """

    monkeypatch.setattr(
        "ralph.api.routers.statements.settings.RUNSERVER_MAX_SEARCH_HITS_COUNT", 2
    )

    statements = [
        {
            "id": "5d345b99-517c-4b54-848e-45010904b177",
            "timestamp": (datetime.now() - timedelta(hours=4)).isoformat(),
        },
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=3)).isoformat(),
        },
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac5",
            "timestamp": (datetime.now() - timedelta(hours=2)).isoformat(),
        },
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac4",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    # First response gets the first two results, with a "more" entry as
    # we have more results to return on a later page.
    first_response = await client.get(
        "/xAPI/statements/",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )
    assert first_response.status_code == 200
    assert first_response.json()["statements"] == [statements[4], statements[3]]
    more = urlparse(first_response.json()["more"])
    more_query_params = parse_qs(more.query)
    assert more.path == "/xAPI/statements/"
    assert all(key in more_query_params for key in ("pit_id", "search_after"))

    # Second response gets the missing result from the first response.
    second_response = await client.get(
        first_response.json()["more"],
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )
    assert second_response.status_code == 200
    assert second_response.json()["statements"] == [statements[2], statements[1]]
    more = urlparse(first_response.json()["more"])
    more_query_params = parse_qs(more.query)
    assert more.path == "/xAPI/statements/"
    assert all(key in more_query_params for key in ("pit_id", "search_after"))

    # Third response gets the missing result from the first response
    third_response = await client.get(
        second_response.json()["more"],
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )
    assert third_response.status_code == 200
    assert third_response.json() == {"statements": [statements[0]]}


@pytest.mark.anyio
async def test_api_statements_get_with_pagination_and_query(
    client,
    monkeypatch,
    insert_statements_and_monkeypatch_backend,
    basic_auth_credentials,
):
    """Test the get statements API route, given a request with a query parameter
    leading to more results than can fit on the first page, should return a list
    of statements non-exceeding the page limit and include a "more" property with
    a link to get the next page of results.
    """

    monkeypatch.setattr(
        "ralph.api.routers.statements.settings.RUNSERVER_MAX_SEARCH_HITS_COUNT", 2
    )

    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "verb": {
                "id": "https://w3id.org/xapi/video/verbs/played",
                "display": {"en-US": "played"},
            },
            "timestamp": (datetime.now() - timedelta(hours=2)).isoformat(),
        },
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac1",
            "verb": {
                "id": "https://w3id.org/xapi/video/verbs/played",
                "display": {"en-US": "played"},
            },
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "verb": {
                "id": "https://w3id.org/xapi/video/verbs/played",
                "display": {"en-US": "played"},
            },
            "timestamp": datetime.now().isoformat(),
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    # First response gets the first two results, with a "more" entry as
    # we have more results to return on a later page.
    first_response = await client.get(
        "/xAPI/statements/?verb="
        + quote_plus("https://w3id.org/xapi/video/verbs/played"),
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )
    assert first_response.status_code == 200
    assert first_response.json()["statements"] == [statements[2], statements[1]]
    more = urlparse(first_response.json()["more"])
    more_query_params = parse_qs(more.query)
    assert more.path == "/xAPI/statements/"
    assert all(key in more_query_params for key in ("verb", "pit_id", "search_after"))

    # Second response gets the missing result from the first response.
    second_response = await client.get(
        first_response.json()["more"],
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )
    assert second_response.status_code == 200
    assert second_response.json() == {"statements": [statements[0]]}


@pytest.mark.anyio
async def test_api_statements_get_with_no_matching_statement(
    client, insert_statements_and_monkeypatch_backend, basic_auth_credentials
):
    """Test the get statements API route, given a query yielding no matching statement,
    should return an empty list.
    """

    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    response = await client.get(
        "/xAPI/statements/?statementId=66c81e98-1763-4730-8cfc-f5ab34f1bad5",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )

    assert response.status_code == 200
    assert response.json() == {"statements": []}


@pytest.mark.anyio
async def test_api_statements_get_with_database_query_failure(
    client, basic_auth_credentials, monkeypatch
):
    """Test the get statements API route, given a query raising a BackendException,
    should return an error response with HTTP code 500.
    """

    def mock_query_statements(*_, **__):
        """Mocks the BACKEND_CLIENT.query_statements method."""
        raise BackendException()

    monkeypatch.setattr(
        "ralph.api.routers.statements.BACKEND_CLIENT.query_statements",
        mock_query_statements,
    )

    response = await client.get(
        "/xAPI/statements/",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "xAPI statements query failed"}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "param,value",
    [
        ("verb", "verb_1"),
        ("verb", "foo bar http://example.com/verb_1"),
        ("activity", "http://example.com/activity 1"),
        ("agent", json.dumps({"foo": "bar"})),
        ("agent", json.dumps([1, 2])),
        ("agent", "not json"),
    ],
)
async def test_api_statements_get_malformed_filter_parameters(
    client, basic_auth_credentials, param, value
):
    """Test that malformed `verb`, `activity` and `agent` return a 422 error."""
    response = await client.get(
        f"/xAPI/statements/?{param}={quote_plus(value)}",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )
    assert response.status_code == 422


@pytest.mark.anyio
async def test_api_statements_get_invalid_query_parameters(
    client, monkeypatch, es, basic_auth_credentials
):
    """Test error response for invalid query parameters"""

    id_1 = "be67b160-d958-4f51-b8b8-1892002dbac6"
    id_2 = "66c81e98-1763-4730-8cfc-f5ab34f1bad5"

    # Check for 400 status code when unknown parameters are provided
    response = await client.get(
        "/xAPI/statements/?mamamia=herewegoagain",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )
    assert response.status_code == 400
    assert response.json() == {
        "detail": "The following parameter is not allowed: `mamamia`"
    }

    # Check for 422 status code when a negative limit parameter is provided
    response = await client.get(
        "/xAPI/statements/?limit=-1",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )
    assert response.status_code == 422

    # Check for 400 status code when both statementId and voidedStatementId are provided
    response = await client.get(
        f"/xAPI/statements/?statementId={id_1}&voidedStatementId={id_2}",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )
    assert response.status_code == 400

    # Check for 400 status code when invalid parameters are provided with a statementId
    for invalid_param, value in [
        ("activity", mock_activity()["id"]),
        ("agent", json.dumps(mock_agent("mbox", 1))),
        ("verb", mock_verb()["id"]),
    ]:
        response = await client.get(
            f"/xAPI/statements/?statementId={id_1}&{invalid_param}={value}",
            headers={"Authorization": f"Basic {basic_auth_credentials}"},
        )
        assert response.status_code == 400
        assert response.json() == {
            "detail": (
                "Querying by id only accepts `attachments` and `format` as "
                "extra parameters"
            )
        }

    backend_client_class_path = "ralph.api.routers.statements.BACKEND_CLIENT"
    monkeypatch.setattr(backend_client_class_path, get_es_test_backend())

    # Defaults `format=exact` and `attachments=false` stay implemented
    for valid_param, value in [("format", "exact"), ("attachments", "false")]:
        response = await client.get(
            f"/xAPI/statements/?statementId={id_1}&{valid_param}={value}",
            headers={"Authorization": f"Basic {basic_auth_credentials}"},
        )
        assert response.status_code != 400


@pytest.mark.anyio
@pytest.mark.parametrize(
    "query,detail",
    [
        (
            "voidedStatementId=be67b160-d958-4f51-b8b8-1892002dbac6",
            "The `voidedStatementId` query parameter is not implemented",
        ),
        (
            "attachments=true",
            "The `attachments=true` query parameter is not implemented",
        ),
        (
            "format=ids",
            "The `format` query parameter only supports `exact`",
        ),
        (
            "format=canonical",
            "The `format` query parameter only supports `exact`",
        ),
        (
            "statementId=be67b160-d958-4f51-b8b8-1892002dbac6&format=ids",
            "The `format` query parameter only supports `exact`",
        ),
        (
            "statementId=be67b160-d958-4f51-b8b8-1892002dbac6&attachments=true",
            "The `attachments=true` query parameter is not implemented",
        ),
    ],
)
async def test_api_statements_get_unimplemented_query_parameters(
    client, basic_auth_credentials, query, detail
):
    """Unimplemented GET params must not return a silent 200 list."""
    response = await client.get(
        f"/xAPI/statements/?{query}",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )
    assert response.status_code == 501
    assert response.json() == {"detail": detail}
    assert response.headers["x-experience-api-version"] == "1.0.3"


@pytest.mark.anyio
@responses.activate
@pytest.mark.parametrize("auth_method", ["basic", "oidc"])
@pytest.mark.parametrize(
    "scopes,is_authorized",
    [
        (["all"], True),
        (["all/read"], True),
        (["statements/read/mine"], True),
        (["statements/read"], True),
        (["profile/write", "statements/read", "profile/read"], True),
        (["statements/write"], False),
        (["profile/read"], False),
        ([], False),
    ],
)
async def test_api_statements_get_scopes(  # noqa: PLR0913
    client, monkeypatch, fs, es, auth_method, scopes, is_authorized
):
    """Test that getting statements behaves properly according to user scopes."""

    # Scopes settings
    monkeypatch.setattr(
        "ralph.api.routers.statements.settings.LRS_RESTRICT_BY_SCOPES", True
    )
    monkeypatch.setattr(
        f"ralph.api.auth.{auth_method}.settings.LRS_RESTRICT_BY_SCOPES", True
    )

    # Authority settings
    monkeypatch.setattr(
        "ralph.api.routers.statements.settings.LRS_RESTRICT_BY_AUTHORITY", True
    )
    monkeypatch.setattr(
        f"ralph.api.auth.{auth_method}.settings.LRS_RESTRICT_BY_AUTHORITY", True
    )

    # Set up the authentication method
    if auth_method == "basic":
        agent = mock_agent("mbox", 1)
        credentials = mock_basic_auth_user(fs, scopes=scopes, agent=agent)
        headers = {"Authorization": f"Basic {credentials}"}
        get_basic_auth_user.cache_clear()

    elif auth_method == "oidc":
        monkeypatch.setenv("RUNSERVER_AUTH_BACKENDS", "oidc")
        monkeypatch.setattr(
            "ralph.api.auth.settings.RUNSERVER_AUTH_BACKENDS", [AuthBackend.OIDC]
        )
        monkeypatch.setattr(
            "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_ISSUER_URI",
            ISSUER_URI,
        )
        monkeypatch.setattr(
            "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_AUDIENCE",
            AUDIENCE,
        )
        monkeypatch.setattr(
            "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_CLIENT_ID",
            CLIENT_ID,
        )
        monkeypatch.setattr(
            "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_CLIENT_SECRET",
            CLIENT_SECRET,
        )

        sub = "123|oidc"
        agent = {"openid": f"{TOKEN_ISS}/{sub}"}
        oidc_token = mock_oidc_user(sub=sub, scopes=scopes)
        headers = {"Authorization": f"Bearer {oidc_token}"}

        monkeypatch.setattr(
            "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_ISSUER_URI", ISSUER_URI
        )
        monkeypatch.setattr(
            "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_AUDIENCE", AUDIENCE
        )

    # Mock statements
    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
            "actor": agent,
            "authority": agent,
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
            "actor": agent,
            "authority": agent,
        },
    ]

    # NB: scopes are not linked to statements and backends, we therefore test with ES
    backend_client_class_path = "ralph.api.routers.statements.BACKEND_CLIENT"
    insert_es_statements(es, statements)
    monkeypatch.setattr(backend_client_class_path, get_es_test_backend())

    # Fetch Statements
    response = await client.get(
        "/xAPI/statements/",
        headers=headers,
    )

    if is_authorized:
        assert response.status_code == 200
        assert response.json() == {"statements": [statements[1], statements[0]]}
    else:
        assert response.status_code == 401
        assert response.json() == {
            "detail": 'Access not authorized to scope: "statements/read/mine".'
        }


@pytest.mark.anyio
@pytest.mark.parametrize(
    "scopes,read_all_access",
    [
        (["all"], True),
        (["all/read", "statements/read/mine"], True),
        (["statements/read"], True),
        (["statements/read/mine"], False),
    ],
)
async def test_api_statements_get_scopes_with_authority(  # noqa: PLR0913
    client, monkeypatch, fs, es, scopes, read_all_access
):
    """Test that restricting by scope and by authority behaves properly.
    Getting statements should be restricted to mine for users which only have
    `statements/read/mine` scope but should not be restricted when the user
    has wider scopes.
    """

    monkeypatch.setattr(
        "ralph.api.routers.statements.settings.LRS_RESTRICT_BY_AUTHORITY", True
    )
    monkeypatch.setattr(
        "ralph.api.routers.statements.settings.LRS_RESTRICT_BY_SCOPES", True
    )
    monkeypatch.setattr("ralph.api.auth.basic.settings.LRS_RESTRICT_BY_SCOPES", True)
    monkeypatch.setattr("ralph.api.auth.oidc.settings.LRS_RESTRICT_BY_SCOPES", True)

    agent = mock_agent("mbox", 1)
    agent_2 = mock_agent("mbox", 2)
    username = "jane"
    password = "janepwd"
    credentials = mock_basic_auth_user(fs, username, password, scopes, agent)
    headers = {"Authorization": f"Basic {credentials}"}

    get_basic_auth_user.cache_clear()

    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
            "actor": agent,
            "authority": agent,
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
            "actor": agent,
            "authority": agent_2,
        },
    ]

    # NB: scopes are not linked to statements and backends, we therefore test with ES
    backend_client_class_path = "ralph.api.routers.statements.BACKEND_CLIENT"
    insert_es_statements(es, statements)
    monkeypatch.setattr(backend_client_class_path, get_es_test_backend())

    response = await client.get(
        "/xAPI/statements/",
        headers=headers,
    )

    assert response.status_code == 200

    if read_all_access:
        assert response.json() == {"statements": [statements[1], statements[0]]}
    else:
        assert response.json() == {"statements": [statements[0]]}


@pytest.mark.anyio
async def test_api_statements_get_ascending_false(
    client, insert_statements_and_monkeypatch_backend, basic_auth_credentials
):
    """`ascending=false` must stay a boolean False, not a truthy string."""
    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)

    response = await client.get(
        "/xAPI/statements/?ascending=false",
        headers={"Authorization": f"Basic {basic_auth_credentials}"},
    )

    assert response.status_code == 200
    assert response.json() == {"statements": [statements[1], statements[0]]}


@pytest.mark.anyio
async def test_api_statements_get_related_agents_false_is_boolean(
    client, insert_statements_and_monkeypatch_backend, basic_auth_credentials
):
    """`related_agents=false` must not enable related-agent matching."""
    agent_1 = mock_agent("mbox", 1)
    agent_2 = mock_agent("mbox", 2)
    statements = [
        {
            "id": "be67b160-d958-4f51-b8b8-1892002dbac6",
            "timestamp": datetime.now().isoformat(),
            "actor": agent_1,
            "authority": agent_1,
        },
        {
            "id": "72c81e98-1763-4730-8cfc-f5ab34f1bad2",
            "timestamp": datetime.now().isoformat(),
            "actor": agent_2,
            "authority": agent_1,
        },
    ]
    insert_statements_and_monkeypatch_backend(statements)
    headers = {"Authorization": f"Basic {basic_auth_credentials}"}
    agent_q = quote_plus(json.dumps(agent_1))

    response = await client.get(
        f"/xAPI/statements/?agent={agent_q}&related_agents=false",
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json() == {"statements": [statements[0]]}

    response = await client.get(
        f"/xAPI/statements/?agent={agent_q}&related_agents=true",
        headers=headers,
    )
    assert response.status_code == 200
    returned_ids = {item["id"] for item in response.json()["statements"]}
    assert returned_ids == {statements[0]["id"], statements[1]["id"]}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "backend_factory", [get_es_test_backend, get_async_es_test_backend]
)
async def test_api_statements_get_rejects_foreign_tenant_pit(
    fs, client, monkeypatch, es_custom, backend_factory
):
    """A client must not reuse another tenant's Elasticsearch point-in-time id.

    GET pagination puts ``pit_id`` in ``more``. Searching with a PIT ignores
    the request index, so a raw foreign PIT would leak the other tenant's
    statements.
    """
    monkeypatch.setattr(
        "ralph.api.routers.statements.settings.RUNSERVER_MAX_SEARCH_HITS_COUNT", 2
    )
    monkeypatch.setattr(
        "ralph.api.routers.statements.BACKEND_CLIENT", backend_factory()
    )

    tenant_a = "tenant-a"
    tenant_b = "tenant-b"
    creds_a = mock_basic_auth_user(
        fs, "alice", "alicepwd", ["all"], mock_agent("mbox", 1), tenant_a
    )
    creds_b = mock_basic_auth_user(
        fs, "bob", "bobpwd", ["all"], mock_agent("mbox", 2), tenant_b
    )
    get_basic_auth_user.cache_clear()

    statements_a = [
        {
            "id": f"aa000000-0000-4000-8000-00000000000{i}",
            "timestamp": (datetime.now() - timedelta(hours=6 - i)).isoformat(),
        }
        for i in range(1, 6)
    ]
    statements_b = [
        {
            "id": "bb000000-0000-4000-8000-000000000001",
            "timestamp": (datetime.now() - timedelta(hours=3)).isoformat(),
        },
        {
            "id": "bb000000-0000-4000-8000-000000000002",
            "timestamp": (datetime.now() - timedelta(hours=2)).isoformat(),
        },
        {
            "id": "bb000000-0000-4000-8000-000000000003",
            "timestamp": (datetime.now() - timedelta(hours=1)).isoformat(),
        },
    ]
    es_a = es_custom(index=tenant_a)
    es_b = es_custom(index=tenant_b)
    insert_es_statements(es_a, statements_a, tenant_a)
    insert_es_statements(es_b, statements_b, tenant_b)

    first_a = await client.get(
        "/xAPI/statements/",
        headers={"Authorization": f"Basic {creds_a}"},
    )
    assert first_a.status_code == 200
    more_a = first_a.json()["more"]
    assert "pit_id" in parse_qs(urlparse(more_a).query)

    # Reuse the still-open PIT before the last page closes it.
    foreign = await client.get(
        more_a,
        headers={"Authorization": f"Basic {creds_b}"},
    )
    assert foreign.status_code == 400
    leaked = {
        item["id"]
        for item in foreign.json().get("statements", [])
        if isinstance(foreign.json().get("statements"), list)
    }
    assert leaked.isdisjoint({item["id"] for item in statements_a})

    own_next = await client.get(
        more_a,
        headers={"Authorization": f"Basic {creds_a}"},
    )
    assert own_next.status_code == 200
    assert {item["id"] for item in own_next.json()["statements"]} <= {
        item["id"] for item in statements_a
    }
