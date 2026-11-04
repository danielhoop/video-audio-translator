# T064 — Build safe job configuration forms

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T013](013-expose-safe-worker-aware-capabilities.md), [T014](014-persist-typed-job-submissions-and-idempotency.md), [T061](061-scaffold-typed-browser-client.md), [T063](063-build-project-and-upload-screens.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Expose approved stage/run options without exposing arbitrary CLI inputs.

## Source context

[`gui_commands.py`](../../../src/video_audio_translator/gui_commands.py), [`gui_help.py`](../../../src/video_audio_translator/gui_help.py), [`cli_defaults.py`](../../../src/video_audio_translator/cli_defaults.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Render capability-backed common forms for run and single-stage jobs with advanced typed backend options.
- Show inherited/effective defaults and explicit stage hardware precedence, required target and unsupported choices.
- Submit idempotent typed requests with explicit new-version/replace intent, never arbitrary command strings..

## Suggested implementation targets

- Proposed files: `web/client/src/jobs/JobForm.tsx`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t064-build-safe-job-configuration-forms.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Form submissions match backend DTOs and preserve omitted versus explicit values.
2. Unsupported pair/voice/device and invalid bounds are surfaced before enqueue.
3. Double-click/retry after response loss creates one job and raw paths/install/script fields are absent..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

