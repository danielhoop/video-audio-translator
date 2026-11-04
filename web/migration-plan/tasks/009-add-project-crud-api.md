# T009 — Add project CRUD API

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T006](006-implement-safe-development-mock-sessions.md), [T007](007-implement-owner-scoped-repositories.md), [T008](008-implement-storage-keys-and-containment.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Create and browse owner-specific projects without exposing filesystem discovery.

## Source context

[`gui_discovery.py`](../../../src/video_audio_translator/gui_discovery.py), [`gui_history.py`](../../../src/video_audio_translator/gui_history.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Implement create/list/detail/rename with pagination and stable IDs.
- Create managed directories through Storage and preserve display names independently.
- Keep deletion as a tombstone request serviced by the deletion task..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/routes/projects.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t009_add_project_crud_api.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t009_add_project_crud_api.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Alice/Bob can create identically named projects with distinct IDs/roots.
2. Renaming changes no storage identity or artifact references.
3. Pagination is deterministic and foreign project reads/renames return not-found..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

