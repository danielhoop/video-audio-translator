# T066 — Build transcript and subtitle review UI

Status: planned

Release gate: B. Scope: this named screen, service or verification gate only.

## Dependencies

[T041](041-expose-transcript-corrections-and-language-tags.md), [T042](042-expose-edited-srt-synchronization.md), [T057](057-implement-restart-safe-compensating-undo.md), [T060](060-implement-authorized-media-proxies-and-captions.md), [T061](061-scaffold-typed-browser-client.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Review source segments and import corrected subtitles in the browser.

## Source context

[`transcript_review.py`](../../../src/video_audio_translator/transcript_review.py), [`srt_sync.py`](../../../src/video_audio_translator/srt_sync.py), [`output.py`](../../../src/video_audio_translator/output.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add paged/virtualized segment table, review evidence, text/speaker/language editor and selected-range playback hooks.
- Stage edits separately, save with revision preconditions and keep draft on conflict.
- Offer SRT parse/change preview before explicit apply and compensating undo..

## Suggested implementation targets

- Proposed files: `web/client/src/review/transcripts/`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t066-build-transcript-and-subtitle-review-ui.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Keyboard edit/save/navigation works without losing draft text.
2. Stale revision and malformed SRT remain visible with no false saved indicator.
3. Compact and full transcript fixtures display removed-passage evidence and correct source time offsets..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

