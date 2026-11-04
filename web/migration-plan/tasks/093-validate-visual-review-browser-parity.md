# T093 — Validate visual-review browser parity

Status: planned

Release gate: C. Scope: this single verification or operation slice.

## Dependencies

[T046](046-expose-visual-source-and-target-editing.md), [T047](047-expose-inclusion-acceptance-and-rejection.md), [T048](048-expose-manual-region-geometry.md), [T049](049-expose-visual-merge-and-split-proposals.md), [T050](050-expose-frame-family-management.md), [T051](051-expose-frame-transfer-proposal-and-apply.md), [T052](052-expose-similar-text-decision-propagation.md), [T053](053-expose-selected-frame-ocr-and-insertion.md), [T054](054-expose-temporal-harmonization-workflows.md), [T055](055-expose-visual-display-span-and-motion-edits.md), [T057](057-implement-restart-safe-compensating-undo.md), [T070](070-build-visual-track-and-frame-browsers.md), [T071](071-build-visual-text-and-canvas-region-editor.md), [T072](072-build-family-and-regrouping-ui.md), [T073](073-build-transfer-and-similar-text-review-ui.md), [T074](074-build-merge-and-harmonization-ui.md), [T075](075-build-timing-motion-and-playback-ui.md), [T096](096-expose-visual-language-pivots-and-mirror-back.md). See [MASTER](../MASTER.md) for links.

## Requirement

Check visual parity feature by feature without combining it with hardware benchmarking.

## Source context

[`tests/test_visual_review.py`](../../../tests/test_visual_review.py), [`tests/test_visual_transfer.py`](../../../tests/test_visual_transfer.py), [`tests/test_visual_merge.py`](../../../tests/test_visual_merge.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), [codebase coverage](../CODEBASE.md), and [verification](../VERIFICATION.md).

## Implementation details

- Add browser/domain comparison fixtures for CODEBASE visual workflow rows including pivot/mirror operations.
- Cover families/propagation, similarity staging, geometry/styles, merges, re-OCR/insertion, harmonization, spans/motion and final previews.
- Record large-document bounded loading and keyboard/draft/undo behavior..

## Suggested implementation targets

- Proposed files: `web/client/tests/visual-parity.spec.ts`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t093-validate-visual-review-browser-parity.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Every visual workflow has passing behavior evidence or a named blocking limitation.
2. Stale proposals/results and failed publication preserve current content and staged choices.
3. Background/style/raw-OCR/source-target history and timeline invariants survive reload/export..

Record exact checks, fixtures, environment and skipped cases. Real infrastructure/inference acceptance requires execution on provisioned hosts with explicit sample consent; a simulation is useful but cannot satisfy that assertion. A missing host/model is a named outstanding validation requirement.

## Scope boundary

Do not change domain behavior to make a parity assertion pass or expand testing claims beyond evidence. Preserve CLI/desktop compatibility and unrelated changes. No model download or paid-provider call is implied by this plan.

