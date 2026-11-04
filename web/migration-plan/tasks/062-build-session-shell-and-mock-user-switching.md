# T062 — Build session shell and mock-user switching

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T006](006-implement-safe-development-mock-sessions.md), [T061](061-scaffold-typed-browser-client.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Display current identity and safe project navigation for testing multiple users.

## Source context

[`gui.py`](../../../src/video_audio_translator/gui.py), [`gui_settings.py`](../../../src/video_audio_translator/gui_settings.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add /me-driven shell, dev-only selector, logout and CSRF-aware requests.
- Clear principal-scoped query caches/drafts/subscriptions on identity change with unsaved draft confirmation.
- Hide mock selector outside development and never store authoritative owner IDs client-side..

## Suggested implementation targets

- Proposed files: `web/client/src/auth/, src/app/SessionShell.tsx`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t062-build-session-shell-and-mock-user-switching.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Two browser contexts stay isolated while switching mock users.
2. Switching/logout cannot display previous user's cached thumbnails/events.
3. Missing/revoked session returns to login state without redirect loops or lost saved work..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

