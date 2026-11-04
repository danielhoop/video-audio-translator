# T059 — Generate authoritative frame previews

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T018](018-implement-resource-admission-and-fairness.md), [T023](023-implement-complete-artifact-group-publication.md), [T033](033-bridge-final-visual-rendering-jobs.md), [T045](045-expose-paginated-visual-queries.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Render private final-text preview images through existing compositing rules.

## Source context

[`visual_review_render.py`](../../../src/video_audio_translator/visual_review_render.py), [`visual_render.py`](../../../src/video_audio_translator/visual_render.py), [`visual_review_frames.py`](../../../src/video_audio_translator/visual_review_frames.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Expose bounded frame/language/revision preview jobs with dimensions and scale metadata.
- Reuse sample-background, motion/color/overlap/font/glyph rendering rather than duplicating it in JS.
- Cache privately by content/settings and reference only approved media/image IDs..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/worker/previews/frames.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/worker/test_t059_generate_authoritative_frame_previews.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/worker -p "test_t059_generate_authoritative_frame_previews.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Preview at a saved frame matches corresponding authoritative export rendering fixture.
2. Wrong revision response can be identified and ignored.
3. Huge dimensions, foreign media and unsupported font requests fail before excessive allocation..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

