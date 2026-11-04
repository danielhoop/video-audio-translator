# Usage metering and customer billing

Status: proposed product/engineering policy, not active pricing. Numeric examples below are fictional. No rate has been chosen and no charges are authorized by this plan. Implement/test shadow metering before requesting product approval for charging. Read [AWS tasks](AWS-MASTER.md).

## Three independent measures

| Measure | Meaning | Use |
| --- | --- | --- |
| Infrastructure resource lifetime | EC2/task/storage/network lifetime and AWS invoice cost | platform cost, idle/cold-start visibility, profitability and reconciliation |
| Allocated application runtime | exclusive resource-class permit while an assigned attempt does useful work | auditable CPU/GPU-worker usage quantity, independent of CUDA utilization |
| Customer billable usage | approved allocated intervals and other explicit product units after policy/credits | customer statements/invoices |

Do not invoice `instance stoppedAt - launchedAt` to whichever user happened to run on that instance. One instance can host sequential users and may boot, idle or drain without customer work. Even a job's AWS RUNNING timestamp includes preparation before CLI execution. GPU utilization samples/CloudWatch charts are operational diagnostics, not authoritative millisecond usage records.

## Proposed first billing policy

- Publish approved CPU-worker-hour and GPU-worker-hour rate classes, currency, included resources and policy version before submit. Initial bundled GPU-worker time includes its advertised CPU/RAM allocation and any CPU-only portions of an intact `run`; no overlapping extra CPU charge for that same allocation.
- Queue time, VM boot, image pull, runtime readiness, model-file download, input hydration, output upload/publication, cleanup and idle scale-down time are platform overhead. Meter them for cost analysis but do not charge them by default.
- Start an allocated execution interval only after authorized inputs/runtime are ready, a funded permit is granted, and the worker is about to load a per-job model or invoke CLI processing. Include disclosed per-job model loading and own process execution; stop immediately when that processing ends. Record stage boundaries where the CLI already reports them. Shared cache hydration is not quietly relabelled model loading.
- Finalize charges only for successfully delivered complete requested artifacts/stages. Earlier completed, accepted stage groups may be chargeable if a later pipeline stage fails, and must be itemized. Failed/interrupted duplicate work, failed infrastructure attempts and platform retry overhead are platform write-offs by default. If only a partial checkpoint survives an interrupted stage, do not charge it as a completed stage.
- A user's deliberate cancellation can charge acknowledged execution up to the server-accepted cancel time or actual execution end, whichever is earlier, under an explicitly displayed policy. Cleanup/late kill delay is platform cost. If this cancellation policy has not been approved/displayed, shadow-meter it without issuing a charge.
- User-requested new work on changed input/options is a new potentially billable job. A retry that reuses clips/journals bills only newly executed eligible intervals; cached audio content duration does not become compute duration. Provider/host retries and duplicate notifications never multiply a finalized line item.
- Storage and outbound data transfer are initially metered as platform cost only and enforced through quotas. Enable priced GB-month/GiB-month or transfer units only through a separately approved rate/policy with precise byte/time definitions and evidence. Do not invent surprise S3/KMS/NAT line items on an existing quote.
- Final payment collection is separate from usage computation. A payment failure blocks new funded admission per policy; it does not rewrite usage, erase media, or silently retry a card charge.

These are recommendations to resolve the engineering contract. The owner must choose actual rates, cancellation/refund rules, free allowances, currency/rounding, payment provider and legal/tax/invoice requirements before paid launch. Provider TTS, if later enabled, must retain the existing USD 5/audio-hour ceiling including retries; generic worker prices do not override it.

## Usage ledger schema

Use PostgreSQL append-only records/adjustments with transactional unique constraints. Do not use floating-point currency or overwrite a historical rate. Domain JSON remains outside the ledger.

| Entity | Key contents |
| --- | --- |
| rate_cards / rates | immutable version, resource class, included allocation, unit, currency, exact rational/decimal amount, effective times, rounding/policy version |
| quotes / quote_acceptances | owner/project, exact rate versions, estimated range, maximum approved amount, expiry, request/input hash, accepted_at |
| budget_reservations | owner/job, reserved funds or credit, outstanding exposure, expiries, state; concurrent atomic hold/release/settle |
| dispatches / external_executions | app job/attempt/generation, provider dispatch ID, Batch job/attempt, ECS task ARN, EC2 instance identity when available, code/image/model identities |
| resource_allocations | allocation UUID, owner/job/attempt/stage, resource class/units, permit/fence, lease, start/end evidence and terminal reason |
| usage_events | allocation/run UUID, monotonic sequence, cumulative monotonic elapsed, phase, server receipt UTC, explicit stage/end markers, source/evidence hash; unique(allocation, sequence) |
| usage_segments | verified bounded interval, quantity, provisional/final/disputed state, complete-stage artifact evidence, eligible policy and price version |
| ledger_entries | immutable charge/credit/hold/release/adjustment, exact quantity/amount/currency, stable deduplication key, referenced original charge and reason |
| statements / invoice_lines | billing account linked to internal user, immutable period snapshot, usage/price references, totals, payment/refund state |
| cost_observations | provider resource/time/cost export version, attribution method, direct/shared/unattributed bucket; never customer-charge authority |

Avoid customer text, names of sensitive media and bearer URLs in billing events/AWS tags. Use internal opaque IDs and minimal provenance. Audit operator adjustments and access; preserve customer-visible explanations.

## Clock and event model

Each allocation gets a new `meter_run_id`, attempt fence and resource class. Worker submits ordered **cumulative** monotonic elapsed runtime and phase markers; never sum heartbeat durations blindly. Coordinator records receipt UTC and its granted permit timeline. Validate increasing sequence/cumulative values, allowed phase transitions, maximum plausible deltas, active generation and no overlap on an exclusive resource. The browser never supplies runtime or a price.

Use monotonic clocks for elapsed duration inside one live process, UTC for audit/correlation, and provider timestamps as corroboration. Process restart gets a new run/allocation ID; do not subtract monotonic counters across hosts or rely on synchronized wall clocks to the millisecond. Limit accepted runtime to granted resource/budget permits and trusted evidence. Retain anomalies for review rather than charging impossible intervals.

Proposed starting parameters for testing: heartbeat every 5 seconds, allocation lease 20 seconds, funded execution permit at most 10 seconds, renew before expiry. They are configurable engineering defaults to benchmark, not guaranteed cloud timing. A supervisor stops execution when funding/authorization renewal fails; shutdown delay is unbillable overrun. A permit represents a worst-case reservation, not an automatic charge for its entire duration.

Normal close includes final cumulative runtime and CLI/stage outcome. On abrupt loss, accept only acknowledged verified intervals through the last receipt/validated evidence. Never extrapolate a heartbeat gap to instance termination or month-end. Keep the rest provisional/disputed until reconciliation; conservative missing evidence is platform loss. Failed-stage policy can write off even verified intervals. Late duplicate events cannot reopen a finalized invoice; later credible corrections create auditable adjustments/credits.

## Rate and amount calculation

For each eligible segment:

```text
exact_amount = verified_runtime_ms * allocated_units * immutable_rate_per_hour / 3_600_000
invoice_total = currency_round(sum(exact_amounts + approved_adjustments))
```

Keep exact high-precision/rational quantities until the declared invoice rounding boundary. Do not round each 5-second heartbeat up to a minute or a cent. Store allocation identity, price version, policy and rounding evidence so a statement can be replayed from durable events. Rate changes affect new quotes, not in-flight reservations that already accepted an older price. A permitted instance substitution cannot silently move a user to a higher-priced resource class.

Fictional fixture: a GPU-worker class at **USD 3.60/hour** executes for 120 seconds after 180 seconds boot/staging, then stays idle 240 seconds. Customer compute is **USD 0.12**; the 420 overhead seconds remain platform cost. If a discarded infrastructure attempt ran 120 seconds before a successful 120-second retry, default customer billing is still USD 0.12, with the other work visible as a platform write-off. This is not an AWS rate quote.

## Budget enforcement

Reserve a user-approved maximum or bounded funded execution chunk before admitting paid work. Each renewal atomically reserves its worst-case next permit against remaining balance, concurrent owner jobs and global platform exposure. Stop/refuse at the cap and preserve useful complete checkpoints. Snapshot the rate so parallel workers cannot spend the same remaining credit. Finish/release unused holds transactionally; release only after attempt/permit exposure has ended or been reconciled.

Quotes are estimates, not a promise of runtime. Show the approved maximum and what happens at it: stop/checkpoint, ask for explicit increased limit, or cancel. Queueing while unfunded must not occupy a costly GPU with a model-loaded waiting process. A worker with no renewal stops locally, even if the coordinator/API is unreachable. Bound worst-case stop/transfer overhead as platform exposure; do not claim a distributed budget limit magically stops AWS billing at an exact penny.

Fleet ceilings, per-job timeout, queue startup watchdog, admission circuit breaker and AWS budget alarms all help control platform cost. They serve different purposes. Batch pool ceilings can overshoot as documented, and billing exports/alerts arrive too late to authorize real-time work.

## AWS invoice reconciliation

Import versioned AWS Cost and Usage/Data Export records into a restricted dataset; use Athena/ETL to associate observed resource time/cost with external execution/allocation evidence. Separate job-associated cost, shared boot/idle, control plane, storage/requests/KMS, network/NAT/egress and unattributed cost. A tag on a Batch job does not guarantee a per-user tag on a reused EC2 instance or an accurate per-job provider invoice line.

Enable chosen non-sensitive cost-allocation tags and document their scope. AWS cost reports are delayed and can be revised, so use them for cost/margin reconciliation, not customer live timers or duplicate financial charges. [Cost and Usage Reports](https://docs.aws.amazon.com/cur/latest/userguide/what-is-cur.html), [tag activation](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/activating-tags.html).

## Required tests before charging

1. Fake-clock examples for queue/boot/staging/execution/upload/idle, exact rational amounts and invoice-level rounding.
2. Duplicate/reordered/missing heartbeats, final event before prior receipt, process restart, wall clock jumps and forged owner/rate/runtime.
3. Same job submitted twice, AWS event replay, duplicate candidate execution losing its permit, lease loss, cancellation versus completion, SIGKILL without close and provider late callbacks.
4. Spot/infrastructure retry, reusable checkpoints, successful earlier stages with failed later stage, and user-requested changed-input rerun.
5. Two owners/parallel same-owner jobs competing for the last reserved credit; no double spend, cross-owner usage leak or hidden higher-rate fallback.
6. Invoice snapshot/export/replay, adjustments/refunds, unique payment submission keys and signed duplicate/out-of-order payment webhooks when payment integration is selected.
7. Shadow pilot comparing event ledger to observed job/resource lifetime and delayed AWS cost observations. Actual cloud/provider tests stay explicit opt-in; no real charge is a unit-test prerequisite.
