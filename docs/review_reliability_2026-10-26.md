# Review reliability and save performance — 26 October 2026

## Findings

The SSD was not the main save bottleneck. The existing English visual review
document contains 35,385,812 bytes, 9,898 tracks and 10,213 sampled frames.
Writing its existing bytes, flushing and requesting disk synchronization took
about 32–34 milliseconds. The corresponding small-file rate was about 1 GB/s;
this includes operating-system/device caching, not sustained-drive throughput.

The previous JSON writer traversed/copied the complete document to round
timeline fields to milliseconds, then used `json.dump`, which iterates small
chunks in Python. Merge also rebuilt transfer-only frame data and refreshed
the complete text table twice when automatic translation was enabled.

## Measurements

All file writes used disposable files. Existing media and review JSONs were
read only. No speech, OCR or translation inference was run for the benchmarks.

| Operation | Before | After |
| --- | ---: | ---: |
| Raw 35.4 MB write, flush, fsync | 0.032 s | 0.034 s |
| Timestamp normalization, ordinary repeated edit | 0.670 s | 0.003 s |
| JSON staging, including formatting, encoding and fsync | 2.086 s | 0.338 s with warm cache |
| Uncached JSON staging | 2.086 s | 1.020 s |
| GUI merge with automatic translation enabled | 1.241 s | 0.751 s |
| GUI merge with automatic translation disabled | 0.934 s | 0.832 s |

Save figures are medians of three runs (initial raw-write figure: five).
Warm staging replaces one track per iteration. Merge figures are medians of
five runs, with the All filter and final-text preview disabled. Merge benchmarks
include the edit and table refresh but exclude disk saving and actual inference;
automatic-translation mode still queues the normal request. Results are specific
to this machine/document, with ordinary run-to-run variation.

A separate complete-worker benchmark included local dictionary assessment,
frame summaries, fingerprints and atomic publication. Subsequent edits took a
median 0.660 s in the worker, plus 0.044 s to merge evidence into the session.
The first save took 8.272 s, including initial dictionary loading/assessment.
The timestamp and staging figures above therefore are not claims about total
startup time or every GUI action.

## Changes

- Use the accelerated compact `json.dumps` encoder for visual JSON staging.
- Cache timestamp-normalized sections/tracks across immutable review snapshots.
  Retain only the preceding snapshot; preserve strict JSON and the existing
  millisecond format. Changed objects are normalized again.
- Preserve track identity when dictionary assessment, OCR thresholds or merging
  completed evidence makes no change.
- Use frame membership directly for text-length summaries and review search,
  avoiding transfer geometry and similarity-string construction.
- Reuse main-table rows while updating values, tags, filtering and ordering.
- Queue automatic merge translation before one table refresh.
- Reject stale Translate again results after an element switch, document switch,
  source/language edit or newer target edit. Results remain editable until saved.
- Keep direct translation busy state when a background save completes, preventing
  duplicate translation requests and keeping the activity indicator accurate.
- Preserve or remove completed translations' `translation_model_text` metadata
  correctly when merging worker results, so a later save cannot restore old data.
- Restore the pending-save counter if executor submission fails.

Continuous atomic JSON publication, backups, external-file checks, ordered saves,
and undo remain in use. No database sidecar was introduced: measured disk time
does not justify it, and moving whole-document serialization into a database
would leave the primary CPU cost intact.

The faster encoder and normalization cache use additional memory: a complete
encoded string and the preceding normalized snapshot. This is a bounded cache,
not a persistent store. Future review edits must continue replacing touched
objects rather than mutating already queued snapshots.

## Validation

**139 focused tests passed**, with no skips. They cover serialization, editor
races, save failures/retries, external changes before and during staging, pending
saves on close, transfer/rebase/undo, main-table reuse, manual and automatic
merges, dynamic families, merge text preparation and frame summaries.

New serialization tests check byte-for-byte agreement with uncached output,
retained timing precision rules, immutable snapshots, changed metadata, removed
tracks/undo, cache reuse and cleanup after strict-JSON failures. New GUI tests
exercise real withdrawn Tk windows and controlled asynchronous translation.
They check that editor-only results do not save prematurely and that later edits
and other sessions cannot be overwritten.

The broad suite is **not clean**. The current broad run executed 860 tests and
reported 42 failures and 16 errors. A separate temporary checkout of the unchanged
Git version executed 846 tests and reported 43 failures and 16 errors under the
same test harness. Counts include failing subtests. Existing failures span
frame-copy/family expectations, similarity controls, older immediate-save
expectations, desktop layout and missing experiment modules; these need separate
triage rather than being hidden by this pass.

Six older activity tests were omitted from both broad runs. Five were separately
confirmed to fail on the unchanged source (three errors and two failures); their
immediate-save expectations differ from the current editor behavior. The sixth
waited on the older acceptance/translation behavior and was not completed.

Comparison of broad failure names found one current-only Windows file-replacement
permission error. It passed the focused rerun; the unchanged version independently
hit the same Windows replacement error in another media test. Persistent file
locks still cause a visible save failure and require retry; this pass adds no
automatic file-lock retry. The obsolete asynchronous-transfer test wrapper was
updated to forward current keyword arguments and now passes.

Tests used disposable data, local dependencies and mocked inference. The test
harness rejected unexpected dialogs instead of waiting for unattended input.
Normal filesystem permissions were needed for the existing atomic hard-link
publication tests. No commit, dependency installation, model download, migration,
or modification of the user's existing review data was performed.

## Reproduction

Run from the repository root in the installed development environment:

```sh
python tools/benchmark_review_save.py --input path/to/film.visual.en.json --repeats 3
python -m unittest discover -s tests -p test_visual_review_serialization.py -v
python -m unittest discover -s tests -p test_visual_review_races.py -v
python -m unittest discover -s tests -p test_visual_review_save.py -v
```

The remaining focused modules were `test_visual_review_performance`,
`test_visual_review_actions`, `test_visual_transfer_async`, `test_compact_json`,
`test_visual_transfer`, `test_visual_manual_merge_list`,
`test_dynamic_frame_families`, `test_visual_merge`, `test_visual_merge_text`,
`test_visual_merge_cli` and `test_visual_frame_text`.
