# T046 — Expose visual source and target editing

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T038](038-implement-revisioned-domain-save-coordinator.md), [T039](039-implement-asynchronous-review-effect-merging.md), [T045](045-expose-paginated-visual-queries.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Save visual text edits with existing retranslation and propagation semantics.

## Source context

[`visual_review.py`](../../../src/video_audio_translator/visual_review.py), [`visual_review_translation.py`](../../../src/video_audio_translator/visual_review_translation.py), [`visual_frame_text.py`](../../../src/video_audio_translator/visual_frame_text.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Add source/target edit commands including retained outdated-target acceptance.
- Preserve user target wording, request-ID suppression, dictionary reassessment and frame-length recalculation.
- Propagate parent edits through configured matching/geometry rules as one operation..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/visual_text.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t046_expose_visual_source_and_target_editing.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t046_expose_visual_source_and_target_editing.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Editing source retains previous target with translation_outdated until fresh translation/acceptance.
2. Newer target edits beat in-flight results and pending text is excluded from displayed lengths.
3. Explicit review decisions and child background-style baselines survive propagation..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

