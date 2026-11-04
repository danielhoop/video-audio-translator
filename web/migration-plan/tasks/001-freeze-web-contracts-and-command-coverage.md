# T001 — Freeze web contracts and command coverage

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

None. See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Define versioned API/job/edit DTOs and the command-to-web coverage matrix before implementing routes.

## Source context

[`cli.py`](../../../src/video_audio_translator/cli.py), [`cli_defaults.py`](../../../src/video_audio_translator/cli_defaults.py), [`pipeline.py`](../../../src/video_audio_translator/pipeline.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Create lightweight web/contracts.py with discriminated request types and protocol version 1.
- Separate submitted options from effective options and preserve explicit-option provenance.
- Exclude owner IDs, raw paths, arbitrary argv and code-loading settings from public DTOs..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/contracts.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t001_freeze_web_contracts_and_command_coverage.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t001_freeze_web_contracts_and_command_coverage.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Round-trip valid run and single-stage requests without loading optional inference libraries.
2. Reject unknown job kinds, forbidden owner/path fields and incompatible protocol versions.
3. Assert every CLI command and alias has an explicit disposition in the coverage matrix..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

