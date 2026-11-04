# T048 — Expose manual region geometry

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T036](036-extract-visual-domain-session-from-tk-imports.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T045](045-expose-paginated-visual-queries.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Create/edit/remove manual regions using validated source-video coordinates.

## Source context

[`visual_manual.py`](../../../src/video_audio_translator/visual_manual.py), [`visual_manual_ui.py`](../../../src/video_audio_translator/visual_manual_ui.py), [`visual_orientation.py`](../../../src/video_audio_translator/visual_orientation.py), [`visual_ids.py`](../../../src/video_audio_translator/visual_ids.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Include validated visual style edits (approved font IDs, size/color/alignment/fit fields) through the same domain command family.
- Define normalized browser gesture DTOs converted to source pixels/rotation on the server.
- Reuse ID generation, scope and manual-only deletion restrictions with private OCR effects.
- Validate finite rectangles, dimensions and display orientation independent of CSS size..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/visual_geometry.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t048_expose_manual_region_geometry.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t048_expose_manual_region_geometry.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Canvas scale/rotation fixtures map back to expected pixel geometry.
2. Invalid/out-of-frame/NaN boxes and deletion of nonmanual regions fail without mutation.
3. New region IDs do not collide and source/child geometry provenance remains reviewable..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

