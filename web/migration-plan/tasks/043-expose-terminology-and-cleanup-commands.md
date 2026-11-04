# T043 — Expose terminology and cleanup commands

Status: planned

Release gate: B. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T037](037-extract-pronunciation-and-sentence-review-domain.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T040](040-expose-speech-translation-review-commands.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Manage shared project terms and cleanup without approving unrelated phrases.

## Source context

[`language_config.py`](../../../src/video_audio_translator/language_config.py), [`translation_review.py`](../../../src/video_audio_translator/translation_review.py), [`translation_cleanup.py`](../../../src/video_audio_translator/translation_cleanup.py), [`terminology_ui.py`](../../../src/video_audio_translator/terminology_ui.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Expose directional pair-scoped term lists, contexts and automatic/approved/rejected decisions.
- Reuse literal boundary-aware integration, manual-memory precedence and ambiguity rules.
- Commit config plus transcript-local snapshots/history through revision coordinator and validate bounded data-only cleanup rules..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/terms.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t043_expose_terminology_and_cleanup_commands.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t043_expose_terminology_and_cleanup_commands.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Term decisions update all associated metadata but do not mark phrases done.
2. Multiple occurrences/conflicting terms remain explicitly ambiguous.
3. Case/direction/nonrecursive replacements and manual-over-automatic precedence match existing fixtures..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

