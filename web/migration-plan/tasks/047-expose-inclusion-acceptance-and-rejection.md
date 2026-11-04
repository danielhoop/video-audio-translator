# T047 — Expose inclusion acceptance and rejection

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T036](036-extract-visual-domain-session-from-tk-imports.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T045](045-expose-paginated-visual-queries.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Apply single/bulk visual decisions without losing stored text or history.

## Source context

[`visual_review.py`](../../../src/video_audio_translator/visual_review.py), [`visual_rejection.py`](../../../src/video_audio_translator/visual_rejection.py), [`visual_ocr_include.py`](../../../src/video_audio_translator/visual_ocr_include.py), [`visual_containment.py`](../../../src/video_audio_translator/visual_containment.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Implement accept/reject/done/include/exclude and frame-selected bulk plans with deduplicated IDs.
- Preserve short/automatic-discard history, pending editor separation and source/target dictionary review.
- Return affected-frame proposals for decisions that require explicit confirmation..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/visual_decisions.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t047_expose_inclusion_acceptance_and_rejection.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t047_expose_inclusion_acceptance_and_rejection.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Including a short item keeps automatic-discard evidence and unsaved browser text untouched.
2. Rejection propagation never re-enables the rejected reference or queues translation.
3. Bulk frame decisions are one operation, affect only authorized planned IDs and are undoable..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

