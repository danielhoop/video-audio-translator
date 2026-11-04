# T050 — Expose frame-family management

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T036](036-extract-visual-domain-session-from-tk-imports.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T045](045-expose-paginated-visual-queries.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Manage static/dynamic families and parent/child relationships headlessly.

## Source context

[`visual_frame_similarity.py`](../../../src/video_audio_translator/visual_frame_similarity.py), [`visual_transfer.py`](../../../src/video_audio_translator/visual_transfer.py), [`visual_parent_unlink.py`](../../../src/video_audio_translator/visual_parent_unlink.py), [`visual_harmonization_groups.py`](../../../src/video_audio_translator/visual_harmonization_groups.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Add regroup preview/apply, promote/declare/release/unlink commands with configured lookahead/sample/count/position policies.
- Preserve sampled child geometry/background and separate earlier/later chain branches.
- Persist chosen family settings and return explicit affected-frame sets..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/visual_families.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t050_expose_frame_family_management.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t050_expose_frame_family_management.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Static versus dynamic fixtures respect hard limits and configured parent position.
2. Promotion/release/unlink updates only expected timelines and keeps child styles.
3. Stale family proposal and unauthorized members fail atomically with reversible history..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

