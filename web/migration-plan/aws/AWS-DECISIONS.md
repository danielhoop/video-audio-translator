# AWS execution contracts and decision gates

Planning baseline: 2026-11-04. These defaults complete the technical design; deployment and commercial values remain explicit operator/product decisions. [Master tasks](AWS-MASTER.md).

## Assigned-execution authentication

Use application-generated 256-bit random bootstrap capabilities, unique per dispatch generation. Store a hash for redemption and an encrypted short-lived dispatch payload for transmission/reconciliation. Submit only opaque capability/dispatch metadata through the supported container environment mechanism, never user credentials or signed file URLs. Restrict Batch DescribeJobs and deployment access because job metadata can expose environment values; redact them from logs, traces and exported request bodies. This is a trusted fixed-code worker design, not permission to execute user scripts.

On TLS bootstrap, coordinator verifies the capability hash, expiry, job state, generation and cancellation/funding status. Coordinator independently calls DescribeJobs to verify the reported external job belongs to the recorded dispatch: approved queue, pinned job definition/image/role and dispatcher-set correlation metadata. Environment job IDs alone confer no authority. In one transaction, bind the first valid external execution and create its fence. Duplicate tasks using the same dispatch lose before customer-data access/model execution. Retries of the same successful redemption use a separate random session credential with an idempotent authenticated renewal path, not reusable bootstrap authority for another task.

Bootstrap expires at a configured admission/startup deadline (initial sandbox maximum queue window: 24 hours). If it expires before start, cancel/reconcile that external job and issue a new generation; never refresh the old capability in place. Retain encrypted submit payload only through uncertainty resolution, then erase it. A task cannot request an owner's arbitrary job, sign arbitrary object keys, read the DB, submit another job, or assume a broader role. Broker read grants pin exact versions; writes target only the assigned candidate/recovery namespace. Keep upload capability lifetimes short and bounded; revoking an app permit does not instantly revoke already minted URLs, which therefore cannot publish accepted heads.

Lost SubmitJob responses enter `submission_uncertain`; do not treat a job name as unique. Reconciliation locates correlated executions; duplicate submissions are possible, but only one can redeem the permit. Track duplicate infrastructure cost separately. Initial Batch retry count is one; an application retry creates a new generation after revoking the old one. Later automatic retries require a distinct external-attempt binding and are optional.

## Resource and state ownership

The application owns authorization/admission, immutable inputs and rates, execution permits, billing and revision heads. Batch owns capacity/placement and underlying host lifecycle. Provider-neutral fixed-pool claims are disabled for a job assigned to Batch. Use separate CPU/GPU environments; do not run an independent worker daemon or shutdown agent as an unsupported extra workload on Batch-managed instances.

Initially use fixed approved x86-64 Linux classes, one application job's full declared slot allocation per chosen class, no fractional GPU sharing, no user code, and no CPU-only jobs on GPU capacity. Validate actual binpacking/isolation on selected instances; a GPU count is not automatically a whole-VM tenancy guarantee. If unrelated untrusted workloads require stronger isolation, choose dedicated compatible hosts/classes or another reviewed execution isolation boundary before enabling them. Block instance metadata access, privileged mode, host sockets and cross-task credentials; private scratch must not expose prior owners' files.

Keep one internal CLI `run` per job. Resource-class billing includes bundled CPU/RAM during its GPU allocation. Warm pools, Spot, EFS, cross-stage offload and storage/egress customer pricing are disabled initially. A separate opt-in task enables each. Model provisioning is operator-owned; per-job loading is distinct from copying approved model files to a cache.

## Usage finalization and retry policy

One charge identity is `(owner, logical job, generation, stage, allocation, rate version, policy version)`, with a unique ledger effect key. Meter stage execution using cumulative monotonic receipts and preserve exact CLI stage manifests. Never charge the same interval twice under CPU and GPU bundled rates. Successful historical outputs are eligible only when registered as complete owner-accessible deliverables for the accepted request; lack of head promotion alone is not failure. Failed/stale asynchronous edit results that cannot be delivered are not chargeable.

If a pipeline fails later, charge only complete accepted earlier stages. If a stage has only partial checkpoint/clip recovery, write off that interrupted stage by default; resumed successful work bills its newly executed eligible intervals, not the duration of reused audio. Provider retries/internal duplicate work remain platform cost. User-requested changed-input work requires a new quote. Cancellation charges require prior acceptance of that policy and stop at the earlier actual execution end/server-accepted cancel boundary. In the initial shadow pilot, all customer charge effects remain noncollectible test statements.

Heartbeat 5 seconds, resource lease 20 seconds and funded execution window at most 10 seconds are initial test defaults. The supervisor must stop without permit renewal; do not renew funds for waiting on an unavailable API. Use acknowledged monotonic intervals only, bounded by valid permits, and retain gaps as disputed/unbilled. Late evidence adjusts the ledger explicitly; it cannot silently rewrite issued invoices. Shutdown overrun, upload, idle and missing-evidence loss are platform exposure.

## Storage and recovery defaults

S3 plus local scratch is canonical for the initial cloud profile. Store exact VersionId and independent application SHA-256; multipart composite checksums and ETags are not assumed to equal that hash. Coordinator-controlled publication references exact candidate versions and accepted publisher-only objects before committing related DB heads. Preserve native checkpoint/cache algorithms; if hydration changes a signature and equivalence cannot be proven, rerun safely and record the reason.

Checkpoint complete clips immediately after closure; take consistent flushed journal snapshots at a configurable initial 30-second cadence and each stage boundary. Checkpoint transfer is outside the eligible execution interval where it pauses CLI work; do not charge background transfers twice. Interrupted hosts may lose the latest local work. Validate bandwidth/cost and tune cadence; do not guarantee zero recovery loss from a best-effort warning.

Suggested sandbox policies: expire unfinished multipart/incoming data after one day and retain failed recovery at least seven days. Production retention, backup RPO/RTO and audit/financial retention must be operator-configured and approved before launch; never expire originals/current referenced revisions through a generic staging lifecycle. Erasure includes explicit versions, caches and copies with documented backup retention exceptions.

## Values required at gates

| Gate | Values/decisions required | Safe progress before decision |
| --- | --- | --- |
| Sandbox apply | AWS account/region, budget, quotas, approved instance allowlist, IaC state ownership and deployment permission | local schemas, fake SDK/provider tests and IaC plans |
| Actual scaling | benchmarked image/models/VRAM, resource ceilings, isolated samples, timeout/queue policies | deterministic worker/process/clock tests |
| Private pilot | retention/restore objectives, trusted tester access, shadow-only rate data and capacity limits | no public service or customer collection |
| Paid launch | actual rate cards/currency/cancellation/refunds, invoice/legal/tax review, funding/collection method, real OIDC and recovery/tenant evidence | shadow statements and replay tests |
| Optional enhancements | individual measured rationale and approved policy for Spot/warm/EFS/offload/storage pricing | keep each disabled |

Prefer versioned USD test fixtures without selecting a real customer currency/rate. Manual/prepaid settlement is a valid documented launch choice; automatic card/provider collection requires a030 and a selected provider. A customer funding reservation is not AWS spend control: account overhead/overshoot requires separate platform budgets and operational circuit breakers.
