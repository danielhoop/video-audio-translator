# T080 — Implement private logs audit and operational metrics

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T003](003-add-optional-api-application-scaffold.md), [T005](005-introduce-principal-and-session-contracts.md), [T015](015-implement-queue-claims-and-fenced-leases.md), [T022](022-implement-durable-job-events-and-sse.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Make failures diagnosable without exposing user content or credentials.

## Source context

[`stage_warnings.py`](../../../src/video_audio_translator/stage_warnings.py), [`gui_history.py`](../../../src/video_audio_translator/gui_history.py), [`gpu_errors.py`](../../../src/video_audio_translator/gpu_errors.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add request/job/attempt/operation correlation and structured state/security audit.
- Redact tokens, provider environment, absolute paths and text payloads from shared/operator summaries by default.
- Expose bounded admin metrics for queue/GPU/disk/mount/errors and private owner diagnostics with retention..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/audit.py, web/src/video_audio_translator_web/metrics.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t080_implement_private_logs_audit_and_operational_metrics.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t080_implement_private_logs_audit_and_operational_metrics.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Secret/text/path fixtures do not appear in normal logs/API errors.
2. Foreign log/events/artifact IDs remain inaccessible.
3. Queue/lease/storage failures carry correlation IDs and metrics without high-cardinality transcript labels..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

