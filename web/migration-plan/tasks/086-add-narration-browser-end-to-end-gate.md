# T086 — Add narration browser end-to-end gate

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T025](025-bridge-full-run-pipeline-jobs.md), [T063](063-build-project-and-upload-screens.md), [T064](064-build-safe-job-configuration-forms.md), [T065](065-build-job-progress-cancel-and-retry-ui.md), [T076](076-build-result-download-and-export-ui.md), [T084](084-add-adversarial-tenant-and-input-tests.md), [T085](085-add-process-crash-and-concurrency-integration-tests.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Verify the first web release through real browser/API/worker boundaries.

## Source context

[`gui.py`](../../../src/video_audio_translator/gui.py), [`gui_commands.py`](../../../src/video_audio_translator/gui_commands.py), [`pipeline.py`](../../../src/video_audio_translator/pipeline.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Use two isolated browser contexts and actual spawned fake CLI stages with temporary server/storage.
- Automate upload/run/progress/reload/cancel/retry/download and source-stage recovery.
- Include session change, unsupported model, quota, conflict and storage-unavailable UI paths..

## Suggested implementation targets

- Proposed files: `web/client/tests/narration.spec.ts`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t086-add-narration-browser-end-to-end-gate.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Alice/Bob complete same-named pipelines with isolated downloads and no cached cross-user leakage.
2. Reload/reconnect never starts a duplicate job and failure preserves earlier stage download.
3. Typecheck/build/backend integration/browser suite all pass with recorded versions and no model downloads..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

