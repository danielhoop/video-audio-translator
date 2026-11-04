# a97 — Separate fixed-pool and managed-job execution providers

Status: planned

Release gate: D (capacity extension).

## Dependencies

[T014](../../tasks/014-persist-typed-job-submissions-and-idempotency.md), [T015](../../tasks/015-implement-queue-claims-and-fenced-leases.md), [T016](../../tasks/016-implement-authenticated-worker-protocol.md), [T019](../../tasks/019-implement-supervised-cli-child-execution.md).

## Requirement

Introduce a portable execution-provider contract before adding a cloud scheduler.

## Source context

Read [worker capacity](../WORKER-CAPACITY.md), [standard architecture](../../ARCHITECTURE.md), [contracts](../../CONTRACTS.md), and [verification](../../VERIFICATION.md). Reuse the provider, scheduler, process and recovery prerequisites above.

## Implementation details

- Represent submit/observe/cancel/reconcile and provider-owned placement explicitly.
- Keep exactly one provider per application job and version the dispatch intent.
- Fixed local workers claim queued jobs, while managed tasks redeem assigned-attempt permits and never claim unrelated work.

## Suggested implementation targets

- `web/src/video_audio_translator_web/worker/execution_provider.py` and focused tests under `tests/worker/` or `tests/web/`.
- Preserve existing fixed-pool behavior; add no paid infrastructure action to unit tests.

## Tests and acceptance criteria

1. One job cannot be active in fixed and managed modes concurrently.
2. Fake managed task cannot claim arbitrary queued work and duplicate dispatch retains one accepted fence.
3. Existing fixed-pool CLI path passes unchanged fake-process regression tests.

Run the focused unittest discovery and affected job/process regressions. Record exact results/skips using [verification](../../VERIFICATION.md).

## Scope boundary

This is the provider-neutral contract. Implement concrete AWS supply/scale-in using the separate [AWS plan](../AWS-MASTER.md); do not invent a second controller for provider-managed instances. No deployment or payment is authorized by a written task.

