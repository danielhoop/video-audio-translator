# T076 — Build result download and export UI

Status: planned

Release gate: A. Scope: this named screen, service or verification gate only.

## Dependencies

[T023](023-implement-complete-artifact-group-publication.md), [T060](060-implement-authorized-media-proxies-and-captions.md), [T061](061-scaffold-typed-browser-client.md), [T065](065-build-job-progress-cancel-and-retry-ui.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Download complete authorized result groups and portable JSON bundles.

## Source context

[`artifact_naming.py`](../../../src/video_audio_translator/artifact_naming.py), [`output.py`](../../../src/video_audio_translator/output.py), [`synthesis.py`](../../../src/video_audio_translator/synthesis.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). New browser/server paths are targets from the architecture, not existing applications.

## Implementation details

- List outputs by logical type/language/voice/report and source revision, including earlier successful stages.
- Provide JSON/SRT/M4A/MP4 and manifest-based portable export with explicit selected dependencies.
- Show historical/stale/failed/unavailable artifacts honestly and avoid public permanent links..

## Suggested implementation targets

- Proposed files: `web/client/src/artifacts/`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `web/client/tests/t076-build-result-download-and-export-ui.spec.ts`. Reuse an existing suite when appropriate.
- Run the client typecheck/build and its focused browser/component test script.

## Tests and acceptance criteria

1. Only complete registered artifacts appear as ready downloads.
2. Browser cannot fetch a foreign artifact via altered ID/range/export dependency.
3. Export round-trips through import without leaking absolute paths or including unselected sibling files..

Record exact commands/results and skipped infrastructure checks with the verification evidence template. Use deterministic fixtures and fake inference in ordinary CI. Infrastructure/inference checks require actual execution to claim success; no automatic downloads or provider calls are authorized by this planning document.

## Scope boundary

Keep domain behavior in Python/CLI services and keep unrelated changes intact. Do not build an alternative backend, expose arbitrary CLI flags, or mark planned dependencies complete. Preserve the documented mock-versus-production and owner isolation boundaries.

