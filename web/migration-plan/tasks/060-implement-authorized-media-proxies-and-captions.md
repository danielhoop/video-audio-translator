# T060 — Implement authorized media proxies and captions

Status: planned

Release gate: A. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T008](008-implement-storage-keys-and-containment.md), [T023](023-implement-complete-artifact-group-publication.md), [T031](031-bridge-mux-jobs.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Deliver seekable media and derived captions without assuming all uploaded codecs play in browsers.

## Source context

[`media.py`](../../../src/video_audio_translator/media.py), [`media_cut.py`](../../../src/video_audio_translator/media_cut.py), [`output.py`](../../../src/video_audio_translator/output.py), [`visual_video_preview.py`](../../../src/video_audio_translator/visual_video_preview.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Add owner-authorized single-range/conditional content delivery and bounded multi-range policy.
- Generate playback proxy/selected-track audio when codecs need it, retaining original/time mapping.
- Derive WebVTT from existing subtitle layout with escaping and protected private cache headers..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/media_delivery.py, web/src/video_audio_translator_web/worker/previews/proxy.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t060_implement_authorized_media_proxies_and_captions.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t060_implement_authorized_media_proxies_and_captions.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Authorized range returns correct 206 bytes and invalid range gets bounded 416 behavior.
2. Foreign ranges/conditional requests reveal no bytes or file metadata.
3. Nonbrowser codec fixture selects proxy and ranged captions align to original/source offsets..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

