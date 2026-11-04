# T003 — Add optional API application scaffold

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T001](001-freeze-web-contracts-and-command-coverage.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Add a thin web application without changing CLI installation requirements.

## Source context

[`pyproject.toml`](../../../pyproject.toml), [`__main__.py`](../../../src/video_audio_translator/__main__.py), [`backend_registry.py`](../../../src/video_audio_translator/backend_registry.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Add an optional `video-audio-translator-web` entry point; worker execution uses a separate `video-audio-translator-worker` entry point implemented with T016/T019. Existing processing command forms remain unchanged.
- Create a separate `web/pyproject.toml` for the web package and its dependencies, and an application factory under `web/src/video_audio_translator_web/`. Install the CLI distribution as a dependency; do not add web dependencies to the CLI package.
- Add operator settings for local DB, shared storage, origin, mock mode and limits.
- Add minimal health endpoint, lifespan cleanup and test factory with dependency injection..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/app.py, web/src/video_audio_translator_web/settings.py, web/pyproject.toml`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t003_add_optional_api_application_scaffold.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t003_add_optional_api_application_scaffold.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Existing CLI help and validate-config run without web dependencies.
2. API startup/health loads no torch, Whisper, ONNX weights or Tk.
3. Invalid roots/origin settings fail clearly and the app shuts down cleanly..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

