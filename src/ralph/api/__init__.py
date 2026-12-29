"""Main module for Ralph's LRS API."""

from contextlib import asynccontextmanager
from functools import lru_cache
from inspect import isawaitable
from typing import Any, Dict, List, Union

import sentry_sdk
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

import ralph.conf
from ralph.conf import settings
from ralph.sentry import filter_sentry_transaction, sentry_init_kwargs

from .auth import get_authenticated_user
from .auth.user import AuthenticatedUser
from .routers import health, statements
from .xapi import XAPI_VERSION_HEADER, xapi_version_middleware


@lru_cache(maxsize=None)
def get_health_check_routes() -> List:
    """Return the health check routes."""
    return [route.path for route in health.router.routes]


def filter_transactions(event: Dict, hint) -> Union[Dict, None]:
    """Scrub PII and optionally drop health-check traces."""
    return filter_sentry_transaction(
        event,
        hint,
        ignore_health=ralph.conf.settings.SENTRY_IGNORE_HEALTH_CHECKS,
        health_paths=get_health_check_routes(),
    )


if ralph.conf.settings.SENTRY_DSN is not None:
    sentry_sdk.init(
        **sentry_init_kwargs(
            traces_sample_rate=ralph.conf.settings.SENTRY_LRS_TRACES_SAMPLE_RATE,
            before_send_transaction=filter_transactions,
        )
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
app.middleware("http")(xapi_version_middleware)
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
            XAPI_VERSION_HEADER,
        ],
        expose_headers=[XAPI_VERSION_HEADER],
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
