# T089 — Implement future OIDC authorization-code adapter

Status: planned

Release gate: E (deferred OAuth work; identity seams are implemented in gate A). Scope: this named screen, service or verification gate only.

## Dependencies

[T005](005-introduce-principal-and-session-contracts.md), [T006](006-implement-safe-development-mock-sessions.md), [T081](081-package-single-coordinator-deployment.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Replace mock authentication through the prepared principal seam when OAuth work is authorized.

## Source context

[`backend_registry.py`](../../../src/video_audio_translator/backend_registry.py), [`interaction.py`](../../../src/video_audio_translator/interaction.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Use vetted OIDC client library and operator-configured issuer/client/redirect settings with code+PKCE, state and nonce.
- Validate issuer/audience/signature/expiry and discovery/JWKS through trusted configuration with bounded refresh.
- Map issuer-subject to internal user and keep provider tokens server-side, never in browser storage..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/auth/oidc.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t089_implement_future_oidc_authorization_code_adapter.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t089_implement_future_oidc_authorization_code_adapter.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Mock issuer proves correct successful callback and existing principal/session contract.
2. Wrong state/nonce/issuer/audience/expired token and replayed code fail without creating a session.
3. Provider outage/key rotation is handled safely and mock routes remain unavailable in production..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

