# AWS port architecture

Status: proposed additional plan, 2026-11-04. Read [AWS-MASTER](AWS-MASTER.md), [worker lifecycle](AWS-WORKER-LIFECYCLE.md), [files](AWS-FILES.md), and [metering/billing](AWS-METERING-BILLING.md). The coordinator, worker and AWS integration live in the separate `web/src/video_audio_translator_web/` package, installed alongside the CLI wheel. This profile extends the standard architecture; it does not replace CLI/domain JSON contracts or authorize deployment/spending.

## Recommended target

| Concern | AWS target | Application boundary retained |
| --- | --- | --- |
| Browser | static client in private S3 origin behind CloudFront; HTTPS | same principal, forms, review actions and API DTOs |
| API | FastAPI on an ECS Fargate service behind an ALB | no inference in HTTP handlers; scalable stateless API |
| Metadata/ledger | RDS PostgreSQL, private subnets, production Multi-AZ | repository interfaces; domain content still JSON |
| Original/generated files | private S3 general-purpose buckets/prefixes with versioned manifests | per-user/project logical keys and immutable revision groups |
| CPU jobs | AWS Batch managed EC2 compute environment, separate CPU queue | worker wrapper invokes existing CLI |
| GPU jobs | AWS Batch managed EC2 NVIDIA GPU environment, separate GPU queue | explicit CUDA, approved hardware class, exclusive GPU allocation |
| Startup/shutdown | Batch-managed capacity, zero floor for batch pools initially | application admits demand; Batch places jobs and manages instances |
| Job notifications | EventBridge → SQS → idempotent event consumer; periodic reconciliation | app job/attempt/fence and publication remain authoritative |
| Container/model supply | ECR digest-pinned images; approved model manifests in S3/local image/cache | no job-triggered pip/model installation or arbitrary URL downloads |
| Secrets/observability | Secrets Manager, KMS, IAM, CloudWatch, CloudTrail | private logs, narrow roles, stable internal user IDs |
| OIDC | prepared auth seam; Cognito or another approved OIDC issuer chosen later | issuer/subject links to existing internal UUID |

This is a recommendation for this workload. It avoids an initial EKS/Kubernetes control plane and a custom EC2 autoscaler. Use GPU-capable EC2 capacity: GPU allocation is supported by Batch's GPU job resource declarations, while Fargate jobs do not support GPU requirements. [GPU jobs](https://docs.aws.amazon.com/batch/latest/userguide/gpu-jobs.html), [Fargate job definitions](https://docs.aws.amazon.com/batch/latest/userguide/fargate-job-definitions.html).

## Data/control flows

```mermaid
flowchart LR
  U[Browser] --> CF[CloudFront static client]
  U -->|HTTPS /api| ALB[ALB]
  ALB --> API[FastAPI ECS service]
  API --> PG[(RDS PostgreSQL)]
  U -->|authorized short-lived multipart URLs| S3[Private S3 user files]
  API -->|outbox dispatcher| B[AWS Batch queues]
  B --> CPU[EC2 CPU job]
  B --> GPU[EC2 GPU job]
  CPU --> CLI[Existing CLI in private local workspace]
  GPU --> CLI
  CLI -->|approved reads / candidate uploads| S3
  API -->|validate manifest and commit head| S3
  B --> EV[EventBridge to SQS]
  EV --> API
  API --> L[Usage ledger / invoices]
```

Configure CloudFront `/api/*` to the API origin with caching disabled, suitable methods/cookie forwarding, and no buffering assumptions that break SSE. Keep heartbeat intervals below measured intermediary idle timeouts. Authorized large media URLs can target S3 directly; the API does not relay every video byte. The API/dispatcher/event consumer can begin in one deployed service, but their concurrency-safe loops must use database ownership, not singleton assumptions.

## Explicit changes from the standard profile

1. **PostgreSQL replaces local SQLite before multiple API replicas or real billing.** Retain a SQLite backend for local development. Do not put SQLite on EFS, a shared EBS filesystem, or ephemeral Fargate storage. Migrate stable UUIDs and metadata through a tested export/import with maintenance/fencing.
2. **S3 replaces a mandatory shared mount as canonical storage.** JSON stays JSON; S3 keys replace server subdirectory paths at the storage adapter boundary. Workers hydrate to private local disk so PyAV, journals, fonts and CLI path assumptions continue to work. Optional EFS is a bridge/cache, not a new source of truth.
3. **Batch replaces fixed worker placement and machine provisioning.** The app's jobs, admission, attempt fences and accepted results remain in PostgreSQL. A Batch job executes only the assigned app attempt. Do not leave an independent local polling worker active for that same job.
4. **A usage ledger and rate card add billing.** Original quota counters are not invoices. Customer prices are versioned product choices; AWS account cost is a separate reconciled dataset.
5. **Production identity gates still apply.** Private mocked development is possible, but public AWS access/customer billing requires OIDC and operational/security review. An AWS account or IAM role is not an end-user account.

## Preserve the CLI first

Initially map one `run` request to one Batch job with the maximum resource requirements of its enabled stages. Keep `run` orchestration inside Python, including preparation, stage handoff and successful-stage recovery. If any stage requests CUDA, the whole job reserves its advertised GPU-worker class. CPU work during that reservation is still allocated worker time; label it honestly. Do not advertise GPU-active milliseconds or charge a second CPU line for the same bundled reservation.

Standalone CPU-only translation, mux, import/proxy and review jobs go to CPU resources when explicitly configured that way. Do not place them on GPU hosts to fill idle capacity by default. Later measurements may justify splitting execution by resource stage using existing standalone CLI commands and artifacts; that is a separate optimization with explicit provenance/billing equivalence tests, not a prerequisite for the port.

## Availability, isolation and region choices

Select the region from approved data residency, NVIDIA GPU availability, quotas, latency and current prices. Do not assume the client's timezone dictates AWS residency or that every GPU family is offered in every region/AZ. Start with a benchmarked x86-64 NVIDIA class compatible with current Python/CUDA/PyTorch/ONNX/native diarization; do not automatically substitute ARM64 or a different accelerator. Store the chosen instance allowlist and images as deployable configuration.

Use private worker/database subnets, no inbound public SSH, restricted egress, managed access for operators, and explicit S3/ECR/log/network endpoint design. A NAT gateway, endpoints, ALB, RDS, logs, KMS and persistent storage can cost money even when GPU capacity reaches zero. Cost them separately. Keep data/model transfer in the same region unless the owner/operator explicitly approves another location.

Use separate task execution, worker, API, publisher, deployment and cost-export roles. Worker containers have no RDS access, no customer-wide S3 listing, no ability to submit more Batch jobs and no ability to mint broader credentials. A coordinator access broker issues exact object/version read and candidate-write capabilities after an assigned-attempt permit. Block host metadata access and privileged/container escape features; GPU EC2 tasks are not equivalent to Fargate's per-task isolation. Begin with exclusive approved compute classes and trusted fixed application code, no uploaded scripts. Validate OS/process/scratch isolation before allowing unrelated untrusted tenants on shared hosts. [ECS task role and isolation guidance](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html).

## Migration order and rollback

1. Implement the portable storage/execution seams and baseline fenced jobs. No need to finish every visual screen before AWS infrastructure work.
2. Build a sandbox with quotas and resource maxima, images and approved models. Run fake CLI stages first.
3. Port storage/metadata and exercise hydration/publication/recovery while using the same logical asset/document IDs.
4. Enable On-Demand Batch execution and validate zero-to-capacity-to-zero, saturation, cancellation and denied-user access.
5. Run shadow usage metering, compare replayed ledgers and actual AWS costs, then obtain explicit product rate/policy approval before charging.
6. Enable authenticated limited production only after backup/restore, rate/budget enforcement and two-user isolation pass. Add Spot after checkpoint/retry/no-double-charge evidence.

For cutover, stop admissions, drain or fence old workers, checkpoint/copy files, migrate DB and validate hashes/head graphs, switch one execution owner per job, then resume. Avoid writable dual-primary local/AWS heads. Rollback blocks new admissions, drains/fences cloud attempts and exports cloud-created revisions/ledger entries before restoring the chosen old backend. Preserve invoice/ledger IDs and acknowledged payments across rollback; never replay a paid invoice as a new charge.

## Source of capacity behavior

Batch-managed environments provision supported resources; AWS warns against modifying Batch-owned underlying clusters/scaling resources yourself. Set supported environment floors/ceilings and use Batch APIs rather than introducing another instance launcher. [Managed compute environments](https://docs.aws.amazon.com/batch/latest/userguide/managed_compute_environments.html).

AWS facts were checked against official documentation on 2026-11-04. Instance availability, rates, quotas and library versions remain implementation/deployment checks. No AWS infrastructure or account credentials were accessed for this plan.
