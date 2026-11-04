# T070 — Build visual track and frame browsers

Status: planned

Release gate: C. Scope: this named screen, service or verification gate only.

## Dependencies

[T045](045-expose-paginated-visual-queries.md), [T056](056-separate-review-settings-and-personal-workspace.md), [T061](061-scaffold-typed-browser-client.md). Also [T053](053-expose-selected-frame-ocr-and-insertion.md) and [T096](096-expose-visual-language-pivots-and-mirror-back.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Browse large visual documents and frame families with existing review indicators.

## Source context

[`visual_review.py`](../../../src/video_audio_translator/visual_review.py), [`visual_review_frames.py`](../../../src/video_audio_translator/visual_review_frames.py), [`visual_family_dividers.py`](../../../src/video_audio_translator/visual_family_dividers.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add selected-frame re-OCR/insertion and visual pivot/mirror-back entry points; present proposals before apply.
- Implement virtualized text/frame views, revision-pinned server filters/search, thumbnails and family visibility toggles.
- Display Incl./Short/status, source/target coverage, retained outdated target and selection-context navigation.
- Preserve session preferences without serializing desktop window state..

## Suggested implementation targets

- Proposed files: `web/client/src/review/visual/Browser.tsx`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t070-build-visual-track-and-frame-browsers.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Large synthetic fixture loads bounded pages/thumbnails rather than all images.
2. Invalid regex preserves previous visible rows and shows an error.
3. Selection/filter/frame navigation follows stable IDs without hidden selection mutation..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

