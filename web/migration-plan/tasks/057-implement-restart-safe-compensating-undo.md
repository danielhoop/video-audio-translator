# T057 — Implement restart-safe compensating undo

Status: planned

Release gate: B. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T038](038-implement-revisioned-domain-save-coordinator.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Undo committed review operations safely across tabs and restarts.

## Source context

[`visual_review.py`](../../../src/video_audio_translator/visual_review.py), [`visual_merge.py`](../../../src/video_audio_translator/visual_merge.py), [`visual_harmonization_groups.py`](../../../src/video_audio_translator/visual_harmonization_groups.py), [`translation_review.py`](../../../src/video_audio_translator/translation_review.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Store changed-field/provenance evidence and operation ancestry with immutable revisions.
- Apply undo as a new CAS operation and revalidate both document and config dependencies.
- Define conflict for later overlapping edits and preserve one-batch boundaries for bulk actions..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/undo.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t057_implement_restart_safe_compensating_undo.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t057_implement_restart_safe_compensating_undo.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Restart then undo a merge/phrase/term batch restores intended prior state with new audit revision.
2. Later conflicting edits cannot be silently erased by undo.
3. Repeated undo operation ID is idempotent and foreign operation IDs are inaccessible..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

