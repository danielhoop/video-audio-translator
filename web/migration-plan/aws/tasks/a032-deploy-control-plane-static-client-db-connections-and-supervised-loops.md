# a032 — Deploy control plane/static client, DB connections and supervised loops

Status: planned. Phase: metering/verification. One focused implementation/review slice.

## Dependencies

[a003](a003-vpc-private-subnets-endpoint-egress-alb-worker-networking.md), [a006](a006-postgresql-repository-adapter-and-migration-from-sqlite.md), [a009](a009-authorized-s3-cloudfront-download-range-cors-and-private-caching.md), [a016](a016-transactional-dispatch-outbox-and-uncertain-submitjob-handling.md), [a018](a018-eventbridge-sqs-ingestion-deduplication-and-durable-event-mapping.md).

## Requirement

Deploy control plane/static client, DB connections and supervised loops. Retain canonical domain JSON, internal owner UUIDs and the existing CLI behavior.

## Source context

Read [architecture](../AWS-ARCHITECTURE.md), [decisions/protocols](../AWS-DECISIONS.md), [files](../AWS-FILES.md), [worker lifecycle](../AWS-WORKER-LIFECYCLE.md), [billing](../AWS-METERING-BILLING.md), and [verification](../AWS-VERIFICATION.md). Prerequisites link the specific baseline services to reuse. Existing source entry points are [cli.py](../../../../src/video_audio_translator/cli.py), [pipeline.py](../../../../src/video_audio_translator/pipeline.py), [checkpoints.py](../../../../src/video_audio_translator/checkpoints.py) and [output.py](../../../../src/video_audio_translator/output.py).

## Implementation details

- Deploy stateless API/static client with private DB connectivity and bounded pools.
- Use DB leases for dispatcher/consumer leadership and test proxy SSE timeouts.

- Persist owner/job/attempt/operation correlation and protocol/policy versions where applicable. Reject untrusted executable/path/role overrides; use server-resolved manifests and allowlists.
- Use the shared failure, credential, funding and publication contracts; report unsupported setup/capacity explicitly. Never infer cloud success from an in-memory notification alone.

## Suggested implementation targets

Proposed area: `infra/aws/a032/`. Use descriptive module names within the established scaffold instead of duplicating a prerequisite's service. Focused automated coverage: `tests/aws/test_a032.py`; browser slices may use `web/client/tests/a032.spec.ts`. Deployment slices add IaC validation/plan assertions. Verification-only slices produce `web/migration-plan/aws/evidence/a032.md`.

## Tests and acceptance criteria

1. Stateless replicas.
2. concurrency-safe dispatcher/consumer ownership.
3. SSE/proxy timeouts and readiness.
4. Repeat the operation after a crash/replayed request and verify one accepted effect, preserved prior data and no foreign-owner access.

Run `python -m unittest discover -s tests/aws -p "test_a032.py"` after that suite exists, plus affected baseline regressions. For IaC run the pinned tool's formatting/validation/plan checks; for client changes run typecheck/build and the focused browser suite. Record commands, versions, fixtures, outcomes and skipped checks. Actual AWS scaling, IAM and restore assertions require an explicitly authorized sandbox execution; fakes alone do not satisfy them.

## Scope boundary

No production apply, provider charge or model download is implied by planning. Optional tasks are excluded from the initial release unless selected explicitly. Do not rewrite CLI/domain schemas, choose unapproved prices or add another queue/autoscaler. Split unrelated changes before implementation; keep IDs stable and update the master if a split is needed.
