# T078 — Implement deletion and garbage collection

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T020](020-implement-cancellation-and-orphan-cleanup.md), [T023](023-implement-complete-artifact-group-publication.md), [T024](024-reconcile-interrupted-jobs-and-publication.md), [T077](077-implement-quotas-and-retention-policy.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Delete owner data without races against running workers or shared references.

## Source context

[`synthesis.py`](../../../src/video_audio_translator/synthesis.py), [`checkpoints.py`](../../../src/video_audio_translator/checkpoints.py), [`video_translation.py`](../../../src/video_audio_translator/video_translation.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add tombstoned project/artifact deletion workflow with revoked publish authority and cancelled/drained attempts.
- Compute reachability for heads/history/dependencies/caches and delete only authorized managed keys.
- Make cleanup retryable across mount failures and record backup-retention limitations..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/deletion.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t078_implement_deletion_and_garbage_collection.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t078_implement_deletion_and_garbage_collection.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Deleting a running project prevents late result publication/reappearance.
2. Repeated cleanup/mount interruption never deletes another owner or shared approved models.
3. Referenced artifact dependency is protected or deletion plan explicitly includes its dependents..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

