# T083 — Validate shared-drive failure behavior

Status: planned

Release gate: D. Scope: this named screen, service or verification gate only.

## Dependencies

[T023](023-implement-complete-artifact-group-publication.md), [T024](024-reconcile-interrupted-jobs-and-publication.md), [T078](078-implement-deletion-and-garbage-collection.md), [T079](079-implement-backup-restore-and-reconciliation-tools.md), [T082](082-deploy-and-supervise-remote-workers.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Prove correctness on the actual multi-server filesystem, not only local mocks.

## Source context

[`output.py`](../../../src/video_audio_translator/output.py), [`synthesis.py`](../../../src/video_audio_translator/synthesis.py), [`video_translation.py`](../../../src/video_audio_translator/video_translation.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add integration harness/fault injection for delayed visibility, disconnects, partial writes, renames, stale workers and coordinator restarts.
- Record actual mount protocol/options, rename/durability/case behavior and representative clip/image/render throughput.
- Verify immutable publication, deletion fencing and recovery with distinct mount roots..

## Suggested implementation targets

- Proposed files: `tests/worker/test_shared_mount.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t083_validate_shared_drive_failure_behavior.py`. Reuse an existing suite when appropriate.
- Run the focused tests and the actual deployment/evidence checks described below.

## Tests and acceptance criteria

1. Partition a worker past lease expiry, run replacement, then reconnect old worker with no duplicate accepted result.
2. Coordinator never exposes mismatched hashes/partial groups during visibility delay or outage.
3. Restore/delete/retry preserve tenant boundaries and evidence lists actual two-host results separately from simulations..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

