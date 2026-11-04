# T058 — Generate browser-playable speech previews

Status: planned

Release gate: B. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T018](018-implement-resource-admission-and-fairness.md), [T019](019-implement-supervised-cli-child-execution.md), [T023](023-implement-complete-artifact-group-publication.md), [T030](030-bridge-narration-synthesis-jobs.md), [T039](039-implement-asynchronous-review-effect-merging.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Generate original/TTS preview artifacts instead of playing audio on the server.

## Source context

[`speech_review_preview.py`](../../../src/video_audio_translator/speech_review_preview.py), [`speech_review_translation.py`](../../../src/video_audio_translator/speech_review_translation.py), [`audio_encoding.py`](../../../src/video_audio_translator/audio_encoding.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Reuse preparation/voice/translation logic without sounddevice and schedule bounded preview jobs.
- Encode browser-supported audio with source interval/speaker/config/revision identity and private cache.
- Support cancellation and discard stale results in contract, keeping GUI review translation CPU defaults..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/worker/previews/speech.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/worker/test_t058_generate_browser_playable_speech_previews.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/worker -p "test_t058_generate_browser_playable_speech_previews.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. No server sound device or Tk is needed to produce preview audio.
2. Newer edits invalidate preview selection and foreign cache keys cannot reveal audio.
3. Tiny consented/fake audio has correct interval/voice and cancelled previews do not replace current results..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

