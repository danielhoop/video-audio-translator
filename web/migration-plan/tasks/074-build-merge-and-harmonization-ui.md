# T074 — Build merge and harmonization UI

Status: planned

Release gate: C. Scope: this named screen, service or verification gate only.

## Dependencies

[T049](049-expose-visual-merge-and-split-proposals.md), [T054](054-expose-temporal-harmonization-workflows.md), [T057](057-implement-restart-safe-compensating-undo.md), [T070](070-build-visual-track-and-frame-browsers.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Review merge/split and temporal harmonization proposals in the browser.

## Source context

[`visual_auto_merge.py`](../../../src/video_audio_translator/visual_auto_merge.py), [`visual_harmonization_ui.py`](../../../src/video_audio_translator/visual_harmonization_ui.py), [`visual_merge.py`](../../../src/video_audio_translator/visual_merge.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add selected-region merge/split previews with reading order/constituent/timing evidence.
- Add guided merge candidate navigation and harmonization master/subordinate review.
- Apply one server-side operation and expose reversible result summaries..

## Suggested implementation targets

- Proposed files: `web/client/src/review/visual/MergeReview.tsx`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t074-build-merge-and-harmonization-ui.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Cancel changes no JSON and stale candidate source blocks apply.
2. Split/restore visibly recovers constituents and time windows.
3. Bulk application/undo is one operation and unrelated rows retain their state..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

