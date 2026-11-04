# a035 — Real cloud scale-zero/saturation/drain integration

Status: planned. Phase: metering/verification. One focused implementation/review slice.

## Dependencies

[a010](a010-worker-hydration-local-scratch-and-known-path-rebasing.md), [a011](a011-periodic-complete-recovery-clip-journal-synchronization.md), [a020](a020-saturation-quotas-startup-watchdogs-queue-reasons-and-platform-spend-controls.md), [a021](a021-scale-in-drain-zero-capacity-evidence-and-idle-cost-alarms.md), [a032](a032-deploy-control-plane-static-client-db-connections-and-supervised-loops.md), [a100](a100-validate-elastic-capacity-and-saturation-contracts.md).

## Requirement

Real cloud scale-zero/saturation/drain integration. Retain canonical domain JSON, internal owner UUIDs and the existing CLI behavior.

## Source context

Read [architecture](../AWS-ARCHITECTURE.md), [decisions/protocols](../AWS-DECISIONS.md), [files](../AWS-FILES.md), [worker lifecycle](../AWS-WORKER-LIFECYCLE.md), [billing](../AWS-METERING-BILLING.md), and [verification](../AWS-VERIFICATION.md). Prerequisites link the specific baseline services to reuse. Existing source entry points are [cli.py](../../../../src/video_audio_translator/cli.py), [pipeline.py](../../../../src/video_audio_translator/pipeline.py), [checkpoints.py](../../../../src/video_audio_translator/checkpoints.py) and [output.py](../../../../src/video_audio_translator/output.py).

## Implementation details

- Run actual zero-to-multiple-worker demand beyond one GPU slot.
- Record startup, saturation reason, cancellation, instance lifetime and eventual scale-in.

- Persist owner/job/attempt/operation correlation and protocol/policy versions where applicable. Reject untrusted executable/path/role overrides; use server-resolved manifests and allowlists.
- Use the shared failure, credential, funding and publication contracts; report unsupported setup/capacity explicitly. Never infer cloud success from an in-memory notification alone.

## Suggested implementation targets

Proposed area: `web/src/video_audio_translator_web/cloud/aws/a035.py`. Use descriptive module names within the established scaffold instead of duplicating a prerequisite's service. Focused automated coverage: `tests/aws/test_a035.py`; browser slices may use `web/client/tests/a035.spec.ts`. Deployment slices add IaC validation/plan assertions. Verification-only slices produce `web/migration-plan/aws/evidence/a035.md`.

## Tests and acceptance criteria

1. Two owners beyond one GPU host, capacity limits, startup failure, cancellation and return to zero with actual evidence.
2. Repeat the operation after a crash/replayed request and verify one accepted effect, preserved prior data and no foreign-owner access.

Run `python -m unittest discover -s tests/aws -p "test_a035.py"` after that suite exists, plus affected baseline regressions. For IaC run the pinned tool's formatting/validation/plan checks; for client changes run typecheck/build and the focused browser suite. Record commands, versions, fixtures, outcomes and skipped checks. Actual AWS scaling, IAM and restore assertions require an explicitly authorized sandbox execution; fakes alone do not satisfy them.

## Scope boundary

No production apply, provider charge or model download is implied by planning. Optional tasks are excluded from the initial release unless selected explicitly. Do not rewrite CLI/domain schemas, choose unapproved prices or add another queue/autoscaler. Split unrelated changes before implementation; keep IDs stable and update the master if a split is needed.
