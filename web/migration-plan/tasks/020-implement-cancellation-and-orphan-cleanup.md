# T020 — Implement cancellation and orphan cleanup

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T015](015-implement-queue-claims-and-fenced-leases.md), [T019](019-implement-supervised-cli-child-execution.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Cancel queued/running work durably and stop complete child trees.

## Source context

[`gui_process.py`](../../../src/video_audio_translator/gui_process.py), [`translation_assessment.py`](../../../src/video_audio_translator/translation_assessment.py), [`diarization.py`](../../../src/video_audio_translator/diarization.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Add owner-authorized cancel API and coordinator publish-authority revocation.
- Implement graceful then bounded forced process-tree shutdown on Windows/Linux and disconnected-worker recovery.
- Keep completed stages/clips/journals and report cancellation separately from inference failure..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/worker/cancellation.py, web/src/video_audio_translator_web/jobs/cancellation.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/worker/test_t020_implement_cancellation_and_orphan_cleanup.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/worker -p "test_t020_implement_cancellation_and_orphan_cleanup.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Queued cancellation prevents launch and repeated cancellation is harmless.
2. A child plus grandchild stop within configured grace/kill bounds.
3. Cancel racing completion has one authoritative outcome and stale children cannot publish afterward..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

