# T092 — Validate speech-review browser parity

Status: planned

Release gate: C. Scope: this single verification or operation slice.

## Dependencies

[T041](041-expose-transcript-corrections-and-language-tags.md), [T042](042-expose-edited-srt-synchronization.md), [T043](043-expose-terminology-and-cleanup-commands.md), [T044](044-expose-pronunciation-and-number-review-commands.md), [T057](057-implement-restart-safe-compensating-undo.md), [T066](066-build-transcript-and-subtitle-review-ui.md), [T067](067-build-speech-phrase-review-ui.md), [T068](068-build-terminology-and-cleanup-ui.md), [T069](069-build-pronunciation-and-number-review-ui.md). See [MASTER](../MASTER.md) for links.

## Requirement

Verify speech/subtitle/term/pronunciation workflows as an independent acceptance slice.

## Source context

[`tests/test_translation_review.py`](../../../tests/test_translation_review.py), [`tests/test_pronunciation_review.py`](../../../tests/test_pronunciation_review.py), [`tests/test_srt_retranslate.py`](../../../tests/test_srt_retranslate.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), [codebase coverage](../CODEBASE.md), and [verification](../VERIFICATION.md).

## Implementation details

- Add browser/API parity fixtures for phrase decisions, grouped IDs, terms, numbers, preparation and SRT import.
- Exercise two-tab drafts, stale translations, failed saves, restarts and undo.
- Record each workflow's existing regression evidence and explicit remaining desktop limitation..

## Suggested implementation targets

- Proposed files: `web/client/tests/speech-parity.spec.ts`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t092-validate-speech-review-browser-parity.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Each speech workflow saves/reloads the same canonical fields/lineage as domain fixtures.
2. Conflicts/failures retain drafts and do not claim a successful save.
3. Unknown fields, integer speaker IDs and original/prepared/model text remain intact across import/edit/export..

Record exact checks, fixtures, environment and skipped cases. Real infrastructure/inference acceptance requires execution on provisioned hosts with explicit sample consent; a simulation is useful but cannot satisfy that assertion. A missing host/model is a named outstanding validation requirement.

## Scope boundary

Do not change domain behavior to make a parity assertion pass or expand testing claims beyond evidence. Preserve CLI/desktop compatibility and unrelated changes. No model download or paid-provider call is implied by this plan.

