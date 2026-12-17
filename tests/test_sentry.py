"""Tests for Sentry event scrubbing and SDK options (M11)."""

import logging

from ralph.conf import Settings
from ralph.logger import DropQueryStringFilter
from ralph.sentry import scrub_sentry_event, sentry_init_kwargs


def test_conf_sentry_traces_sample_rate_defaults():
    """Trace sampling defaults to 10%, not 100%."""
    conf = Settings()
    assert conf.SENTRY_LRS_TRACES_SAMPLE_RATE == 0.1
    assert conf.SENTRY_CLI_TRACES_SAMPLE_RATE == 0.1


def test_sentry_init_never_sends_request_bodies():
    """Sentry must not attach HTTP bodies (xAPI mbox in POST/PUT)."""
    options = sentry_init_kwargs(traces_sample_rate=0.1)
    assert options["max_request_body_size"] == "never"
    assert options["send_default_pii"] is False
    assert options["before_send"] is scrub_sentry_event


def test_sentry_before_send_strips_request_body_and_query():
    """Request data, cookies, query strings and Authorization are dropped."""
    event = {
        "request": {
            "url": "http://lrs/xAPI/statements?agent=%7B%22mbox%22%3A%22mailto%3Aa@b.c%22%7D",
            "query_string": 'agent={"mbox":"mailto:a@b.c"}',
            "data": {"actor": {"mbox": "mailto:a@b.c"}},
            "cookies": {"session": "secret"},
            "headers": {
                "Authorization": "Basic abc",
                "Content-Type": "application/json",
            },
            "method": "POST",
        }
    }
    scrubbed = scrub_sentry_event(event, hint=None)
    request = scrubbed["request"]
    assert "data" not in request
    assert "cookies" not in request
    assert request["query_string"] == ""
    assert "mbox" not in request["url"]
    assert "?" not in request["url"]
    assert "Authorization" not in request["headers"]
    assert request["headers"]["Content-Type"] == "application/json"
    assert request["method"] == "POST"


def test_access_log_drops_query_string():
    """uvicorn access records must not keep agent= / mbox query strings."""
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname="",
        lineno=0,
        msg='%s - "%s %s HTTP/%s" %d',
        args=(
            "127.0.0.1",
            "GET",
            '/xAPI/statements?agent={"mbox":"mailto:a@b.c"}',
            "1.1",
            200,
        ),
        exc_info=None,
    )
    assert DropQueryStringFilter().filter(record) is True
    rendered = record.msg % record.args
    assert "mbox" not in rendered
    assert "?" not in rendered
    assert "/xAPI/statements" in rendered


def test_sentry_transaction_drops_health_checks():
    """Health-check traces are dropped when ignore_health is set."""
    from ralph.sentry import filter_sentry_transaction

    event = {"request": {"url": "http://lrs/__heartbeat__"}}
    assert (
        filter_sentry_transaction(
            event, hint=None, ignore_health=True, health_paths=["/__heartbeat__"]
        )
        is None
    )


def test_conf_logging_registers_query_string_filter():
    """Default LOGGING applies the query-string filter to access logs."""
    filters = Settings().LOGGING.get("filters", {})
    assert "drop_query_string" in filters
    handler_filters = Settings().LOGGING["handlers"]["console"].get("filters", [])
    assert "drop_query_string" in handler_filters
