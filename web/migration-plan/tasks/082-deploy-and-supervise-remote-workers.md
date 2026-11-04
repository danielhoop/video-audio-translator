# T082 — Deploy and supervise remote workers

Status: planned

Release gate: D. Scope: this named screen, service or verification gate only.

## Dependencies

[T016](016-implement-authenticated-worker-protocol.md), [T017](017-implement-worker-mount-and-workspace-resolver.md), [T018](018-implement-resource-admission-and-fairness.md), [T019](019-implement-supervised-cli-child-execution.md), [T020](020-implement-cancellation-and-orphan-cleanup.md), [T081](081-package-single-coordinator-deployment.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Run workers on additional servers using the shared mount and coordinator API.

## Source context

[`gpu.py`](../../../src/video_audio_translator/gpu.py), [`runtime_setup.py`](../../../src/video_audio_translator/runtime_setup.py), [`render_processes.py`](../../../src/video_audio_translator/render_processes.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- Add remote worker service settings, registration credential rotation, health/version/mount checks and host-local model provisioning.
- Document distinct Windows/Linux roots and network/TLS/firewall requirements.
- Ensure disconnect/reconnect orphan cleanup, per-host resource slots and safe capability withdrawal..

## Suggested implementation targets

- Proposed files: `web/deployment/workers/`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t082_deploy_and_supervise_remote_workers.py`. Reuse an existing suite when appropriate.
- Run the focused tests and the actual deployment/evidence checks described below.

## Tests and acceptance criteria

1. Two worker hosts claim different eligible jobs and never open metadata.sqlite3 remotely.
2. Revoked credentials and wrong mount/protocol prevent new claims.
3. Reconnect cleans stale child trees before new GPU work and does not accept old-fence publication..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

