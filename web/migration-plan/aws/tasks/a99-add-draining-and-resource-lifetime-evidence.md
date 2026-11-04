# a99 — Add draining and resource-lifetime evidence

Status: planned

Release gate: D (capacity extension).

## Dependencies

[T020](../../tasks/020-implement-cancellation-and-orphan-cleanup.md), [T021](../../tasks/021-add-structured-cli-lifecycle-events.md), [T022](../../tasks/022-implement-durable-job-events-and-sse.md), [T024](../../tasks/024-reconcile-interrupted-jobs-and-publication.md), [a97](a97-separate-fixed-pool-and-managed-job-execution-providers.md).

## Requirement

Retire capacity without killing authorized work or confusing runtime with instance uptime.

## Source context

Read [worker capacity](../WORKER-CAPACITY.md), [standard architecture](../../ARCHITECTURE.md), [contracts](../../CONTRACTS.md), and [verification](../../VERIFICATION.md). Reuse the provider, scheduler, process and recovery prerequisites above.

## Implementation details

- Persist startup/ready/allocation/drain/stop lifecycle tied to provider execution IDs.
- Stop new claims while draining and flush complete recovery/meter evidence before exit.
- Keep machine lifetime, allocated execution and future billable usage separate, including abrupt loss.

## Suggested implementation targets

- `web/src/video_audio_translator_web/worker/lifecycle.py` and focused tests under `tests/worker/` or `tests/web/`.
- Preserve existing fixed-pool behavior; add no paid infrastructure action to unit tests.

## Tests and acceptance criteria

1. Draining worker gets no new claims and active work keeps its valid fence until explicit stop.
2. Missed shutdown event is reconciled without extending a user's execution indefinitely.
3. Forced termination preserves previous complete stages and records unconfirmed cleanup as platform overhead.

Run the focused unittest discovery and affected job/process regressions. Record exact results/skips using [verification](../../VERIFICATION.md).

## Scope boundary

This is the provider-neutral contract. Implement concrete AWS supply/scale-in using the separate [AWS plan](../AWS-MASTER.md); do not invent a second controller for provider-managed instances. No deployment or payment is authorized by a written task.

