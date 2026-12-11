"""Main module for Ralph's LRS API."""

from contextlib import asynccontextmanager
from functools import lru_cache
from inspect import isawaitable
from typing import Any, Dict, List, Union
from urllib.parse import urlparse

import sentry_sdk
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

import ralph.conf
from ralph.conf import settings

from .. import __version__
from .auth import get_authenticated_user
from .auth.user import AuthenticatedUser
from .routers import health, statements


@lru_cache(maxsize=None)
def get_health_check_routes() -> List:
    """Return the health check routes."""
    return [route.path for route in health.router.routes]


def filter_transactions(event: Dict, hint) -> Union[Dict, None]:  # noqa: ARG001
    """Filter transactions for Sentry."""
    url = urlparse(event["request"]["url"])

    if settings.SENTRY_IGNORE_HEALTH_CHECKS and url.path in get_health_check_routes():
        return None

    return event


if settings.SENTRY_DSN is not None:
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        traces_sample_rate=settings.SENTRY_LRS_TRACES_SAMPLE_RATE,
        release=__version__,
        environment=settings.EXECUTION_ENVIRONMENT,
        max_breadcrumbs=50,
        before_send_transaction=filter_transactions,
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Fail fast when optional unique-id backends cannot start."""
    if (
        ralph.conf.settings.LRS_MONGO_UNIQUE_STATEMENT_IDS
        or ralph.conf.settings.LRS_CLICKHOUSE_UNIQUE_EVENT_IDS
    ):
        # Imported lazily: statements.BACKEND_CLIENT is created at module load.
        from ralph.api.routers.statements import BACKEND_CLIENT

        if ralph.conf.settings.LRS_MONGO_UNIQUE_STATEMENT_IDS:
            ensure = getattr(BACKEND_CLIENT, "ensure_unique_statement_id_index", None)
            if ensure is not None:
                result = ensure()
                if isawaitable(result):
                    await result
        if ralph.conf.settings.LRS_CLICKHOUSE_UNIQUE_EVENT_IDS:
            ensure = getattr(BACKEND_CLIENT, "ensure_replacing_mergetree", None)
            if ensure is not None:
                result = ensure()
                if isawaitable(result):
                    await result
    yield


app = FastAPI(lifespan=lifespan)
if len(settings.RUNSERVER_CORS_ALLOW_ORIGINS) != 0:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.RUNSERVER_CORS_ALLOW_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=[
            "Authorization",
            "User-Agent",
            "Keep-Alive",
            "Content-Type",
            "X-Experience-API-Version",
        ],
    )
app.include_router(statements.router)
app.include_router(health.router)


@app.get("/whoami")
async def whoami(
    user: AuthenticatedUser = Depends(get_authenticated_user),
) -> Dict[str, Any]:
    """Return the current user's username along with their scopes."""
    return {
        "agent": user.agent.model_dump(mode="json", exclude_none=True),
        "scopes": user.scopes,
    }
