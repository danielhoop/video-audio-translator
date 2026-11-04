# T015 — Implement queue claims and fenced leases

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T004](004-implement-sqlite-metadata-migrations.md), [T014](014-persist-typed-job-submissions-and-idempotency.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Make job ownership durable and safe under concurrent claimers and stale workers.

## Source context

[`checkpoints.py`](../../../src/video_audio_translator/checkpoints.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Implement transactional queued-to-running claim with attempt UUID, monotonic fence and lease.
- Add heartbeat, attempt terminal transitions and conditional coordinator publication authority.
- Define interrupted/retry transitions and reject obsolete tokens without relying on file locks..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/queue.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/worker/test_t015_implement_queue_claims_and_fenced_leases.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/worker -p "test_t015_implement_queue_claims_and_fenced_leases.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Two simultaneous claimers obtain a job at most once for its current attempt.
2. Expired attempt callbacks cannot publish or mutate a new attempt.
3. Restart reconstructs queue state and terminal transitions are idempotent..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

