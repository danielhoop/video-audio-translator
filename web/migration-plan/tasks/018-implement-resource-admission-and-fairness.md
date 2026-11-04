# T018 — Implement resource admission and fairness

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T015](015-implement-queue-claims-and-fenced-leases.md), [T016](016-implement-authenticated-worker-protocol.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Bound multi-user CPU/GPU usage before launching processes.

## Source context

[`render_threads.py`](../../../src/video_audio_translator/render_threads.py), [`render_processes.py`](../../../src/video_audio_translator/render_processes.py), [`parallel_translation.py`](../../../src/video_audio_translator/parallel_translation.py), [`gpu.py`](../../../src/video_audio_translator/gpu.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Track physical GPU and CPU-heavy slots per worker with local supervisor enforcement.
- Add per-user queue admission, round-robin fairness and bounded interactive preview priority.
- Bound nested render/OCR/translation parallelism and preserve explicit CPU/CUDA selections..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/scheduler.py, web/src/video_audio_translator_web/worker/resources.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/worker/test_t018_implement_resource_admission_and_fairness.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/worker -p "test_t018_implement_resource_admission_and_fairness.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Two GPU-heavy jobs never overlap one configured GPU slot.
2. Two users make progress under a sustained queue without preview starvation of batch work.
3. Worker disconnect retains local slot ownership until orphan shutdown and unsupported hardware is not silently changed..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

