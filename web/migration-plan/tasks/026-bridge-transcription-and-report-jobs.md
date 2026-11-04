# T026 — Bridge transcription and report jobs

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T019](019-implement-supervised-cli-child-execution.md), [T021](021-add-structured-cli-lifecycle-events.md), [T023](023-implement-complete-artifact-group-publication.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Expose server-side transcription and review-transcript reports through typed jobs.

## Source context

[`cli.py`](../../../src/video_audio_translator/cli.py), [`transcript_review.py`](../../../src/video_audio_translator/transcript_review.py), [`checkpoints.py`](../../../src/video_audio_translator/checkpoints.py), [`backends/faster_whisper.py`](../../../src/video_audio_translator/backends/faster_whisper.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Map uploaded asset/audio stream/language/range/VAD options through existing validators.
- Preserve compact/full details, review flags, multilingual tags, default speaker and stable auto journal behavior.
- Recheck detected-language output paths and capability before publication..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/adapters/transcription.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t026_bridge_transcription_and_report_jobs.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t026_bridge_transcription_and_report_jobs.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Fake backend verifies mixed original audio is fed directly and source media is unchanged.
2. Auto language yields correct final filenames and journal association.
3. JSON/SRT text, retained review evidence and finite timing rules match existing domain behavior..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

