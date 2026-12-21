"""ClickHouse LRS backend for Ralph."""

import logging
from functools import reduce
from io import IOBase
from typing import Generator, Iterable, Iterator, List, Optional, Union

from clickhouse_connect.driver.exceptions import ClickHouseError
from pydantic_settings import SettingsConfigDict

import ralph.conf
from ralph.backends.data.base import BaseOperationType
from ralph.backends.data.clickhouse import (
    ClickHouseDataBackend,
    ClickHouseDataBackendSettings,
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

EVENT_ID_SKIP_INDEX = "idx_event_id"
UNIQUE_EVENT_IDS_ENGINE_MSG = (
    "Cannot enable RALPH_LRS_CLICKHOUSE_UNIQUE_EVENT_IDS: "
    "table {table} uses {engine}, not ReplacingMergeTree. "
    "Migrate as in UPGRADE.md."
)


class ClickHouseLRSBackendSettings(
    BaseLRSBackendSettings, ClickHouseDataBackendSettings
):
    """ClickHouse LRS backend default configuration.

    Attributes:
        IDS_CHUNK_SIZE (int): The chunk size for querying by ids.
    """

    model_config = {
        **BASE_SETTINGS_CONFIG,
        **SettingsConfigDict(env_prefix="RALPH_BACKENDS__LRS__CLICKHOUSE__"),
    }

    IDS_CHUNK_SIZE: int = 10000


class ClickHouseLRSBackend(
    BaseLRSBackend[ClickHouseLRSBackendSettings], ClickHouseDataBackend
):
    """ClickHouse LRS backend implementation."""

    def ensure_replacing_mergetree(self, target: Optional[str] = None) -> None:
        """Refuse FINAL reads unless the table is ReplacingMergeTree.

        ClickHouse 23.1 MergeTree rejects ``FINAL`` (``ILLEGAL_FINAL``).
        """
        # Look up at call time: tests/api/test_cors.py reloads ralph.conf.
        if not ralph.conf.settings.LRS_CLICKHOUSE_UNIQUE_EVENT_IDS:
            return
        table = self._validated_table(target)
        checked = getattr(self, "_replacing_ok", None)
        if checked is None:
            self._replacing_ok = set()
            checked = self._replacing_ok
        if table in checked:
            return
        try:
            result = self.client.query(
                "SELECT engine FROM system.tables "
                "WHERE database = {db:String} AND name = {tbl:String}",
                parameters={"db": self.database, "tbl": table},
            )
            rows = list(result.named_results())
        except ClickHouseError as error:
            msg = "Failed to inspect ClickHouse table engine: %s"
            logger.error(msg, error)
            raise BackendException(msg % error) from error
        engine = rows[0]["engine"] if rows else "missing"
        if not str(engine).startswith("ReplacingMergeTree"):
            msg = UNIQUE_EVENT_IDS_ENGINE_MSG.format(table=table, engine=engine)
            logger.error(msg)
            raise BackendException(msg)
        checked.add(table)

    def ensure_event_id_skip_index(self, target: Optional[str] = None) -> None:
        """Add a bloom-filter skip index on ``event_id`` for GET-by-id lookups."""
        table = self._validated_table(target)
        try:
            result = self.client.query(
                "SELECT name FROM system.data_skipping_indices "
                "WHERE database = {db:String} AND table = {tbl:String} "
                "AND name = {name:String}",
                parameters={
                    "db": self.database,
                    "tbl": table,
                    "name": EVENT_ID_SKIP_INDEX,
                },
            )
            if list(result.named_results()):
                return
            self.client.command(
                f"ALTER TABLE {self.database}.{table} "
                f"ADD INDEX {EVENT_ID_SKIP_INDEX} event_id "
                "TYPE bloom_filter GRANULARITY 4"
            )
        except ClickHouseError as error:
            logger.warning("Could not ensure ClickHouse event_id skip index: %s", error)

    def write(
        self,
        data: Union[IOBase, Iterable[bytes], Iterable[dict]],
        target: Optional[str] = None,
        chunk_size: Optional[int] = None,
        ignore_errors: bool = False,
        operation_type: Optional[BaseOperationType] = None,
    ) -> int:
        """Write statements; ensure the event_id skip index exists."""
        self.ensure_event_id_skip_index(target=target)
        return super().write(data, target, chunk_size, ignore_errors, operation_type)

    def query_statements(
        self, params: RalphStatementsQuery, target: Optional[str] = None
    ) -> StatementQueryResult:
        """Return the statements query payload using xAPI parameters."""
        self.ensure_event_id_skip_index(target=target)
        if ralph.conf.settings.LRS_CLICKHOUSE_UNIQUE_EVENT_IDS:
            self.ensure_replacing_mergetree(target=target)
        ch_params = params.model_dump(exclude_none=True)

        if "statement_id" in ch_params:
            ch_params["statementId"] = ch_params["statement_id"]

        where = []

        if params.statement_id:
            where.append("event_id = {statementId:UUID}")

        if params.related_agents:
            self._add_related_agent_filters(ch_params, where, params.agent)
        else:
            self._add_agent_filters(ch_params, where, params.agent, "actor")
        ch_params.pop("agent", None)

        self._add_agent_filters(ch_params, where, params.authority, "authority")
        ch_params.pop("authority", None)

        if params.verb:
            where.append("JSONExtractString(event, 'verb', 'id') = {verb:String}")

        if params.activity:
            where.append("JSONExtractString(event, 'object', 'id') = {activity:String}")

        if params.since:
            where.append("emission_time > {since:DateTime64(6)}")

        if params.until:
            where.append("emission_time <= {until:DateTime64(6)}")

        if params.search_after:
            search_order = ">" if params.ascending else "<"

            where.append(
                f"(emission_time {search_order} "
                "{search_after:DateTime64(6)}"
                " OR "
                "(emission_time = {search_after:DateTime64(6)}"
                " AND "
                f"event_id {search_order} "
                "{pit_id:UUID}"
                "))"
            )

        sort_order = "ASCENDING" if params.ascending else "DESCENDING"
        order_by = f"emission_time {sort_order}, event_id {sort_order}"

        query = self.query_class(
            select=["event_id", "emission_time", "event"],
            where=where,
            parameters=ch_params,
            limit=params.limit,
            sort=order_by,
            final=ralph.conf.settings.LRS_CLICKHOUSE_UNIQUE_EVENT_IDS,
        )

        try:
            clickhouse_response = list(
                self.read(
                    query=query,
                    target=target,
                    ignore_errors=True,
                )
            )
        except (BackendException, BackendParameterException) as error:
            logger.error("Failed to read from ClickHouse")
            raise error

        new_search_after = None
        new_pit_id = None

        if clickhouse_response:
            # Our search after string is a combination of event timestamp and
            # event id, so that we can avoid losing events when they have the
            # same timestamp, and also avoid sending the same event twice.
            new_search_after = clickhouse_response[-1]["emission_time"].isoformat()
            new_pit_id = str(clickhouse_response[-1]["event_id"])

        return StatementQueryResult(
            statements=[document["event"] for document in clickhouse_response],
            search_after=new_search_after,
            pit_id=new_pit_id,
        )

    def query_statements_by_ids(
        self, ids: List[str], target: Optional[str] = None
    ) -> Iterator[dict]:
        """Yield statements with matching ids from the backend."""
        self.ensure_event_id_skip_index(target=target)
        if ralph.conf.settings.LRS_CLICKHOUSE_UNIQUE_EVENT_IDS:
            self.ensure_replacing_mergetree(target=target)

        def chunk_id_list(chunk_size: int = self.settings.IDS_CHUNK_SIZE) -> Generator:
            for i in range(0, len(ids), chunk_size):
                yield ids[i : i + chunk_size]

        query = self.query_class(
            select="event",
            where="event_id IN ({ids:Array(String)})",
            parameters={"ids": ["1"]},
            column_oriented=True,
            final=ralph.conf.settings.LRS_CLICKHOUSE_UNIQUE_EVENT_IDS,
        )
        try:
            for chunk_ids in chunk_id_list():
                query.parameters["ids"] = chunk_ids
                ch_response = self.read(
                    query=query,
                    target=target,
                    ignore_errors=True,
                )
                yield from (document["event"] for document in ch_response)
        except (BackendException, BackendParameterException) as error:
            msg = "Failed to read from ClickHouse"
            logger.error(msg)
            raise error

    @staticmethod
    def _get_agent_filters(
        agent_params: AgentParameters,
        target_field: Union[str, tuple[str, ...]],
        idx: Optional[int] = None,
    ) -> Union[tuple[list[str], dict], None]:
        """Return ClickHouse clauses and parameters for one agent."""
        if not agent_params:
            return None

        if not isinstance(agent_params, dict):
            agent_params = agent_params.model_dump()

        if isinstance(target_field, str):
            extract_string_field = f"'{target_field}'"
            base_field = target_field
        else:
            extract_string_field = ", ".join([f"'{part}'" for part in target_field])
            base_field = "__".join(target_field)
        param_field = f"{base_field}_{idx}" if idx is not None else base_field

        if agent_params.get("mbox"):
            return (
                [
                    f"JSONExtractString(event, {extract_string_field}, 'mbox') = "
                    f"{{{param_field}__mbox:String}}"
                ],
                {f"{param_field}__mbox": agent_params.get("mbox")},
            )
        if agent_params.get("mbox_sha1sum"):
            return (
                [
                    f"JSONExtractString(event, {extract_string_field},"
                    f" 'mbox_sha1sum') = "
                    f"{{{param_field}__mbox_sha1sum:String}}"
                ],
                {f"{param_field}__mbox_sha1sum": agent_params.get("mbox_sha1sum")},
            )
        if agent_params.get("openid"):
            return (
                [
                    f"JSONExtractString(event, {extract_string_field}, 'openid') = "
                    f"{{{param_field}__openid:String}}"
                ],
                {f"{param_field}__openid": agent_params.get("openid")},
            )
        if agent_params.get("account__name"):
            return (
                [
                    f"JSONExtractString(event, {extract_string_field},"
                    f" 'account', 'name') = "
                    f"{{{param_field}__account__name:String}}",
                    f"JSONExtractString(event, {extract_string_field},"
                    f" 'account', 'homePage') = "
                    f"{{{param_field}__account__home_page:String}}",
                ],
                {
                    f"{param_field}__account__name": agent_params.get("account__name"),
                    f"{param_field}__account__home_page": agent_params.get(
                        "account__home_page"
                    ),
                },
            )
        return None

    @classmethod
    def _add_agent_filters(
        cls,
        ch_params: dict,
        where: list,
        agent_params: Union[AgentParameters, list[AgentParameters]],
        target_field: Union[str, tuple[str, ...]],
    ) -> None:
        """Add filters relative to agents to `where`."""
        if not agent_params:
            return
        if not isinstance(agent_params, list):
            filters = cls._get_agent_filters(
                agent_params=agent_params, target_field=target_field
            )
            if filters:
                _where, _ch_params = filters
                ch_params.update(_ch_params)
                where.extend(_where)
            return

        filters = [
            result
            for idx, params in enumerate(agent_params)
            if params
            and (
                result := cls._get_agent_filters(
                    agent_params=params, target_field=target_field, idx=idx
                )
            )
        ]
        if not filters:
            return
        ch_params.update(reduce(lambda acc, el: acc | el[1], filters, {}))
        # Parentheses: this clause is later joined with AND, and AND binds
        # tighter than OR.
        where.append(
            "(" + " OR ".join(" AND ".join(clauses) for clauses, _ in filters) + ")"
        )

    @classmethod
    def _add_related_agent_filters(
        cls,
        ch_params: dict,
        where: list,
        agent_params: AgentParameters,
    ) -> None:
        """Add filters relative to agents to `where`, including any 'related agents'."""
        if not agent_params:
            return

        related_where = []
        for field in RELATED_AGENTS_FIELDS:
            field_where = []
            cls._add_agent_filters(
                ch_params=ch_params,
                where=field_where,
                agent_params=agent_params,
                target_field=field,
            )
            if len(field_where) > 0:
                related_where.append(" AND ".join(field_where))
        if len(related_where) > 0:
            # Parentheses: this clause is later joined with AND, and AND binds
            # tighter than OR.
            where.append("(" + " OR ".join(related_where) + ")")
