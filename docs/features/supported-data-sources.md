# Supported data sources

Ralph talks to several storage backends. **Supported versions** are the
server versions exercised in CI. Compose defaults and the Helm
`data-lake` manifest use the **Compose / Helm** column. The CircleCI
`test` matrix still uses the previous **baseline** images until they
are dropped. Extra CircleCI jobs run additional images **in parallel**.
They are not a promise about every deployment: production stacks (for
example at FUN) must be inventoried separately.

Python extras and driver pins live in [`pyproject.toml`](https://github.com/openfun/ralph/blob/main/pyproject.toml).
A driver constraint is **not** a certification of every server in that range.

## LRS databases

These backends can store xAPI statements for the LRS (`RUNSERVER_BACKEND`).

| Engine | Support | Compose / Helm | CircleCI `test` | CI additive | Python extra |
| --- | --- | --- | --- | --- | --- |
| Elasticsearch | ✅ Stable | `elasticsearch:8.19.26` | `elasticsearch:8.8.1` | `8.19.26` (`test-es-8.19`), `9.5.7` (`test-es-9.5`) (Python 3.12) | `backend-es` |
| MongoDB | ✅ Stable | `mongo:8.0.38` | `mongo:5.0.9` | `6.0.28` (`test-mongo-6`), `7.0.48` (`test-mongo-7`), `8.0.38` (`test-mongo-8`) (Python 3.12) | `backend-mongo` |
| ClickHouse | ✅ Stable | `clickhouse/clickhouse-server:26.8.57.3-alpine` | `23.1.1.3077-alpine` | `26.8.57.3-alpine` (`test-ch-26.8`, Python 3.12) | `backend-clickhouse` |

| Engine | Python driver | Constraint |
| --- | --- | --- |
| Elasticsearch | `elasticsearch[async]` | `>=8.0.0,<9.0.0` |
| MongoDB | `motor[srv]`, `pymongo[srv]` | `>=3.3.0` / `>=4.0.0` |
| ClickHouse | `clickhouse-connect` | `<0.8` |

See the [LRS backends tutorial](../tutorials/lrs/backends.md) for Compose
examples. Those examples must match the **Compose / Helm** column
above. Additive CI jobs and CircleCI `test` may use other images.

## Other data backends

| Engine | Support | Notes | Python extra |
| --- | --- | --- | --- |
| Filesystem | ✅ Stable | Local files; not intended for production LRS storage | (core) |
| Amazon S3 | ✅ Stable | Object storage for archives | `backend-s3` |
| OpenStack Swift | ✅ Stable | Object storage for archives | `backend-swift` |
| OVH Logs Data Platform (LDP) | ✅ Stable | Read-only | `backend-ldp` |
| HTTP LRS | ✅ Stable | Talks to another LRS over xAPI | `backend-lrs` |
| WebSocket | ✅ Stable | Read-only stream | `backend-ws` |

Configuration for each backend is documented in
[Backends for data storage](./backends.md).

## Version support policy

**Absolute rule: no regression on currently tested versions.**

1. A server version that is in CI today is not removed until a newer
   replacement has run **in parallel** on the same branch and is green.
2. Adding a version is additive. Dropping a version is a later, explicit
   step, called out as a breaking change in `CHANGELOG.md` and
   `UPGRADE.md`.
3. Documentation examples (`docs/tutorials/lrs/backends.md`),
   `docker-compose.yml`, and Helm `data-lake.yml` follow the
   **Compose / Helm** column. CircleCI `test` may stay on older images
   until they are dropped. Extra CircleCI jobs run in parallel.
4. Driver upgrades that would break the current CI image are rejected
   until the new server is also in CI.
5. Every hop is gated locally first (`make test-lrs-baseline`, then
   `make test-lrs-<engine>` on the new image). CircleCI then adds a
   Python 3.12 job for that image. A hop that fails locally does not
   land.

## Implemented features to keep green

API tests parametrize Elasticsearch, MongoDB and ClickHouse together, so
the other two engines stay on the **Compose default** image while one
image is swapped.

| Feature | ES | Mongo | ClickHouse | Tests |
| --- | --- | --- | --- | --- |
| POST `/xAPI/statements` | yes | yes | yes | `tests/api/test_statements_post.py` |
| PUT `/xAPI/statements` | yes | yes | yes | `tests/api/test_statements_put.py` |
| GET `/xAPI/statements` (incl. `related_agents`) | yes | yes | yes | `tests/api/test_statements_get.py` |
| `partialSuccess` / `ignoreInvalid` | yes | via API params | via API params | `tests/api/test_partial_success.py`, `test_partial_success_post.py` |
| Elasticsearch key validation | yes | n/a | n/a | `tests/backends/lrs/test_es_key_validation.py` |
| Data backend read/write | yes | yes | yes | `tests/backends/data/test_{es,mongo,clickhouse}.py` |
| LRS backend query/index | yes | yes | yes | `tests/backends/lrs/test_{es,mongo,clickhouse}.py` |

`partialSuccess` against a Moodle `logstore_xapi` client (no query string)
is an extra local check, not part of `make test-lrs-*`. See
[partial success](../tutorials/lrs/partial-success.md).

## Local no-regression

Compose images are overridable (`RALPH_ES_IMAGE`, `RALPH_MONGO_IMAGE`,
`RALPH_CLICKHOUSE_IMAGE`). Defaults are the Compose / Helm versions above.
The Make targets collect `tests/api` before `tests/backends`, like CircleCI,
so the cached Motor client is not reused on a closed event loop.

**Gate A — Compose defaults (must stay green):**

```bash
make test-lrs-baseline
```

**Gate B — one new image, other engines unchanged:**

```bash
make test-lrs-es RALPH_ES_IMAGE=elasticsearch:8.19.0
make test-lrs-mongo RALPH_MONGO_IMAGE=mongo:6.0
make test-lrs-clickhouse RALPH_CLICKHOUSE_IMAGE=clickhouse/clickhouse-server:26.8
```

Both gates must pass before the hop is recorded in the matrix. After a
failed Gate B, re-run Gate A so a leftover container image cannot hide a
regression on the old version.

`make test-lrs-*` removes the target service **and its anonymous
volume** before starting the new image. MongoDB refuses to start 7.0 on
a data directory whose featureCompatibilityVersion is still `5.0`
(exit 62). These gates test Ralph against a **fresh** server of that
version, not an in-place FCV upgrade.

After Gate B, wipe volumes before returning to the baseline image:

```bash
docker compose down -v
make test-lrs-baseline
```

## Docs update at every hop

When a version is added or a default image changes, update **all** of:

1. This page (matrix + roadmap status)
2. `docker-compose.yml` default (only after Gate B is green **and**
   Gate A still is)
3. `docs/tutorials/lrs/backends.md` Compose example
4. Helm `src/helm/manifests/data-lake.yml` (Elasticsearch)
5. CircleCI `.circleci/config.yml` (additive job; keep the baseline
   `test` matrix until those images are dropped)
6. `CHANGELOG.md`
7. `UPGRADE.md` if a driver pin or a removed version is involved

## Upgrade roadmap

Vendor support for the current images is stale (MongoDB 5.0 is EOL,
ClickHouse 23.1 is unsupported, Elasticsearch 8.8 is outside Elastic's
maintained 8.x minors). Hops expand coverage **without** dropping the
rows in the table above. Local pytest is the first gate; CircleCI runs
additive jobs in parallel with the baseline `test` matrix: `test-es-8.19`
and `test-es-9.5` (Elasticsearch `8.19.26` / `9.5.7`), `test-mongo-6` /
`test-mongo-7` / `test-mongo-8` (MongoDB `6.0.28` / `7.0.48` / `8.0.38`),
and `test-ch-26.8` (ClickHouse `26.8.57.3-alpine`), all on Python 3.12.

| Phase | Engine | Keep (Gate A) | Add (Gate B) | Driver work | Status |
| --- | --- | --- | --- | --- | --- |
| 0 | All | current images | local `make test-lrs-*` harness | — | Done |
| 1 | Elasticsearch | `8.8.1` | `8.19.26` (last 8.x minor) | none (`<9` already allows 8.19) | Local pytest green (2026-12-07). CircleCI job `test-es-8.19`. Compose / Helm default **`8.19.26`** |
| 2a | MongoDB | `5.0.9` | `mongo:6.0` (`6.0.28`) | none | Local gates green (2026-12-07). CircleCI job `test-mongo-6`. Intermediate hop only |
| 2b | MongoDB | `5.0.9` + `6.0` | `mongo:7.0` (`7.0.48`) | none | Local gates green (2026-12-07). CircleCI job `test-mongo-7`. Intermediate hop only |
| 2c | MongoDB | keep `5.0.9` in CI `test` | `mongo:8.0` (`8.0.38`) | none | Local gates green (2026-12-07). CircleCI job `test-mongo-8`. Compose / Helm default **`8.0.38`** |
| 3 | ClickHouse | `23.1.1.3077-alpine` | `26.8` LTS (`26.8.57.3-alpine`) | pin `clickhouse-connect<0.8` kept | Local gates green (2026-12-07). CircleCI job `test-ch-26.8`. Compose / Helm default **`26.8.57.3-alpine`** |
| 4 | Elasticsearch | `8.8.1` + `8.19.26` | server `9.5.7` | pin `elasticsearch[async]<9` kept | Local pytest green (2026-12-07). CircleCI job `test-es-9.5`. Compose / Helm default stays **`8.19.26`** (not 9.x) |
| D | Compose / Helm | CI `test` still `8.8.1` / `5.0.9` / `23.1` | defaults → `8.19.26` / `8.0.38` / `26.8.57.3-alpine` | none | This change. Drop of CI `test` images is a later step |

Phase 1 (run 2026-12-07):

```bash
make test-lrs-baseline
# 529 passed (8.8.1 / 5.0.9 / 23.1)
make test-lrs-es RALPH_ES_IMAGE=elasticsearch:8.19.26
# 409 passed (Mongo 5.0.9 and ClickHouse 23.1 unchanged)
make down && make test-lrs-baseline
# 529 passed again on 8.8.1
```

Phase 2a (run 2026-12-07):

```bash
make test-lrs-baseline
# 529 passed
make test-lrs-mongo RALPH_MONGO_IMAGE=mongo:6.0
# 399 passed (ES 8.8.1 and ClickHouse 23.1 unchanged; image is 6.0.28)
make down && make test-lrs-baseline
# 529 passed again on 5.0.9
```

Phase 2b (run 2026-12-07):

```bash
make test-lrs-baseline
# 529 passed
make test-lrs-mongo RALPH_MONGO_IMAGE=mongo:7.0
# first attempt: mongod exit 62 (FCV 5.0 data on 7.0 binary)
# after volume wipe: 399 passed (ES 8.8.1 and ClickHouse 23.1 unchanged;
# image is 7.0.48)
docker compose down -v && make test-lrs-baseline
# 529 passed again on 5.0.9
```

Phase 2c (run 2026-12-07):

```bash
make test-lrs-baseline
# 529 passed
make test-lrs-mongo RALPH_MONGO_IMAGE=mongo:8.0
# 399 passed (volume wiped; ES 8.8.1 and ClickHouse 23.1 unchanged;
# image is 8.0.38)
docker compose down -v && make test-lrs-baseline
# 529 passed again on 5.0.9
```

MongoDB in-place upgrades cannot skip a major: **5.0 → 6.0 → 7.0 → 8.0**.
MongoDB 6.0 is also EOL; it is only a required hop, not a target.

Phase 3 (run 2026-12-07):

```bash
make test-lrs-baseline
# 529 passed
make test-lrs-clickhouse \
  RALPH_CLICKHOUSE_IMAGE=clickhouse/clickhouse-server:26.8.57.3-alpine
# 357 passed (volume wiped; ES 8.8.1 and Mongo 5.0.9 unchanged)
docker compose down -v && make test-lrs-baseline
# 529 passed again on 23.1
```

ClickHouse 26.8 LTS is preferred over 26.3 LTS (longer remaining support).
The Compose healthcheck (`wget … /ping`) still works on
`26.8.57.3-alpine`. `clickhouse-connect<0.8` stayed: both 23.1 and 26.8
passed with that pin. ClickHouse 26.8 rejects `get_client(database=…)`
when the named database is missing; the test fixtures now create
`test_statements` first (23.1 still green). After `close()`,
`status()` is still `OK`: the ClickHouse client is HTTP and not
stateful.

Phase 4 (run 2026-12-07):

```bash
make test-lrs-baseline
# 529 passed
make test-lrs-es RALPH_ES_IMAGE=elasticsearch:9.5.7
# 409 passed (Mongo 5.0.9 and ClickHouse 23.1 unchanged)
# xAPI POST/GET checks identical on 8.8.1 and 9.5.7
docker compose down -v && make test-lrs-baseline
# 529 passed again on 8.8.1
```

Elasticsearch 9 is not blocked by the current Python pin for the **server**
(the 8.x client speaks to 9.x; local Gate B on `9.5.7` is green). The pin
`<9.0.0` only forbids installing elasticsearch-py 9. Compose / Helm use
`8.19.26`; CircleCI also runs `test-es-9.5`. Elasticsearch 9 is not the
Compose default.

Each phase lands as its own PR after local gates are green. Compose /
tutorial images become the new default only then; the previous image
stays documented as still supported until maintainers drop it.
