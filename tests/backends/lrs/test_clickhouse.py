"""Tests for Ralph clickhouse database backend."""

import logging
import uuid
from datetime import datetime, timezone

import pytest
from clickhouse_connect.driver.exceptions import ClickHouseError

from ralph.backends.lrs.base import RalphStatementsQuery
from ralph.backends.lrs.clickhouse import ClickHouseLRSBackend
from ralph.exceptions import BackendException
from ralph.models.xapi.base.common import IRI

from tests.fixtures.backends import (
    CLICKHOUSE_TEST_DATABASE,
    CLICKHOUSE_TEST_HOST,
    CLICKHOUSE_TEST_PORT,
)
from tests.helpers import mock_statement


def test_backends_lrs_clickhouse_default_instantiation(monkeypatch, fs):
    """Test the `ClickHouseLRSBackend` default instantiation."""
    fs.create_file(".env")
    monkeypatch.delenv("RALPH_BACKENDS__LRS__CLICKHOUSE__IDS_CHUNK_SIZE", raising=False)
    backend = ClickHouseLRSBackend()
    assert backend.settings.IDS_CHUNK_SIZE == 10000

    monkeypatch.setenv("RALPH_BACKENDS__LRS__CLICKHOUSE__IDS_CHUNK_SIZE", "1")
    backend = ClickHouseLRSBackend()
    assert backend.settings.IDS_CHUNK_SIZE == 1


@pytest.mark.parametrize(
    "params,expected_params",
    [
        # 0. Default query.
        (
            {},
            {
                "where": [],
                "params": {
                    "ascending": False,
                    "attachments": False,
                    "format": "exact",
                    "limit": 0,
                    "related_activities": False,
                    "related_agents": False,
                },
                "limit": 0,
                "sort": "emission_time DESCENDING, event_id DESCENDING",
            },
        ),
        # 1. Query by statementId.
        (
            {"statementId": "test_id"},
            {
                "where": ["event_id = {statementId:UUID}"],
                "params": {
                    "ascending": False,
                    "attachments": False,
                    "format": "exact",
                    "limit": 0,
                    "related_activities": False,
                    "related_agents": False,
                    "statementId": "test_id",
                    "statement_id": "test_id",
                },
                "limit": 0,
                "sort": "emission_time DESCENDING, event_id DESCENDING",
            },
        ),
        # 2. Query by statementId and agent with mbox IFI.
        (
            {"statementId": "test_id", "agent": {"mbox": "mailto:foo@bar.baz"}},
            {
                "where": [
                    "event_id = {statementId:UUID}",
                    "JSONExtractString(event, 'actor', 'mbox') = {actor__mbox:String}",
                ],
                "params": {
                    "actor__mbox": "mailto:foo@bar.baz",
                    "ascending": False,
                    "attachments": False,
                    "format": "exact",
                    "limit": 0,
                    "related_activities": False,
                    "related_agents": False,
                    "statementId": "test_id",
                    "statement_id": "test_id",
                },
                "limit": 0,
                "sort": "emission_time DESCENDING, event_id DESCENDING",
            },
        ),
        # 3. Query by statementId and agent with mbox_sha1sum IFI.
        (
            {
                "statementId": "test_id",
                "agent": {"mbox_sha1sum": "a7a5b7462b862c8c8767d43d43e865ffff754a64"},
            },
            {
                "where": [
                    "event_id = {statementId:UUID}",
                    "JSONExtractString(event, 'actor', 'mbox_sha1sum') = {"
                    "actor__mbox_sha1sum:String}",
                ],
                "params": {
                    "actor__mbox_sha1sum": "a7a5b7462b862c8c8767d43d43e865ffff754a64",
                    "ascending": False,
                    "attachments": False,
                    "format": "exact",
                    "limit": 0,
                    "related_activities": False,
                    "related_agents": False,
                    "statementId": "test_id",
                    "statement_id": "test_id",
                },
                "limit": 0,
                "sort": "emission_time DESCENDING, event_id DESCENDING",
            },
        ),
        # 4. Query by statementId and agent with openid IFI.
        (
            {
                "statementId": "test_id",
                "agent": {"openid": "http://toby.openid.example.org/"},
            },
            {
                "where": [
                    "event_id = {statementId:UUID}",
                    "JSONExtractString(event, 'actor', 'openid') = {"
                    "actor__openid:String}",
                ],
                "params": {
                    "actor__openid": "http://toby.openid.example.org/",
                    "ascending": False,
                    "attachments": False,
                    "format": "exact",
                    "limit": 0,
                    "related_activities": False,
                    "related_agents": False,
                    "statementId": "test_id",
                    "statement_id": "test_id",
                },
                "limit": 0,
                "sort": "emission_time DESCENDING, event_id DESCENDING",
            },
        ),
        # 5. Query by statementId and agent with account IFI.
        (
            {
                "statementId": "test_id",
                "agent": {
                    "account__home_page": "http://www.example.com",
                    "account__name": "13936749",
                },
                "ascending": True,
            },
            {
                "where": [
                    "event_id = {statementId:UUID}",
                    "JSONExtractString(event, 'actor', 'account', 'name') = {"
                    "actor__account__name:String}",
                    "JSONExtractString(event, 'actor', 'account', 'homePage') = {"
                    "actor__account__home_page:String}",
                ],
                "params": {
                    "actor__account__name": "13936749",
                    "actor__account__home_page": "http://www.example.com",
                    "ascending": True,
                    "attachments": False,
                    "format": "exact",
                    "limit": 0,
                    "related_activities": False,
                    "related_agents": False,
                    "statementId": "test_id",
                    "statement_id": "test_id",
                },
                "limit": 0,
                "sort": "emission_time ASCENDING, event_id ASCENDING",
            },
        ),
        # 6. Query by verb and activity with limit.
        (
            {
                "verb": IRI("http://adlnet.gov/expapi/verbs/attended"),
                "activity": IRI("http://www.example.com/meetings/34534"),
                "limit": 100,
            },
            {
                "where": [
                    "JSONExtractString(event, 'verb', 'id') = {verb:String}",
                    "JSONExtractString(event, 'object', 'id') = {activity:String}",
                ],
                "params": {
                    "ascending": False,
                    "activity": "http://www.example.com/meetings/34534",
                    "attachments": False,
                    "format": "exact",
                    "limit": 100,
                    "related_activities": False,
                    "related_agents": False,
                    "verb": "http://adlnet.gov/expapi/verbs/attended",
                },
                "limit": 100,
                "sort": "emission_time DESCENDING, event_id DESCENDING",
            },
        ),
        # 7. Query by timerange (with since/until).
        (
            {
                "since": "2021-06-24T00:00:20.194929+00:00",
                "until": "2023-06-24T00:00:20.194929+00:00",
            },
            {
                "where": [
                    "emission_time > {since:DateTime64(6)}",
                    "emission_time <= {until:DateTime64(6)}",
                ],
                "params": {
                    "ascending": False,
                    "attachments": False,
                    "format": "exact",
                    "limit": 0,
                    "related_activities": False,
                    "related_agents": False,
                    "since": datetime(
                        2021, 6, 24, 0, 0, 20, 194929, tzinfo=timezone.utc
                    ).isoformat(),
                    "until": datetime(
                        2023, 6, 24, 0, 0, 20, 194929, tzinfo=timezone.utc
                    ).isoformat(),
                },
                "limit": 0,
                "sort": "emission_time DESCENDING, event_id DESCENDING",
            },
        ),
        # 8. Query with pagination and pit_id.
        (
            {"search_after": "1686557542970|0", "pit_id": "46ToAwMDaWR5BXV1a"},
            {
                "where": [
                    (
                        "(emission_time < {search_after:DateTime64(6)}"
                        " OR "
                        "(emission_time = {search_after:DateTime64(6)}"
                        " AND "
                        "event_id < {pit_id:UUID}))"
                    ),
                ],
                "params": {
                    "ascending": False,
                    "attachments": False,
                    "format": "exact",
                    "limit": 0,
                    "pit_id": "46ToAwMDaWR5BXV1a",
                    "related_activities": False,
                    "related_agents": False,
                    "search_after": "1686557542970|0",
                },
                "limit": 0,
                "sort": "emission_time DESCENDING, event_id DESCENDING",
            },
        ),
        # 9. Query agent with account IFI, with related_agents.
        (
            {
                "agent": {
                    "account__home_page": "http://www.example.com",
                    "account__name": "13936749",
                },
                "ascending": True,
                "related_agents": True,
            },
            {
                "where": [
                    "(JSONExtractString(event, 'actor', 'account', 'name') = {"
                    "actor__account__name:String}"
                    " AND "
                    "JSONExtractString(event, 'actor', 'account', 'homePage') = {"
                    "actor__account__home_page:String}"
                    " OR "
                    "JSONExtractString(event, 'object', 'account', 'name') = {"
                    "object__account__name:String}"
                    " AND "
                    "JSONExtractString(event, 'object', 'account', 'homePage') = {"
                    "object__account__home_page:String}"
                    " OR "
                    "JSONExtractString(event, 'authority', 'account', 'name') = {"
                    "authority__account__name:String}"
                    " AND "
                    "JSONExtractString(event, 'authority', 'account', 'homePage') = {"
                    "authority__account__home_page:String}"
                    " OR "
                    "JSONExtractString(event, 'context', 'instructor', 'account', 'name') = {"  # noqa: E501
                    "context__instructor__account__name:String}"
                    " AND "
                    "JSONExtractString(event, 'context', 'instructor', 'account', 'homePage') = {"  # noqa: E501
                    "context__instructor__account__home_page:String}"
                    " OR "
                    "JSONExtractString(event, 'context', 'team', 'account', 'name') = {"
                    "context__team__account__name:String}"
                    " AND "
                    "JSONExtractString(event, 'context', 'team', 'account', 'homePage') = {"  # noqa: E501
                    "context__team__account__home_page:String}"
                    " OR "
                    "JSONExtractString(event, 'object', 'actor', 'account', 'name') = {"
                    "object__actor__account__name:String}"
                    " AND "
                    "JSONExtractString(event, 'object', 'actor', 'account', 'homePage') = {"  # noqa: E501
                    "object__actor__account__home_page:String}"
                    " OR "
                    "JSONExtractString(event, 'object', 'object', 'account', 'name') = {"  # noqa: E501
                    "object__object__account__name:String}"
                    " AND "
                    "JSONExtractString(event, 'object', 'object', 'account', 'homePage') = {"  # noqa: E501
                    "object__object__account__home_page:String}"
                    " OR "
                    "JSONExtractString(event, 'object', 'context', 'instructor', 'account', 'name') = {"  # noqa: E501
                    "object__context__instructor__account__name:String}"
                    " AND "
                    "JSONExtractString(event, 'object', 'context', 'instructor', 'account', 'homePage') = {"  # noqa: E501
                    "object__context__instructor__account__home_page:String}"
                    " OR "
                    "JSONExtractString(event, 'object', 'context', 'team', 'account', 'name') = {"  # noqa: E501
                    "object__context__team__account__name:String}"
                    " AND "
                    "JSONExtractString(event, 'object', 'context', 'team', 'account', 'homePage') = {"  # noqa: E501
                    "object__context__team__account__home_page:String})"
                ],
                "params": {
                    "actor__account__name": "13936749",
                    "actor__account__home_page": "http://www.example.com",
                    "object__account__name": "13936749",
                    "object__account__home_page": "http://www.example.com",
                    "authority__account__name": "13936749",
                    "authority__account__home_page": "http://www.example.com",
                    "context__instructor__account__name": "13936749",
                    "context__instructor__account__home_page": "http://www.example.com",
                    "context__team__account__name": "13936749",
                    "context__team__account__home_page": "http://www.example.com",
                    "object__actor__account__name": "13936749",
                    "object__actor__account__home_page": "http://www.example.com",
                    "object__object__account__name": "13936749",
                    "object__object__account__home_page": "http://www.example.com",
                    "object__context__instructor__account__name": "13936749",
                    "object__context__instructor__account__home_page": "http://www.example.com",
                    "object__context__team__account__name": "13936749",
                    "object__context__team__account__home_page": "http://www.example.com",
                    "ascending": True,
                    "attachments": False,
                    "format": "exact",
                    "limit": 0,
                    "related_activities": False,
                    "related_agents": True,
                },
                "limit": 0,
                "sort": "emission_time ASCENDING, event_id ASCENDING",
            },
        ),
        # 10. Query agent with openid IFI, with related_agents.
        (
            {
                "agent": {"openid": "http://toby.openid.example.org/"},
                "ascending": True,
                "related_agents": True,
            },
            {
                "where": [
                    "(JSONExtractString(event, 'actor', 'openid') = {"
                    "actor__openid:String}"
                    " OR "
                    "JSONExtractString(event, 'object', 'openid') = {"
                    "object__openid:String}"
                    " OR "
                    "JSONExtractString(event, 'authority', 'openid') = {"
                    "authority__openid:String}"
                    " OR "
                    "JSONExtractString(event, 'context', 'instructor', 'openid') = {"
                    "context__instructor__openid:String}"
                    " OR "
                    "JSONExtractString(event, 'context', 'team', 'openid') = {"
                    "context__team__openid:String}"
                    " OR "
                    "JSONExtractString(event, 'object', 'actor', 'openid') = {"
                    "object__actor__openid:String}"
                    " OR "
                    "JSONExtractString(event, 'object', 'object', 'openid') = {"
                    "object__object__openid:String}"
                    " OR "
                    "JSONExtractString(event, 'object', 'context', 'instructor', 'openid') = {"  # noqa: E501
                    "object__context__instructor__openid:String}"
                    " OR "
                    "JSONExtractString(event, 'object', 'context', 'team', 'openid') = {"  # noqa: E501
                    "object__context__team__openid:String})"
                ],
                "params": {
                    "actor__openid": "http://toby.openid.example.org/",
                    "object__openid": "http://toby.openid.example.org/",
                    "authority__openid": "http://toby.openid.example.org/",
                    "context__instructor__openid": "http://toby.openid.example.org/",
                    "context__team__openid": "http://toby.openid.example.org/",
                    "object__actor__openid": "http://toby.openid.example.org/",
                    "object__object__openid": "http://toby.openid.example.org/",
                    "object__context__instructor__openid": "http://toby.openid.example.org/",
                    "object__context__team__openid": "http://toby.openid.example.org/",
                    "ascending": True,
                    "attachments": False,
                    "format": "exact",
                    "limit": 0,
                    "related_activities": False,
                    "related_agents": True,
                },
                "limit": 0,
                "sort": "emission_time ASCENDING, event_id ASCENDING",
            },
        ),
        # 11. Query by multiple authorities with OpenID.
        (
            {
                "authority": [
                    {"openid": "http://toby.openid.example.org/"},
                    {"openid": "http://alex.openid.example.org/"},
                ]
            },
            {
                "where": [
                    "(JSONExtractString(event, 'authority', 'openid') = {"
                    "authority_0__openid:String}"
                    " OR "
                    "JSONExtractString(event, 'authority', 'openid') = {"
                    "authority_1__openid:String})",
                ],
                "params": {
                    "authority_0__openid": "http://toby.openid.example.org/",
                    "authority_1__openid": "http://alex.openid.example.org/",
                    "ascending": False,
                    "attachments": False,
                    "format": "exact",
                    "limit": 0,
                    "related_activities": False,
                    "related_agents": False,
                },
                "limit": 0,
                "sort": "emission_time DESCENDING, event_id DESCENDING",
            },
        ),
    ],
)
def test_backends_database_clickhouse_query_statements_query(
    params,
    expected_params,
    monkeypatch,
    clickhouse,
    clickhouse_lrs_backend,
):
    """Test that the ClickHouse backend query_statements method uses the appropriate
    query parameters."""

    def mock_read(query, target, ignore_errors):
        """Mock the `ClickHouseDataBackend.read` method."""

        assert query == backend.query_class(
            select=["event_id", "emission_time", "event"],
            where=expected_params["where"],
            parameters=expected_params["params"],
            limit=expected_params["limit"],
            sort=expected_params["sort"],
        )

        return {}

    backend = clickhouse_lrs_backend()
    monkeypatch.setattr(backend, "read", mock_read)
    ralph_statements_query = RalphStatementsQuery.model_construct(**params)
    backend.query_statements(ralph_statements_query)
    backend.close()


def test_backends_lrs_clickhouse_query_statements(clickhouse, clickhouse_lrs_backend):
    """Test the `ClickHouseLRSBackend.query_statements` method, given a query,
    should return matching statements.
    """

    # Create another table
    custom_target = "custom_table"
    sql = f"""
        CREATE TABLE {custom_target} (
        event_id UUID NOT NULL,
        emission_time DateTime64(6) NOT NULL,
        event String NOT NULL
        )
        ENGINE MergeTree ORDER BY (emission_time, event_id)
        PRIMARY KEY (emission_time, event_id)
    """
    clickhouse.command(sql)

    backend = clickhouse_lrs_backend()

    # Insert documents into the default table
    date_str = "09-19-2022"
    datetime_object = datetime.strptime(date_str, "%m-%d-%Y").utcnow()
    test_id = str(uuid.uuid4())
    statements = [
        {
            "id": test_id,
            "timestamp": datetime_object.isoformat(),
            "actor": {"account": {"name": "test_name"}},
            "verb": {"id": "verb_id"},
            "object": {"id": "http://example.com"},
        },
    ]
    success = backend.write(statements, chunk_size=1)
    assert success == 1

    # Insert documents into the custom table
    date_str = "01-31-2024"
    datetime_object = datetime.strptime(date_str, "%m-%d-%Y").utcnow()
    test_id_custom = str(uuid.uuid4())
    statements_custom = [
        {
            "id": test_id_custom,
            "timestamp": datetime_object.isoformat(),
            "actor": {"account": {"name": "test_name"}},
            "verb": {"id": "verb_id"},
            "object": {"id": "http://example.com"},
        },
    ]
    success = backend.write(statements_custom, target=custom_target, chunk_size=1)
    assert success == 1

    # Check the expected search query results from default target.
    result = backend.query_statements(
        RalphStatementsQuery.model_construct(statementId=test_id, limit=10)
    )
    assert result.statements == statements

    # Check the expected search query results from custom target.
    result = backend.query_statements(
        RalphStatementsQuery.construct(statementId=test_id_custom, limit=10),
        target=custom_target,
    )
    assert result.statements == statements_custom

    sql = f"""DROP TABLE IF EXISTS {custom_target}"""
    clickhouse.command(sql)
    backend.close()


def test_backends_lrs_clickhouse__find(clickhouse, clickhouse_lrs_backend):
    """Test the `ClickHouseLRSBackend._find` method, given a query,
    should return matching statements.
    """

    backend = clickhouse_lrs_backend()

    # Insert documents
    date_str = "09-19-2022"
    datetime_object = datetime.strptime(date_str, "%m-%d-%Y").utcnow()
    statements = [
        {
            "id": str(uuid.uuid4()),
            "timestamp": datetime_object.isoformat(),
            "actor": {"account": {"name": "test_name"}},
            "verb": {"id": "verb_id"},
            "object": {"id": "http://example.com"},
        },
    ]

    success = backend.write(statements, chunk_size=1)
    assert success == 1

    # Check the expected search query results.
    result = backend.query_statements(RalphStatementsQuery.model_construct())
    assert result.statements == statements
    backend.close()


def test_backends_lrs_clickhouse_query_statements_by_ids(
    clickhouse, clickhouse_lrs_backend
):
    """Test the `ClickHouseLRSBackend.query_statements_by_ids` method, given
    a list of ids, should return matching statements.
    """

    # Create another table
    custom_target = "custom_table"
    sql = f"""
        CREATE TABLE {custom_target} (
        event_id UUID NOT NULL,
        emission_time DateTime64(6) NOT NULL,
        event String NOT NULL
        )
        ENGINE MergeTree ORDER BY (emission_time, event_id)
        PRIMARY KEY (emission_time, event_id)
    """
    clickhouse.command(sql)

    backend = clickhouse_lrs_backend()

    # Insert documents into the default table
    date_str = "09-19-2022"
    datetime_object = datetime.strptime(date_str, "%m-%d-%Y").utcnow()
    test_id = str(uuid.uuid4())
    statements = [
        {
            "id": test_id,
            "timestamp": datetime_object.isoformat(),
            "actor": {"account": {"name": "test_name"}},
            "verb": {"id": "verb_id"},
            "object": {"id": "http://example.com"},
        },
    ]
    count = backend.write(statements, chunk_size=1)
    assert count == 1

    # Insert documents into the custom table
    date_str = "01-31-2024"
    datetime_object = datetime.strptime(date_str, "%m-%d-%Y").utcnow()
    test_id_custom = str(uuid.uuid4())
    statements_custom = [
        {
            "id": test_id_custom,
            "timestamp": datetime_object.isoformat(),
            "actor": {"account": {"name": "test_name"}},
            "verb": {"id": "verb_id"},
            "object": {"id": "http://example.com"},
        },
    ]
    count = backend.write(statements_custom, target=custom_target, chunk_size=1)
    assert count == 1

    # Check the expected search query results from default table.
    result = list(backend.query_statements_by_ids([test_id]))
    assert result[0] == statements[0]

    # Check the expected search query results from custom table.
    result = list(
        backend.query_statements_by_ids([test_id_custom], target=custom_target)
    )
    assert result[0] == statements_custom[0]

    backend.close()


def test_backends_lrs_clickhouse_query_statements_client_failure(
    clickhouse, clickhouse_lrs_backend, monkeypatch, caplog
):
    """Test the `ClickHouseLRSBackend.query_statements`, given a client query
    failure, should raise a `BackendException` and log the error.
    """

    def mock_query(*args, **kwargs):
        """Mock the clickhouse_connect.client.search method."""
        raise ClickHouseError("Query error")

    backend = clickhouse_lrs_backend()
    monkeypatch.setattr(backend.client, "query", mock_query)

    caplog.set_level(logging.ERROR)

    msg = "Failed to read documents: Query error"
    with pytest.raises(BackendException, match=msg):
        next(backend.query_statements(RalphStatementsQuery.model_construct()))

    assert (
        "ralph.backends.lrs.clickhouse",
        logging.ERROR,
        "Failed to read from ClickHouse",
    ) in caplog.record_tuples
    backend.close()


def test_backends_lrs_clickhouse_query_statements_by_ids_client_failure(
    clickhouse, clickhouse_lrs_backend, monkeypatch, caplog
):
    """Test the `ClickHouseLRSBackend.query_statements_by_ids`, given a client
    query failure, should raise a `BackendException` and log the error.
    """

    def mock_query(*args, **kwargs):
        """Mock the clickhouse_connect.client.search method."""
        raise ClickHouseError("Query error")

    backend = clickhouse_lrs_backend()
    monkeypatch.setattr(backend.client, "query", mock_query)

    caplog.set_level(logging.ERROR)

    msg = "Failed to read documents: Query error"
    with pytest.raises(BackendException, match=msg):
        next(backend.query_statements_by_ids(["test_id"]))

    assert (
        "ralph.backends.lrs.clickhouse",
        logging.ERROR,
        "Failed to read from ClickHouse",
    ) in caplog.record_tuples
    backend.close()


def test_backends_lrs_clickhouse_default_allows_duplicate_event_ids(
    clickhouse, clickhouse_lrs_backend
):
    """Without the unique-id flag, the same xAPI id can be inserted twice."""
    backend = clickhouse_lrs_backend()
    statement_id = str(uuid.uuid4())
    assert backend.write([mock_statement(id_=statement_id, verb=1, timestamp=1)]) == 1
    assert backend.write([mock_statement(id_=statement_id, verb=2, timestamp=2)]) == 1
    stored = list(backend.query_statements_by_ids([statement_id]))
    assert len(stored) == 2
    backend.close()


def test_backends_lrs_clickhouse_unique_flag_rejects_mergetree(
    clickhouse, clickhouse_lrs_backend, monkeypatch
):
    """FINAL is illegal on MergeTree 23.1: refuse the flag until migration."""
    monkeypatch.setattr("ralph.conf.settings.LRS_CLICKHOUSE_UNIQUE_EVENT_IDS", True)
    backend = clickhouse_lrs_backend()
    with pytest.raises(BackendException, match="ReplacingMergeTree"):
        list(backend.query_statements_by_ids([str(uuid.uuid4())]))
    backend.close()


def test_backends_lrs_clickhouse_unique_flag_get_collapses_duplicates(
    clickhouse, monkeypatch
):
    """On ReplacingMergeTree, FINAL returns one row per event_id."""
    table = "test_xapi_events_replacing"
    clickhouse.command(f"DROP TABLE IF EXISTS {table}")
    clickhouse.command(
        f"""
        CREATE TABLE {table} (
            event_id UUID NOT NULL,
            emission_time DateTime64(6) NOT NULL,
            event String NOT NULL
        )
        ENGINE ReplacingMergeTree ORDER BY (event_id)
        """
    )
    monkeypatch.setattr("ralph.conf.settings.LRS_CLICKHOUSE_UNIQUE_EVENT_IDS", True)
    backend = ClickHouseLRSBackend(
        settings=ClickHouseLRSBackend.settings_class(
            HOST=CLICKHOUSE_TEST_HOST,
            PORT=CLICKHOUSE_TEST_PORT,
            DATABASE=CLICKHOUSE_TEST_DATABASE,
            EVENT_TABLE_NAME=table,
        )
    )
    statement_id = str(uuid.uuid4())
    assert backend.write([mock_statement(id_=statement_id, verb=1, timestamp=1)]) == 1
    assert backend.write([mock_statement(id_=statement_id, verb=2, timestamp=2)]) == 1
    stored = list(backend.query_statements_by_ids([statement_id]))
    assert len(stored) == 1
    backend.close()
    clickhouse.command(f"DROP TABLE IF EXISTS {table}")


def test_backends_lrs_clickhouse_write_creates_event_id_skip_index(
    clickhouse, clickhouse_lrs_backend
):
    """LRS writes must add a skip index on event_id for GET-by-id lookups."""
    backend = clickhouse_lrs_backend()
    before = list(
        clickhouse.query(
            "SELECT name FROM system.data_skipping_indices "
            "WHERE database = {db:String} AND table = {tbl:String} "
            "AND name = {name:String}",
            parameters={
                "db": CLICKHOUSE_TEST_DATABASE,
                "tbl": backend.settings.EVENT_TABLE_NAME,
                "name": "idx_event_id",
            },
        ).named_results()
    )
    assert before == []
    assert backend.write([mock_statement()]) == 1
    after = list(
        clickhouse.query(
            "SELECT name FROM system.data_skipping_indices "
            "WHERE database = {db:String} AND table = {tbl:String} "
            "AND name = {name:String}",
            parameters={
                "db": CLICKHOUSE_TEST_DATABASE,
                "tbl": backend.settings.EVENT_TABLE_NAME,
                "name": "idx_event_id",
            },
        ).named_results()
    )
    assert after
    backend.close()
