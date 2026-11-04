# T087 — Run review parity and real-inference validation

Status: planned

Release gate: C. Scope: this named screen, service or verification gate only.

## Dependencies

[T092](092-validate-speech-review-browser-parity.md), [T093](093-validate-visual-review-browser-parity.md), [T094](094-run-consented-cpu-inference-smoke-test.md), [T095](095-validate-gpu-admission-and-memory-limits.md). See [MASTER](../MASTER.md) for links.

## Requirement

Review the separately produced speech parity, visual parity, CPU inference and GPU admission evidence. This task aggregates release acceptance; it does not implement those four suites again.

## Source context

[`tests/test_visual_review.py`](../../../tests/test_visual_review.py), [`tests/test_video_translation.py`](../../../tests/test_video_translation.py), [`tests/test_translation_review.py`](../../../tests/test_translation_review.py), [`README_dev.md`](../../../README_dev.md)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Check T092 and T093 against every workflow row in CODEBASE.
- Check T094 and T095 execution records, exact models/languages/devices, limitations and artifacts.
- Publish one release evidence summary with unresolved parity blockers; do not edit production behavior to approve it.

## Suggested implementation targets

- Proposed files: `web/migration-plan/evidence/release-parity.md`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t087_run_review_parity_and_real_inference_validation.py`. Reuse an existing suite when appropriate.
- Run the focused tests and the actual deployment/evidence checks described below.

## Tests and acceptance criteria

1. Every workflow has independent passing evidence or a named blocker that prevents a parity claim.
2. Real-inference evidence distinguishes actual CPU/GPU execution from simulations and untested adapters.
3. Source/provenance/unknown-field preservation, conflicts, stale results, drafts and undo have regression evidence in both review domains.

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

