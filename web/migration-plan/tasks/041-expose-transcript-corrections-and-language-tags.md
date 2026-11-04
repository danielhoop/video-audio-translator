# T041 — Expose transcript corrections and language tags

Status: planned

Release gate: B. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T026](026-bridge-transcription-and-report-jobs.md), [T038](038-implement-revisioned-domain-save-coordinator.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Edit source text, speaker/language tags and transcript-review findings safely.

## Source context

[`sentence_edits.py`](../../../src/video_audio_translator/sentence_edits.py), [`transcript_review.py`](../../../src/video_audio_translator/transcript_review.py), [`language_detection.py`](../../../src/video_audio_translator/language_detection.py), [`output.py`](../../../src/video_audio_translator/output.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Add typed segment-level commands with finite timeline and known speaker/language validation.
- Preserve source IDs and route dependent changes through existing sentence-edit planning.
- Rebuild appropriate SRT/cue ownership and mark dependent translations/speech stale rather than silently retranslating..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/transcripts.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t041_expose_transcript_corrections_and_language_tags.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t041_expose_transcript_corrections_and_language_tags.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Text/tag edits keep unrelated segments and review-removal evidence unchanged.
2. Stale words/metrics/prepared speech are invalidated only when appropriate.
3. Invalid timestamp/language/speaker changes fail atomically and explicit dependent updates are previewable..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

