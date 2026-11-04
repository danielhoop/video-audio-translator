# T056 — Separate review settings and personal workspace

Status: planned

Release gate: B. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T038](038-implement-revisioned-domain-save-coordinator.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Persist domain review thresholds separately from per-user browser preferences.

## Source context

[`visual_review_settings.py`](../../../src/video_audio_translator/visual_review_settings.py), [`visual_review_workspace.py`](../../../src/video_audio_translator/visual_review_workspace.py), [`config_mirror.py`](../../../src/video_audio_translator/config_mirror.py), [`gui_settings.py`](../../../src/video_audio_translator/gui_settings.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Keep per-document thresholds/similarity/matching settings in revisioned JSON with validation.
- Store user filter/sort/selection/layout preferences in scoped metadata, not Tk geometry/window objects.
- Add safe settings read/update endpoints with revision checks and no global config edits..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/settings.py, web/src/video_audio_translator_web/routes/preferences.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t056_separate_review_settings_and_personal_workspace.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t056_separate_review_settings_and_personal_workspace.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Changing personal sort/filter does not mutate document content or another user's preferences.
2. Invalid thresholds/fonts/matching settings fail consistently with existing validators.
3. Reload restores compatible choices while stale IDs/window geometry are ignored..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

