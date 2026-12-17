# Personal data

xAPI statements may include identifiers such as `mbox` (an email address).
Ralph does not expose an HTTP DELETE for statements. This page describes
what the LRS redacts in telemetry and how operators erase stored records
in the configured backend.

## Telemetry

- Sentry never attaches HTTP request bodies.
- Query strings and `Authorization` headers are removed from Sentry events.
- Uvicorn access logs omit the query string, so
  `GET /xAPI/statements?agent=...` does not record `mbox` values.
- Default trace sample rates are `0.1`. See [Sentry](sentry.md).

## Erasure in the store

Erase data in the backend you configured (index, collection, table, or
JSONL file). Typical operations:

- Elasticsearch: delete-by-query on the statements index
- MongoDB: delete documents in the statements collection
- ClickHouse: a mutation (or lightweight delete) on the events table
- Filesystem: remove or rewrite the JSONL file for that target

Prefer an `mbox_sha1sum` (or another non-email) inverse functional
identifier at the learning record producer if you must avoid storing raw
email addresses.
