# T077 — Implement quotas and retention policy

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T004](004-implement-sqlite-metadata-migrations.md), [T007](007-implement-owner-scoped-repositories.md), [T008](008-implement-storage-keys-and-containment.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Bound storage/queue/compute resources per owner with recoverable reservations.

## Source context

[`synthesis.py`](../../../src/video_audio_translator/synthesis.py), [`video_translation.py`](../../../src/video_audio_translator/video_translation.py), [`render_threads.py`](../../../src/video_audio_translator/render_threads.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add operator-configured bytes/duration/resolution/queue/concurrency/preview/output limits and user-visible remaining capacity.
- Reserve before streaming/enqueue and account for attempts/caches/intermediate/final bytes, enforcing runtime output caps.
- Reconcile reservations on crash and apply documented recovery/cache retention without deleting originals..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/quotas.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t077_implement_quotas_and_retention_policy.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t077_implement_quotas_and_retention_policy.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Concurrent uploads/jobs cannot both consume the same remaining quota.
2. Worker-generated oversized output fails without changing current heads.
3. Crashed reservations reconcile and retention preserves referenced revisions/originals and the promised recovery window..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

