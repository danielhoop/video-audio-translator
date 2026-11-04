# T072 — Build family and regrouping UI

Status: planned

Release gate: C. Scope: this named screen, service or verification gate only.

## Dependencies

[T050](050-expose-frame-family-management.md), [T070](070-build-visual-track-and-frame-browsers.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Port parent/child family selection and static/dynamic regroup review.

## Source context

[`visual_regroup_ui.py`](../../../src/video_audio_translator/visual_regroup_ui.py), [`visual_review.py`](../../../src/video_audio_translator/visual_review.py), [`visual_transfer_ui.py`](../../../src/video_audio_translator/visual_transfer_ui.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add parent navigation/promote/declare/release/unlink actions and explicit affected-frame previews.
- Expose validated static/dynamic thresholds/lookahead and selected child scopes.
- Preserve multiselection and show async outcomes before updating family display..

## Suggested implementation targets

- Proposed files: `web/client/src/review/visual/Families.tsx`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t072-build-family-and-regrouping-ui.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Cancel proposal changes nothing and stale proposals require refresh.
2. Releasing all children shows explicit affected set and confirmation.
3. Parent edits/child membership remain consistent after refresh/undo..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

