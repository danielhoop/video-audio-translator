# T088 — Write operator user and migration rollout guides

Status: planned

Release gate: C. Scope: this named screen, service or verification gate only.

## Dependencies

[T079](079-implement-backup-restore-and-reconciliation-tools.md), [T081](081-package-single-coordinator-deployment.md), [T083](083-validate-shared-drive-failure-behavior.md), [T086](086-add-narration-browser-end-to-end-gate.md), [T087](087-run-review-parity-and-real-inference-validation.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Document staged rollout, import/export, recovery and support boundaries.

## Source context

[`README.md`](../../../README.md), [`README_dev.md`](../../../README_dev.md), [`start_gui.py`](../../../start_gui.py), [`AGENTS.md`](../../../AGENTS.md)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add web user/operator guides linked from existing guides without removing CLI documentation.
- Record release gate evidence, feature parity matrix, mock-auth limits, remote mounts, backup/restore and explicit rollback.
- Describe existing artifact import, queued-job version drain and desktop coexistence without relocating user files..

## Suggested implementation targets

- Proposed files: `web/README.md, README.md, README_dev.md`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t088_write_operator_user_and_migration_rollout_guides.py`. Reuse an existing suite when appropriate.
- Run the focused tests and the actual deployment/evidence checks described below.

## Tests and acceptance criteria

1. A reviewer follows clean setup/import/run/review/export/restore steps using documented commands.
2. All exposed options/defaults match implemented capabilities and no unimplemented feature is claimed.
3. Rollback leaves canonical JSON/media and earlier completed CLI artifacts usable..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

