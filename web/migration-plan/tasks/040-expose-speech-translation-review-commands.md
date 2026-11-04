# T040 — Expose speech translation review commands

Status: planned

Release gate: B. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T034](034-bridge-advisory-assessment-jobs-safely.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T039](039-implement-asynchronous-review-effect-merging.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Review assessments and edit phrases through headless APIs.

## Source context

[`translation_review.py`](../../../src/video_audio_translator/translation_review.py), [`translation_review_ui.py`](../../../src/video_audio_translator/translation_review_ui.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Return paged phrase DTOs with current/model/original text, lineage, assessment freshness and review status.
- Implement save-current/accept-model/reject-model/done/recover-draft actions via existing session logic.
- Preserve raw/normalized user text/history and invalidate changed speech/word fields, with SRT/config commits coordinated..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/speech.py, web/src/video_audio_translator_web/routes/speech_review.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t040_expose_speech_translation_review_commands.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t040_expose_speech_translation_review_commands.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Grouped split/merged targets cannot silently redistribute a correction.
2. Stale assessment fingerprints are flagged instead of presented as current.
3. Accept/reject/save persist correct history and unknown metadata while recover-original only changes a browser draft until save..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

