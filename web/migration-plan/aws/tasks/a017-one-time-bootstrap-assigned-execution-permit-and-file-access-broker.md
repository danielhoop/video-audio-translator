# a017 — One-time bootstrap, assigned execution permit and file-access broker

Status: planned. Phase: execution. One focused implementation/review slice.

## Dependencies

[a004](a004-iam-kms-secrets-roles-and-least-privilege-policies.md), [a016](a016-transactional-dispatch-outbox-and-uncertain-submitjob-handling.md), [T016](../../tasks/016-implement-authenticated-worker-protocol.md).

## Requirement

One-time bootstrap, assigned execution permit and file-access broker. Retain canonical domain JSON, internal owner UUIDs and the existing CLI behavior.

## Source context

Read [architecture](../AWS-ARCHITECTURE.md), [decisions/protocols](../AWS-DECISIONS.md), [files](../AWS-FILES.md), [worker lifecycle](../AWS-WORKER-LIFECYCLE.md), [billing](../AWS-METERING-BILLING.md), and [verification](../AWS-VERIFICATION.md). Prerequisites link the specific baseline services to reuse. Existing source entry points are [cli.py](../../../../src/video_audio_translator/cli.py), [pipeline.py](../../../../src/video_audio_translator/pipeline.py), [checkpoints.py](../../../../src/video_audio_translator/checkpoints.py) and [output.py](../../../../src/video_audio_translator/output.py).

## Implementation details

- Implement bootstrap and broker protocol in AWS-DECISIONS.
- Bind one external execution to the active fence before returning exact input capabilities.

- Persist owner/job/attempt/operation correlation and protocol/policy versions where applicable. Reject untrusted executable/path/role overrides; use server-resolved manifests and allowlists.
- Use the shared failure, credential, funding and publication contracts; report unsupported setup/capacity explicitly. Never infer cloud success from an in-memory notification alone.

## Suggested implementation targets

Proposed area: `web/src/video_audio_translator_web/cloud/aws/a017.py`. Use descriptive module names within the established scaffold instead of duplicating a prerequisite's service. Focused automated coverage: `tests/aws/test_a017.py`; browser slices may use `web/client/tests/a017.spec.ts`. Deployment slices add IaC validation/plan assertions. Verification-only slices produce `web/migration-plan/aws/evidence/a017.md`.

## Tests and acceptance criteria

1. Do not trust environment owner/job ID alone.
2. duplicate task loses before model/data access.
3. narrow capability renewal.
4. Repeat the operation after a crash/replayed request and verify one accepted effect, preserved prior data and no foreign-owner access.

Run `python -m unittest discover -s tests/aws -p "test_a017.py"` after that suite exists, plus affected baseline regressions. For IaC run the pinned tool's formatting/validation/plan checks; for client changes run typecheck/build and the focused browser suite. Record commands, versions, fixtures, outcomes and skipped checks. Actual AWS scaling, IAM and restore assertions require an explicitly authorized sandbox execution; fakes alone do not satisfy them.

## Scope boundary

No production apply, provider charge or model download is implied by planning. Optional tasks are excluded from the initial release unless selected explicitly. Do not rewrite CLI/domain schemas, choose unapproved prices or add another queue/autoscaler. Split unrelated changes before implementation; keep IDs stable and update the master if a split is needed.
