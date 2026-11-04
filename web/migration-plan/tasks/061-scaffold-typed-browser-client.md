# T061 — Scaffold typed browser client

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T001](001-freeze-web-contracts-and-command-coverage.md), [T003](003-add-optional-api-application-scaffold.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Create the static browser application and shared typed API access.

## Source context

[`gui.py`](../../../src/video_audio_translator/gui.py), [`gui_commands.py`](../../../src/video_audio_translator/gui_commands.py), [`pyproject.toml`](../../../pyproject.toml)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add web/client TypeScript/React scaffold with pinned lockfile and documented package manager.
- Generate or verify API types from server schemas and centralize credentials/error/cancellation handling.
- Add typecheck/build/unit/browser-test scripts, accessible component primitives and same-origin development proxy..

## Suggested implementation targets

- Proposed files: `web/client/package.json, src/api/, src/app/`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t061-scaffold-typed-browser-client.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Production build serves from a configurable prefix without a second app server.
2. Typecheck detects a deliberately incompatible API fixture.
3. Session/network/validation errors map to typed states and no secrets/server paths enter compiled config..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

