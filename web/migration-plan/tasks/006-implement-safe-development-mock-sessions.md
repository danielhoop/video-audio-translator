# T006 — Implement safe development mock sessions

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T005](005-introduce-principal-and-session-contracts.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Allow trusted development testing as different users with no OAuth backend.

## Source context

[`interaction.py`](../../../src/video_audio_translator/interaction.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Provision Alice/Bob in a development issuer namespace.
- Add explicit opt-in dev session selection and /me/logout routes using normal session cookies.
- Enforce production startup rejection of mock mode, origin/CSRF rules and secure cookie settings appropriate to deployment..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/auth/mock.py, web/src/video_audio_translator_web/routes/auth.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t006_implement_safe_development_mock_sessions.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t006_implement_safe_development_mock_sessions.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Two independent browser/test contexts receive different stable principals.
2. Forged X-User-ID, owner payload and changed cookie cannot impersonate Bob.
3. Production mode rejects mock configuration and logout invalidates the session..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

