# T035 — Bridge safe auxiliary commands

Status: planned

Release gate: B. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T012](012-build-operator-user-configuration-policy.md), [T019](019-implement-supervised-cli-child-execution.md), [T021](021-add-structured-cli-lifecycle-events.md), [T023](023-implement-complete-artifact-group-publication.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Cover non-GUI utilities and define operator-only diagnostics.

## Source context

[`config_mirror.py`](../../../src/video_audio_translator/config_mirror.py), [`srt_sync.py`](../../../src/video_audio_translator/srt_sync.py), [`transcript_review.py`](../../../src/video_audio_translator/transcript_review.py), [`cli.py`](../../../src/video_audio_translator/cli.py), [`correct_srt.py`](../../../correct_srt.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Expose owner-scoped reports, correct-SRT and safe movie/review-settings mirroring through typed bindings.
- Keep validate-config/check-gpu and global-config mirroring operator-only, with sanitized readiness available through capabilities.
- Never discover arbitrary server siblings and preserve standalone script semantics..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/jobs/adapters/utilities.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t035_bridge_safe_auxiliary_commands.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t035_bridge_safe_auxiliary_commands.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Reports/SRT correction leave source files unchanged until an explicit managed revision commit.
2. Mirroring cannot modify global model/runtime/code configuration.
3. Command coverage includes aliases and diagnostics with an explicit allowed/denied/operator route..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

