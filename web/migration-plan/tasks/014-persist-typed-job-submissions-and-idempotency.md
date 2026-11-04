# T014 — Persist typed job submissions and idempotency

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T007](007-implement-owner-scoped-repositories.md), [T012](012-build-operator-user-configuration-policy.md), [T013](013-expose-safe-worker-aware-capabilities.md), [T077](077-implement-quotas-and-retention-policy.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Accept durable validated jobs whose owner/paths are supplied only by the server.

## Source context

[`pipeline_preflight.py`](../../../src/video_audio_translator/pipeline_preflight.py), [`cli_defaults.py`](../../../src/video_audio_translator/cli_defaults.py), [`language_support.py`](../../../src/video_audio_translator/language_support.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Persist versioned submitted/effective specs, input hashes/revisions and config snapshot.
- Add atomic owner/project-scoped idempotency keys and quota reservation.
- Return 202/job ID and reject stale inputs before enqueue..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/submission.py, web/src/video_audio_translator_web/routes/jobs.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t014_persist_typed_job_submissions_and_idempotency.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t014_persist_typed_job_submissions_and_idempotency.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Concurrent same-key/same-body submissions create exactly one job.
2. Same key with changed normalized body returns conflict.
3. Foreign inputs, stale heads, unsupported models and explicit device violations never enqueue..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

