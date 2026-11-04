# T044 — Expose pronunciation and number-review commands

Status: planned

Release gate: B. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T029](029-bridge-speech-preparation-jobs.md), [T037](037-extract-pronunciation-and-sentence-review-domain.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T039](039-implement-asynchronous-review-effect-merging.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Review candidate pronunciations/numbers with explicit sentence edits and map revisions.

## Source context

[`pronunciation.py`](../../../src/video_audio_translator/pronunciation.py), [`number_harmonization.py`](../../../src/video_audio_translator/number_harmonization.py), [`pronunciation_review.py`](../../../src/video_audio_translator/pronunciation_review.py), [`sentence_edits.py`](../../../src/video_audio_translator/sentence_edits.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Return candidate/context DTOs and typed edit/ignore/accept/recheck/transliterate commands.
- Use exact language-map validation and documented CLI/documentary/model override precedence.
- Coordinate sentence/map changes, preview synthesis_text and stale-target metadata without automatic universal transliteration..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/pronunciation.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t044_expose_pronunciation_and_number_review_commands.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t044_expose_pronunciation_and_number_review_commands.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Accepted pronunciations survive recheck and saved maps are used exactly once.
2. Invalid languages/entries/residual unsupported Piper characters fail before inference.
3. Cross-document edits require explicit authorized target revisions and never touch server-discovered siblings..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

