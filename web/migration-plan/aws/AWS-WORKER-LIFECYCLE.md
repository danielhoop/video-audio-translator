# AWS workers: demand, spawn, saturation, drain and shutdown

This document implements the [capacity extension](WORKER-CAPACITY.md) with managed AWS Batch jobs. Tasks are in [AWS-MASTER](AWS-MASTER.md). Scaling manages compute supply; the application retains authorization, price/budget admission, attempt fences and publication authority.

## What actually spawns a worker

1. API validates an owner request, snapshots inputs/config/rate card, reserves budget and inserts a dispatch intent in the same database transaction as job admission.
2. A dispatcher submits an approved, revision-pinned Batch job definition with resource class, application dispatch ID and one-time bootstrap capability. Only the application dispatcher has SubmitJob/PassRole permissions. The browser cannot choose AMI, IAM role, job definition, queue, command or instance type.
3. Batch queues runnable demand and places it on compatible available resources; managed environments add compute as needed within their supported settings. Capacity requested/starting is distinct from a ready application worker. A full GPU host plus queued compatible jobs produces demand for additional hosts, subject to limits/quotas/availability.
4. A started job redeems its unique attempt capability. Coordinator binds the external Batch job ID and attempt, verifies dispatch metadata through AWS APIs, grants one active execution permit/fence, and rejects duplicates. A task that loses this race exits before loading models or receiving customer input URLs.
5. Worker verifies runtime/model availability, hydrates exact input versions, runs existing CLI with noninteractive policies, uploads recoverable work, closes usage, submits a complete manifest, and exits. No always-polling daemon is necessary inside Batch compute environments.

Do not assume ordinary EC2 Batch SubmitJob accepts an idempotency token. The checked [SubmitJob API](https://docs.aws.amazon.com/batch/latest/APIReference/API_SubmitJob.html) has no `clientToken` field. Use a transactional dispatch outbox, unique dispatch IDs/tags, uncertain-submit state and reconciliation. An ambiguous API response may cause duplicate cloud tasks; the app permit ensures only one can execute/publish/bill. If eliminating duplicate *infrastructure* starts is required later, evaluate a verified idempotent orchestration wrapper; do not fake exactly-once submission with a repeated job name.

## Pool configuration

| Pool | Initial policy | Reasons and boundaries |
| --- | --- | --- |
| CPU batch | separate queue/environment, `minvCpus=0`, bounded `maxvCpus`, On-Demand | avoid GPU-host spend for CPU-only work; benchmark native codec/memory requirements |
| GPU batch | separate NVIDIA-only queue/environment, zero floor, approved instance allowlist and resource requests | each GPU assigned exclusively for job lifetime; initially prefer single-GPU classes |
| Interactive previews | CPU queue/priority with bounded reserved admission; no latency guarantee while cold | a warm pool is a measured opt-in platform cost; Batch is not an instant inference server |
| Spot | optional distinct opt-in pool, initially disabled | enable only after remote checkpoint/retry/metering tests; no hidden more-expensive fallback |

Use per-owner admission fairness first and a fair-share scheduling policy for active Batch shares where useful. Active share identifiers have a documented limit; do not map an unbounded registered user population directly to active AWS shares. Application fairness remains authoritative, with bounded active owner windows or an explicitly tested shard mapping. Queue priority alone does not reserve preview capacity or prevent starvation. [Fair-share scheduling](https://docs.aws.amazon.com/batch/latest/userguide/fair-share-scheduling.html), [SubmitJob limits](https://docs.aws.amazon.com/batch/latest/APIReference/API_SubmitJob.html).

## Limits are not unlimited capacity

Validate memory, vCPU, GPU count/VRAM class, instance types, image/architecture, disk, subnet addresses, EC2 On-Demand/Spot quotas and region/AZ offerings. Monitor oldest eligible `RUNNABLE` age and distinguish budget hold, max pool reached, quota shortage, hardware unavailable, bad resource request, invalid environment, image/startup failure and coordinator/storage outage. Notify owners of queued reason/ETA uncertainty; notify operators on stuck startup/provisioning.

`maxvCpus` is a scheduling configuration, not a strict account-dollar ceiling: under documented allocation strategies Batch can exceed it by up to one instance. Bound the instance allowlist, account quota, outstanding admitted work, per-job permits and platform spend, and include the possible overshoot in exposure estimates. AWS Budgets alerts are not synchronous application budget enforcement. [ComputeResource](https://docs.aws.amazon.com/batch/latest/APIReference/API_ComputeResource.html).

Do not edit `desiredvCpus` in a tight utilization loop or mutate Batch-created ASGs. Demand is admitted jobs, not just GPU utilization. Suppress new admission when platform budget/quotas require it, cancel queued jobs when appropriate and reconcile already-starting tasks. An account kill switch must enumerate/drain resources safely and account for billed infrastructure that remains alive.

## Cold start and scale-in

Expose distinct application phases: waiting/admitted, provisioning, image initialization, input/model staging, executing, checkpointing/uploading, publishing, cleaning and terminal. AWS `RUNNING` starts the container, not necessarily useful CLI work. Image pulls/init are in `STARTING`, which is excluded from ordinary Batch job runtime timeouts; add separate watchdogs for queue age, startup, hydration and application execution. [Job states](https://docs.aws.amazon.com/batch/latest/userguide/job_states.html), [job timeouts](https://docs.aws.amazon.com/batch/latest/userguide/job_timeouts.html).

When a task finishes its CLI, it flushes and transfers complete recovery/result data, closes its metering interval, receives publication/terminal acknowledgement and exits. Batch releases resources and scales an idle managed environment toward its zero minimum; scale-in is asynchronous and must be measured, not promised as immediate. Configure supported scale-down delay settings when available, bounded by an operator cost/latency policy. Never implement a parallel script that terminates active Batch instances. [Scaling updates](https://docs.aws.amazon.com/batch/latest/userguide/scaling-updates.html).

Customer billing stops at the agreed execution boundary, even if the instance remains paid and idle during provider scale-in. Instances/containers/caches that do not disappear within an expected measured window raise an infrastructure-cost alarm. CloudWatch traces and AWS cost data measure those platform seconds separately.

## Failure, cancellation and Spot

- Default Batch retries to one attempt initially; the application reconciles failure and creates an explicitly budgeted/fenced retry. Later enable narrowly classified infrastructure retries only if each external attempt has its own binding/usage record. Never combine unconstrained Batch retries with application and provider automatic retries. [Retry behavior](https://docs.aws.amazon.com/batch/latest/userguide/job_retries.html).
- Cancel queued jobs versus terminate starting/running jobs through their supported APIs; cancellation first revokes execute/publish permits. A new generation cannot overlap a still-authorized old generation. Keep completed stage outputs and acknowledge uncertain shutdown without billing endless heartbeat gaps.
- EventBridge carries Batch state notifications at least once; deduplicate and tolerate reordered events, and reconcile with DescribeJobs/ECS and app receipts. Do not assume every event is ordered or keep historical evidence only in Batch. [Batch event stream](https://docs.aws.amazon.com/batch/latest/userguide/cloudwatch_event_stream.html).
- A Spot warning is best effort; interruption can remove the host before a final upload. Periodically persist **complete** journal/chunk/clip checkpoints to S3 during execution, not only at shutdown. Preserve current checkpoint semantics and cross-host identity validation. [Spot interruption notices](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/spot-instance-termination-notices.html).
- A fresh attempt hydrates the latest validated recovery manifest; CPU/CUDA intent and owner cost limits remain unchanged. No automatic cross-region or On-Demand fallback beyond approved policy. An uncertain paid-provider call is not automatically retried because a VM disappeared.

## Required operating evidence

Run two owners with demand beyond one GPU worker: observe zero → first host → additional eligible host → limits/queued reason → job completion → idle → zero. Record cold start and drain times, actual instance/resource class, concurrent permit count, snapshots and customer-versus-platform runtime. Repeat for startup failure, duplicate submit, duplicate/reordered events, denied quota, cancellation, SIGKILL with no final meter event, Spot loss, coordinator outage and restore. A high utilization chart alone does not prove autoscaling correctness.
