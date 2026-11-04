# T025 — Bridge full run pipeline jobs

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T019](019-implement-supervised-cli-child-execution.md), [T021](021-add-structured-cli-lifecycle-events.md), [T023](023-implement-complete-artifact-group-publication.md), [T026](026-bridge-transcription-and-report-jobs.md), [T027](027-bridge-translation-jobs.md), [T028](028-bridge-optional-diarization-jobs.md), [T029](029-bridge-speech-preparation-jobs.md), [T030](030-bridge-narration-synthesis-jobs.md), [T031](031-bridge-mux-jobs.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Execute the existing internal run pipeline and preserve its stage handoffs.

## Source context

[`pipeline.py`](../../../src/video_audio_translator/pipeline.py), [`pipeline_preflight.py`](../../../src/video_audio_translator/pipeline_preflight.py), [`cli_defaults.py`](../../../src/video_audio_translator/cli_defaults.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Map web inputs to CLI run with validated stage overrides/skip rules/ranges.
- Follow actual result_json, saved pronunciation preparation, visual-mode and audio-only/preview mux behavior.
- Register complete earlier stage groups on failure without browser orchestration..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/adapters/pipeline.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t025_bridge_full_run_pipeline_jobs.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t025_bridge_full_run_pipeline_jobs.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Fake run follows auto-detected transcript names and recorded stage devices.
2. Translation failure leaves downloadable completed transcription usable for standalone retry.
3. Skip/resume/prepare-speech and audio-only/preview constraints match CLI regression fixtures..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

