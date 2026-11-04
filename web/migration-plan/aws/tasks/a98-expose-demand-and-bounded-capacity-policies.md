# a98 — Expose demand and bounded capacity policies

Status: planned

Release gate: D (capacity extension).

## Dependencies

[T018](../../tasks/018-implement-resource-admission-and-fairness.md), [T077](../../tasks/077-implement-quotas-and-retention-policy.md), [T080](../../tasks/080-implement-private-logs-audit-and-operational-metrics.md), [a97](a97-separate-fixed-pool-and-managed-job-execution-providers.md).

## Requirement

Define how eligible demand requests additional supply and how saturation is reported.

## Source context

Read [worker capacity](../WORKER-CAPACITY.md), [standard architecture](../../ARCHITECTURE.md), [contracts](../../CONTRACTS.md), and [verification](../../VERIFICATION.md). Reuse the provider, scheduler, process and recovery prerequisites above.

## Implementation details

- Track eligible backlog/oldest wait, starting/ready/busy/draining slots and resource class.
- Validate configured warm floor, ceiling, launch rate and platform budget with hysteresis where app-managed supply exists.
- Delegate managed-provider capacity to that provider and surface queue/quota/unavailable reasons without a competing VM launcher.

## Suggested implementation targets

- `web/src/video_audio_translator_web/jobs/capacity.py` and focused tests under `tests/worker/` or `tests/web/`.
- Preserve existing fixed-pool behavior; add no paid infrastructure action to unit tests.

## Tests and acceptance criteria

1. Busy GPU with no queued demand does not create a new capacity request.
2. Starting capacity is included and two controller loops cannot amplify one request.
3. Ceiling/no-compatible-hardware leaves jobs queued with a reason and never silently switches CUDA to CPU.

Run the focused unittest discovery and affected job/process regressions. Record exact results/skips using [verification](../../VERIFICATION.md).

## Scope boundary

This is the provider-neutral contract. Implement concrete AWS supply/scale-in using the separate [AWS plan](../AWS-MASTER.md); do not invent a second controller for provider-managed instances. No deployment or payment is authorized by a written task.

