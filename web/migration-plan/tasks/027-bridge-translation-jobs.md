# T027 — Bridge translation jobs

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T019](019-implement-supervised-cli-child-execution.md), [T021](021-add-structured-cli-lifecycle-events.md), [T023](023-implement-complete-artifact-group-publication.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Expose standalone translation while preserving provenance and bounded recovery.

## Source context

[`translation.py`](../../../src/video_audio_translator/translation.py), [`multilingual_translation.py`](../../../src/video_audio_translator/multilingual_translation.py), [`parallel_translation.py`](../../../src/video_audio_translator/parallel_translation.py), [`backends/marian.py`](../../../src/video_audio_translator/backends/marian.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Consume immutable transcript revision and explicit target language with optional source assertion.
- Reuse pair support checks, grouping, language tags, token splitting, passthrough and per-pair checkpoints.
- Preserve original transcript/source IDs and never attach source word timings to target text..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/adapters/translation.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t027_bridge_translation_jobs.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t027_bridge_translation_jobs.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Fake multilingual translation loads supported pairs and restores chronological IDs.
2. Identical/unsupported pairs and incomplete generation fail as existing validators require.
3. Failed retry does not lose successful source/translation checkpoints or change target implicitly..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

