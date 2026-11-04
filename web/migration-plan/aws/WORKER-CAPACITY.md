# Worker capacity extension to the standard migration

Status: proposed, 2026-11-04. The original T018/T082 cover admission, resource slots and additional running servers; they do **not** provision servers automatically. a97–a100 close that design gap. [AWS-MASTER.md](AWS-MASTER.md) is the separate managed-cloud implementation plan.

## Separate three responsibilities

- **Admission:** may this owner run this work, with this resource class and remaining budget? The application owns quotas, fair admission, immutable requests and accepted publication.
- **Placement and capacity:** where can admitted work run, and who launches/retires machines? A fixed local pool uses existing worker claims. A managed job provider such as AWS Batch owns job placement and machine capacity.
- **Execution:** a process runs the existing CLI against local files, records progress/checkpoints/metering, and submits a fenced result. It does not decide a user's price or launch arbitrary instances.

The application uses an `ExecutionProvider` contract: submit a dispatch intent, observe its external execution(s), cancel/drain, report capabilities/queue delays, and reconcile uncertain submission. Supported modes are `fixed_pool` and `managed_jobs`. A job has exactly one execution provider for its lifetime. In managed mode a newly started task redeems a permit for its assigned attempt; it must not poll the local queue and claim a different job. This avoids two schedulers independently executing the same work.

## Scale-out behavior

Evaluate **eligible queued demand** by resource/model/VRAM class, oldest queue age, currently allocated slots, healthy ready capacity and already-starting capacity. CPU/GPU utilization is diagnostic; it does not distinguish a saturated queue from a single long-running job with no waiting work. Do not spawn more machines simply because one GPU reads 100%.

Fixed-pool mode reports capacity shortage and relies on an operator/provider integration; the application cannot invent machines on the user's LAN. Managed-job mode submits admitted resource requests and delegates provisioning to that provider. An external provider can add supply when existing machines are full, subject to explicit pool/global limits, account quotas, available hardware and budget. A full pool means the job stays queued with a reason; it never silently moves from CUDA to CPU or exceeds an approved price class.

For a future explicitly managed VM pool, a useful *planning* quantity is `ceil(eligible_work_seconds / target_clearance_seconds)` concurrent slots, bounded by configured minimum/maximum, starting capacity, fairness and launch-rate limits. This is an estimate, not a billing rule or the AWS Batch autoscaling algorithm. Unknown durations use bounded conservative defaults and queue-age signals. New capacity needs runtime/model/mount validation before being called ready. A warm floor trades cost for startup latency and is platform overhead unless the user explicitly buys dedicated reserved capacity.

## Scale-in behavior

Mark eligible capacity draining so it accepts no new work. Finish or explicitly cancel owned work, flush/upload complete recovery data, close metering, acknowledge shutdown, and let the capacity owner terminate it. Do not kill an active GPU worker to satisfy an idle timer. Startup, drain, unavailable, retry-backoff and idle states are distinct from billable execution.

Use hysteresis, a configurable idle grace, bounded drain deadline, reconciliation after provider failure and one authoritative controller per pool. For AWS Batch-managed environments, configure supported compute-environment options and let Batch scale instances; do not directly edit its Auto Scaling Group or run a competing instance killer.

## Observe and test

Expose eligible backlog, oldest wait, requested/starting/ready/busy/draining slots, provisioning failures, configured ceilings, quota/capacity shortage, cold-start duration and idle resource-seconds. Bound label cardinality; do not publish user names in fleet metrics. Keep a durable history of provider dispatches and lifecycle events, not just an in-memory worker registry.

Tests must cover zero demand, zero ready capacity with demand, existing capacity full, two simultaneous admission loops, already-starting capacity, unavailable GPUs, ceiling reached, queue drain, stuck startup, stale heartbeat and coordinator restart. A fake provider establishes controller correctness; real scale-zero → scale-out → busy → drain → zero evidence is required for an AWS deployment claim.

## Billing boundary

Record machine uptime for infrastructure cost, resource allocation for scheduling, and accepted per-user execution intervals for customer usage. Keep them separate. [AWS-METERING-BILLING.md](AWS-METERING-BILLING.md) defines the proposed commercial policy, ledger and tests. No charges or AWS resources are created by this plan.
