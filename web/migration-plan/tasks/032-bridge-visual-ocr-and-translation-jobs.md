# T032 — Bridge visual OCR and translation jobs

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T019](019-implement-supervised-cli-child-execution.md), [T021](021-add-structured-cli-lifecycle-events.md), [T023](023-implement-complete-artifact-group-publication.md), [T027](027-bridge-translation-jobs.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Expose the existing visual pipeline's extraction/translation stages independently of narration.

## Source context

[`video_translation.py`](../../../src/video_audio_translator/video_translation.py), [`visual_text.py`](../../../src/video_audio_translator/visual_text.py), [`visual_orientation.py`](../../../src/video_audio_translator/visual_orientation.py), [`backends/rapid_ocr.py`](../../../src/video_audio_translator/backends/rapid_ocr.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Bind media and approved OCR/translation config, selected range and stop-after mode.
- Preserve frame/text IDs, orientation, OCR include/containment/merge/family rules and source image evidence.
- Retain VisualCache/checkpoints privately and publish complete visual JSON/image manifests..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/adapters/visual_processing.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t032_bridge_visual_ocr_and_translation_jobs.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t032_bridge_visual_ocr_and_translation_jobs.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Fake OCR produces deterministic IDs/review images and preserves original OCR strings.
2. Extract-only and translated modes do not invent narration or change source audio.
3. Interrupted jobs retain caches and referenced images remain authorized and portable..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

