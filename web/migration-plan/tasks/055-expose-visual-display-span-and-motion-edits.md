# T055 — Expose visual display-span and motion edits

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T038](038-implement-revisioned-domain-save-coordinator.md), [T045](045-expose-paginated-visual-queries.md), [T048](048-expose-manual-region-geometry.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Support local hiding, extension and motion using authoritative timeline services.

## Source context

[`visual_timeline.py`](../../../src/video_audio_translator/visual_timeline.py), [`visual_motion.py`](../../../src/video_audio_translator/visual_motion.py), [`visual_extension.py`](../../../src/video_audio_translator/visual_extension.py), [`motion_colors.py`](../../../src/video_audio_translator/motion_colors.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Extract extension planning from UI dependencies and add explicit frame/interval commands.
- Validate finite ordered spans, frame membership and source time origins.
- Preserve sampled color/geometry, excluded gaps, hard-copy intervals and motion endpoint semantics..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/visual_timing.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t055_expose_visual_display_span_and_motion_edits.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t055_expose_visual_display_span_and_motion_edits.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Hide/unhide/extend acts only on selected windows and retains hidden items for restoration.
2. Gapped/ranged/rotated fixtures render at expected original-media times.
3. Invalid spans fail atomically and undo restores previous timing/style fields..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

