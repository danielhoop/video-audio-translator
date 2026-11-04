# T004 — Implement SQLite metadata migrations

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T003](003-add-optional-api-application-scaffold.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Create durable metadata tables and migration tooling while leaving domain content in JSON.

## Source context

[`checkpoints.py`](../../../src/video_audio_translator/checkpoints.py), [`translation_assessment.py`](../../../src/video_audio_translator/translation_assessment.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Implement CONTRACTS entities with foreign keys, ownership constraints and queue/idempotency indexes.
- Use local DB path, WAL, short transactions, connection lifecycle and bounded busy handling.
- Add schema_version migrations and an operator upgrade command with backup guidance..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/db.py, web/src/video_audio_translator_web/migrations/`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t004_implement_sqlite_metadata_migrations.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t004_implement_sqlite_metadata_migrations.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Fresh DB and repeat startup produce identical schema.
2. Upgrade a previous fixture preserving IDs and reject unsupported future schema.
3. Concurrent short writes either commit safely or return a bounded retryable error without lost rows..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

