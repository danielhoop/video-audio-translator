# T022 — Implement durable job events and SSE

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T015](015-implement-queue-claims-and-fenced-leases.md), [T016](016-implement-authenticated-worker-protocol.md), [T021](021-add-structured-cli-lifecycle-events.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Deliver reconnectable private progress without backpressuring workers.

## Source context

[`progress.py`](../../../src/video_audio_translator/progress.py), [`stage_warnings.py`](../../../src/video_audio_translator/stage_warnings.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Persist bounded sequenced coordinator events with attempt IDs and replay cursors.
- Expose authorized SSE plus polling, Last-Event-ID and explicit expired-history reset.
- Separate private raw logs from safe structured messages and rate-limit/truncate noise..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/events.py, web/src/video_audio_translator_web/routes/events.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t022_implement_durable_job_events_and_sse.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t022_implement_durable_job_events_and_sse.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. A disconnected/slow browser cannot stall a fake stdout-flood worker.
2. Reconnect yields terminal status and no duplicate applied event IDs.
3. Foreign event streams/log IDs fail and secret/absolute-path fixtures are redacted..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

