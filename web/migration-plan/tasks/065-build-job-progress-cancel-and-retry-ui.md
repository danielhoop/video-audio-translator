# T065 — Build job progress cancel and retry UI

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T020](020-implement-cancellation-and-orphan-cleanup.md), [T022](022-implement-durable-job-events-and-sse.md), [T024](024-reconcile-interrupted-jobs-and-publication.md), [T064](064-build-safe-job-configuration-forms.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Monitor durable jobs across navigation/reconnect and expose explicit recovery actions.

## Source context

[`gui_process.py`](../../../src/video_audio_translator/gui_process.py), [`gui.py`](../../../src/video_audio_translator/gui.py), [`stage_warnings.py`](../../../src/video_audio_translator/stage_warnings.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Show stage/progress/warnings, queued/running/publishing/terminal states and completed earlier-stage artifacts.
- Connect SSE with replay/poll fallback and bounded display logs.
- Add cancel/retry controls respecting authoritative state and explicit device/setup guidance..

## Suggested implementation targets

- Proposed files: `web/client/src/jobs/JobMonitor.tsx`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t065-build-job-progress-cancel-and-retry-ui.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Closing/reopening screen shows current job without restarting processing.
2. Event replay/noisy logs keep UI responsive and terminal status is accurate.
3. Cancel/completion races and setup failures show correct actions, with no false a100-percent success..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

