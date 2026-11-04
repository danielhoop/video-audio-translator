# T085 — Add process crash and concurrency integration tests

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T015](015-implement-queue-claims-and-fenced-leases.md), [T019](019-implement-supervised-cli-child-execution.md), [T020](020-implement-cancellation-and-orphan-cleanup.md), [T023](023-implement-complete-artifact-group-publication.md), [T024](024-reconcile-interrupted-jobs-and-publication.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T077](077-implement-quotas-and-retention-policy.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Test real process/transaction boundaries with deterministic fake workers.

## Source context

[`gui_process.py`](../../../src/video_audio_translator/gui_process.py), [`checkpoints.py`](../../../src/video_audio_translator/checkpoints.py), [`visual_review_save.py`](../../../src/video_audio_translator/visual_review_save.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add subprocess helpers that crash/hang/flood output/spawn children/write partial pairs.
- Race queue claims, cancellation/publication, revision CAS and quota reservations with barriers.
- Restart coordinator/worker and assert reconciled states, retained recovery and stale-fence rejection..

## Suggested implementation targets

- Proposed files: `tests/worker/test_crash_concurrency.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t085_add_process_crash_and_concurrency_integration_tests.py`. Reuse an existing suite when appropriate.
- Run the focused tests and the actual deployment/evidence checks described below.

## Tests and acceptance criteria

1. At most one accepted publication/head advance per operation despite duplicate completions.
2. Kill at every prepare/register boundary yields no mixed visible group.
3. Browser/event disconnect and DB busy conditions never deadlock the child or discard committed stages..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

