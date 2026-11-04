# T002 — Create synthetic migration fixtures

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T001](001-freeze-web-contracts-and-command-coverage.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Provide small deterministic documents/media for ownership, processing, review and crash tests.

## Source context

[`output.py`](../../../src/video_audio_translator/output.py), [`video_translation.py`](../../../src/video_audio_translator/video_translation.py), [`tests/test_video_translation.py`](../../../tests/test_video_translation.py), [`tests/test_translation_review.py`](../../../tests/test_translation_review.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Add tests/web/fixtures helpers for two owners with identical filenames/segment IDs.
- Include source, multilingual, translated, prepared speech, visual/family and movie-config JSON plus legacy path fixtures.
- Generate tiny audio/video locally or use fake decoders, without downloading copyrighted samples or models..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/testing/fixtures.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t002_create_synthetic_migration_fixtures.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t002_create_synthetic_migration_fixtures.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Validate fixtures with existing domain validators.
2. Confirm unknown extension fields, integer speaker 0, source IDs and range offsets survive round-trip.
3. Import fixtures independently in two storage roots without collisions..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

