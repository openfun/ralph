# Upgrade

All instructions to upgrade this project from one release to the next will be documented in this file. Upgrades must be run sequentially, meaning you should not skip minor/major releases while upgrading (fix releases can be skipped).

This project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

### Unreleased — xAPI GET honesty (501) and version header

GET `/xAPI/statements/` no longer ignores unimplemented query
parameters. The following now return **501** with a JSON `detail`
(they previously returned 200 and an unfiltered list):

- `voidedStatementId` (voiding is not implemented; both
  `statementId` and `voidedStatementId` together stay **400**)
- `attachments=true`
- `format=ids` or `format=canonical` (`format=exact`, the default,
  is unchanged)

`registration` and `related_activities` are unchanged (still ignored).

Every `/xAPI` response includes `X-Experience-API-Version: 1.0.3`.
Clients that omit the request header keep working. If the header is
sent, only `1.0.0`–`1.0.3` are accepted; any other value is **400**.
Health probes (`/__heartbeat__`, `/__lbheartbeat__`) are not xAPI
routes and ignore that header.

### Unreleased — Helm pod hardening (opt-in)

The Helm chart adds `hardening.enabled` (**default `false`**). Existing
releases keep the previous empty `securityContext` / `resources` and do
not gain `--forwarded-allow-ips` or a PDB.

To switch to the recommended pod spec:

```yaml
hardening:
  enabled: true
  forwardedAllowIps: "<ingress CIDR>"
```

Do not set `forwardedAllowIps: "*"`. A PDB is created only with two or
more replicas. NetworkPolicy stays off (`hardening.networkPolicy.enabled:
false`). See `src/helm/README.md`.

### Unreleased — FastAPI 0.128.8 / Starlette 0.40+

extras `lrs` now pins `fastapi==0.128.8` (was `0.114.2`) and
`starlette>=0.40.0,<1.0.0`. That is the last FastAPI line that still
supports Python 3.9. It pulls Starlette 0.40+ so CVE-2024-47874
(multipart DoS) is patched.

Starlette 1.3.1 (CVE-2026-48818 StaticFiles UNC on Windows,
CVE-2026-54283 `request.form()` urlencoded limits) requires Python
`>=3.10`. Ralph still tests 3.9, so those two stay until that floor
is raised. The LRS does not use `StaticFiles` or `request.form()`. GET
`?agent=` is unchanged for clients (JSON-encoded Agent in the query
string); FastAPI 0.128 no longer types that parameter as
`Json[BaseXapiAgent]`.

### Unreleased — production image: digest pin, no curl/wget/jq

The production Docker image is built from `python:3.12.16-slim` pinned
by digest (was a floating `python:3.12.0-slim`). `curl`, `wget` and
`jq` are installed only on the `development` target.

If you health-checked Ralph by `docker exec`/`kubectl exec` of `curl`
inside the production container, switch to Python (stdlib) or probe
from another pod:

```bash
python -c "import sys,urllib.request; sys.stdout.buffer.write(urllib.request.urlopen('http://127.0.0.1:8080/__heartbeat__').read())"
```

Helm HTTP probes are unchanged. Compose healthchecks on Elasticsearch
and ClickHouse still use `curl`/`wget` **in those images**, not Ralph's.

The Swarm `docker-compose.prod.yml` healthcheck now uses the same
Python one-liner.

Trivy may still list `setuptools 70.3.0` (CVE-2025-47273) from an
intermediate image layer. It is uninstalled on the production
filesystem (`pip show setuptools` reports it is not installed).
Starlette HIGH CVEs (StaticFiles / `request.form()`) stay until
Python 3.9 is dropped.

### Unreleased — production image without setuptools/wheel

The Docker `production` target uninstalls `setuptools` and `wheel`
after `pip install .[full]`. Runtime `ralph` does not import them.
The `development` target still has patched versions for editable
installs. Do not `pip install` extra packages into a running
production container without reinstalling a build helper.

`cryptography` is now a direct extra of `lrs` (`>=50.0.0,<52`), not
only of extras `dev`. `pip install ralph-malph[lrs]` / `[full]` will
not resolve below 50.0.0.

### 6.2.1 — database image defaults and CircleCI drop

`docker-compose.yml`, Makefile, LRS backend tutorial examples, Helm
`data-lake.yml`, and CircleCI `test` (Python 3.9–3.12) now use:

- Elasticsearch `8.19.26` (was `8.8.1`)
- MongoDB `8.0.38` (was `5.0.9`)
- ClickHouse `26.8.57.3-alpine` (was `23.1.1.3077-alpine`)

CircleCI no longer exercises `elasticsearch:8.8.1`, `mongo:5.0.9`, or
ClickHouse `23.1`. Elasticsearch **9** is not the Compose / CI default
(`9.5.7` stays an additive job). The Python client pin stays
`elasticsearch[async]>=8.0.0,<9.0.0`. `clickhouse-connect<0.8` is
unchanged.

**MongoDB:** do not start `8.0` on a volume whose
featureCompatibilityVersion is still 5.0, 6.0, or 7.0. Wipe Compose
volumes (`docker compose down -v`) or upgrade in-place **5 → 6 → 7 →
8**. Skipping a major fails with exit 62.

**Elasticsearch:** 8.8.1 → 8.19.26 is an 8.x hop. Recreate local
Compose volumes if the old cluster does not rejoin.

**ClickHouse:** use a new volume for 26.8 locally.

### 6.2.0 — LRS restrict-by-authority and restrict-by-scopes default on

`RALPH_LRS_RESTRICT_BY_AUTHORITY` and `RALPH_LRS_RESTRICT_BY_SCOPES`
default to **True** (Helm `lrs.auth.restrictByAuthority` /
`restrictByScope` too). Authenticated users without matching scopes get
**401** on statement POST/PUT/GET. Users with only
`statements/read/mine` only see their own statements. Users with
`statements/read` or `all` still see every statement on GET.

To keep the previous open LRS (any authenticated user, all statements):

```bash
RALPH_LRS_RESTRICT_BY_AUTHORITY=False
RALPH_LRS_RESTRICT_BY_SCOPES=False
```

Helm: `lrs.auth.restrictByAuthority: false` and
`restrictByScope: false`. `auth.json` users need real xAPI scopes
(`statements/write`, `statements/read` or `statements/read/mine`, or
`all`). Empty `scopes: []` is no longer enough to call the LRS HTTP API.

### 6.2.0 — LRS read indexes and Elasticsearch mappings

The LRS backends now create read indexes on first use:

- MongoDB: non-unique `statement_id` on `_source.id` and
  `statement_timestamp` on `(_source.timestamp, _id)`. The optional
  unique `_source.id` flag (`RALPH_LRS_MONGO_UNIQUE_STATEMENT_IDS`) is
  unchanged.
- ClickHouse: skip index `idx_event_id` (`bloom_filter`) on `event_id`.
  New granules use it automatically. For rows already on disk, run
  `ALTER TABLE … MATERIALIZE INDEX idx_event_id` once.
- Elasticsearch: on LRS write, Ralph creates the target index (if
  missing) or updates mappings: `timestamp` as a date and `extensions`
  as `flattened` so IRI keys cannot explode the mapping. Existing
  indexes whose `extensions` field is already an `object` keep that
  mapping; create a new index (or reindex) to apply flattened.

CLI `ralph write -b es|mongo|clickhouse` is unchanged (data backends,
not LRS).

### 6.2.0 — OIDC IdP HTTP does not block the event loop

OpenID Connect discovery, JWKS, introspection and `/userinfo` still use
the blocking `requests` library, but Ralph runs them in a worker thread
so async LRS routes stay responsive while the IdP is slow. HTTP status
mapping is unchanged (401 vs 503).

### 6.2.0 — Sentry and access logs (personal data)

Sentry no longer attaches HTTP request bodies
(`max_request_body_size=never`). Query strings and `Authorization`
headers are stripped from events. Default
`RALPH_SENTRY_LRS_TRACES_SAMPLE_RATE` and
`RALPH_SENTRY_CLI_TRACES_SAMPLE_RATE` are **0.1** (was 1.0). Set `1.0`
to keep sending every trace.

Uvicorn access logs omit the query string so `GET /xAPI/statements?agent=`
does not record `mbox` values.

The LRS HTTP API still has no statement DELETE. Operators erase stored
statements in Elasticsearch, MongoDB, ClickHouse or the filesystem
backend; see `docs/tutorials/lrs/personal-data.md`.

### 6.2.0 — Disabled auth backends are not executed

`RALPH_RUNSERVER_AUTH_BACKENDS` now controls which verifiers run, not
only which result is kept. A Bearer token on a Basic-only LRS no longer
contacts the identity provider (HTTP 401, not 503 if the IdP is down).
A Basic header on an OIDC-only LRS no longer reads `auth.json`.

### 6.2.0 — OIDC discovery, JWKS rotation, IdP errors

OIDC discovery and JWKS are cached with `RALPH_AUTH_OIDC_CACHE_TTL`
(default 60 s), not forever. An unknown JWT `kid` triggers a JWKS
refetch so key rotation does not require a restart.

When the identity provider is unreachable or returns 5xx, Ralph
responds **503** (`Identity provider unavailable`) instead of 401.
Invalid tokens remain **401**. Cached token introspection is rejected
once `exp` is in the past.

### 6.2.0 — Basic auth cache and auth.json reload

HTTP Basic no longer keeps the password in the in-memory cache key.
`auth.json` is re-read when its modification time changes: adding or
removing a user takes effect on the next request without restart and
without waiting for `RALPH_AUTH_CACHE_TTL` (default 3600 s).

### 6.2.0 — GET pagination cursor bound to LRS target

`GET /xAPI/statements` `more` links now carry a signed `pit_id` bound to
the user's store (`target`). Reusing another user's cursor, a raw
Elasticsearch point-in-time id, or a tampered token returns HTTP **400**.
In-flight `more` URLs from a previous version expire with the PIT
keep-alive (default `1m`).

Optional `RALPH_LRS_PAGINATION_KEY` shares the HMAC key across replicas.
When unset, the key is derived from `AUTH_FILE`. Set the variable for
OIDC-only deployments (no auth file) or if `auth.json` changes often.

### 6.2.0 — xAPI forwarding after successful write

POST and PUT forward to configured LRS targets only after the statement
is stored locally. HTTP 409, 500, and idempotent 204 (already stored,
equivalent) do not forward. Partial-success POST forwards only the
statements that were inserted.

### 6.2.0 — POST/PUT body and batch size limits

LRS POST and PUT now reject oversized payloads:

| Setting | Default | `0` means |
| --- | --- | --- |
| `RALPH_RUNSERVER_MAX_REQUEST_BODY_BYTES` | 16777216 (16 MiB) | unlimited |
| `RALPH_RUNSERVER_MAX_STATEMENTS_PER_POST` | 10000 | unlimited |

Oversize body → HTTP **413**. POST array longer than the statement cap →
HTTP **400**. PUT is always one statement; only the body cap applies.

The defaults cover large bulk POSTs (up to 10 000 statements). Increase
the values or set `0` for bigger lots. A reverse proxy
`client_max_body_size` can sit in front of these limits.

### 6.2.0 — concurrent PUT/POST of the same statement id

LRS POST and PUT now write with Elasticsearch `create` instead of
`index`. Two concurrent inserts of the same statement id no longer
silently overwrite each other. The loser receives HTTP 409 if the
stored statement differs, or 204 if it is equivalent. Sequential
idempotent PUTs of the same statement are unchanged (204). Elasticsearch
does not need an opt-in flag: `_id` is already unique.

### 6.2.0 — optional unique MongoDB statement ids

Default stays **off** (`RALPH_LRS_MONGO_UNIQUE_STATEMENT_IDS=false`):
same behaviour as before. Mongo `_id` still includes the timestamp, so
two statements with the same xAPI id and different timestamps can both
be stored.

To enforce uniqueness like Elasticsearch (method B):

```bash
RALPH_LRS_MONGO_UNIQUE_STATEMENT_IDS=true
```

**Empty collection or no duplicate `_source.id`:** start Ralph; the LRS
creates a unique index on `_source.id`. Concurrent PUT of a different
statement with the same id returns HTTP 409.

**Collection already contains duplicate ids:**

1. Count duplicates, for example:
   `db.<collection>.aggregate([{$group:{_id:"$_source.id",n:{$sum:1}}},{$match:{n:{$gt:1}}}])`
2. Keep **one** document per id (equivalent statements → keep one;
   different statements → operator choice, not automatic).
3. Create the unique index, or start Ralph with the flag set (index
   creation runs at startup and on first write).
4. If duplicates remain, Ralph **refuses** to start / the first write
   fails with a clear error. Do not ignore it.

`ralph write -b mongo` (CLI data backend) is unchanged and does not
read this flag.

### 6.2.0 — optional unique ClickHouse event ids

Default stays **off** (`RALPH_LRS_CLICKHOUSE_UNIQUE_EVENT_IDS=false`):
same behaviour as before. The tutorial table stays `MergeTree ORDER BY
(emission_time, event_id)`. Two rows can share the same `event_id`.
Concurrent PUT of the same id can both succeed (204+204). ClickHouse
does **not** return HTTP 409 on insert.

To collapse duplicates on GET (method B):

```bash
RALPH_LRS_CLICKHOUSE_UNIQUE_EVENT_IDS=true
```

LRS GET then uses `SELECT … FINAL`. This only collapses rows if the
table is `ReplacingMergeTree ORDER BY (event_id)`. Enabling the flag on
the default `MergeTree` table **fails** (ClickHouse 23.1 rejects
`FINAL` on `MergeTree`): Ralph refuses to start / GET raises a clear
error pointing here. Do not set the flag before the migration.

`ALTER TABLE … ENGINE` is not supported. Migrate:

1. Create a new table, for example `xapi_events_all_uniq`:

   ```sql
   CREATE TABLE xapi.xapi_events_all_uniq (
     event_id UUID NOT NULL,
     emission_time DateTime64(6) NOT NULL,
     event String NOT NULL
   )
   ENGINE ReplacingMergeTree ORDER BY (event_id)
   ```

2. Copy data:

   ```sql
   INSERT INTO xapi.xapi_events_all_uniq
   SELECT * FROM xapi.xapi_events_all
   ```

3. Swap names:

   ```sql
   EXCHANGE TABLES xapi.xapi_events_all AND xapi.xapi_events_all_uniq
   ```

4. Set the flag and restart Ralph. GET by `statementId` should return
   one statement per id (`FINAL` applies replacements at query time).

5. Drop the old table when you no longer need it.

**New install with method B:** create the `ReplacingMergeTree` table
directly (see `docs/tutorials/lrs/backends.md`); skip the copy/exchange.

Which row survives a duplicate `event_id` is ClickHouse's last-insert
wins (or a `version` column if you add one). Ralph does not pick
between conflicting statements.

`ralph write -b clickhouse` / `ralph read -b clickhouse` (CLI data
backend) do not read this flag.

### 6.1.0 — PyJWT, LRS targets, Helm probes, fs APPEND

OIDC JWT validation now uses PyJWT. Tokens must include `iss` (the
configured issuer URI, no trailing slash), `aud` (the configured audience)
and `exp`. Only RS256 and ES256 are accepted; HS256 is rejected.

LRS `target` values (auth.json / OIDC claim) must match
`^[a-z0-9_-]{1,64}$`. Uppercase letters, dots, slashes and SQL
metacharacters return HTTP 400.

The filesystem LRS backend now defaults to APPEND with an advisory lock.
Consecutive POSTs to the same target append statements instead of replacing
the file.

Helm liveness now calls `/__lbheartbeat__`. If you overrode probes in
values, keep readiness on `/__heartbeat__` and liveness on
`/__lbheartbeat__`.

### 6.0.1 — Helm env names and `limit=0`

If you enabled LRS scope restriction via Helm or `.env` using the misspelled
`RALPH_LRS_RESTRICT_BY_SCOPE` (no trailing `S`), that variable was ignored.
Rename it to `RALPH_LRS_RESTRICT_BY_SCOPES`. Defaults stay `False`.

OIDC on Helm now reads `lrs.auth.oidc.audience` and `lrs.auth.oidc.issuerURI`.
Starting the server with the OIDC backend and an empty audience or issuer
raises a configuration error.

`GET /xAPI/statements/?limit=0` returns at most
`RUNSERVER_MAX_SEARCH_HITS_COUNT` statements (xAPI server maximum).

Do not copy `src/helm/manifests/auth-demo.json` into production: create
users with `ralph auth`.

### 6.0.0 — Rename LDP `STREAM_ID` setting (issue #572)

#### Rename LDP `DEFAULT_STREAM_ID` setting (issue #572)

The `DEFAULT_STREAM_ID` setting of the LDP data backend has been renamed to
`STREAM_ID`. The old name is no longer read, so you must update your
configuration:

- environment variable: `RALPH_BACKENDS__DATA__LDP__DEFAULT_STREAM_ID` becomes
  `RALPH_BACKENDS__DATA__LDP__STREAM_ID`
- CLI option: `--ldp-default-stream-id` becomes `--ldp-stream-id`
- Python: `LDPDataBackendSettings(DEFAULT_STREAM_ID=...)` becomes
  `LDPDataBackendSettings(STREAM_ID=...)`

As before, the stream can still be selected per command with the `--target`
option, which takes precedence over this setting.

### 5.1.0 — partial success (issue #622)

#### partialSuccess (issue #622)

Optional bulk ingestion when some statements in a batch are invalid.

**This feature is disabled by default and does nothing until you turn it on.**
`POST /xAPI/statements` stays atomic (xAPI-strict) unless one of the following
applies:

| Trigger | Set by |
|---------|--------|
| `?partialSuccess=true` or `?ignoreInvalid=true` | the client, per request |
| `RALPH_LRS_PARTIAL_SUCCESS_DEFAULT=true` (default: `false`) | the server, globally |

Clients that cannot add a query parameter — the Moodle `logstore_xapi` plugin is
the typical case — are **only** covered by the server setting. Upgrading the
image without setting it changes nothing for them.

Once the server default is on, a client can still force strict behaviour per
request with `?partialSuccess=false`.

See the [partial success tutorial](https://openfun.github.io/ralph/tutorials/lrs/partial-success/).

#### Elasticsearch per-statement isolation (5.0.2-beta1)

In partial-success mode, statements that pass Pydantic validation but fail Elasticsearch
indexation are skipped individually (`_write_statements_partial`) instead of failing the
whole batch with HTTP 500.

#### Elasticsearch-compatible dict keys (5.1.0)

When `RUNSERVER_BACKEND=es` and `RALPH_LRS_ELASTICSEARCH_VALIDATE_KEYS=true` (default),
`POST /xAPI/statements` rejects statements whose JSON object keys are incompatible with
Elasticsearch **before** indexation:

- empty string key (`""`) — e.g. quiz match extension with no response key
- non-IRI key containing `.` — e.g. `nested.key` inside an extension map

**xAPI extension IRI keys** (URLs with dots) remain valid. Only local / non-IRI keys with
a dot are rejected.

Opt out: `RALPH_LRS_ELASTICSEARCH_VALIDATE_KEYS=false`.

> **Enable `RALPH_LRS_PARTIAL_SUCCESS_DEFAULT` first.** In strict mode this check
> rejects the whole batch *before* any write, so nothing is indexed. Up to
> `5.0.2-beta1`, such a batch returned HTTP 500 while the valid statements were
> still written to Elasticsearch. Deployments relying on that partial write will
> lose those statements unless partial-success mode is turned on beforehand.

### 4.x to 5.y

#### Upgrade learning events models

xAPI learning statements validator and converter are built with Pydantic. Ralph 5.x
is compatible with Pydantic 2.x. Please refer to [Pydantic migration
guide](https://docs.pydantic.dev/dev/migration/) if you are using Ralph `models`
feature.

> Most of fields in Pydantic models that are optional are set with `None` as
  default value in Ralph 5.y. If you serialize some Pydantic models from ralph
  and want to keep the same content in your serialization, please set
  `exclude_none` to `True` in the serialization method `model_dump`.

### 3.x to 4.y

#### Upgrade user credentials
To conform to xAPI specifications, we need to represent users as xAPI Agents. You must therefore delete and re-create the credentials file using the updated cli, OR you can modify it directly to add the `agents` field. The credentials file is located in `{ RALPH_APP_DIR }/{ RALPH_AUTH_FILE }` (defaults to `.ralph/auth.json`). Each user profile must follow the following pattern (see [this post](https://xapi.com/blog/deep-dive-actor-agent/) for examples of valid agent objects) :

```
{
  "username": "USERNAME_UNCHANGED",
  "hash": "PASSWORD_HASH_UNCHANGED",
  "scopes": [ LIST_OF_SCOPES_UNCHANGED ],
  "agent": { A_VALID_AGENT_OBJECT }
}
```
Agent can take one of the following forms, as specified by the [xAPI specification](https://github.com/adlnet/xAPI-Spec/blob/master/xAPI-Data.md#2423-inverse-functional-identifier):
- mbox:
```
"agent": {
      "mbox": "mailto:john.doe@example.com"
}
```
- mbox_sha1sum:
```
"agent": {
        "mbox_sha1sum": "ebd31e95054c018b10727ccffd2ef2ec3a016ee9",
}
```
- openid:
```
"agent": {
      "openid": "http://foo.openid.example.org/"
}
```
- account:
```
"agent": {
      "account": {
        "name": "simonsAccountName",
        "homePage": "http://www.exampleHomePage.com"
}
```

For example here is a valid `auth.json` file:

```
[
  {
    "username": "john.doe@example.com",
    "hash": "$2b$12$yBXrzIuRIk6yaft5KUgVFOIPv0PskCCh9PXmF2t7pno.qUZ5LK0D2",
    "scopes": ["example_scope"],
    "agent": {
      "mbox": "mailto:john.doe@example.com"
    }
  },
  {
    "username": "simon.says@example.com",
    "hash": "$2b$12$yBXrzIuRIk6yaft5KUgVFOIPv0PskCCh9PXmF2t7pno.qUZ5LK0D2",
    "scopes": ["second_scope", "third_scope"],
    "agent": {
      "account": {
        "name": "simonsAccountName",
        "homePage": "http://www.exampleHomePage.com"
      }
    }
  }
]
```

#### Upgrade Ralph CLI usage

If you are using Ralph's CLI, the following changes may affect you:

- The `ralph fetch` command changed to `ralph read`
  - The `-b ws` backend option changed to `-b async_ws`
    - The corresponding `--ws-uri` option changed to `--async-ws-uri`
  - The `-c --chunk-size` option changed to `-s --chunk-size`
  - The `DEFAULT_BACKEND_CHUNK_SIZE` environment variable configuration is removed in
    favor of allowing each backend to define their own defaults:

    | Backend           | Environment variable for default (read) chunk size    |
    |-------------------|-------------------------------------------------------|
    | async_es/es       | RALPH_BACKENDS__DATA__ES__READ_CHUNK_SIZE=500         |
    | async_lrs/lrs     | RALPH_BACKENDS__DATA__LRS__READ_CHUNK_SIZE=500        |
    | async_mongo/mongo | RALPH_BACKENDS__DATA__MONGO__READ_CHUNK_SIZE=500      |
    | clickhouse        | RALPH_BACKENDS__DATA__CLICKHOUSE__READ_CHUNK_SIZE=500 |
    | fs                | RALPH_BACKENDS__DATA__FS__READ_CHUNK_SIZE=4096        |
    | ldp               | RALPH_BACKENDS__DATA__LDP__READ_CHUNK_SIZE=4096       |
    | s3                | RALPH_BACKENDS__DATA__S3__READ_CHUNK_SIZE=4096        |
    | swift             | RALPH_BACKENDS__DATA__SWIFT__READ_CHUNK_SIZE=4096     |

- The `ralph push` command changed to `ralph write`
  - The `-c --chunk-size` option changed to `-s --chunk-size`
  - The `DEFAULT_BACKEND_CHUNK_SIZE` environment variable configuration is removed in
    favor of allowing each backend to define their own defaults:

    | Backend           | Environment variable for default (write) chunk size    |
    |-------------------|--------------------------------------------------------|
    | async_es/es       | RALPH_BACKENDS__DATA__ES__WRITE_CHUNK_SIZE=500         |
    | async_lrs/lrs     | RALPH_BACKENDS__DATA__LRS__WRITE_CHUNK_SIZE=500        |
    | async_mongo/mongo | RALPH_BACKENDS__DATA__MONGO__WRITE_CHUNK_SIZE=500      |
    | clickhouse        | RALPH_BACKENDS__DATA__CLICKHOUSE__WRITE_CHUNK_SIZE=500 |
    | fs                | RALPH_BACKENDS__DATA__FS__WRITE_CHUNK_SIZE=4096        |
    | ldp               | RALPH_BACKENDS__DATA__LDP__WRITE_CHUNK_SIZE=4096       |
    | s3                | RALPH_BACKENDS__DATA__S3__WRITE_CHUNK_SIZE=4096        |
    | swift             | RALPH_BACKENDS__DATA__SWIFT__WRITE_CHUNK_SIZE=4096     |

- Environment variables used to configure backend options for CLI usage
  (read/write/list commands) changed their prefix:
  `RALPH_BACKENDS__{{DATABASE or HTTP or STORAGE or STREAM}}__{{BACKEND}}__{{OPTION}}`
  changed to
  `RALPH_BACKENDS__DATA__{{BACKEND}}__{{OPTION}}`
- Environment variables used to configure backend options for LRS usage
  (runserver command) changed their prefix:
  `RALPH_BACKENDS__{{DATABASE}}__{{BACKEND}}__{{OPTION}}`
  changed to
  `RALPH_BACKENDS__LRS__{{BACKEND}}__{{OPTION}}`

#### Upgrade history syntax

CLI syntax has been changed from `fetch` & `push` to `read` & `write` affecting the command history. You must replace the command history after updating:
- locate your history file path, which is in `{ RALPH_APP_DIR }/history.json` (defaults to `.ralph/history.json`)
- run the commands below to update history

```bash
sed -i 's/"fetch"/"read"/g' { my_history_file_path }
sed -i 's/"push"/"write"/g' { my_history_file_path }
```

#### Upgrade Ralph library usage (backends)

If you use Ralph's backends in your application, the following changes might affect you:

Backends from `ralph.backends.database`, `ralph.backends.http`, `ralph.backends.stream`,
and `ralph.backends.storage` packages have moved to a single `ralph.backends.data`
package.

| Ralph v3 (database/http/storage/stream) backends        | Ralph v4 data backends                                 |
|---------------------------------------------------------|--------------------------------------------------------|
| `ralph.backends.database.clickhouse.ClickHouseDatabase` | `ralph.backends.data.clickhouse.ClickHouseDataBackend` |
| `ralph.backends.database.es.ESDatabase`                 | `ralph.backends.data.es.ESDataBackend`                 |
| `ralph.backends.database.mongo.MongoDatabase`           | `ralph.backends.data.mongo.MongoDataBackend`           |
| `ralph.backends.http.async_lrs.AsyncLRSHTTP`            | `ralph.backends.data.async_lrs.AsyncLRSDataBackend`    |
| `ralph.backends.http.lrs.LRSHTTP`                       | `ralph.backends.data.lrs.LRSDataBackend`               |
| `ralph.backends.storage.fs.FSStorage`                   | `ralph.backends.data.fs.FSDataBackend`                 |
| `ralph.backends.storage.ldp.LDPStorage`                 | `ralph.backends.data.ldp.LDPDataBackend`               |
| `ralph.backends.storage.s3.S3Storage`                   | `ralph.backends.data.s3.S3DataBackend`                 |
| `ralph.backends.storage.swift.SwiftStorage`             | `ralph.backends.data.swift.SwiftDataBackend`           |
| `ralph.backends.stream.ws.WSStream`                     | `ralph.backends.data.async_ws.AsyncWSDataBackend`      |

LRS-specific `query_statements` and `query_statements_by_ids` database backend methods
have moved to a dedicated `ralph.backends.lrs.BaseLRSBackend` interface that extends the
data backend interface with these two methods.

The `query_statements_by_ids` method return type changed to `Iterator[dict]`.

| Ralph v3 database backends for lrs usage                | Ralph v4 LRS data backends                             |
|---------------------------------------------------------|--------------------------------------------------------|
| `ralph.backends.database.clickhouse.ClickHouseDatabase` | `ralph.backends.lrs.clickhouse.ClickHouseLRSBackend`   |
| `ralph.backends.database.es.ESDatabase`                 | `ralph.backends.lrs.es.ESLRSBackend`                   |
| `ralph.backends.database.mongo.MongoDatabase`           | `ralph.backends.lrs.mongo.MongoLRSBackend`             |

**Backend interface differences**

- Data backends are read-only by default
- Data backends that support write operations inherit from the
  `ralph.backends.data.base.Writable` interface
- Data backends that support list operations inherit from the
  `ralph.backends.data.base.Listable` interface
- Data backends that support LRS operations
  (`query_statements`/`query_statements_by_ids`) inherit from the
  `ralph.backends.lrs.BaseLRSBackend` interface
- `__init__(self, **kwargs)` changed to `__init__(self, settings: DataBackendSettings)`
  where each DataBackend defines it's own Settings object
  For example the `FSDataBackend` uses `FSDataBackendSettings`
- `stream` and `get` methods changed to `read`
- `put` methods changed to `write`

**Backend usage migration example**

Ralph v3 using `ESDatabase`:

```python
from ralph.conf import ESClientOptions
from ralph.backends.database.es import ESDatabase, ESQuery

# Instantiate the backend.
backend = ESDatabase(
  hosts="localhost",
  index="statements"
  client_options=ESClientOptions(verify_certs=False)
)
# Read records from backend.
query = ESQuery(query={"query": {"term": {"modulo": 0}}})
es_statements = list(backend.get(query))

# Write records to backend.
backend.put([{"id": 1}])
```

Ralph v4 using `ESDataBackend`:

```python
from ralph.backends.data.es import (
  ESClientOptions,
  ESDataBackend,
  ESDataBackendSettings,
  ESQuery,
)

# Instantiate the backend.
settings = ESDataBackendSettings(
  HOSTS="localhost",
  INDEX="statements",
  CLIENT_OPTIONS=ESClientOptions(verify_certs=False)
)
backend = ESDataBackend(settings)

# Read records from backend.
query = ESQuery(query={"term": {"modulo": 0}})
es_statements = list(backend.read(query))

# Write records to backend.
backend.write([{"id": 1}])
```

#### Upgrade ClickHouse schema

If you are using the ClickHouse backend, schema changes have been made
to drop the existing JSON column in favor of the String version of the
same data. See [this issue](https://github.com/openfun/ralph/issues/482)
for details.

Ralph does not manage the ClickHouse schema, so if you have existing
data you will need to manually alter it as an admin user. Note: this
will rewrite the statements table, which may take a long time if you
have many rows. The command to run is:

```sql
-- If RALPH_BACKENDS__DATA__CLICKHOUSE__DATABASE is 'xapi'
-- and RALPH_BACKENDS__DATA__CLICKHOUSE__EVENT_TABLE_NAME is 'test'

ALTER TABLE xapi.test DROP COLUMN event, RENAME COLUMN event_str to event;
```
