"""Asynchronous Elasticsearch LRS backend for Ralph."""

import logging
from io import IOBase
from typing import AsyncIterator, Iterable, List, Optional, Union

from elasticsearch import ApiError, TransportError
from pydantic import PositiveInt

from ralph.backends.data.async_es import AsyncESDataBackend
from ralph.backends.data.base import BaseOperationType
from ralph.backends.lrs.base import (
    BaseAsyncLRSBackend,
    RalphStatementsQuery,
    StatementQueryResult,
)
from ralph.backends.lrs.es import (
    LRS_MAPPINGS,
    ESLRSBackend,
    ESLRSBackendSettings,
    lrs_mappings_applied,
)
from ralph.exceptions import BackendException, BackendParameterException

logger = logging.getLogger(__name__)


class AsyncESLRSBackend(BaseAsyncLRSBackend[ESLRSBackendSettings], AsyncESDataBackend):
    """Asynchronous Elasticsearch LRS backend implementation."""

    async def ensure_index_mappings(self, target: Optional[str] = None) -> None:
        """Flatten ``extensions`` and type ``timestamp`` on the target index."""
        index = target if target else self.settings.DEFAULT_INDEX
        try:
            if await self.client.indices.exists(index=index):
                if lrs_mappings_applied(
                    await self.client.indices.get_mapping(index=index)
                ):
                    return
                await self.client.indices.put_mapping(
                    index=index,
                    dynamic_templates=LRS_MAPPINGS["dynamic_templates"],
                    properties=LRS_MAPPINGS["properties"],
                )
            else:
                await self.client.indices.create(index=index, mappings=LRS_MAPPINGS)
        except (ApiError, TransportError, TypeError, ValueError) as error:
            logger.warning(
                "Could not apply LRS Elasticsearch mappings on %s: %s", index, error
            )

    async def write(  # noqa: PLR0913
        self,
        data: Union[IOBase, Iterable[bytes], Iterable[dict]],
        target: Optional[str] = None,
        chunk_size: Optional[int] = None,
        ignore_errors: bool = False,
        operation_type: Optional[BaseOperationType] = None,
        concurrency: Optional[PositiveInt] = None,
    ) -> int:
        """Write statements after applying LRS mappings."""
        await self.ensure_index_mappings(target=target)
        return await super().write(
            data, target, chunk_size, ignore_errors, operation_type, concurrency
        )

    async def query_statements(
        self, params: RalphStatementsQuery, target: Optional[str] = None
    ) -> StatementQueryResult:
        """Return the statements query payload using xAPI parameters."""
        query = ESLRSBackend.get_query(params=params)
        try:
            statements = [
                document["_source"]
                async for document in self.read(
                    query=query, target=target, chunk_size=params.limit
                )
            ]
        except (BackendException, BackendParameterException) as error:
            logger.error("Failed to read from Elasticsearch")
            raise error

        return StatementQueryResult(
            statements=statements,
            pit_id=query.pit.id,
            search_after="|".join(query.search_after) if query.search_after else "",
        )

    async def query_statements_by_ids(
        self, ids: List[str], target: Optional[str] = None
    ) -> AsyncIterator[dict]:
        """Yield statements with matching ids without opening a point in time."""
        try:
            async for document in self.mget_sources(ids=ids, target=target):
                yield document
        except (BackendException, BackendParameterException) as error:
            logger.error("Failed to read from Elasticsearch")
            raise error
