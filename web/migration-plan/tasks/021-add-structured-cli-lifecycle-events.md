# T021 — Add structured CLI lifecycle events

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T001](001-freeze-web-contracts-and-command-coverage.md), [T002](002-create-synthetic-migration-fixtures.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Provide a stable machine channel without parsing human console output.

## Source context

[`cli.py`](../../../src/video_audio_translator/cli.py), [`pipeline.py`](../../../src/video_audio_translator/pipeline.py), [`progress.py`](../../../src/video_audio_translator/progress.py), [`stage_warnings.py`](../../../src/video_audio_translator/stage_warnings.py), [`output.py`](../../../src/video_audio_translator/output.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Add opt-in event file/sink with protocol version and stage/progress/warning/artifact-ready events.
- Preserve ordinary console and VAT_INPUT behavior when not selected.
- Emit stage manifests only after complete files close, including detected-language result_json and earlier successful stages..

## Suggested implementation targets

- Proposed files: `src/video_audio_translator/machine_events.py, src/video_audio_translator/cli.py, src/video_audio_translator/pipeline.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/worker/test_t021_add_structured_cli_lifecycle_events.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/worker -p "test_t021_add_structured_cli_lifecycle_events.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Fake stage events match actual returned paths for auto language and ranges.
2. Human progress format changes cannot break machine event consumers.
3. Failed stages never emit complete artifacts and ordinary CLI invocations retain existing output semantics..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

