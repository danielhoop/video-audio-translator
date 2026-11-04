# T011 — Import existing JSON and related files

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T002](002-create-synthetic-migration-fixtures.md), [T008](008-implement-storage-keys-and-containment.md), [T010](010-implement-bounded-streaming-uploads.md), [T012](012-build-operator-user-configuration-policy.md), [T038](038-implement-revisioned-domain-save-coordinator.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Bring desktop artifacts into a project through explicit asset bindings.

## Source context

[`translation.py`](../../../src/video_audio_translator/translation.py), [`video_translation.py`](../../../src/video_audio_translator/video_translation.py), [`language_config.py`](../../../src/video_audio_translator/language_config.py), [`srt_sync.py`](../../../src/video_audio_translator/srt_sync.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Accept bounded JSON/SRT/movie-config data and individually uploaded review images.
- Validate schemas, IDs, finite times/geometry, nested references and safe config fields before rebasing known paths.
- Preserve unknown inert fields and source provenance, require explicit mapping rather than scanning server siblings..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/imports.py, web/src/video_audio_translator_web/routes/imports.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t011_import_existing_json_and_related_files.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t011_import_existing_json_and_related_files.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Import legacy Windows and Linux fixtures referencing the same authorized media.
2. Reject foreign assets, arbitrary source paths, executable config and unresolved dependencies.
3. Export/reload retains original IDs, timings, review decisions and unknown extension fields..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

