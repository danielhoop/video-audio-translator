# T096 — Expose visual language pivots and mirror-back

Status: planned

Release gate: C. Scope: this single verification or operation slice.

## Dependencies

[T027](027-bridge-translation-jobs.md), [T032](032-bridge-visual-ocr-and-translation-jobs.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T045](045-expose-paginated-visual-queries.md). See [MASTER](../MASTER.md) for links.

## Requirement

Preserve visual multilingual pivot and explicit reverse-synchronization workflows.

## Source context

[`visual_pivot.py`](../../../src/video_audio_translator/visual_pivot.py), [`video_translation.py`](../../../src/video_audio_translator/video_translation.py), [`language_config.py`](../../../src/video_audio_translator/language_config.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), [codebase coverage](../CODEBASE.md), and [verification](../VERIFICATION.md).

## Implementation details

- Add typed same-owner source/target revision bindings for pivot and mirror-back proposals.
- Reuse language_fields/select_translation_source/mirror_documents, lineage and region replacement rules with explicit affected-ID preview.
- Coordinate current head/config revision changes and forbid arbitrary sibling discovery or transitive glossary inference..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/visual_pivots.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t096_expose_visual_language_pivots_and_mirror_back.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t096_expose_visual_language_pivots_and_mirror_back.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. DE-to-EN-to-RU fixtures keep correct original/source/target lineage and selected pivot.
2. Mirror-back applies only explicitly reviewed compatible IDs and rejects stale/ambiguous/foreign documents.
3. Cancel changes nothing and terminology remains directional without inferred DE-to-RU entries..

Record exact checks, fixtures, environment and skipped cases. Real infrastructure/inference acceptance requires execution on provisioned hosts with explicit sample consent; a simulation is useful but cannot satisfy that assertion. A missing host/model is a named outstanding validation requirement.

## Scope boundary

Do not change domain behavior to make a parity assertion pass or expand testing claims beyond evidence. Preserve CLI/desktop compatibility and unrelated changes. No model download or paid-provider call is implied by this plan.

