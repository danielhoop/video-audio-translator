# T024 — Reconcile interrupted jobs and publication

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T015](015-implement-queue-claims-and-fenced-leases.md), [T020](020-implement-cancellation-and-orphan-cleanup.md), [T023](023-implement-complete-artifact-group-publication.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Recover metadata/files after crashes without pretending inference is exactly once.

## Source context

[`checkpoints.py`](../../../src/video_audio_translator/checkpoints.py), [`synthesis.py`](../../../src/video_audio_translator/synthesis.py), [`video_translation.py`](../../../src/video_audio_translator/video_translation.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Record preparation/publication operations and completion markers with bounded reconciliation.
- Quarantine orphan manifests, mark missing/unreadable registered bytes unavailable, and retain resumable data.
- Define explicit retry with immutable request and validated recovery signatures, including cross-host copy/rebase where safe..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/recovery.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/worker/test_t024_reconcile_interrupted_jobs_and_publication.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/worker -p "test_t024_reconcile_interrupted_jobs_and_publication.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Crash before/after registration produces old or new complete heads on restart.
2. Mount outage never triggers false deletion or automatic replacement.
3. Compatible journals/clips resume, incompatible identities rerun safely, and uncertain paid calls are not auto-repeated..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

