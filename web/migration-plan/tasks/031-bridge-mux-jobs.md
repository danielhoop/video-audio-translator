# T031 — Bridge mux jobs

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T019](019-implement-supervised-cli-child-execution.md), [T021](021-add-structured-cli-lifecycle-events.md), [T023](023-implement-complete-artifact-group-publication.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Assemble authorized video/narration artifacts with existing track/timeline rules.

## Source context

[`muxing.py`](../../../src/video_audio_translator/muxing.py), [`text_mux.py`](../../../src/video_audio_translator/text_mux.py), [`media_cut.py`](../../../src/video_audio_translator/media_cut.py), [`white_noise.py`](../../../src/video_audio_translator/white_noise.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Bind original video, narration/report and optional visual revision explicitly.
- Reuse PyAV remux/render/range and selected language metadata.
- Preserve configured pause-noise behavior and reject incompatible preview/audio-only/video-output combinations..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/adapters/mux.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t031_bridge_mux_jobs.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t031_bridge_mux_jobs.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Tiny/fake mux uses only chosen owner assets and retains source video untouched.
2. Ranged narration/video offsets and target audio language match existing tests.
3. Partial MP4 or missing narration is not registered successful..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

