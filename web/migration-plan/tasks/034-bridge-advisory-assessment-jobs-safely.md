# T034 — Bridge advisory assessment jobs safely

Status: planned

Release gate: B. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T019](019-implement-supervised-cli-child-execution.md), [T021](021-add-structured-cli-lifecycle-events.md), [T023](023-implement-complete-artifact-group-publication.md), [T080](080-implement-private-logs-audit-and-operational-metrics.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Offer assessment only through operator-approved provider execution policy.

## Source context

[`translation_assessment.py`](../../../src/video_audio_translator/translation_assessment.py), [`assessment_adapters/codex.py`](../../../src/video_audio_translator/assessment_adapters/codex.py), [`backends/codex.py`](../../../src/video_audio_translator/backends/codex.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Disable external/provider adapters by default and reject uploaded script/adapter-directory selection.
- For enabled service adapters isolate credentials/home, record disclosure/cost consent and reservation, preserve request/result evidence.
- Reuse strict IDs, source lineage, cache identities and bounded application retry semantics separately from infrastructure retry..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/adapters/assessment.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t034_bridge_advisory_assessment_jobs_safely.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t034_bridge_advisory_assessment_jobs_safely.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Fake adapter malformed/missing/duplicate IDs fail without losing prior successful batches.
2. No user's request can execute arbitrary Python or inherit a developer's personal credentials.
3. Uncertain provider timeout is explicit and retry does not exceed configured reservation..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

