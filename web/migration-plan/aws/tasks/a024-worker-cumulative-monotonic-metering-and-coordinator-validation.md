# a024 — Worker cumulative monotonic metering and coordinator validation

Status: planned. Phase: metering/verification. One focused implementation/review slice.

## Dependencies

[a017](a017-one-time-bootstrap-assigned-execution-permit-and-file-access-broker.md), [a023](a023-financial-schema-immutable-rates-quote-acceptance-and-ledger-constraints.md), [T021](../../tasks/021-add-structured-cli-lifecycle-events.md).

## Requirement

Worker cumulative monotonic metering and coordinator validation. Retain canonical domain JSON, internal owner UUIDs and the existing CLI behavior.

## Source context

Read [architecture](../AWS-ARCHITECTURE.md), [decisions/protocols](../AWS-DECISIONS.md), [files](../AWS-FILES.md), [worker lifecycle](../AWS-WORKER-LIFECYCLE.md), [billing](../AWS-METERING-BILLING.md), and [verification](../AWS-VERIFICATION.md). Prerequisites link the specific baseline services to reuse. Existing source entry points are [cli.py](../../../../src/video_audio_translator/cli.py), [pipeline.py](../../../../src/video_audio_translator/pipeline.py), [checkpoints.py](../../../../src/video_audio_translator/checkpoints.py) and [output.py](../../../../src/video_audio_translator/output.py).

## Implementation details

- Emit cumulative monotonic execution and stage markers per new meter_run_id.
- Validate receipts against permits, sequence and plausible time, retaining rejected evidence.

- Persist owner/job/attempt/operation correlation and protocol/policy versions where applicable. Reject untrusted executable/path/role overrides; use server-resolved manifests and allowlists.
- Use the shared failure, credential, funding and publication contracts; report unsupported setup/capacity explicitly. Never infer cloud success from an in-memory notification alone.

## Suggested implementation targets

Proposed area: `web/src/video_audio_translator_web/cloud/aws/a024.py`. Use descriptive module names within the established scaffold instead of duplicating a prerequisite's service. Focused automated coverage: `tests/aws/test_a024.py`; browser slices may use `web/client/tests/a024.spec.ts`. Deployment slices add IaC validation/plan assertions. Verification-only slices produce `web/migration-plan/aws/evidence/a024.md`.

## Tests and acceptance criteria

1. Duplicates/reordering/restart/wall-clock jumps.
2. reject impossible deltas.
3. record phases separately.
4. Repeat the operation after a crash/replayed request and verify one accepted effect, preserved prior data and no foreign-owner access.

Run `python -m unittest discover -s tests/aws -p "test_a024.py"` after that suite exists, plus affected baseline regressions. For IaC run the pinned tool's formatting/validation/plan checks; for client changes run typecheck/build and the focused browser suite. Record commands, versions, fixtures, outcomes and skipped checks. Actual AWS scaling, IAM and restore assertions require an explicitly authorized sandbox execution; fakes alone do not satisfy them.

## Scope boundary

No production apply, provider charge or model download is implied by planning. Optional tasks are excluded from the initial release unless selected explicitly. Do not rewrite CLI/domain schemas, choose unapproved prices or add another queue/autoscaler. Split unrelated changes before implementation; keep IDs stable and update the master if a split is needed.
