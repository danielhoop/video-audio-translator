# T023 — Implement complete artifact group publication

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T008](008-implement-storage-keys-and-containment.md), [T015](015-implement-queue-claims-and-fenced-leases.md), [T017](017-implement-worker-mount-and-workspace-resolver.md), [T021](021-add-structured-cli-lifecycle-events.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Expose results only after complete validated manifests and coordinator publication.

## Source context

[`output.py`](../../../src/video_audio_translator/output.py), [`synthesis.py`](../../../src/video_audio_translator/synthesis.py), [`video_translation.py`](../../../src/video_audio_translator/video_translation.py), [`muxing.py`](../../../src/video_audio_translator/muxing.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Validate candidate containment, sizes/hashes/schema and current attempt fence.
- Publish immutable coordinator-owned revision sets and advance DB heads atomically after file preparation.
- Keep worker-writable candidates separate from accepted bytes and reject stale head promotion..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/artifacts/publication.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t023_implement_complete_artifact_group_publication.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t023_implement_complete_artifact_group_publication.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Inject failure between every JSON/SRT/media/report write and ensure no mixed group is visible.
2. Mutating attempt files after submission cannot mutate accepted results.
3. Duplicate/stale completion is harmless and old-source output is historical rather than silently current..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

