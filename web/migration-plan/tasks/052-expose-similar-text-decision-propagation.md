# T052 — Expose similar-text decision propagation

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T038](038-implement-revisioned-domain-save-coordinator.md), [T045](045-expose-paginated-visual-queries.md), [T047](047-expose-inclusion-acceptance-and-rejection.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Search and apply reference accept/reject decisions to explicit similar tracks.

## Source context

[`visual_text_similarity.py`](../../../src/video_audio_translator/visual_text_similarity.py), [`visual_text_similarity_ui.py`](../../../src/video_audio_translator/visual_text_similarity_ui.py), [`visual_transfer.py`](../../../src/video_audio_translator/visual_transfer.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Extract proposal staging from Tk into pure candidate IDs/signatures with bounded thresholds and optional translation comparison.
- Preserve include-already-accepted behavior and require explicit final selection.
- Validate frozen reference even if not selected and use stored text decisions, not unsaved editor values..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/visual_similarity.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t052_expose_similar_text_decision_propagation.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t052_expose_similar_text_decision_propagation.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Changing metric choices preserves valid staged IDs but never silently applies them.
2. Rejected reference propagates rejection with no translation and accepted hidden items remain intact.
3. Removed candidates retain previous saved acceptance and stale reference blocks the whole apply..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

