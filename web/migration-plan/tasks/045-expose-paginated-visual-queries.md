# T045 — Expose paginated visual queries

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T036](036-extract-visual-domain-session-from-tk-imports.md), [T038](038-implement-revisioned-domain-save-coordinator.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Browse visual tracks/frames with server-authoritative filters and counts.

## Source context

[`visual_review.py`](../../../src/video_audio_translator/visual_review.py), [`visual_review_search.py`](../../../src/video_audio_translator/visual_review_search.py), [`visual_frame_similarity.py`](../../../src/video_audio_translator/visual_frame_similarity.py), [`visual_frame_text.py`](../../../src/video_audio_translator/visual_frame_text.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Execute arbitrary-compatible regex search in an isolated bounded-time process or equivalent safe engine; input length alone is not a regex time limit.
- Add revision-pinned track/frame pages, stable sort/search/case/whole-word/regex limits and family/selection filters.
- Return authorized image IDs, review/coverage/short/inclusion/outdated indicators and separate source/current-target lengths.
- Keep raw OCR summaries distinct from corrected text and exclude pending target text..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/visual_queries.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t045_expose_paginated_visual_queries.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t045_expose_paginated_visual_queries.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. All existing filter families work against synthetic merged/hidden/family fixtures.
2. Invalid/expensive regex fails within a bounded budget without losing visible client rows.
3. Pagination does not duplicate/drop IDs under a fixed revision and stale-page revision is detectable..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

