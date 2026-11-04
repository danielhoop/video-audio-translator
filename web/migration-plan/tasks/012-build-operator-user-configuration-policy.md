# T012 — Build operator/user configuration policy

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T001](001-freeze-web-contracts-and-command-coverage.md), [T008](008-implement-storage-keys-and-containment.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Reuse real configuration semantics while restricting web users to safe data options.

## Source context

[`backend_registry.py`](../../../src/video_audio_translator/backend_registry.py), [`cli_defaults.py`](../../../src/video_audio_translator/cli_defaults.py), [`config_validation.py`](../../../src/video_audio_translator/config_validation.py), [`options.py`](../../../src/video_audio_translator/options.py), [`config.json`](../../../src/video_audio_translator/config.json)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Allowlist approved IDs/options and immutable operator registry settings.
- Snapshot effective layered config using current global/project/metadata/arguments precedence and RUN_DEFAULT_SOURCES.
- Override all install/download/pause/GUI policies server-side and reject external scripts, URLs and arbitrary paths even in nested imported config..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/config_policy.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t012_build_operator_user_configuration_policy.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t012_build_operator_user_configuration_policy.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. User config cannot change adapter import, requirements, executable, model URL/path or environment.
2. Explicit stage device options retain CLI precedence and invalid backend options use existing validators.
3. Unsafe defaults cannot re-enable stdin prompts, auto-install or a GUI..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

