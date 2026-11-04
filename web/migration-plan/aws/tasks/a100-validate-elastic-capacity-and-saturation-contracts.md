# a100 — Validate elastic capacity and saturation contracts

Status: planned

Release gate: D (capacity extension).

## Dependencies

[a97](a97-separate-fixed-pool-and-managed-job-execution-providers.md), [a98](a98-expose-demand-and-bounded-capacity-policies.md), [a99](a99-add-draining-and-resource-lifetime-evidence.md).

## Requirement

Verify capacity/provider boundaries before implementing AWS-specific deployment.

## Source context

Read [worker capacity](../WORKER-CAPACITY.md), [standard architecture](../../ARCHITECTURE.md), [contracts](../../CONTRACTS.md), and [verification](../../VERIFICATION.md). Reuse the provider, scheduler, process and recovery prerequisites above.

## Implementation details

- Add deterministic fake provider/time tests for zero demand/zero supply, saturated pools and warm floors.
- Race submit/reconcile/drain/controller ownership, include startup failure and orphan attempts.
- Record real provider validation separately from local simulations.

## Suggested implementation targets

- `tests/worker/test_capacity_provider.py` and focused tests under `tests/worker/` or `tests/web/`.
- Preserve existing fixed-pool behavior; add no paid infrastructure action to unit tests.

## Tests and acceptance criteria

1. Zero-to-demand and demand-to-drain transitions obey ceilings and one execution provider per job.
2. Duplicate/uncertain submit cannot execute or publish twice.
3. Queue age and capacity shortage are observable and no simulation is labelled actual cloud scaling.

Run the focused unittest discovery and affected job/process regressions. Record exact results/skips using [verification](../../VERIFICATION.md).

## Scope boundary

This is the provider-neutral contract. Implement concrete AWS supply/scale-in using the separate [AWS plan](../AWS-MASTER.md); do not invent a second controller for provider-managed instances. No deployment or payment is authorized by a written task.

