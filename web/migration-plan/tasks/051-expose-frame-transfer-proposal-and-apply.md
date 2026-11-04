# T051 — Expose frame-transfer proposal and apply

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T036](036-extract-visual-domain-session-from-tk-imports.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T045](045-expose-paginated-visual-queries.md), [T050](050-expose-frame-family-management.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Reuse frame-copy matching and replacement semantics through safe frozen proposals.

## Source context

[`visual_transfer.py`](../../../src/video_audio_translator/visual_transfer.py), [`visual_transfer_ui.py`](../../../src/video_audio_translator/visual_transfer_ui.py), [`visual_timeline.py`](../../../src/video_audio_translator/visual_timeline.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Build server proposals using independently saved frame similarity and region matching settings.
- Support matching-only/full-layout, selected destinations, unmatched behavior and sample_background preservation.
- Validate source/destination signatures again on one-batch apply and retain transfer provenance..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/visual_transfers.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t051_expose_frame_transfer_proposal_and_apply.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t051_expose_frame_transfer_proposal_and_apply.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Preview/apply use identical frozen settings and changed source rejects apply.
2. Geometry counts/position/text And-Or boundaries match existing tests.
3. Unselected frames remain untouched and full-layout hidden intervals/styles are restored by undo..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

