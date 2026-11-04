# T042 — Expose edited SRT synchronization

Status: planned

Release gate: B. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T011](011-import-existing-json-and-related-files.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T041](041-expose-transcript-corrections-and-language-tags.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Upload subtitle corrections and synchronize through existing anchor rules.

## Source context

[`srt_sync.py`](../../../src/video_audio_translator/srt_sync.py), [`srt_retranslate.py`](../../../src/video_audio_translator/srt_retranslate.py), [`output.py`](../../../src/video_audio_translator/output.py), [`correct_srt.py`](../../../correct_srt.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Bind corrected SRT to an explicit transcript revision and offer a parse/change preview.
- Reuse tolerant cue parsing, merged cue ownership, source boundaries and optional dependent retranslation plan.
- Publish normalized SRT and resulting JSON as one managed revision group, preserving originals..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/subtitles.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t042_expose_edited_srt_synchronization.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t042_expose_edited_srt_synchronization.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Missing indices/blank separators and millisecond variants match existing accepted fixtures.
2. Malformed nonempty blocks return precise safe diagnostics and no published change.
3. Deleted/merged cues preserve unchanged owners and stale dependencies without data loss..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

