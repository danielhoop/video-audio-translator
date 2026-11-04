# T030 — Bridge narration synthesis jobs

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T019](019-implement-supervised-cli-child-execution.md), [T021](021-add-structured-cli-lifecycle-events.md), [T023](023-implement-complete-artifact-group-publication.md), [T029](029-bridge-speech-preparation-jobs.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Produce private TTS-only M4A/reports using existing voice/cache/timing behavior.

## Source context

[`synthesis.py`](../../../src/video_audio_translator/synthesis.py), [`synthesis_speed.py`](../../../src/video_audio_translator/synthesis_speed.py), [`synthesis_warnings.py`](../../../src/video_audio_translator/synthesis_warnings.py), [`audio_encoding.py`](../../../src/video_audio_translator/audio_encoding.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Map approved model/voice pools/speaker overrides and saved speech fields to synthesize.
- Retain FLAC clips, existing cache identity, aligned/sequential timing and explicit auto-speed/retry controls.
- Publish audio/report group and preserve warning/correction diagnostics..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/adapters/synthesis.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t030_bridge_narration_synthesis_jobs.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t030_bridge_narration_synthesis_jobs.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Fake TTS verifies speaker rotation and original/synthesis text in reports.
2. Cached clips survive failure/retry with no cross-user reuse or threshold-only invalidation.
3. Overlap/speed bounds and voice/language failures match regression tests and no music is reconstructed..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

