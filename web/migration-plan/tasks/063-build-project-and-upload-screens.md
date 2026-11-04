# T063 — Build project and upload screens

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T009](009-add-project-crud-api.md), [T010](010-implement-bounded-streaming-uploads.md), [T011](011-import-existing-json-and-related-files.md), [T062](062-build-session-shell-and-mock-user-switching.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Let users create projects and upload/import their own files.

## Source context

[`gui_discovery.py`](../../../src/video_audio_translator/gui_discovery.py), [`gui.py`](../../../src/video_audio_translator/gui.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add project rename/delete-request controls with visible pending deletion state.
- Add owner project list/detail, file picker, streamed upload progress/cancel and capacity feedback.
- Support explicit JSON/media/config binding for imports with validation details.
- Render original names as text and treat upload completion as distinct from media validation..

## Suggested implementation targets

- Proposed files: `web/client/src/projects/, src/uploads/`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t063-build-project-and-upload-screens.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. A normal upload/import flow yields ready private assets and linked documents.
2. Interrupted/oversize/invalid uploads display recoverable state and never start inference.
3. HTML-like filenames are escaped and Bob cannot select Alice's asset through modified browser requests..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

