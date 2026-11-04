# T037 — Extract pronunciation and sentence-review domain

Status: planned

Release gate: B. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T002](002-create-synthetic-migration-fixtures.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Move pronunciation/number/sentence decisions and cleanup storage out of desktop widgets.

## Source context

[`pronunciation_review.py`](../../../src/video_audio_translator/pronunciation_review.py), [`pronunciation.py`](../../../src/video_audio_translator/pronunciation.py), [`sentence_edits.py`](../../../src/video_audio_translator/sentence_edits.py), [`number_harmonization.py`](../../../src/video_audio_translator/number_harmonization.py), [`terminology_ui.py`](../../../src/video_audio_translator/terminology_ui.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Create headless commands for candidate edits/ignore/accept/transliteration/recheck and sentence propagation.
- Extract CleanupStore-like data logic and keep prompts/navigation/audio controls in Tk.
- Return explicit touched document/config sets and prepared text/provenance..

## Suggested implementation targets

- Proposed files: `src/video_audio_translator/review/pronunciation.py, src/video_audio_translator/review/cleanup.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t037_extract_pronunciation_and_sentence_review_domain.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t037_extract_pronunciation_and_sentence_review_domain.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Domain services run with Tk and sounddevice unavailable.
2. Candidate/number and cross-sibling sentence changes match existing fixtures without hidden filesystem scans.
3. Original texts/IDs/timings and explicit review decisions remain intact after reassessment..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

