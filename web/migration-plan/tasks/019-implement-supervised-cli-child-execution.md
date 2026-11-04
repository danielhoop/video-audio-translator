# T019 — Implement supervised CLI child execution

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T012](012-build-operator-user-configuration-policy.md), [T016](016-implement-authenticated-worker-protocol.md), [T017](017-implement-worker-mount-and-workspace-resolver.md), [T018](018-implement-resource-admission-and-fairness.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Execute approved CLI work in a separate process without web request blocking.

## Source context

[`gui_process.py`](../../../src/video_audio_translator/gui_process.py), [`gui_commands.py`](../../../src/video_audio_translator/gui_commands.py), [`cli.py`](../../../src/video_audio_translator/cli.py), [`dependencies.py`](../../../src/video_audio_translator/dependencies.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Build argv from typed specs and approved option mapping, never shell strings.
- Set stdin DEVNULL, pause never, auto-install false, private cwd/log paths and minimal environment without GUI transport.
- Drain output continuously with bounded memory and propagate exit/error context to coordinator..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/worker/cli_bridge.py, web/src/video_audio_translator_web/worker/process.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/worker/test_t019_implement_supervised_cli_child_execution.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/worker -p "test_t019_implement_supervised_cli_child_execution.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Spawn a real fake CLI that emits more output than pipe buffers and verify no deadlock.
2. Shell metacharacters remain inert values and unsafe argv/config fields are rejected.
3. Missing setup fails without prompting, package installation, model download or Tk display..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

