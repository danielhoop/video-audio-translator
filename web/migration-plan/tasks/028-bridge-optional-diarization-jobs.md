# T028 — Bridge optional diarization jobs

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T019](019-implement-supervised-cli-child-execution.md), [T021](021-add-structured-cli-lifecycle-events.md), [T023](023-implement-complete-artifact-group-publication.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Support opt-in speaker clustering without web-triggered runtime installation.

## Source context

[`diarization.py`](../../../src/video_audio_translator/diarization.py), [`diarization_runtime.py`](../../../src/video_audio_translator/diarization_runtime.py), [`language_support.py`](../../../src/video_audio_translator/language_support.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Bind transcript and explicit source media/audio stream IDs to approved runtime/model.
- Preserve native subprocess isolation, speaker attribution and no-word-timing limitations.
- Keep standalone output distinct and ordinary narration non-diarized..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/adapters/diarization.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t028_bridge_optional_diarization_jobs.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t028_bridge_optional_diarization_jobs.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Default transcription never invokes diarization.
2. Fake turns produce integer first-arrival speaker IDs without dropping words.
3. Foreign source references/missing runtime fail before inference and completed ASR journal survives nested failure..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

