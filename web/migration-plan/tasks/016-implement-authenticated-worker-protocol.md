# T016 — Implement authenticated worker protocol

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T003](003-add-optional-api-application-scaffold.md), [T004](004-implement-sqlite-metadata-migrations.md), [T005](005-introduce-principal-and-session-contracts.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Let local and future remote workers communicate only through versioned internal APIs.

## Source context

[`runtime_setup.py`](../../../src/video_audio_translator/runtime_setup.py), [`gpu.py`](../../../src/video_audio_translator/gpu.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Add provisioned worker credentials distinct from user sessions and capability registration.
- Implement claim/heartbeat/event/complete/fail DTOs and assignment-scoped authorization.
- Provide worker HTTP client with bounded retries for safe requests and protocol/code-version compatibility checks..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/worker/protocol.py, web/src/video_audio_translator_web/worker/client.py, web/src/video_audio_translator_web/routes/internal_workers.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/worker/test_t016_implement_authenticated_worker_protocol.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/worker -p "test_t016_implement_authenticated_worker_protocol.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. User cookies cannot invoke worker endpoints and worker tokens cannot browse user APIs.
2. Worker A cannot report for worker B's attempt or invent owner/storage roots.
3. Lost heartbeat/response retries do not duplicate accepted transitions and incompatible protocols are refused..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

