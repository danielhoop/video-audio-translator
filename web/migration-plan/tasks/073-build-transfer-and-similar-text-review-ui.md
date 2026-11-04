# T073 — Build transfer and similar-text review UI

Status: planned

Release gate: C. Scope: this named screen, service or verification gate only.

## Dependencies

[T051](051-expose-frame-transfer-proposal-and-apply.md), [T052](052-expose-similar-text-decision-propagation.md), [T057](057-implement-restart-safe-compensating-undo.md), [T070](070-build-visual-track-and-frame-browsers.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Stage explicit copy/similarity choices and apply one auditable batch.

## Source context

[`visual_transfer_ui.py`](../../../src/video_audio_translator/visual_transfer_ui.py), [`visual_text_similarity_ui.py`](../../../src/video_audio_translator/visual_text_similarity_ui.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Implement paginated unchecked frame candidate grid, selected/all-shown staging and resizable preview.
- Add separate frame/region matching settings plus similar-text two-list choices.
- Preserve staged choices across page/metric changes and apply only frozen server proposal IDs..

## Suggested implementation targets

- Proposed files: `web/client/src/review/visual/TransferReview.tsx`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t073-build-transfer-and-similar-text-review-ui.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Accept-all-shown selects current page without saving or losing other pages.
2. Removing a staged item never revokes its saved acceptance.
3. Failed/stale apply keeps dialog/choices and reference reject propagates rejection accurately..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

