# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- LRS: send `X-Experience-API-Version: 1.0.3` on `/xAPI` responses.
  A missing request header stays allowed; an unknown present value is
  400. GET `voidedStatementId`, `attachments=true`, and `format` other
  than `exact` return 501 instead of a silent unfiltered list
- CI: Trivy scan of the production Docker image (HIGH/CRITICAL,
  ignore-unfixed, non-blocking; same contract as `pip-audit`)
- Helm: opt-in `hardening.enabled` (non-root, drop ALL, read-only root
  with `emptyDir`, resources, `--forwarded-allow-ips`). Default `false`
  keeps the previous pod spec. PDB only if replicas ≥ 2. NetworkPolicy
  off by default. See `src/helm/README.md`.

### Changed

- Pin `cryptography` `43.0.1` → `49.0.0` in extras `dev` (OpenSSL in
  wheels; GHSA-79v4-65xg-pq4g, GHSA-537c-gmf6-5ccf)
- Pin `cryptography` `49.0.0` → `50.0.0` in extras `dev`
  (CVE-2026-69247 PKCS#7)
- Pin `cryptography` `>=50.0.0,<52` in extras `lrs` so Docker
  `pip install .[full]` cannot float below the SECURITY floor already
  pinned in extras `dev`
- Docker: upgrade `setuptools` and `wheel` on the base image; uninstall
  them from the production target (CVE-2024-6345, CVE-2025-47273,
  CVE-2026-24049). The development target still uses them for
  `pip install -e`
- Upgrade `fastapi` `0.114.2` → `0.128.8` (last release that still
  supports Python 3.9) and pin `starlette>=0.40.0,<1.0.0`
  (CVE-2024-47874). GET `?agent=` is still a JSON-encoded xAPI Agent
  string (FastAPI 0.128 no longer accepts `Json[Model]` query params).
  CVE-2026-48818 and CVE-2026-54283 need Starlette `>=1.3.1` (Python
  `>=3.10`); they stay until Python 3.9 is dropped
- Docker: pin `python:3.12.16-slim` by digest; `curl`, `wget` and `jq`
  stay on the `development` target only. Production health checks use
  Python's stdlib (CircleCI Helm, Swarm). Elasticsearch/ClickHouse
  Compose healthchecks are unchanged (those tools live in the DB
  images)

## [6.2.1] - 2026-12-22

### Changed

- Compose, Makefile, LRS backend tutorial examples, Helm
  `data-lake.yml`, and CircleCI `test` (Python 3.9–3.12) use
  Elasticsearch `8.19.26`, MongoDB `8.0.38`, and ClickHouse
  `26.8.57.3-alpine`. CircleCI no longer runs `elasticsearch:8.8.1`,
  `mongo:5.0.9`, or ClickHouse `23.1`. Additive jobs `test-es-8.19`,
  `test-mongo-8`, and `test-ch-26.8` merge into the baseline.
  `test-es-9.5`, `test-mongo-6`, and `test-mongo-7` stay additive.
  Elasticsearch 9 is not the Compose default. See `UPGRADE.md`.

## [6.2.0] - 2026-12-21

### Added

- CI: run pytest on Python 3.12 against Elasticsearch `8.19.26`
  (baseline `test` jobs stay on `elasticsearch:8.8.1`; Compose and
  Helm defaults are unchanged)
- CI: run pytest on Python 3.12 against MongoDB `6.0.28`, `7.0.48`
  and `8.0.38` (baseline `test` jobs stay on `mongo:5.0.9`; Compose
  and Helm defaults are unchanged)
- CI: run pytest on Python 3.12 against ClickHouse `26.8.57.3-alpine`
  (baseline `test` jobs stay on `23.1.1.3077-alpine`; Compose and
  Helm defaults are unchanged)
- CI: run pytest on Python 3.12 against Elasticsearch `9.5.7`
  (baseline `test` jobs stay on `elasticsearch:8.8.1`; Compose and
  Helm defaults are unchanged; Python client pin stays
  `elasticsearch[async]>=8.0.0,<9.0.0`)
- API: optional unique MongoDB `_source.id` via
  `RALPH_LRS_MONGO_UNIQUE_STATEMENT_IDS` (default `false`). When true,
  concurrent PUTs of the same id return 409 if the stored statement
  differs; duplicate ids already in the collection block index creation
  (see `UPGRADE.md`)
- API: optional ClickHouse unique `event_id` via
  `RALPH_LRS_CLICKHOUSE_UNIQUE_EVENT_IDS` (default `false`). When true,
  LRS GET uses `SELECT … FINAL`; use a `ReplacingMergeTree` table
  (`ORDER BY event_id`). Concurrent PUT is not 409 — see `UPGRADE.md`
- Docs: LRS personal-data page (telemetry redaction and stored-statement
  erasure; the HTTP API still has no DELETE)
- Docs: GitHub-visible OpenAPI link on the LRS HTTP server page (MkDocs
  still renders the OAD widget on the published site)
- LRS: create Mongo read indexes (`statement_id`, `statement_timestamp`),
  a ClickHouse skip index on `event_id`, and Elasticsearch mappings
  that store xAPI `extensions` as `flattened`

### Changed

- API: `RALPH_LRS_RESTRICT_BY_AUTHORITY` and
  `RALPH_LRS_RESTRICT_BY_SCOPES` default to `true` (Helm
  `restrictByAuthority` / `restrictByScope` too). Set both to `false` to
  keep an open LRS. See `UPGRADE.md`
- API: cap POST/PUT statement bodies at 16 MiB and POST batches at 10 000
  statements (`RALPH_RUNSERVER_MAX_REQUEST_BODY_BYTES`,
  `RALPH_RUNSERVER_MAX_STATEMENTS_PER_POST`; `0` disables a limit).
  Oversized body → 413; oversized batch → 400. See `UPGRADE.md`
- Sentry: default ``RALPH_SENTRY_LRS_TRACES_SAMPLE_RATE`` and
  ``RALPH_SENTRY_CLI_TRACES_SAMPLE_RATE`` are ``0.1`` (was ``1.0``)

### Fixed

- API: POST/PUT statements use Elasticsearch `create` (not `index`) so
  two concurrent writes of the same id cannot silently overwrite; the
  loser gets 409 if the stored statement differs, 204 if it is
  equivalent
- API: forward xAPI statements only after a successful local write; 409,
  500 and idempotent 204 do not forward
- API: bind GET ``more`` ``pit_id`` to the authenticated user's LRS
  target so another tenant cannot reuse an Elasticsearch point in time
- Auth: reload Basic ``auth.json`` when its mtime changes; TTLCache
  keys HMAC the password instead of storing it in plaintext
- Auth: OIDC discovery and JWKS use ``RALPH_AUTH_OIDC_CACHE_TTL`` and
  refetch JWKS on an unknown ``kid``; an unreachable IdP returns 503;
  cached introspection respects token ``exp``
- CI: set ``GLIBC_TUNABLES=glibc.pthread.rseq=1`` on the MongoDB service
  so ``test-mongo-8`` can start on CircleCI Docker hosts (kernel
  6.19–7.0.13, SERVER-121912)
- Auth: skip disabled Basic and OIDC backends so a Bearer token does not
  contact the IdP when only Basic is enabled
- Sentry: never send HTTP request bodies; strip query strings and
  ``Authorization`` from events
- Logs: uvicorn access lines drop the query string (no ``agent=`` / ``mbox``)
- Auth: run OIDC IdP HTTP in a worker thread so async LRS routes are not
  blocked by blocking ``requests``
- Backends: LRS GET no longer table-scans Mongo ``_source.id`` /
  timestamp; ClickHouse GET by id uses a bloom-filter skip index;
  Elasticsearch maps ``extensions`` as flattened so IRI keys cannot
  explode the mapping

## [6.1.0] - 2026-12-08

### Changed

- Auth: replace `python-jose` with `PyJWT[crypto]`; verify JWT `iss` /
  `aud` / `exp` and accept only RS256/ES256
- CI: install `twine>=6.1` in the package job and run `twine check`;
  add a non-blocking `pip-audit` job
- Helm: liveness probe hits `/__lbheartbeat__`, readiness `/__heartbeat__`
- LRS filesystem backend: default write mode is `APPEND` with an advisory
  lock
- Elasticsearch: close points in time after the last search page; look up
  statements by id with `mget` (no PIT leak on POST/PUT dedup)

### Fixed

- OIDC: build `openIdConnectUrl` as a single issuer + discovery path
- Elasticsearch key validation also runs when `RUNSERVER_BACKEND=async_es`
- API: parse GET query parameters with `model_validate` so
  `ascending=false` / `related_agents=false` are booleans
- API: reject LRS targets that are not `^[a-z0-9_-]{1,64}$` (ClickHouse /
  Elasticsearch identifier injection)

## [6.0.1] - 2026-12-08

### Fixed

- Helm: emit `RALPH_LRS_RESTRICT_BY_SCOPES` (the ConfigMap dropped the
  trailing `S`, so Helm never enabled scope restriction) and read OIDC
  audience/issuer from `lrs.auth.oidc.*`
- API: `GET /xAPI/statements/?limit=0` now returns at most
  `RUNSERVER_MAX_SEARCH_HITS_COUNT` results (xAPI server maximum).
  MongoDB and ClickHouse treated `0` as unlimited
- Forwarding: do not log basic-auth passwords; store them as secrets
- Helm: stop shipping a public `admin` / `password` demo user; generate
  credentials with `ralph auth`
- CI: build packages with `python -m build`, skip `check-changelog` on
  tags, and set the test job `no_output_timeout` to 20 minutes

## [6.0.0] - 2026-12-07

### Added

- Docs: supported data sources matrix (LRS database versions tested in
  CI) and additive upgrade policy
- Local LRS no-regression targets (`make test-lrs-baseline`,
  `test-lrs-es`, `test-lrs-mongo`, `test-lrs-clickhouse`) with
  overridable Compose database images
- Docs: record local no-regression of Elasticsearch `8.19.26`
  (CI / Compose default remains `8.8.1`)
- Docs: record local no-regression of MongoDB `6.0.28`
  (`mongo:6.0`; CI / Compose default remains `5.0.9`)
- Docs: record local no-regression of MongoDB `7.0.48`
  (`mongo:7.0`; CI / Compose default remains `5.0.9`)
- Docs: record local no-regression of MongoDB `8.0.38`
  (`mongo:8.0`; CI / Compose default remains `5.0.9`)
- Docs: record local no-regression of ClickHouse `26.8.57.3-alpine`
  (CI / Compose default remains `23.1.1.3077-alpine`;
  `clickhouse-connect<0.8` unchanged)
- Docs: record local no-regression of Elasticsearch `9.5.7`
  (CI / Compose default remains `8.8.1`; Python client pin stays
  `elasticsearch[async]>=8.0.0,<9.0.0`)

### Changed

- Tests: ClickHouse fixtures create the named test database before
  `get_client` (ClickHouse 26.8 rejects a missing database); the
  `close` test expects `OK` because the HTTP client is not stateful
- Tests: wipe the Compose DB volume before swapping a major
  server image (`make test-lrs-*`)
- Docs: align the LRS Elasticsearch Compose example with CI
  (`elasticsearch:8.8.1`, was `8.1.0`)
- Docs: point the ESUP Rocket.Chat badge to
  `https://chat.esup-portail.org/channel/ralph-tdbp` (invite link expired)
- Backends: rename LDP data backend `DEFAULT_STREAM_ID` setting to `STREAM_ID`
  (`--ldp-stream-id` CLI option) (BC)

## [5.1.0] - 2026-10-12

### Added

- API: optional `partialSuccess` / `ignoreInvalid` query flag on
  `POST /xAPI/statements` for bulk backfill. Valid statements are indexed
  and invalid ones are reported per index (issue #622).
- API: `RALPH_LRS_PARTIAL_SUCCESS_DEFAULT` enables partial-success
  ingestion for clients that do not send the query flag (opt out with
  `?partialSuccess=false`).
- API: reject statements containing Elasticsearch-incompatible dict keys
  (empty key or non-IRI key containing `.`) when `RUNSERVER_BACKEND=es`
  and `RALPH_LRS_ELASTICSEARCH_VALIDATE_KEYS=true` (default). xAPI
  extension IRI keys remain valid.
- API: support for CORS request
- Improve validation error reporting for empty or invalid values
  in xAPI statements
- API: allow users with new `authority/write` scope to override authority
       when PUTting or POSTing statements
- API: implement GET '/statements' 'related_agents' query parameter
- Backends: (internal) add support for multiple authority queries

### Removed

- Drop support for Python 3.8

### Fixed

- Fix type of `statement.result.score.scaled` from `int` to `Decimal`
- Fix optional `member` field in Identified Groups not actually being optional
- Fix misregistered `TypeError` in Pydantic models validation
- Fix `check-changelog` CI job by replacing the removed `git whatchanged`
  command with `git log --name-only`
- Make MongoDB delete-failure tests tolerant to pymongo error message changes
- Replace the `check-changelog` tag filter lookahead regex, no longer
  supported by CircleCI, with an `ignore` filter to fix all CI pipelines
- Pin Arnold to `6.23.0` (was `master`) to fix the CircleCI `tray` job broken
  by the ansible-core `2.14.18` vault handling change
- Pin the ECK operator and poll the Elasticsearch resource status in the
  `test-helm` CI job to fix flaky "no matching resources"/"status not found"
- Drop the stale `add_ssh_keys` entry from the `deploy-docs` CI job so it
  pushes to `gh-pages` with the read-write checkout key
- Bump the Elasticsearch test service to `8.8.1` so its bundled JDK can read
  cgroup v2 hosts, fixing the `test-python` CI jobs
- Fix XAPI definitions extensions not accepting empty strings as values.
- Keep CORS disabled by default in `.env.dist` so a bootstrapped `.env` no
  longer breaks the `RUNSERVER_CORS_ALLOW_ORIGINS` settings unit tests
- Fix Ralph returning 500 errors on query parameter validation errors
- Fix type of OIDC ID tokens
- Fix error with OIDC scopes unrelated to Ralph
- Fix oidc test `test_api_auth_oidc_get_whoami_invalid_backend`
  being misconfigured

### Changed

- API: partial-success mode skips Elasticsearch indexation failures per
  statement instead of failing the whole batch with HTTP 500.
- Refactor statements' ExtensionMap
- OIDC: cache IdP responses for 60 seconds
- OIDC: Add query to `/userinfo` endpoint when receiving a
  token to support more OIDC IdPs
- OIDC: Add token introspection to support querying from OIDC clients
  (Client Credentials flow)

## [5.0.1] - 2024-07-11

### Changed

- Force Elasticsearch REFRESH_AFTER_WRITE setting to be a string

### Fixed

- Fix LaxStatement validation to prevent statements IDs modification

## [5.0.0] - 2024-05-02

### Added

- Models: Add Webinar xAPI activity type

### Changed

- Upgrade `pydantic` to `2.7.0`
- Migrate model tests from hypothesis strategies to polyfactory
- Replace soon-to-be deprecated `parse_obj_as` with `TypeAdapter`

## [4.2.0] - 2024-04-08

### Added

- Models: Add Edx teams-related events support
- Models: Add Edx notes events support
- Models: Add Edx certificate events support
- Models: Add Edx bookmark (renamed Course Resource) events support
- Models: Add Edx poll and survey events support
- Models: Add Edx Course Content Completion events support
- Models: Add Edx drag and drop events support
- Models: Add Edx cohort events support
- Models: Add Edx content library interaction events support
- Backends: Add `ralph.backends.data` and `ralph.backends.lrs` entry points
  to discover backends from plugins.

### Changed

- Backends: the first argument of the `get_backends` method now requires a list
  of `EntryPoints`, each pointing to a backend class, instead of a tuple of
  packages containing backends.
- API: The `RUNSERVER_BACKEND` configuration value is no longer validated to
  point to an existing backend.

### Fixed

- LRS: Fix querying on `activity` when LRS contains statements with an object
  lacking a `objectType` attribute

## [4.1.0] - 2024-02-12

### Added

- Add LRS multitenancy support for user-specific target storage

### Changed

- `query_statements` and `query_statements_by_ids` methods can now take an
optional user-specific target

### Fixed

- Backends: switch LRSStatementsQuery since/until field types to iso 8601 string

### Removed

- Removed `event_table_name` attribute of the ClickHouse data backend

## [4.0.0] - 2024-01-23

### Added

- Backends: Add `Writable` and `Listable` interfaces to distinguish supported
  functionalities among `data` backends
- Backends: Add `max_statements` option to data backends `read` method
- Backends: Add `prefetch` option to async data backends `read` method
- Backends: Add `concurrency` option to async data backends `write` method
- Backends: Add `get_backends` function to automatically discover backends
  for CLI and LRS usage
- Backends: Add client options for WSDataBackend
- Backends: Add `READ_CHUNK_SIZE` and `WRITE_CHUNK_SIZE` data backend settings
- Models: Implement Pydantic model for LRS Statements resource query parameters
- Models: Implement xAPI LMS Profile statements validation
- Models: Add `EdX` to `xAPI` converters for enrollment events
- Project: Add aliases for `ralph-malph` extra dependencies: `backends` and
  `full`

### Changed

- Arnold: Add variable to override PVC name in arnold deployment
- API: `GET /statements` now has "mine" option which matches statements that
  have an authority field matching that of the user
- API: Invalid parameters now return 400 status code
- API: Forwarding PUT now uses PUT (instead of POST)
- API: Incoming statements are enriched with `id`, `timestamp`, `stored`
  and `authority`
- API: Add `RALPH_LRS_RESTRICT_BY_AUTHORITY` option making `?mine=True`
  implicit
- API: Add `RALPH_LRS_RESTRICT_BY_SCOPE` option enabling endpoint access
  control by user scopes
- API: Enhance 'limit' query parameter's validation
- API: Variable `RUNSERVER_AUTH_BACKEND` becomes `RUNSERVER_AUTH_BACKENDS`, and
  multiple authentication methods are supported simultaneously
- Backends: Refactor LRS Statements resource query parameters defined for
  `ralph` API
- Backends: Refactor `database`, `storage`, `http` and `stream` backends under
  the unified `data` backend interface [BC]
- Backends: Refactor LRS `query_statements` and `query_statements_by_ids`
  backends methods under the unified `lrs` backend interface [BC]
- Backends: Update `statementId` and `voidedStatementId` to snake_case,
  with camelCase alias, in `LRSStatementsQuery`
- Backends: Replace reference to a JSON column in ClickHouse with
  function calls on the String column [BC]
- CLI: User credentials must now include an "agent" field which can be created
  using the cli
- CLI: Change `push` to `write` and `fetch` to `read` [BC]
- CLI: Change `-c --chunk-size` option to `-s --chunk-size` [BC]
- CLI: Change websocket backend name `-b ws` to `-b async_ws` along with it's
  uri option `--ws-uri` to `--async-ws-uri` [BC]
- CLI: List cli usage strings in alphabetical order
- CLI: Change backend configuration environment variable prefixes from
  `RALPH_BACKENDS__{{DATABASE|HTTP|STORAGE|STREAM}}__{{BACKEND}}__{{OPTION}}`
  to `RALPH_BACKENDS__DATA__{{BACKEND}}__{{OPTION}}`
- Models: The xAPI `context.contextActivities.category` field is now mandatory
  in the video and virtual classroom profiles. [BC]
- Upgrade base python version to 3.12 for the development stack and Docker
  image
- Upgrade `bcrypt` to `4.1.2`
- Upgrade `cachetools` to `5.3.2`
- Upgrade `fastapi` to `0.108.0`
- Upgrade `sentry_sdk` to `1.39.1`
- Upgrade `uvicorn` to `0.25.0`

### Fixed

- API: Fix a typo ('attachements' -> 'attachments') to ensure compliance with
  the LRS specification and prevent potential silent bugs

### Removed

- Project: Drop support for Python 3.7
- Models: Remove `school`, `course`, `module` context extensions in Edx to xAPI
  base converter
- Models: Remove `name` field in `VideoActivity` xAPI model mistakenly used in
  `video` profile
- CLI: Remove `DEFAULT_BACKEND_CHUNK_SIZE` environment variable configuration

## [3.9.0] - 2023-07-21

### Changed

- Upgrade `fastapi` to `0.100.0`
- Upgrade `sentry_sdk` to `1.28.1`
- Upgrade `uvicorn` to `0.23.0`
- Enforce valid IRI for `activity` parameter in `GET /statements`
- Change how duplicate xAPI statements are handled for `clickhouse` backend

## [3.8.0] - 2023-06-21

### Added

- Implement edX open response assessment events pydantic models
- Implement edx peer instruction events pydantic models
- Implement xAPI VideoDownloaded pydantic model
  (using xAPI TinCan `downloaded` verb)

### Changed

- Allow to use a query for HTTP backends in the CLI

## [3.7.0] - 2023-06-13

### Added

- Implement asynchronous `async_lrs` backend
- Implement synchronous `lrs` backend
- Implement xAPI virtual classroom pydantic models
- Allow to insert custom endpoint url for S3 service
- Cache the HTTP Basic auth credentials to improve API response time
- Support OpenID Connect authentication method

### Changed

- Clean xAPI pydantic models naming convention
- Upgrade `fastapi` to `0.97.0`
- Upgrade `sentry_sdk` to `1.25.1`
- Set Clickhouse `client_options` to a dedicated pydantic model
- Upgrade `httpx` to `0.24.1`
- Force a valid (JSON-formatted) IFI to be passed for the `/statements`
GET query `agent` filtering
- Upgrade `cachetools` to `5.3.1`

### Removed

- `verb`.`display` field no longer mandatory in xAPI models and for converter

## [3.6.0] - 2023-05-17

### Added

- Allow to ignore health check routes for Sentry transactions

### Changed

- Upgrade `sentry_sdk` to `1.22.2`
- Upgrade `uvicorn` to `0.22.0`
- LRS `/statements` `GET` method returns a code 400 with certain parameters
as per the xAPI specification
- Use batch/v1 api in cronjob_pipeline manifest
- Use autoscaling/v2 in HorizontalPodAutoscaler manifest

### Fixed

- Fix the `more` IRL building in LRS `/statements` GET requests

## [3.5.1] - 2023-04-18

### Changed

- Upgrade `httpx` to `0.24.0`
- Upgrade `fastapi` to `0.95.1`
- Upgrade `sentry_sdk` to `1.19.1`
- Upgrade `uvicorn` to `0.21.1`

### Fixed

- An issue with starting Ralph in pre-built Docker containers
- Fix double quoting in ClickHouse backend server parameters
- An issue Ralph starting when ClickHouse is down

## [3.5.0] - 2023-03-08

### Added

- Implement PUT verb on statements endpoint
- Add ClickHouse database backend support

### Changed

- Make trailing slashes optional on statements endpoint
- Upgrade `sentry_sdk` to `1.16.0`

## [3.4.0] - 2023-03-01

### Changed

- Upgrade `fastapi` to `0.92.0`
- Upgrade `sentry_sdk` to `1.15.0`

### Fixed

- Restore sentry integration in the LRS server

## [3.3.0] - 2023-02-03

### Added

- Restore python 3.7+ support for library usage (models)

### Changed

- Allow xAPI extra fields in `extensions` fields

## [3.2.1] - 2023-02-01

### Changed

- Relax required Python version to `3.7`+

## [3.2.0] - 2023-01-25

### Added

- Add a new `auth` subcommand to generate required credentials file for the LRS
- Implement support for AWS S3 storage backend
- Add CLI `--version` option

### Changed

- Upgrade `fastapi` to `0.89.1`
- Upgrade `httpx` to `0.23.3`
- Upgrade `sentry_sdk` to `1.14.0`
- Upgrade `uvicorn` to `0.20.0`
- Tray: add the `ca_certs` path for the ES backend client option (LRS)
- Improve Sentry integration for the LRS
- Update handbook link to `https://handbook.openfun.fr`
- Upgrade base python version to 3.11 for the development stack and Docker
  image

### Fixed

- Restore ES and Mongo backends ability to use client options


## [3.1.0] - 2022-11-17

### Added

- EdX to xAPI converters for video events

### Changed

- Improve Ralph's library integration by unpinning dependencies (and prefer
  ranges)
- Upgrade `fastapi` to `0.87.0`

### Removed

- ModelRules constraint

## [3.0.0] - 2022-10-19

### Added

- Implement edX video browser events pydantic models
- Create a `post` endpoint for statements implementing the LRS spec
- Implement support for the MongoDB database backend
- Implement support for custom queries when using database backends `get`
  method (used in the `fetch` command)
- Add dotenv configuration file support and `python-dotenv` dependency
- Add `host` and `port` options for the `runserver` cli command
- Add support for database selection when running the Ralph LRS server
- Implement support for xAPI statement forwarding
- Add database backends `status` checking
- Add `health` LRS router
- Tray: add LRS server support

### Changed

- Migrate to `python-legacy` handler for `mkdocstrings` package
- Upgrade `click` to `8.1.3`
- Upgrade `elasticsearch` to `8.3.3`
- Upgrade `fastapi` to `0.79.1`
- Upgrade `ovh` to `1.0.0`
- Upgrade `pydantic` to `1.9.2`
- Upgrade `pymongo` to `4.2.0`
- Upgrade `python-keystoneclient` to `5.0.0`
- Upgrade `python-swiftclient` to `4.0.1`
- Upgrade `requests` to `2.28.1`
- Upgrade `sentry_sdk` to `1.9.5`
- Upgrade `uvicorn` to `0.18.2`
- Upgrade `websockets` to `10.3`
- Make backends yield results instead of writing to standard streams (BC)
- Use pydantic settings management instead of global variables in defaults.py
- Rename backend and parser parameter environment variables (BC)
- Make project dependencies management more modular for library usage

### Removed

- Remove YAML configuration file support and `pyyaml` dependency (BC)

### Fixed

- Tray: do not create a cronjobs list when no cronjob has been defined
- Restore history mixin logger

## [2.1.0] - 2022-04-13

### Added

- Implement edX problem interaction events pydantic models
- Implement edX textbook interaction events pydantic models
- `ws` websocket stream backend (compatible with the `fetch` command)
- bundle `jq`, `curl` and `wget` in the `fundocker/ralph` Docker image
- Tray: enable ralph app deployment command configuration
- Add a `runserver` command with basic auth and a `Whoami` route
- Create a `get` endpoint for statements implementing the LRS spec
- Add optional fields to BaseXapiModel

### Changed

- Upgrade `uvicorn` to `0.17.4`
- Upgrade `elasticsearch` to `7.17.0`
- Upgrade `sentry_sdk` to `1.5.5`
- Upgrade `fastapi` to `0.73.0`
- Upgrade `pyparsing` to `3.0.7`
- Upgrade `pydantic` to `1.9.0`
- Upgrade `python-keystoneclient` to `4.4.0`
- Upgrade `python-swiftclient` to `3.13.0`
- Upgrade `pyyaml` to `6.0`
- Upgrade `requests` to `2.27.1`
- Upgrade `websockets` to `10.1`

## [2.0.1] - 2021-07-15

### Changed

- Upgrade `elasticsearch` to `7.13.3`

### Fixed

- Restore elasticsearch backend datastream compatibility for bulk operations

## [2.0.0] - 2021-07-09

### Added

- xAPI video `interacted` pydantic models
- xAPI video `terminated` pydantic models
- xAPI video `completed` pydantic models
- xAPI video `seeked` pydantic models
- xAPI video `initialized` pydantic models
- xAPI video `paused` pydantic models
- `convert` command to transform edX events to xAPI format
- EdX to xAPI converters for page `viewed` and`page_close` events
- Implement core event format converter
- xAPI video `played` pydantic models
- xAPI page `viewed` and page `terminated` pydantic models
- Implement edX navigational events pydantic models
- Implement edX enrollment events pydantic models
- Install security updates in project Docker images
- Model selector to retrieve associated pydantic model of a given event
- `validate` command to lint edX events using pydantic models
- Support all available bulk operation types for the elasticsearch backend
  (create, index, update, delete) using the `--es-op-type` option

### Changed

- Upgrade `elasticsearch` to `7.13.2`
- Upgrade `python-swiftclient` to `3.12.0`
- Upgrade `click` to `8.0.1`
- Upgrade `click-option-group` to `0.5.3`
- Upgrade `pydantic` to `1.8.2`
- Upgrade `sentry_sdk` to `1.1.0`
- Rename edX models
- Migrate model tests from factories to hypothesis strategies
- Tray: switch from openshift to k8s (BC)
- Tray: remove useless deployment probes

### Fixed

- Tray: remove `version` immutable field in DC selector

## [1.2.0] - 2021-02-26

### Added

- edX server event pydantic model and factory
- edX page_close browser event pydantic model and factory
- Tray: allow to specify a self-generated elasticsearch cluster CA certificate

### Fixed

- Tray: add missing Swift variables in the secret
- Tray: fix pods anti-affinity selector

### Removed

- `pandas` is no longer required

## [1.1.0] - 2021-02-04

### Added

- Support for Swift storage backend
- Use the `push` command `--ignore-errors` option to ignore ES bulk import
  errors
- The elasticsearch backend now accepts passing all supported client options

### Changed

- Upgrade `pyyaml` to `5.4.1`
- Upgrade `pandas` to `1.2.1`

### Removed

- `click_log` is no longer required as we are able to configure logging

## [1.0.0] - 2021-01-13

### Added

- Implement base CLI commands (list, extract, fetch & push) for supported
  backends
- Support for ElasticSearch database backend
- Support for LDP storage backend
- Support for FS storage backend
- Parse (gzipped) tracking logs in GELF format
- Support for application's configuration file
- Add optional sentry integration
- Distribute Arnold's tray to deploy Ralph in a k8s cluster as cronjobs

[unreleased]: https://github.com/openfun/ralph/compare/v6.2.1...main
[6.2.1]: https://github.com/openfun/ralph/compare/v6.2.0...v6.2.1
[6.2.0]: https://github.com/openfun/ralph/compare/v6.1.0...v6.2.0
[6.1.0]: https://github.com/openfun/ralph/compare/v6.0.1...v6.1.0
[6.0.1]: https://github.com/openfun/ralph/compare/v6.0.0...v6.0.1
[6.0.0]: https://github.com/openfun/ralph/compare/v5.1.0...v6.0.0
[5.1.0]: https://github.com/openfun/ralph/compare/v5.0.1...v5.1.0
[5.0.1]: https://github.com/openfun/ralph/compare/v5.0.0...v5.0.1
[5.0.0]: https://github.com/openfun/ralph/compare/v4.2.0...v5.0.0
[4.2.0]: https://github.com/openfun/ralph/compare/v4.1.0...v4.2.0
[4.1.0]: https://github.com/openfun/ralph/compare/v4.0.0...v4.1.0
[4.0.0]: https://github.com/openfun/ralph/compare/v3.9.0...v4.0.0
[3.9.0]: https://github.com/openfun/ralph/compare/v3.8.0...v3.9.0
[3.8.0]: https://github.com/openfun/ralph/compare/v3.7.0...v3.8.0
[3.7.0]: https://github.com/openfun/ralph/compare/v3.6.0...v3.7.0
[3.6.0]: https://github.com/openfun/ralph/compare/v3.5.1...v3.6.0
[3.5.1]: https://github.com/openfun/ralph/compare/v3.5.0...v3.5.1
[3.5.0]: https://github.com/openfun/ralph/compare/v3.4.0...v3.5.0
[3.4.0]: https://github.com/openfun/ralph/compare/v3.3.0...v3.4.0
[3.3.0]: https://github.com/openfun/ralph/compare/v3.2.1...v3.3.0
[3.2.1]: https://github.com/openfun/ralph/compare/v3.2.0...v3.2.1
[3.2.0]: https://github.com/openfun/ralph/compare/v3.1.0...v3.2.0
[3.1.0]: https://github.com/openfun/ralph/compare/v3.0.0...v3.1.0
[3.0.0]: https://github.com/openfun/ralph/compare/v2.1.0...v3.0.0
[2.1.0]: https://github.com/openfun/ralph/compare/v2.0.1...v2.1.0
[2.0.1]: https://github.com/openfun/ralph/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/openfun/ralph/compare/v1.2.0...v2.0.0
[1.2.0]: https://github.com/openfun/ralph/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/openfun/ralph/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/openfun/ralph/compare/3d03d85...v1.0.0
