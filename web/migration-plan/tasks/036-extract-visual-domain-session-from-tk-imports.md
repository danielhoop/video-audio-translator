# T036 — Extract visual domain session from Tk imports

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T002](002-create-synthetic-migration-fixtures.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Make visual domain actions importable and callable without a graphical environment.

## Source context

[`visual_review.py`](../../../src/video_audio_translator/visual_review.py), [`visual_review_widgets.py`](../../../src/video_audio_translator/visual_review_widgets.py), [`gui_widgets.py`](../../../src/video_audio_translator/gui_widgets.py), [`visual_rejection.py`](../../../src/video_audio_translator/visual_rejection.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Move ReviewSession and pure indexing/filter helpers into a headless review module.
- Inject persistence/effect callbacks and split UI-dependent confirmation helpers from domain plan creation.
- Keep compatibility imports for desktop tests and move no geometry/decision semantics into HTTP routes..

## Suggested implementation targets

- Proposed files: `src/video_audio_translator/review/visual_session.py, src/video_audio_translator/visual_review.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t036_extract_visual_domain_session_from_tk_imports.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t036_extract_visual_domain_session_from_tk_imports.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Import and instantiate the extracted session when tkinter imports are blocked.
2. Existing ReviewSession action fixtures and desktop compatibility imports retain behavior.
3. Domain actions return changes/effects without creating dialogs or starting playback..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

