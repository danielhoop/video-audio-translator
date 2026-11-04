# T094 — Run consented CPU inference smoke test

Status: planned

Release gate: C. Scope: this single verification or operation slice.

## Dependencies

[T025](025-bridge-full-run-pipeline-jobs.md), [T032](032-bridge-visual-ocr-and-translation-jobs.md), [T033](033-bridge-final-visual-rendering-jobs.md), [T081](081-package-single-coordinator-deployment.md), [T086](086-add-narration-browser-end-to-end-gate.md). See [MASTER](../MASTER.md) for links.

## Requirement

Establish one real local-model path separately from ordinary fake-inference CI.

## Source context

[`backends/faster_whisper.py`](../../../src/video_audio_translator/backends/faster_whisper.py), [`backends/marian.py`](../../../src/video_audio_translator/backends/marian.py), [`backends/kokoro.py`](../../../src/video_audio_translator/backends/kokoro.py), [`backends/rapid_ocr.py`](../../../src/video_audio_translator/backends/rapid_ocr.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), [codebase coverage](../CODEBASE.md), and [verification](../VERIFICATION.md).

## Implementation details

- Use operator-provisioned approved models and a tiny explicitly consented/generated sample.
- Run CPU transcription/translation/TTS and OCR/render with recorded code/runtime/model IDs and output hashes.
- Inspect audible speech, source preservation, captions, timeline and final media, and list adapters/languages not exercised..

## Suggested implementation targets

- Proposed files: `tests/worker/test_real_cpu.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t094_run_consented_cpu_inference_smoke_test.py`. Reuse an existing suite when appropriate.
- Run the focused tests and the actual deployment/evidence checks described below.

## Tests and acceptance criteria

1. Sample completes through the actual browser/coordinator/CLI path without hidden CPU fallback or downloads.
2. Audio/video inspection confirms intelligible TTS-only narration and usable overlays/subtitles.
3. Evidence names executed model/language/device combinations and never generalizes untested engines as passing..

Record exact checks, fixtures, environment and skipped cases. Real infrastructure/inference acceptance requires execution on provisioned hosts with explicit sample consent; a simulation is useful but cannot satisfy that assertion. A missing host/model is a named outstanding validation requirement.

## Scope boundary

Do not change domain behavior to make a parity assertion pass or expand testing claims beyond evidence. Preserve CLI/desktop compatibility and unrelated changes. No model download or paid-provider call is implied by this plan.

