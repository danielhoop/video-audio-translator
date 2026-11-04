# T029 — Bridge speech preparation jobs

Status: planned

Release gate: A. Scope: one independently reviewable implementation slice; split further before implementation if it requires unrelated features.

## Dependencies

[T019](019-implement-supervised-cli-child-execution.md), [T021](021-add-structured-cli-lifecycle-events.md), [T023](023-implement-complete-artifact-group-publication.md) See [MASTER](../MASTER.md) for links and ordering.

## Requirement

Prepare synthesis_text on a new managed revision using approved pronunciation data.

## Source context

[`pronunciation.py`](../../../src/video_audio_translator/pronunciation.py), [`piper_text.py`](../../../src/video_audio_translator/piper_text.py), [`language_config.py`](../../../src/video_audio_translator/language_config.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Source paths are relative to this task file; inspect the current implementation before editing.

## Implementation details

- Reuse exact normalized language maps and override precedence against captured config revision.
- Preserve original text/times/SRT, selected map metadata and nonrecursive longest-first replacements.
- Ensure run preparation uses same translated JSON in its private workspace without a separate speech-document product..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/adapters/preparation.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t029_bridge_speech_preparation_jobs.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t029_bridge_speech_preparation_jobs.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. prepare-speech needs no inference packages/model downloads and preserves SRT.
2. Missing language/invalid map fails before publication.
3. Saved synthesis_text is consumed once and explicit standalone map behavior matches CLI rules..

Add focused automated tests for these behaviors, including the failure cases. Use synthetic fixtures/fake inference unless the criterion explicitly requires real infrastructure. Run relevant existing domain regressions. Record exact commands/results and skipped checks using the verification evidence template.

## Scope boundary

Keep CLI/desktop contracts, domain JSON and unrelated user changes intact. Do not implement future OAuth, another storage/queue system, or adjacent UI features unless this task explicitly requires them. A reviewer must verify the acceptance behavior independently before marking complete.

