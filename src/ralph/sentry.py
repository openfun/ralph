"""Sentry helpers: never send xAPI bodies or query strings."""

from typing import Any, Dict, Optional, Sequence
from urllib.parse import urlparse

import ralph.conf
from ralph import __version__

_SENSITIVE_HEADERS = frozenset({"authorization", "cookie", "x-api-key"})
_HEALTH_PATHS = ("/__heartbeat__", "/__lbheartbeat__")


def _strip_query(url: str) -> str:
    return url.split("?", 1)[0]


def _drop_sensitive_headers(headers: Any) -> Any:
    """Drop Authorization / Cookie from dict or Sentry [[name, value], ...] lists."""
    if isinstance(headers, dict):
        return {
            key: value
            for key, value in headers.items()
            if str(key).lower() not in _SENSITIVE_HEADERS
        }
    if isinstance(headers, list):
        cleaned = []
        for item in headers:
            if (
                isinstance(item, (list, tuple))
                and item
                and str(item[0]).lower() in _SENSITIVE_HEADERS
            ):
                continue
            cleaned.append(item)
        return cleaned
    return headers


def _scrub_request(request: Dict[str, Any]) -> Dict[str, Any]:
    request = dict(request)
    request.pop("data", None)
    request.pop("cookies", None)
    request.pop("env", None)
    if isinstance(request.get("url"), str):
        request["url"] = _strip_query(request["url"])
    if "query_string" in request:
        request["query_string"] = ""
    if "headers" in request:
        request["headers"] = _drop_sensitive_headers(request["headers"])
    return request


def scrub_sentry_event(
    event: Optional[Dict[str, Any]], hint: Any  # noqa: ARG001
) -> Optional[Dict[str, Any]]:
    """Remove request bodies, cookies, query strings and auth headers."""
    if not event:
        return event
    request = event.get("request")
    if isinstance(request, dict):
        event["request"] = _scrub_request(request)
    return event


def filter_sentry_transaction(
    event: Optional[Dict[str, Any]],
    hint: Any,
    *,
    ignore_health: bool,
    health_paths: Sequence[str],
) -> Optional[Dict[str, Any]]:
    """Scrub the transaction and optionally drop health-check traces."""
    event = scrub_sentry_event(event, hint)
    if event is None:
        return None
    if ignore_health:
        url = urlparse((event.get("request") or {}).get("url") or "")
        if url.path in health_paths:
            return None
    return event


def _default_transaction_filter(
    event: Optional[Dict[str, Any]], hint: Any
) -> Optional[Dict[str, Any]]:
    return filter_sentry_transaction(
        event,
        hint,
        ignore_health=ralph.conf.settings.SENTRY_IGNORE_HEALTH_CHECKS,
        health_paths=_HEALTH_PATHS,
    )


def sentry_init_kwargs(
    traces_sample_rate: float,
    before_send_transaction=None,
) -> Dict[str, Any]:
    """Keyword arguments for ``sentry_sdk.init`` (LRS and CLI)."""
    return {
        "dsn": ralph.conf.settings.SENTRY_DSN,
        "traces_sample_rate": traces_sample_rate,
        "release": __version__,
        "environment": ralph.conf.settings.EXECUTION_ENVIRONMENT,
        "max_breadcrumbs": 50,
        "max_request_body_size": "never",
        "send_default_pii": False,
        "before_send": scrub_sentry_event,
        "before_send_transaction": before_send_transaction
        or _default_transaction_filter,
    }
