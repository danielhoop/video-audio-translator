# T038 — Implement revisioned domain save coordinator

Status: planned

Release gate: A. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T002](002-create-synthetic-migration-fixtures.md), [T007](007-implement-owner-scoped-repositories.md), [T008](008-implement-storage-keys-and-containment.md), [T023](023-implement-complete-artifact-group-publication.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Commit document/SRT/config edits as complete managed revision sets with optimistic concurrency.

## Source context

[`visual_review_save.py`](../../../src/video_audio_translator/visual_review_save.py), [`translation_review.py`](../../../src/video_audio_translator/translation_review.py), [`language_config.py`](../../../src/video_audio_translator/language_config.py), [`sentence_edits.py`](../../../src/video_audio_translator/sentence_edits.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Add durable operation IDs, missing/stale precondition responses and project mutation ordering.
- Prepare on private copies, validate fingerprints and expected head/config revisions then atomically advance related DB heads.
- Preserve backups/audit and unknown fields, return committed snapshots and never share mutable sessions across principals..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/persistence.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t038_implement_revisioned_domain_save_coordinator.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t038_implement_revisioned_domain_save_coordinator.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Two real concurrent edits yield one current commit and one conflict with retained draft.
2. Faults during config/JSON/SRT preparation expose no mixed revision set.
3. Retrying a committed operation returns the same outcome and no duplicate terminology mutation..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

