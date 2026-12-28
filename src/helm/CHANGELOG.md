# Changelog

All notable changes to the helm chart will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).


## [Unreleased]

### Added

- Opt-in `hardening.enabled` (default `false`): non-root, drop ALL,
  read-only root with `emptyDir`, resource requests/limits,
  `--forwarded-allow-ips`. PDB only when replicas ≥ 2. NetworkPolicy
  off unless `hardening.networkPolicy.enabled`.

## [0.6.4] - 2026-12-22

### Changed

- Elasticsearch `data-lake.yml` example version `8.8.1` → `8.19.26`
- Upgrade appVersion to `6.2.1`

## [0.6.3] - 2026-12-21

### Changed

- Access logs drop query strings (`ralph.logger.DropQueryStringFilter`)
- Default `lrs.auth.restrictByAuthority` and `restrictByScope` to
  `true` (set `false` to keep an open LRS)
- Upgrade appVersion to `6.2.0`

## [0.6.2] - 2026-12-08

### Fixed

- Liveness probe uses `/__lbheartbeat__` (no database); readiness keeps
  `/__heartbeat__`

### Changed

- Upgrade appVersion to `6.1.0`

## [0.6.1] - 2026-12-08

### Fixed

- Emit `RALPH_LRS_RESTRICT_BY_SCOPES` (trailing `S`) so Helm can enable
  scope restriction
- Read OIDC audience and issuer from `lrs.auth.oidc.audience` /
  `lrs.auth.oidc.issuerURI`
- Replace the public `admin` / `password` sample in `auth-demo.json`
  with a CI-only bootstrap user; tutorials use `ralph auth`

### Changed

- Upgrade appVersion to `6.0.1`

## [0.6.0] - 2026-12-07

### Changed

- Upgrade appVersion to `6.0.0`

## [0.5.2] - 2026-10-12

### Changed

- Upgrade appVersion to `5.1.0`

## [0.5.1] - 2024-07-11

### Changed

- Upgrade appVersion to `5.0.1`

## [0.5.0] - 2024-07-01

### Changed

- Upgrade appVersion to `5.0.0`

## [0.4.0] - 2024-02-12

### Changed

- Upgrade appVersion to `4.1.0`

## [0.3.0] - 2024-02-07

### Added

- A NOTE.txt file with instructions for chart users
- A ConfigMap template for Ralph configuration
- A ConfigMap for logging configuration
- A secret Manifest for helping user configure Ralph
- A Helm connection test for Ralph

### Changed

- Upgrade appVersion to `4.0.0`
- Environment variables are now provided through a ConfigMap and a Secret
- Improve Ingress configuration
- Improved values based on Helm chart template file

### Removed

- Dependencies to mongodb and clickhouse (managed outside of chart scope)
- Secrets template and vault values (managed outside of chart scope)

## [0.2.0] - 2023-11-08

### Added

- Add variable ``ingress.hosts``

### Changed

- Improve chart modularity
- Fix clickhouse version
- Improve volumes and ingress configurations

### Removed

- Remove variable ``ingress.hostname`` and ``ingress.tls``

## [0.1.0] - 2023-06-30

### Added

- Add an official Helm Chart (experimental)

[unreleased]: https://github.com/openfun/ralph/tree/main/src/helm
[0.6.4]: https://github.com/openfun/ralph/releases/tag/v0.6.4-helm
[0.6.3]: https://github.com/openfun/ralph/releases/tag/v0.6.3-helm
[0.6.2]: https://github.com/openfun/ralph/releases/tag/v0.6.2-helm
[0.6.1]: https://github.com/openfun/ralph/releases/tag/v0.6.1-helm
[0.6.0]: https://github.com/openfun/ralph/releases/tag/v0.6.0-helm
[0.5.2]: https://github.com/openfun/ralph/releases/tag/v0.5.2-helm
[0.5.1]: https://github.com/openfun/ralph/releases/tag/v0.5.1-helm
[0.5.0]: https://github.com/openfun/ralph/releases/tag/v0.5.0-helm
[0.4.0]: https://github.com/openfun/ralph/releases/tag/v0.4.0-helm
[0.3.0]: https://github.com/openfun/ralph/releases/tag/v0.3.0-helm
[0.2.0]: https://github.com/openfun/ralph/releases/tag/v0.2.0-helm
[0.1.0]: https://github.com/openfun/ralph/releases/tag/v0.1.0-helm
