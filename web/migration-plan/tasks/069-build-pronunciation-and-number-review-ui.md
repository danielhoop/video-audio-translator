# T069 — Build pronunciation and number-review UI

Status: planned

Release gate: B. Scope: this named screen, service or verification gate only.

## Dependencies

[T044](044-expose-pronunciation-and-number-review-commands.md), [T058](058-generate-browser-playable-speech-previews.md), [T061](061-scaffold-typed-browser-client.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Port pronunciation/number candidates, context edits and preview controls.

## Source context

[`pronunciation_review.py`](../../../src/video_audio_translator/pronunciation_review.py), [`number_harmonization.py`](../../../src/video_audio_translator/number_harmonization.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add candidate filters, context navigation, manual pronunciation/ignore/accept and bounded transliterate/recheck actions.
- Show original versus prepared sentence with map/model/voice selection from capabilities.
- Save explicit sentence/map changes and preserve drafts when asynchronous results arrive..

## Suggested implementation targets

- Proposed files: `web/client/src/review/pronunciation/`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t069-build-pronunciation-and-number-review-ui.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Reviewed candidate decisions survive refresh/recheck.
2. Outdated preview/translation results never replace a newer editor draft.
3. Number contexts and original/TTS playback remain correctly aligned after sentence changes..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

