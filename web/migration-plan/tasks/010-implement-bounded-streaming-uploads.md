# T010 — Implement bounded streaming uploads

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T009](009-add-project-crud-api.md), [T077](077-implement-quotas-and-retention-policy.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Upload local media to private server storage without loading the whole file into RAM.

## Source context

[`media.py`](../../../src/video_audio_translator/media.py), [`media_cut.py`](../../../src/video_audio_translator/media_cut.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Support declared media/image/JSON/SRT upload kinds with per-kind limits; probe media only, validate image dimensions, and send data documents through T011 import validation before use.
- Reserve quota and stream to attempt-specific incomplete files.
- Validate filename, declared/actual size, bounded media probing, supported streams and checksum before marking ready.
- Finalize atomically with metadata and recover/expire abandoned reservations..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/routes/uploads.py, web/src/video_audio_translator_web/uploads.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t010_implement_bounded_streaming_uploads.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t010_implement_bounded_streaming_uploads.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Oversize/chunked uploads stop at configured byte limits and never become ready assets.
2. Interrupted/invalid uploads release or reconcile reservations and preserve other assets.
3. Valid audio/video is owner-isolated and recorded hash matches streamed bytes..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

