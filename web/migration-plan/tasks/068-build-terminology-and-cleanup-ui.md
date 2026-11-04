# T068 — Build terminology and cleanup UI

Status: planned

Release gate: B. Scope: this named screen, service or verification gate only.

## Dependencies

[T043](043-expose-terminology-and-cleanup-commands.md), [T061](061-scaffold-typed-browser-client.md), [T067](067-build-speech-phrase-review-ui.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Review project terms and data-only cleanup independently of phrase approval.

## Source context

[`terminology_ui.py`](../../../src/video_audio_translator/terminology_ui.py), [`translation_review_ui.py`](../../../src/video_audio_translator/translation_review_ui.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add term filters/search/context and approve/reject/edit controls with revision-aware saves.
- Expose ambiguity/multiple-match evidence and directional source-target scope.
- Add bounded cleanup editor from approved DTOs and refresh dependent phrase suggestions..

## Suggested implementation targets

- Proposed files: `web/client/src/review/terms/`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t068-build-terminology-and-cleanup-ui.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Term-only approval does not mark a phrase done.
2. Concurrent config edits retain draft and show conflict.
3. Existing/model/user wording and ambiguous integration evidence remain distinguishable..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

