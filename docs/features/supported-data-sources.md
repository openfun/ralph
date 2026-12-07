# Supported data sources

Ralph talks to several storage backends. **Supported versions** are the
server versions exercised in CI (`docker-compose.yml`, CircleCI `test`, and
the Helm `data-lake` manifest). They are not a promise about every
deployment: production stacks (for example at FUN) must be inventoried
separately.

Python extras and driver pins live in [`pyproject.toml`](https://github.com/openfun/ralph/blob/main/pyproject.toml).
A driver constraint is **not** a certification of every server in that range.

## LRS databases

These backends can store xAPI statements for the LRS (`RUNSERVER_BACKEND`).

| Engine | Support | Supported versions | CI image | Python extra |
| --- | --- | --- | --- | --- |
| Elasticsearch | ✅ Stable | 8.8 | `elasticsearch:8.8.1` | `backend-es` |
| MongoDB | ✅ Stable | 5.0 | `mongo:5.0.9` | `backend-mongo` |
| ClickHouse | ✅ Stable | 23.1 | `clickhouse/clickhouse-server:23.1.1.3077-alpine` | `backend-clickhouse` |

| Engine | Python driver | Constraint |
| --- | --- | --- |
| Elasticsearch | `elasticsearch[async]` | `>=8.0.0,<9.0.0` |
| MongoDB | `motor[srv]`, `pymongo[srv]` | `>=3.3.0` / `>=4.0.0` |
| ClickHouse | `clickhouse-connect` | `<0.8` |

See the [LRS backends tutorial](../tutorials/lrs/backends.md) for Compose
examples. Those examples must match the CI images above.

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
   `docker-compose.yml`, CircleCI, and Helm test manifests stay aligned.
4. Driver upgrades that would break the current CI image are rejected
   until the new server is also in CI.

## Upgrade roadmap

Vendor support for the current CI images is stale (MongoDB 5.0 is EOL,
ClickHouse 23.1 is unsupported, Elasticsearch 8.8 is outside Elastic's
maintained 8.x minors). The work below expands CI **without** dropping the
rows in the table above.

| Phase | Engine | Keep in CI | Add in CI | Driver work | Status |
| --- | --- | --- | --- | --- | --- |
| 0 | All | current images | — | — | This documentation |
| 1 | Elasticsearch | `8.8.1` | `8.19` (last 8.x minor) | none (`<9` already allows 8.19) | Planned |
| 2 | MongoDB | `5.0.9` | `6.0`, then `7.0`, then `8.0` (no skipped majors) | confirm Motor / PyMongo at each hop | Planned |
| 3 | ClickHouse | `23.1.1.3077-alpine` | `26.8` LTS | raise `clickhouse-connect` only once 26.8 is green **and** 23.1 still is | Planned |
| 4 | Elasticsearch | `8.8.1` + `8.19` | server `9.x` (8.x client can talk to 9.x) | later: `elasticsearch` 9.x | Planned |

MongoDB in-place upgrades cannot skip a major: **5.0 → 6.0 → 7.0 → 8.0**.
MongoDB 6.0 is also EOL; it is only a required hop, not a target.

ClickHouse 26.8 LTS is preferred over 26.3 LTS (longer remaining support).
Do not point a 26.x server at `clickhouse-connect<0.8` in production until
CI says otherwise.

Elasticsearch 9 is not blocked by the current Python pin for the **server**
(the 8.x client can speak to 9.x). It **is** untested. The pin `<9.0.0`
only forbids installing elasticsearch-py 9.

Each phase lands as its own PR. Compose / tutorial images become the new
default only after the extra CI job is green; the previous image stays as
a second job until maintainers agree to drop it.
