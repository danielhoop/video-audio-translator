# T039 — Implement asynchronous review effect merging

Status: planned

Release gate: B. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T015](015-implement-queue-claims-and-fenced-leases.md), [T023](023-implement-complete-artifact-group-publication.md), [T038](038-implement-revisioned-domain-save-coordinator.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Run review translation/OCR through durable jobs and reject stale results.

## Source context

[`visual_review_translation.py`](../../../src/video_audio_translator/visual_review_translation.py), [`visual_review_save.py`](../../../src/video_audio_translator/visual_review_save.py), [`speech_review_translation.py`](../../../src/video_audio_translator/speech_review_translation.py), [`visual_manual.py`](../../../src/video_audio_translator/visual_manual.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Record immutable request/source signatures, per-edit request IDs and expected revisions.
- Schedule effects outside DB transactions through approved CPU-default review policies and preserve ordered operation outcomes.
- Merge only if text/signature/request still matches, retaining outdated target and visible error after failure..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/effects.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t039_implement_asynchronous_review_effect_merging.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t039_implement_asynchronous_review_effect_merging.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. An older translation cannot overwrite newer source/target edits or another tab's draft.
2. Duplicate snapshots reuse one active request and failure still commits corrected source with outdated target.
3. Review translation uses CPU by default and coordinator restart preserves pending/error outcomes..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

