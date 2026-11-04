# T090 — Implement account linking and authenticated session lifecycle

Status: planned

Release gate: E (deferred OAuth work; identity seams are implemented in gate A). Scope: this named screen, service or verification gate only.

## Dependencies

[T089](089-implement-future-oidc-authorization-code-adapter.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Preserve private files when a testing user gains real login and define account lifecycle.

## Source context

[`gui_history.py`](../../../src/video_audio_translator/gui_history.py), [`language_config.py`](../../../src/video_audio_translator/language_config.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add explicit operator-authorized mock-user-to-OIDC identity link with audit and collision checks.
- Implement session expiry/rotation/revocation/logout and documented provider logout policy.
- Define disabled-user and deletion handling without email-based automatic merging..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/auth/linking.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t090_implement_account_linking_and_authenticated_session_lifecycle.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t090_implement_account_linking_and_authenticated_session_lifecycle.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Deliberate linking preserves internal UUID/projects while a matching email alone never links accounts.
2. Two issuers/subjects cannot claim an existing identity and failed linking leaves data untouched.
3. Disabled/logout/expired sessions cannot access artifacts, worker routes or event streams..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

