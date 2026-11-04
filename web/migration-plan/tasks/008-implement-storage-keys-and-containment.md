# T008 — Implement storage keys and containment

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T007](007-implement-owner-scoped-repositories.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Resolve private storage through logical keys and prevent path escape.

## Source context

[`artifact_naming.py`](../../../src/video_audio_translator/artifact_naming.py), [`output.py`](../../../src/video_audio_translator/output.py), [`visual_review_frames.py`](../../../src/video_audio_translator/visual_review_frames.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Add Storage interface with safe root-relative keys and private user/project builders.
- Validate resolved containment and reject symlink/reparse escape, traversal, drive/UNC names, ADS and unsafe filenames.
- Keep display names separate from storage keys and support configurable Windows/Linux roots..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/storage.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t008_implement_storage_keys_and_containment.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t008_implement_storage_keys_and_containment.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Traversal and encoded/double-encoded separators never access a sibling user.
2. Symlink/reparse escape fixtures fail on supported OS or explicitly skip platform-only setup.
3. Same logical key resolves under different mount roots and names with safe Unicode remain usable..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

