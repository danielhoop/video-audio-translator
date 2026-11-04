# T033 — Bridge final visual rendering jobs

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T031](031-bridge-mux-jobs.md), [T032](032-bridge-visual-ocr-and-translation-jobs.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Render authoritative final overlays server-side using a chosen visual revision.

## Source context

[`visual_render.py`](../../../src/video_audio_translator/visual_render.py), [`text_mux.py`](../../../src/video_audio_translator/text_mux.py), [`render_threads.py`](../../../src/video_audio_translator/render_threads.py), [`render_processes.py`](../../../src/video_audio_translator/render_processes.py), [`render_chunks.py`](../../../src/video_audio_translator/render_chunks.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Use approved fonts and captured style/timing config with bounded render parallelism.
- Reuse background sampling, glyph validation, overlap handling, motion and selected-language rendering.
- Publish rendered media/report groups without changing review data or original media..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/adapters/visual_render.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t033_bridge_final_visual_rendering_jobs.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t033_bridge_final_visual_rendering_jobs.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Representative fixtures match existing compositing/glyph/motion expectations.
2. Unsupported fonts/characters fail before publishing a corrupt video.
3. All render strategies retain order/timing and partial worker output is never downloadable as complete..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

