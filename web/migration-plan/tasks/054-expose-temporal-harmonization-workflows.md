# T054 — Expose temporal harmonization workflows

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T036](036-extract-visual-domain-session-from-tk-imports.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T045](045-expose-paginated-visual-queries.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Preview/apply reversible harmonization groups without moving algorithm logic into the browser.

## Source context

[`visual_harmonization.py`](../../../src/video_audio_translator/visual_harmonization.py), [`visual_harmonization_groups.py`](../../../src/video_audio_translator/visual_harmonization_groups.py), [`visual_harmonization_ui.py`](../../../src/video_audio_translator/visual_harmonization_ui.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Add typed settings and frozen proposals from prepare_harmonization/harmonize_document.
- Expose master/subordinate creation/restore/group actions with bounded frame scope.
- Keep review roles, original observations and rebuild-family behavior consistent..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/visual_harmonization.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t054_expose_temporal_harmonization_workflows.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t054_expose_temporal_harmonization_workflows.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Number/text similarity and temporal threshold fixtures match existing tests.
2. Applying a stale proposal refuses rather than guessing matches.
3. Restoring a group returns previous membership/visibility and the operation remains one undo unit..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

