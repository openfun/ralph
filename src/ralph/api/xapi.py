"""xAPI Communication helpers (version header, spec §2.1)."""

from starlette.requests import Request
from starlette.responses import JSONResponse

XAPI_VERSION = "1.0.3"
XAPI_VERSION_HEADER = "X-Experience-API-Version"
SUPPORTED_XAPI_VERSIONS = frozenset({"1.0.0", "1.0.1", "1.0.2", "1.0.3"})


def _is_xapi_path(path: str) -> bool:
    return path.startswith("/xAPI")


async def xapi_version_middleware(request: Request, call_next):
    """Echo 1.0.3 on xAPI responses; 400 only if a present version is unknown.

    A missing header is allowed so existing clients and tests that send only
    Authorization keep working. Health probes are not xAPI resources.
    """
    path = request.url.path
    if _is_xapi_path(path) and request.method != "OPTIONS":
        version = request.headers.get(XAPI_VERSION_HEADER)
        if version is not None and version not in SUPPORTED_XAPI_VERSIONS:
            return JSONResponse(
                status_code=400,
                content={"detail": "Unsupported X-Experience-API-Version"},
                headers={XAPI_VERSION_HEADER: XAPI_VERSION},
            )
    response = await call_next(request)
    if _is_xapi_path(path):
        response.headers[XAPI_VERSION_HEADER] = XAPI_VERSION
    return response
