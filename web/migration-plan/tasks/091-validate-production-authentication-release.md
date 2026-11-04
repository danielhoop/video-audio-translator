# T091 — Validate production authentication release

Status: planned

Release gate: E (deferred OAuth work; identity seams are implemented in gate A). Scope: this named screen, service or verification gate only.

## Dependencies

[T084](084-add-adversarial-tenant-and-input-tests.md), [T089](089-implement-future-oidc-authorization-code-adapter.md), [T090](090-implement-account-linking-and-authenticated-session-lifecycle.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Prove real-auth deployment cannot silently fall back to mock identities.

## Source context

[`interaction.py`](../../../src/video_audio_translator/interaction.py), [`README_dev.md`](../../../README_dev.md)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add mock-OIDC integration suite for discovery/JWKS/key rotation/callback replay and session/CSRF flows.
- Test production configuration, reverse-proxy cookie/origin settings and absence of development user selectors.
- Document operator issuer setup/account linking/recovery and run isolation tests with OIDC-derived Alice/Bob..

## Suggested implementation targets

- Proposed files: `tests/web/test_oidc_production.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t091_validate_production_authentication_release.py`. Reuse an existing suite when appropriate.
- Run the focused tests and the actual deployment/evidence checks described below.

## Tests and acceptance criteria

1. Production startup rejects mock mode and unauthenticated public routes reveal no user data.
2. Provider-derived sessions pass full cross-tenant/cookie/logout/CSRF suite.
3. Auth outage/revocation cannot grant anonymous mock access and deployment evidence records all checks..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

