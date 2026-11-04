# T067 — Build speech phrase review UI

Status: planned

Release gate: B. Scope: this named screen, service or verification gate only.

## Dependencies

[T040](040-expose-speech-translation-review-commands.md), [T057](057-implement-restart-safe-compensating-undo.md), [T058](058-generate-browser-playable-speech-previews.md), [T061](061-scaffold-typed-browser-client.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Port speech assessment/phrase actions with model/original/current distinctions.

## Source context

[`translation_review_ui.py`](../../../src/video_audio_translator/translation_review_ui.py), [`translation_review.py`](../../../src/video_audio_translator/translation_review.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add filters and virtualized phrase table with lineage, stale/error/unassessed states.
- Implement save-current/accept-model/reject-model/transfer/recover and draft-aware navigation.
- Show async save/translation/error/conflict and selected original/TTS previews..

## Suggested implementation targets

- Proposed files: `web/client/src/review/speech/`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t067-build-speech-phrase-review-ui.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Accept/reject action preserves raw replaced draft in recorded history.
2. Grouped corrections require explicit target mapping and cannot overwrite silently.
3. Reload reflects only committed status and stale assessments are clearly marked..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

