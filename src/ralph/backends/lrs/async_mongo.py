"""Async MongoDB LRS backend for Ralph."""

import logging
from io import IOBase
from typing import AsyncIterator, Iterable, List, Optional, Union

from pydantic import PositiveInt
from pymongo import ASCENDING
from pymongo.errors import DuplicateKeyError, OperationFailure

import ralph.conf
from ralph.backends.data.async_mongo import AsyncMongoDataBackend
from ralph.backends.data.base import BaseOperationType
from ralph.backends.lrs.base import (
    BaseAsyncLRSBackend,
    RalphStatementsQuery,
    StatementQueryResult,
)
from ralph.backends.lrs.mongo import (
    STATEMENT_ID_INDEX,
    STATEMENT_TIMESTAMP_INDEX,
    UNIQUE_STATEMENT_ID_DUPES_MSG,
    UNIQUE_STATEMENT_ID_INDEX,
    MongoLRSBackend,
    MongoLRSBackendSettings,
)
from ralph.exceptions import BackendException, BackendParameterException

logger = logging.getLogger(__name__)


class AsyncMongoLRSBackend(
    BaseAsyncLRSBackend[MongoLRSBackendSettings], AsyncMongoDataBackend
):
    """Async MongoDB LRS backend implementation."""

    async def ensure_unique_statement_id_index(
        self, target: Optional[str] = None
    ) -> None:
        """Create a unique index on ``_source.id`` or fail if duplicates exist."""
        collection = self._get_target_collection(target)
        try:
            await collection.create_index(
                [("_source.id", ASCENDING)],
                name=UNIQUE_STATEMENT_ID_INDEX,
                unique=True,
            )
        except (DuplicateKeyError, OperationFailure) as error:
            logger.error(UNIQUE_STATEMENT_ID_DUPES_MSG)
            raise BackendException(UNIQUE_STATEMENT_ID_DUPES_MSG) from error

    async def ensure_read_indexes(self, target: Optional[str] = None) -> None:
        """Create non-unique indexes used by LRS GET (id lookup and timestamp sort)."""
        collection = self._get_target_collection(target)
        names = {index["name"] async for index in collection.list_indexes()}
        if UNIQUE_STATEMENT_ID_INDEX not in names and STATEMENT_ID_INDEX not in names:
            await collection.create_index(
                [("_source.id", ASCENDING)],
                name=STATEMENT_ID_INDEX,
            )
        if STATEMENT_TIMESTAMP_INDEX not in names:
            await collection.create_index(
                [("_source.timestamp", ASCENDING), ("_id", ASCENDING)],
                name=STATEMENT_TIMESTAMP_INDEX,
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
        """Write statements; optionally enforce unique ``_source.id`` first."""
        # Look up at call time: tests/api/test_cors.py reloads ralph.conf.
        if ralph.conf.settings.LRS_MONGO_UNIQUE_STATEMENT_IDS:
            await self.ensure_unique_statement_id_index(target=target)
        await self.ensure_read_indexes(target=target)
        return await super().write(
            data, target, chunk_size, ignore_errors, operation_type, concurrency
        )

    async def query_statements(
        self, params: RalphStatementsQuery, target: Optional[str] = None
    ) -> StatementQueryResult:
        """Return the statements query payload using xAPI parameters."""
        await self.ensure_read_indexes(target=target)
        query = MongoLRSBackend.get_query(params)
        try:
            mongo_response = [
                document
                async for document in self.read(
                    query=query, target=target, chunk_size=params.limit
                )
            ]
        except (BackendException, BackendParameterException) as error:
            logger.error("Failed to read from async MongoDB")
            raise error

        search_after = None
        if mongo_response:
            search_after = mongo_response[-1]["_id"]

        return StatementQueryResult(
            statements=[document["_source"] for document in mongo_response],
            pit_id=None,
            search_after=search_after,
        )

    async def query_statements_by_ids(
        self, ids: List[str], target: Optional[str] = None
    ) -> AsyncIterator[dict]:
        """Yield statements with matching ids from the backend."""
        await self.ensure_read_indexes(target=target)
        query = self.query_class(filter={"_source.id": {"$in": ids}})
        try:
            async for document in self.read(query=query, target=target):
                yield document["_source"]
        except (BackendException, BackendParameterException) as error:
            logger.error("Failed to read from MongoDB")
            raise error
