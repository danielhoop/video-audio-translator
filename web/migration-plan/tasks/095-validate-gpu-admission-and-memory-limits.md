# T095 — Validate GPU admission and memory limits

Status: planned

Release gate: C. Scope: this single verification or operation slice.

## Dependencies

[T018](018-implement-resource-admission-and-fairness.md), [T020](020-implement-cancellation-and-orphan-cleanup.md), [T025](025-bridge-full-run-pipeline-jobs.md), [T081](081-package-single-coordinator-deployment.md), [T086](086-add-narration-browser-end-to-end-gate.md). See [MASTER](../MASTER.md) for links.

## Requirement

Verify actual GPU operation and resource admission on representative hardware.

## Source context

[`gpu.py`](../../../src/video_audio_translator/gpu.py), [`gpu_errors.py`](../../../src/video_audio_translator/gpu_errors.py), [`runtime_setup.py`](../../../src/video_audio_translator/runtime_setup.py), [`synthesis.py`](../../../src/video_audio_translator/synthesis.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), [codebase coverage](../CODEBASE.md), and [verification](../VERIFICATION.md).

## Implementation details

- Run a short consented supported GPU pipeline on the current 4 GB RTX 3050 or explicitly recorded equivalent.
- Queue competing users/previews and measure peak memory, cancellation release and bounded nested threads.
- Record precise setup/device failure guidance and distinguish real from simulated coverage..

## Suggested implementation targets

- Proposed files: `tests/worker/test_real_gpu.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t095_validate_gpu_admission_and_memory_limits.py`. Reuse an existing suite when appropriate.
- Run the focused tests and the actual deployment/evidence checks described below.

## Tests and acceptance criteria

1. Only one heavy job uses the configured GPU slot while both users eventually progress.
2. A supported real GPU stage completes and cancelling/failing frees memory/slot without stale publication.
3. Missing/insufficient GPU resources remain explicit errors and no silent CPU execution is recorded as GPU success..

Record exact checks, fixtures, environment and skipped cases. Real infrastructure/inference acceptance requires execution on provisioned hosts with explicit sample consent; a simulation is useful but cannot satisfy that assertion. A missing host/model is a named outstanding validation requirement.

## Scope boundary

Do not change domain behavior to make a parity assertion pass or expand testing claims beyond evidence. Preserve CLI/desktop compatibility and unrelated changes. No model download or paid-provider call is implied by this plan.

