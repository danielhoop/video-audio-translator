# a003 — VPC/private subnets, endpoint/egress/ALB/worker networking

Status: planned. Phase: foundation. One focused implementation/review slice.

## Dependencies

[a002](a002-infrastructure-as-code-scaffold-isolated-environments-remote-state-and-reviewed-apply-pipeline.md).

## Requirement

VPC/private subnets, endpoint/egress/ALB/worker networking. Retain canonical domain JSON, internal owner UUIDs and the existing CLI behavior.

## Source context

Read [architecture](../AWS-ARCHITECTURE.md), [decisions/protocols](../AWS-DECISIONS.md), [files](../AWS-FILES.md), [worker lifecycle](../AWS-WORKER-LIFECYCLE.md), [billing](../AWS-METERING-BILLING.md), and [verification](../AWS-VERIFICATION.md). Prerequisites link the specific baseline services to reuse. Existing source entry points are [cli.py](../../../../src/video_audio_translator/cli.py), [pipeline.py](../../../../src/video_audio_translator/pipeline.py), [checkpoints.py](../../../../src/video_audio_translator/checkpoints.py) and [output.py](../../../../src/video_audio_translator/output.py).

## Implementation details

- Create private worker/DB subnets and narrowly routed ALB/API connectivity.
- Inventory S3/ECR/log/DNS and provider egress, no public SSH, cost NAT/endpoints explicitly.

- Persist owner/job/attempt/operation correlation and protocol/policy versions where applicable. Reject untrusted executable/path/role overrides; use server-resolved manifests and allowlists.
- Use the shared failure, credential, funding and publication contracts; report unsupported setup/capacity explicitly. Never infer cloud success from an in-memory notification alone.

## Suggested implementation targets

Proposed area: `infra/aws/a003/`. Use descriptive module names within the established scaffold instead of duplicating a prerequisite's service. Focused automated coverage: `tests/aws/test_a003.py`; browser slices may use `web/client/tests/a003.spec.ts`. Deployment slices add IaC validation/plan assertions. Verification-only slices produce `web/migration-plan/aws/evidence/a003.md`.

## Tests and acceptance criteria

1. Only required paths reachable.
2. model/data transfer and endpoint/NAT cost assumptions recorded.
3. Repeat the operation after a crash/replayed request and verify one accepted effect, preserved prior data and no foreign-owner access.

Run `python -m unittest discover -s tests/aws -p "test_a003.py"` after that suite exists, plus affected baseline regressions. For IaC run the pinned tool's formatting/validation/plan checks; for client changes run typecheck/build and the focused browser suite. Record commands, versions, fixtures, outcomes and skipped checks. Actual AWS scaling, IAM and restore assertions require an explicitly authorized sandbox execution; fakes alone do not satisfy them.

## Scope boundary

No production apply, provider charge or model download is implied by planning. Optional tasks are excluded from the initial release unless selected explicitly. Do not rewrite CLI/domain schemas, choose unapproved prices or add another queue/autoscaler. Split unrelated changes before implementation; keep IDs stable and update the master if a split is needed.
