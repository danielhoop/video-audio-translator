# Family copy performance — 27 October 2026

The previous save improvements did not address family transactions. The 1:1
path cloned all tracks and then cloned them again individually, including long
review histories, before deciding whether each track needed a change. Parent
propagation deep-copied entire tracks every time it compared a frame's rectangles.
These costs occur before disk publication. Full-document cloning also discarded
the save cache's identity matches for unrelated tracks.

## Changes

- Hard copies use an immutable working snapshot with detached changed tracks and
  detached undo data. Unrelated tracks retain their object identity.
- Parent/child matching uses shallow read-only region views; actual edits still
  detach the affected tracks. Ordinary editable source regions remain detached.
- Family comparisons prepare geometry only for the relevant frames, and normalize
  each rectangle once per matching plan instead of once per pair.
- 1:1 copy reuses the current review membership inventory during UI preparation,
  avoiding two full index rebuilds. Matching metadata never mutates that cache.
- Family validation/parent lookup uses membership directly, without building
  geometry and text summaries for the whole recording.
- Frozen source regions are no longer deep-copied twice. Adding unobserved active
  source regions only copies the missing regions.

Family routing, frozen 1:1 sources, source/destination timing, matching thresholds,
raw OCR, child appearance, backup/publication protection and batch undo retain
their existing behavior. No database, output migration or model inference was
introduced. Other existing staged/unstaged work was preserved.

## Measurements

A fixed in-memory snapshot contained 35,590,966 bytes, 9,903 tracks and a family
with 57 children and 52 source regions. Medians of three unprofiled runs:

| Operation | Before | After |
| --- | ---: | ---: |
| Prepare 1:1 copy transaction | 2.729 s | 0.191 s |
| Propagate parent edits | 1.972 s | 0.344 s |

These are transaction timings, excluding save publication and screen redraw.
The complete copy result and undo document were compared against the original
implementation on the same snapshot, with fixed history timestamps: both were
equal. The input snapshot remained unchanged.

The parent-propagation comparison used the previous implementation with the
current shared matching helper; its baseline therefore already benefits from
rectangle-normalization improvements. Earlier profiling still showed that track
deep-copying dominated both paths.

A separate withdrawn-GUI profile, including synchronous transaction preparation
and completion refresh but excluding disk publication, fell from 2.40 s after the
initial copying fixes to 1.33 s after cached-index reuse. These profiler figures
include instrumentation overhead and are not ordinary click-to-display latency.
Normal asynchronous operation performs preparation in its existing worker.

## Verification

91 focused tests passed without skips, covering the new family performance guards,
dynamic families, transfer/rebase/undo, matching, queued saves, serialization caches
and GUI refresh behavior. New checks verify:

- Unrelated histories are never deep-copied during hard copying.
- Changed tracks and undo data are detached from the original snapshot.
- Repeating an identical copy retains untouched objects without duplicate undo.
- Read-only matching preserves sample-specific raw text and original geometry.
- Ordinary editable source regions still detach nested fields.
- Restricting preparation to a family produces the same data as the full inventory.
- Cached frame inventories remain unchanged during matching preparation.
- Parent propagation preserves the original snapshot and the child's style.

An additional 84-test run including older display/copy-mode tests retained the
previously documented failing Done/tag expectation and missing-font test fixture.
This follow-up does not claim that the full project suite is clean.

All test writes used disposable data. User review JSONs were read only, and no
existing GUI session was controlled or restarted. Reopen the review GUI to load
the updated implementation.

## Asynchronous declaration correction — 28 October 2026

The performance changes above optimized family work but did not move the GUI's
Declare children handler off Tk. Its previous direct call to
`session.declare_frame_children` still performed grouping, propagation and
validation on the GUI thread before queuing disk saving.

Declaration now always prepares an immutable transaction in a worker, rebasing
when the current document changes before completion. Tk applies the prepared
document and undo entry and queues saving. Closing/loading waits for preparation
and saving; newer unsaved editor contents are kept, with a full table refresh
deferred until safe. Preparation errors leave the selection available for retry.
The synchronous session API remains usable outside the GUI.

An event-loop measurement on a temporary copy of the current 37,263,003-byte JSON
and its 57-child family recorded a 0.064-second handler dispatch. Timer callbacks
continued while preparation ran. The longest gap was 0.348 seconds, including
completion/widget refresh; this test excluded disk publication and is not a claim
that all remaining UI pauses were eliminated. Tk widget updates still run on Tk.

Focused tests exercise worker/Tk thread identity, event-loop heartbeats while
preparation is blocked, stale-snapshot rebase, one-batch undo, preparation/commit
failure recovery, unsaved editor preservation, close/load waiting and closing the
frame browser while a declaration is in progress. Existing family window tests
now wait for asynchronous completion rather than assuming immediate publication.
