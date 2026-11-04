# T081 — Package single-coordinator deployment

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T003](003-add-optional-api-application-scaffold.md), [T012](012-build-operator-user-configuration-policy.md), [T016](016-implement-authenticated-worker-protocol.md), [T019](019-implement-supervised-cli-child-execution.md), [T077](077-implement-quotas-and-retention-policy.md), [T079](079-implement-backup-restore-and-reconciliation-tools.md), [T080](080-implement-private-logs-audit-and-operational-metrics.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Run a reproducible coordinator and worker with provisioned dependencies/models.

## Source context

[`pyproject.toml`](../../../pyproject.toml), [`dependencies.py`](../../../src/video_audio_translator/dependencies.py), [`runtime_setup.py`](../../../src/video_audio_translator/runtime_setup.py), [`start_gui.py`](../../../start_gui.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add documented operator startup/config, static SPA serving, TLS reverse-proxy example and optional container/service definitions.
- Separate local DB, private shared data, read-only model/cache mounts and secrets with least-privilege process accounts.
- Add readiness/drain/graceful shutdown and disable web-time installs/downloads..

## Suggested implementation targets

- Proposed files: `web/deployment/, web/README.md`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t081_package_single_coordinator_deployment.py`. Reuse an existing suite when appropriate.
- Run the focused tests and the actual deployment/evidence checks described below.

## Tests and acceptance criteria

1. Clean deployment serves API/client with no inference model loaded in coordinator.
2. Missing models/mount/secrets fail readiness clearly and no user request performs setup.
3. Restart/drain preserves jobs, and existing standalone CLI/desktop startup still works..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

