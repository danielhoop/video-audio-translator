# T079 — Implement backup restore and reconciliation tools

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T004](004-implement-sqlite-metadata-migrations.md), [T008](008-implement-storage-keys-and-containment.md), [T023](023-implement-complete-artifact-group-publication.md), [T024](024-reconcile-interrupted-jobs-and-publication.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Restore consistent metadata and private artifact manifests on a new coordinator.

## Source context

[`output.py`](../../../src/video_audio_translator/output.py), [`checkpoints.py`](../../../src/video_audio_translator/checkpoints.py), [`language_config.py`](../../../src/video_audio_translator/language_config.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Use SQLite backup facilities rather than an unchecked live DB file copy.
- Define quiesce/snapshot or watermark protocol tying metadata to immutable manifest inventory and copies.
- Add integrity/reconcile report and restore with new mount roots while retaining internal user IDs..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/maintenance/backup.py, web/src/video_audio_translator_web/maintenance/restore.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t079_implement_backup_restore_and_reconciliation_tools.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t079_implement_backup_restore_and_reconciliation_tools.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Restore synthetic two-user projects/jobs/revisions and verify all expected hashes.
2. Simulate missing/corrupt artifact and ensure it is unavailable, never silently successful.
3. Restored coordinator rejects stale attempt tokens and leaves originals/config/provenance intact..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

