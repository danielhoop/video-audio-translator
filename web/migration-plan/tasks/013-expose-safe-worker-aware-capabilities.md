# T013 — Expose safe worker-aware capabilities

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T012](012-build-operator-user-configuration-policy.md), [T016](016-implement-authenticated-worker-protocol.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

List approved options/models/languages/voices without inference or setup.

## Source context

[`backend_registry.py`](../../../src/video_audio_translator/backend_registry.py), [`language_support.py`](../../../src/video_audio_translator/language_support.py), [`synthesis.py`](../../../src/video_audio_translator/synthesis.py), [`config_validation.py`](../../../src/video_audio_translator/config_validation.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Produce DTOs from registries/defaults and option declarations with public labels and bounds.
- Combine configured support with provisioned healthy worker capabilities.
- Include ranked voice arrays, selected-device support and explicit setup-required states without local paths..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/capabilities.py, web/src/video_audio_translator_web/routes/capabilities.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t013_expose_safe_worker_aware_capabilities.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t013_expose_safe_worker_aware_capabilities.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Capability listing never loads a model, downloads or imports Tk.
2. Unsupported language pairs/voices are rejected consistently with CLI validators.
3. Worker loss changes availability without silently switching a requested device/backend..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

