# T075 — Build timing motion and playback UI

Status: planned

Release gate: C. Scope: this named screen, service or verification gate only.

## Dependencies

[T055](055-expose-visual-display-span-and-motion-edits.md), [T058](058-generate-browser-playable-speech-previews.md), [T059](059-generate-authoritative-frame-previews.md), [T060](060-implement-authorized-media-proxies-and-captions.md), [T070](070-build-visual-track-and-frame-browsers.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Review source/final playback and edit explicit visual occurrence timing.

## Source context

[`visual_video_preview.py`](../../../src/video_audio_translator/visual_video_preview.py), [`visual_extension.py`](../../../src/video_audio_translator/visual_extension.py), [`visual_timeline.py`](../../../src/video_audio_translator/visual_timeline.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add HTML video/audio controls, selected track/range/seek/speed and caption toggles.
- Show frame-local hide/extend/display spans and bounded motion endpoints through typed commands.
- Explain original versus proxy timeline and discard stale media/preview requests..

## Suggested implementation targets

- Proposed files: `web/client/src/review/visual/Playback.tsx`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t075-build-timing-motion-and-playback-ui.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Seek/ranged/rotated fixtures keep overlay/caption/audio coordinates aligned.
2. Source audio and TTS play in browser with no server audio device.
3. Rapid seek/edit/cancel ignores stale responses and invalid timeline edits retain drafts..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

