# T053 — Expose selected-frame OCR and insertion

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T032](032-bridge-visual-ocr-and-translation-jobs.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T039](039-implement-asynchronous-review-effect-merging.md), [T045](045-expose-paginated-visual-queries.md), [T048](048-expose-manual-region-geometry.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Rerun OCR or insert real media samples through durable bounded review jobs.

## Source context

[`visual_rerun.py`](../../../src/video_audio_translator/visual_rerun.py), [`visual_insert_frames.py`](../../../src/video_audio_translator/visual_insert_frames.py), [`visual_manual.py`](../../../src/video_audio_translator/visual_manual.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Accept explicit frame IDs/range with media binding and frozen input revision.
- Reuse selected-frame replacement and midpoint sampling with approved OCR config.
- Merge only matching revision/request, preserve unrelated edits and clean partial candidate images safely..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/visual_ocr.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t053_expose_selected_frame_ocr_and_insertion.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t053_expose_selected_frame_ocr_and_insertion.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Fake OCR replaces only selected frames and maintains valid references/IDs.
2. Inserted samples use actual source timestamps and do not duplicate existing frames.
3. Cancel/stale result retains current document and no orphan image is exposed as committed..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

