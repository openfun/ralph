"""Bind LRS GET pagination cursors to the authenticated user's target.

Elasticsearch point-in-time ids are cluster-wide. Searching with a PIT does
not use the request index, so a raw ``pit_id`` from another tenant would
read that tenant's statements. ``more`` URLs therefore carry a signed cursor
that includes the target; a mismatch or a tampered token is rejected.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from typing import Optional

import ralph.conf

CURSOR_PREFIX = "r1."
INVALID_PAGINATION_CURSOR = "Invalid pagination cursor"


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(token: str) -> bytes:
    padded = token + "=" * (-len(token) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _pagination_key() -> bytes:
    """Return HMAC key material; look up settings at call time (conf reload)."""
    settings = ralph.conf.settings
    configured = settings.LRS_PAGINATION_KEY
    if configured is not None:
        secret = configured.get_secret_value()
        if secret:
            return hashlib.sha256(secret.encode("utf-8")).digest()
    try:
        material = settings.AUTH_FILE.read_bytes()
    except OSError:
        material = b""
    return hashlib.sha256(b"ralph-lrs-pit-v1\0" + material).digest()


def _normalize_target(target: Optional[str]) -> str:
    return target or ""


def bind_pit_id(pit_id: Optional[str], target: Optional[str]) -> str:
    """Return a signed cursor for the ``more`` query string."""
    bound_target = _normalize_target(target)
    pit = pit_id or ""
    digest = hmac.new(
        _pagination_key(),
        f"{bound_target}\n{pit}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    payload = {
        "t": bound_target,
        "p": pit,
        "m": _b64url_encode(digest),
    }
    return CURSOR_PREFIX + _b64url_encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    )


def unbind_pit_id(token: Optional[str], target: Optional[str]) -> Optional[str]:
    """Return the backend pit id if *token* is bound to *target*.

    Raise ValueError when the cursor is missing, forged, or belongs to
    another LRS target.
    """
    if not token or not token.startswith(CURSOR_PREFIX):
        raise ValueError(INVALID_PAGINATION_CURSOR)
    try:
        payload = json.loads(_b64url_decode(token[len(CURSOR_PREFIX) :]))
        pit = payload["p"]
        bound_target = payload["t"]
        mac = payload["m"]
    except (
        KeyError,
        TypeError,
        ValueError,
        json.JSONDecodeError,
        binascii.Error,
    ) as error:
        raise ValueError(INVALID_PAGINATION_CURSOR) from error
    if not isinstance(pit, str) or not isinstance(bound_target, str):
        raise ValueError(INVALID_PAGINATION_CURSOR)
    expected = hmac.new(
        _pagination_key(),
        f"{bound_target}\n{pit}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(mac, _b64url_encode(expected)):
        raise ValueError(INVALID_PAGINATION_CURSOR)
    if bound_target != _normalize_target(target):
        raise ValueError(INVALID_PAGINATION_CURSOR)
    return pit or None
