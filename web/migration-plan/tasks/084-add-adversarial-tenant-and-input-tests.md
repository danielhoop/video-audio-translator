# T084 — Add adversarial tenant and input tests

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T006](006-implement-safe-development-mock-sessions.md), [T007](007-implement-owner-scoped-repositories.md), [T008](008-implement-storage-keys-and-containment.md), [T010](010-implement-bounded-streaming-uploads.md), [T011](011-import-existing-json-and-related-files.md), [T014](014-persist-typed-job-submissions-and-idempotency.md), [T022](022-implement-durable-job-events-and-sse.md), [T023](023-implement-complete-artifact-group-publication.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T060](060-implement-authorized-media-proxies-and-captions.md), [T078](078-implement-deletion-and-garbage-collection.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Test user isolation beyond ordinary happy-path route tests.

## Source context

[`config_validation.py`](../../../src/video_audio_translator/config_validation.py), [`options.py`](../../../src/video_audio_translator/options.py), [`visual_review.py`](../../../src/video_audio_translator/visual_review.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Build table-driven attacks against every route/resource family with Alice/Bob and nested foreign IDs.
- Cover traversal/symlink/reparse, JSON path injection, executable config/SSRF, regex/body/range/image limits and CSRF/origin enforcement.
- Verify private caching/session switching and controlled error contents..

## Suggested implementation targets

- Proposed files: `tests/web/test_tenant_security.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t084_add_adversarial_tenant_and_input_tests.py`. Reuse an existing suite when appropriate.
- Run the focused tests and the actual deployment/evidence checks described below.

## Tests and acceptance criteria

1. All foreign list/detail/mutate/range/events/preview/import/cancel/export attempts fail without leakage.
2. Imported configs cannot execute scripts, install packages or fetch supplied URLs.
3. Limits bound malicious payload handling and tests run without models/network credentials..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

