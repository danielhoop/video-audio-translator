# T007 — Implement owner-scoped repositories

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T004](004-implement-sqlite-metadata-migrations.md), [T005](005-introduce-principal-and-session-contracts.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Enforce tenant ownership for all metadata access, including nested resources.

## Source context

[`language_config.py`](../../../src/video_audio_translator/language_config.py), [`gui_discovery.py`](../../../src/video_audio_translator/gui_discovery.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Require a principal/owner scope in user-facing repository methods.
- Validate project/asset/document/job/operation ancestry rather than filtering only top-level lists.
- Return indistinguishable not-found errors for foreign and nonexistent IDs..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/repositories.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t007_implement_owner_scoped_repositories.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t007_implement_owner_scoped_repositories.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Alice cannot list/read/update Bob's project, child artifact, job or operation.
2. A foreign child ID nested in Alice's valid project is rejected.
3. Missing scope cannot invoke a user-facing repository query..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

