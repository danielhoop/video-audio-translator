# T005 — Introduce principal and session contracts

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T004](004-implement-sqlite-metadata-migrations.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Make application identity independent of mock or OAuth providers.

## Source context

[`gui_history.py`](../../../src/video_audio_translator/gui_history.py), [`gui_settings.py`](../../../src/video_audio_translator/gui_settings.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Add immutable Principal with internal user UUID and an AuthProvider interface.
- Implement opaque hashed session tokens, expiry/revocation and issuer-subject mapping repository.
- Centralize route principal dependency and reserve separate worker actor identities..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/auth/principals.py, web/src/video_audio_translator_web/auth/sessions.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t005_introduce_principal_and_session_contracts.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t005_introduce_principal_and_session_contracts.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Changing an email/display name never changes user storage identity.
2. Same subject under two issuers maps to different external identities.
3. Expired/revoked sessions fail and raw session tokens never appear in DB dumps/logs..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

