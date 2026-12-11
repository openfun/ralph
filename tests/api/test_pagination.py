"""Tests for GET pagination cursors bound to the LRS target."""

import pytest

from ralph.api.pagination import (
    INVALID_PAGINATION_CURSOR,
    bind_pit_id,
    unbind_pit_id,
)


@pytest.fixture(autouse=True)
def _stable_pagination_key(monkeypatch):
    monkeypatch.setattr(
        "ralph.api.pagination._pagination_key", lambda: b"unit-test-key-32-bytes-long!!"
    )


def test_pagination_cursor_roundtrip_binds_target():
    token = bind_pit_id("es-pit-raw", "tenant-a")
    assert unbind_pit_id(token, "tenant-a") == "es-pit-raw"
    with pytest.raises(ValueError, match=INVALID_PAGINATION_CURSOR):
        unbind_pit_id(token, "tenant-b")


def test_pagination_cursor_rejects_raw_pit_id():
    with pytest.raises(ValueError, match=INVALID_PAGINATION_CURSOR):
        unbind_pit_id("es-pit-raw", "tenant-a")


def test_pagination_cursor_rejects_tampered_token():
    token = bind_pit_id("es-pit-raw", "tenant-a")
    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
    with pytest.raises(ValueError, match=INVALID_PAGINATION_CURSOR):
        unbind_pit_id(tampered, "tenant-a")


def test_pagination_cursor_empty_pit_roundtrip():
    token = bind_pit_id(None, None)
    assert unbind_pit_id(token, None) is None
