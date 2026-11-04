# T017 — Implement worker mount and workspace resolver

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T008](008-implement-storage-keys-and-containment.md), [T012](012-build-operator-user-configuration-policy.md), [T016](016-implement-authenticated-worker-protocol.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Materialize portable jobs on hosts with different shared-drive mount paths.

## Source context

[`artifact_naming.py`](../../../src/video_audio_translator/artifact_naming.py), [`visual_review.py`](../../../src/video_audio_translator/visual_review.py), [`language_config.py`](../../../src/video_audio_translator/language_config.py), [`checkpoints.py`](../../../src/video_audio_translator/checkpoints.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Resolve logical storage keys through worker-local mount settings and explicit manifest bindings.
- Copy writable JSON/config dependencies into private attempt workspace and rebase known nested path fields while retaining provenance.
- Verify mount health, input hashes and protected read-only model/source locations before CLI launch..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/worker/workspace.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/worker/test_t017_implement_worker_mount_and_workspace_resolver.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/worker -p "test_t017_implement_worker_mount_and_workspace_resolver.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Windows-to-Linux and reverse fixtures resolve source/review/config dependencies.
2. Unmapped absolute path or foreign key fails before decoding.
3. Worker writes cannot mutate original uploads, active document heads or another attempt..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

