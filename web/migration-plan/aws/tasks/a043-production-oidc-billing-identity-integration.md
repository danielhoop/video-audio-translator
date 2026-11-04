# a043 — Production OIDC/billing identity integration

Status: planned. Phase: paid-launch. One focused implementation/review slice.

## Dependencies

[a032](a032-deploy-control-plane-static-client-db-connections-and-supervised-loops.md), [T089](../../tasks/089-implement-future-oidc-authorization-code-adapter.md), [T090](../../tasks/090-implement-account-linking-and-authenticated-session-lifecycle.md), [T091](../../tasks/091-validate-production-authentication-release.md).

## Requirement

Production OIDC/billing identity integration. Retain canonical domain JSON, internal owner UUIDs and the existing CLI behavior.

## Source context

Read [architecture](../AWS-ARCHITECTURE.md), [decisions/protocols](../AWS-DECISIONS.md), [files](../AWS-FILES.md), [worker lifecycle](../AWS-WORKER-LIFECYCLE.md), [billing](../AWS-METERING-BILLING.md), and [verification](../AWS-VERIFICATION.md). Prerequisites link the specific baseline services to reuse. Existing source entry points are [cli.py](../../../../src/video_audio_translator/cli.py), [pipeline.py](../../../../src/video_audio_translator/pipeline.py), [checkpoints.py](../../../../src/video_audio_translator/checkpoints.py) and [output.py](../../../../src/video_audio_translator/output.py).

## Implementation details

- Integrate baseline OIDC principal with billing-account ownership via stable UUID.
- Require explicit identity linking and reject production mock sessions.

- Persist owner/job/attempt/operation correlation and protocol/policy versions where applicable. Reject untrusted executable/path/role overrides; use server-resolved manifests and allowlists.
- Use the shared failure, credential, funding and publication contracts; report unsupported setup/capacity explicitly. Never infer cloud success from an in-memory notification alone.

## Suggested implementation targets

Proposed area: `web/src/video_audio_translator_web/cloud/aws/a043.py`. Use descriptive module names within the established scaffold instead of duplicating a prerequisite's service. Focused automated coverage: `tests/aws/test_a043.py`; browser slices may use `web/client/tests/a043.spec.ts`. Deployment slices add IaC validation/plan assertions. Verification-only slices produce `web/migration-plan/aws/evidence/a043.md`.

## Tests and acceptance criteria

1. Baseline OIDC gates apply.
2. internal IDs preserved.
3. mock routes impossible in production.
4. Repeat the operation after a crash/replayed request and verify one accepted effect, preserved prior data and no foreign-owner access.

Run `python -m unittest discover -s tests/aws -p "test_a043.py"` after that suite exists, plus affected baseline regressions. For IaC run the pinned tool's formatting/validation/plan checks; for client changes run typecheck/build and the focused browser suite. Record commands, versions, fixtures, outcomes and skipped checks. Actual AWS scaling, IAM and restore assertions require an explicitly authorized sandbox execution; fakes alone do not satisfy them.

## Scope boundary

No production apply, provider charge or model download is implied by planning. Optional tasks are excluded from the initial release unless selected explicitly. Do not rewrite CLI/domain schemas, choose unapproved prices or add another queue/autoscaler. Split unrelated changes before implementation; keep IDs stable and update the master if a split is needed.
