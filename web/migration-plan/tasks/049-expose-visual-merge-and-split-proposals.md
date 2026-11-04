# T049 — Expose visual merge and split proposals

Status: planned

Release gate: C. Scope: one domain operation family, shared service or transport slice; keep browser UI in its separate task.

## Dependencies

[T036](036-extract-visual-domain-session-from-tk-imports.md), [T038](038-implement-revisioned-domain-save-coordinator.md), [T045](045-expose-paginated-visual-queries.md). See [MASTER](../MASTER.md) for task links.

## Requirement

Make manual/guided/automatic merge decisions reusable outside Tk.

## Source context

[`visual_merge.py`](../../../src/video_audio_translator/visual_merge.py), [`visual_merge_cli.py`](../../../src/video_audio_translator/visual_merge_cli.py), [`visual_merge_text.py`](../../../src/video_audio_translator/visual_merge_text.py), [`visual_merge_timing.py`](../../../src/video_audio_translator/visual_merge_timing.py), [`visual_auto_merge.py`](../../../src/video_audio_translator/visual_auto_merge.py)

Read [architecture](../ARCHITECTURE.md), [contracts](../CONTRACTS.md), and [verification](../VERIFICATION.md). Reuse the named domain functions; extract UI coupling behind compatibility imports where required.

## Implementation details

- Extract frozen candidate proposal building from AutoMergeController where necessary.
- Expose bounded preview/apply/split commands with reading order, hyphen-aware text and timing partitions.
- Preserve constituents, merge_hidden, source IDs and one-operation undo..

## Suggested implementation targets

- Proposed files: `web/src/video_audio_translator_web/review/visual_merges.py`. Adjust filenames to the established scaffold without duplicating domain algorithms.
- Focused acceptance test/evidence target: `tests/web/test_t049_expose_visual_merge_and_split_proposals.py`. Reuse an existing suite when appropriate.
- Run `python -m unittest discover -s tests/web -p "test_t049_expose_visual_merge_and_split_proposals.py"` plus relevant existing regressions.

## Tests and acceptance criteria

1. Changed reference/list signature rejects applying a stale merge proposal.
2. Splitting restores constituents and their timings/decision metadata.
3. Distinct display windows stay partitioned and no text is silently dropped or recursively replaced..

Add focused automated tests for these behaviors, including failure/stale/unauthorized cases. Use synthetic fixtures and fake inference by default. Re-run the named domain's existing regression tests and record exact results/skips using the verification evidence template.

## Scope boundary

Do not redesign JSON schema/cache identity, implement adjacent UI, scan arbitrary sibling files, or replace domain rules with route-specific copies. Keep CLI/desktop compatibility and unrelated working-tree changes. Review independent behavior before marking complete.

