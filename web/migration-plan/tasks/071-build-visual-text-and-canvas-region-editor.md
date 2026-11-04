# T071 — Build visual text and canvas region editor

Status: planned

Release gate: C. Scope: this named screen, service or verification gate only.

## Dependencies

[T046](046-expose-visual-source-and-target-editing.md), [T047](047-expose-inclusion-acceptance-and-rejection.md), [T048](048-expose-manual-region-geometry.md), [T059](059-generate-authoritative-frame-previews.md), [T070](070-build-visual-track-and-frame-browsers.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Edit visual wording/inclusion and manual rectangles in browser coordinates.

## Source context

[`visual_manual_ui.py`](../../../src/video_audio_translator/visual_manual_ui.py), [`visual_review_preview.py`](../../../src/video_audio_translator/visual_review_preview.py), [`visual_review.py`](../../../src/video_audio_translator/visual_review.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Include approved font/style/fit controls and source-coordinate edit feedback.
- Add draft-aware source/target editors and explicit accept/reject/done/include actions.
- Implement canvas draw/resize/rotation gestures with source dimension mapping and server validation.
- Show authoritative final-text preview and pending/outdated/save/conflict states..

## Suggested implementation targets

- Proposed files: `web/client/src/review/visual/Editor.tsx`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t071-build-visual-text-and-canvas-region-editor.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Scaled/rotated canvas actions map to correct source rectangles.
2. Inclusion toggle does not erase unsaved editor wording.
3. Server failure/conflict retains drafts and stale previews cannot flash as current..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

