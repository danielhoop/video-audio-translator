# Developer guide

User installation, command arguments, examples, and troubleshooting are in
[README.md](README.md). This guide covers implementation and extension points.
Project decisions and working conventions are maintained in [AGENTS.md](AGENTS.md).

## Launcher input

All CLI questions use `interaction.read_input`. It delegates to ordinary terminal
input unless the launcher enables its input transport. `CommandProcess` then opens
a stdin pipe and enables `VIDEO_AUDIO_TRANSLATOR_GUI_INPUT` for the child. Questions
travel as newline-delimited `VAT_INPUT` JSON records on merged output; answers
travel as JSON lines on stdin. The output window shows a dialog with recent output
for context. Cancellation sends JSON null, treated as EOF by the normal decline
handlers. Explicit overwrite/setup policies still bypass questions as usual.
Setup restart children inherit the transport; ordinary scripts retain noninteractive
failure behavior. Error pauses are suppressed in the launcher because its output
window remains open. New CLI questions must use this shared helper.

## Translation assessment adapters

`assess-translation` is implemented in `translation_assessment.py`, independently
of translation inference, pipeline orchestration, dictionary review and GUI saves.
Only this command writes assessments; adapters receive text, not document paths,
and return results rather than editing the target document. Built-in scripts are
installed from the `assessment_adapters` Python package. External scripts are
selected by exact filename with `--adapter-directory` and `--adapter`.

Register every adapter under `translation-assessment.adapters` in application or
project configuration. For example:

```json
{
  "translation-assessment": {
    "adapters": {
      "my_llm.py": {
        "options": {
          "model": {"type": "str", "default": "my-model"},
          "temperature": {"type": "float", "default": 0.0, "minimum": 0, "maximum": 2}
        }
      }
    }
  }
}
```

Supported option types are `str`, `int`, `float`, `bool`, `dict`, with optional
`minimum`/`maximum` and `choices`. `--backend-option` uses the existing typed parser;
unknown/duplicate options are rejected. `validate-config` validates these
declarations without importing or executing adapter files. Command-level defaults
belong in `defaults.assess-translation`; model/effort defaults belong in the adapter
option declarations. External scripts use the current Python interpreter and
inherit its environment; configure credentials through the relevant provider.

The program executes `[sys.executable, adapter_path]` without a shell. Read one
UTF-8 JSON object from stdin. The request contains `protocol_version: "1.0"`,
`instructions`, `options`, explicit `source_language`/`target_language`,
`documentary_context`, `response_schema`, and `batch` with `preceding_context`
and `items`. Items contain stable request IDs, source/target IDs, source/target
text, timings and a text fingerprint. Context-only units need no results.

Write exactly one JSON envelope to stdout:

```json
{"protocol_version":"1.0","raw_response":"{\"items\":[{\"id\":\"assessment-000001\",\"quality\":\"good\",\"reason\":null,\"corrected_text\":null,\"words\":[]}]}"}
```

Medium/poor items must include nonempty `corrected_text` containing the rewritten
whole target-language assessment unit, in addition to reason/words. Good provider
items include `corrected_text: null` and `reason: null`; persistence omits both.
The bundled schema and prompt are part of cache identity, so older outcomes lacking
the new rewrite cannot masquerade as a current result. `--omit-good` only affects
current-run publication and is excluded from inference identity. Complete batch
cache outcomes are retained. `collect_terminology` normalizes Unicode/whitespace
and deduplicates exact language-pair/source/target suggestions, retaining differing
translations as distinct candidates and merging occurrence IDs and wrong forms.

`raw_response` may instead be a parsed JSON object. An adapter failure can return
an `error` string alongside any available `raw_response`. Send diagnostic logs to
stderr. Do not retry provider requests automatically. The shared command handles
batch validation, failure reporting, persistence and explicit retries. The schema
requires `reason: null` for good outputs to accommodate strict structured-output
providers; persistence removes that field. Poor/medium results require a reason.
Every requested ID must occur exactly once, with no unknown IDs. A malformed batch
is rejected as a whole; its raw output remains available.

The Codex adapter uses saved CLI authentication, `--ephemeral`, read-only access,
an empty temporary working folder, disabled project document loading and ignored
user configuration. It sends the full prompt over stdin and reads only
`--output-last-message`, constrained by `--output-schema`. On Windows it resolves
the npm launcher through Node instead of running a shell shim. It does not install
Codex or authenticate automatically. The outer adapter timeout terminates the
process tree. `gpt-6-luna`/`low` are the preliminary configured defaults, verified
against the official model documentation and local Codex model catalog on
2026-10-30. No price or quality guarantee is inferred from these defaults.

Speech matching follows `original_transcription` and `source_segment_ids` through
each language hop; matching source IDs also require matching stored timing.
Connected components group split/merged targets sharing source IDs, preventing
false omissions from comparing partial translations against whole source segments.
Visual matching expands `merged_from` into leaf IDs, rejects ambiguous coverage,
and checks source media identity. IDs are scoped by their document ancestry;
timestamps alone never establish correspondence. Visual mirror suggestions search
same-directory JSONs for compatible shared-language pivots and emit escaped shell
commands with explicit input/output directions; they never perform mirroring.

`translation_assessment` is a namespaced extension containing `schema_version`,
`latest_run`, and `runs` keyed by a deterministic fingerprint. Reports retain the
actual assessed source/target text, IDs, timings, context, options and artifact
locations. Text fingerprints are snapshots, not automatic edit hooks; consumers
must compare current text/timing before displaying old annotations as current.
Different runs are retained for audit. `review-translation` uses
`translation_review.py` for its headless session and `translation_review_ui.py`
for Tk. The main launcher's parser-driven forms expose both assessment and review.
Loading/saving runs off Tk's thread; input mutations are blocked during publication.
Phrase decisions preserve segment IDs/times, invalidate stale derived speech/word
fields when text changes, and optionally regenerate SRT plus cue ownership. Review
metadata retains the model's original assessment and the user's current text.
Missing/omitted assessments remain manually reviewable; good entries can be
recovered from matching request/result artifacts for the All/Good filters.
First-save backups and content fingerprints protect JSON/SRT. Config publication,
JSON replacement and SRT replacement are individually atomic, not transactional;
failed saves retain pending edits and word decisions for retry.

Movie-language-config `translation_suggestions` entries contain explicit
source/target languages and text, status (`automatic`, `approved`, `rejected`),
attested `wrong_translations`, and origin run/assessment IDs. Automatic proposals
are active fallbacks as explicitly requested; manual `translation_extension`
memory wins, followed by approved proposals. Conflicting proposals without a
single winner are inactive. Reassessment merges origins without revoking decisions.
`save_translation_reviews` publishes approved/rejected word decisions together;
approvals also update active translation memory. Source/target terms are directional
and case-sensitive. No transitive DE→EN→RU glossary inference is performed.

`apply_translation_suggestions` supports source-conditioned whole-word/phrase
correction of attested wrong target wording in longer visual labels. It applies
longest-first in one regex pass and does not guess morphology. Both fresh and
cached visual translations get current terms after cleanup; model caches retain
raw output and need no invalidation when terminology changes. Visual GUI
retranslation uses the same helper. Exact full-label memory is resolved before
inference. Only user-approved vocabulary extends native dictionary coverage;
automatic terminology is not silently marked dictionary-approved.

Resume identity includes the prompt/schema version, selected languages, complete
unit content/grouping, context, options, adapter path/file hash and batch controls.
Each batch also validates its request fingerprint and successful cached results.
Successful and failed outcomes are durable. After the full initial queue, unreadable
JSON/schema responses get one automatic recovery pass in newly grouped batches
with half the original size limit, minimum one. Retrying batches carry an additional
JSON-format reminder and use the full original timeline for preceding context.
The retry queue is fixed before this second pass, so another failure never schedules
a third attempt. Process/timeout/oversize errors are excluded. Each batch records
its initial/retry phase; final annotations replace prior errors and preserve
`attempt_history`. Counts/exit status are computed from final unique unit outcomes,
and `retry_summary` records recovery. Omitted-good recovery and Add missing inspect
successful retry artifacts just like initial artifacts. Remaining failures need
an explicit subsequent run (`--retry-failed` or Add missing) for another attempt.
Retries use unique artifact names so prior provider evidence stays
intact. Interrupted calls without a complete outcome may repeat on resume.
Changing the adapter's imported helpers or the provider's underlying model under
an unchanged name is not automatically detectable; use `--no-resume` if needed.

Completed batches are saved before target publication. Target/source content
fingerprints detect external edits; output replacement is atomic. The writer
preserves arbitrary document fields and numeric precision, without transcript
export normalization or SRT regeneration. Tests cover fake subprocess adapters,
DE→EN→RU provenance, visual merges, immediate console/mirror guidance, strict IDs,
failure continuation, explicit retry, resume and external-file protection.

Validation on 2026-10-30: 17 assessment tests and 50 related configuration,
language-config, visual-pivot and translation-cleanup tests passed; packaged
configuration validation also passed. A three-unit live Codex CLI smoke test
using `gpt-6-luna`/`low` returned valid schema-conforming results and identified a
literal Russian rendering of Milchstraße, proposing Млечный Путь. It rated the
nonstandard Russian term коричневые карлики for brown dwarfs as good, missing
the conventional бурые карлики. This confirms transport/validation and demonstrates
that low-effort model ratings are advisory, not a reliable terminology guarantee.
Only artificial fixtures were submitted; no production documentary was assessed.

The subsequent rewrite/terminology/GUI extension passed 136 focused tests:
20 assessment, 10 speech-review, 32 launcher, 14 movie-language-config,
5 visual-retranslation and 55 video-translation tests, plus configuration
validation. The updated live fixture returned a complete correction and one
deduplicated automatic term; `--omit-good` removed two good annotations while the
review session recovered both from cache. Tk load/save workers retain only
headless sessions and queues, so final Tk references are released on the GUI
thread rather than during background-thread/interpreter cleanup.

Speech review also has an independent Terms notebook tab. Its deduplicated session
index merges current-pair assessment words, run terminology and movie-config
suggestions/manual memory. It includes config-only terms without row references.
Search/filter operations work directly on that index; decisions propagate to
every associated phrase's word-review metadata without approving the phrases or
editing transcript text. Both tabs share the same pending-word queue and atomic
movie-config publication. Optional phrase navigation provides context only.

The phrase action row has five controls: save current/done, accept-model/save/done,
reject-model/save/done, transfer model text into the editor, and recover original. The first three
dispatch the existing background save path immediately; completion refreshes the
review filter only after persistence succeeds. Accept/reject are shortcuts for
loading the model/original text and saving a review decision. Original per-segment
target wording is persisted under `processing.translation_review.original_texts`,
with assessment snapshots/first-review backup as compatibility fallbacks. Recovery
only changes editor drafts. Grouped corrections are never redistributed silently.

Phrase `review` now retains action/done, normalized `user_texts`, raw
`user_input_texts`, original per-segment text, untouched model text, timestamps and
history. Term `translation_suggestions[].review` similarly retains original,
model, normalized/raw user text, action/status/done and history; movie-config
validation checks this optional extension while accepting older entries. A
transcript-local term snapshot also lives under `processing.translation_review.terms`.
Accept/reject shortcuts preserve the draft they replace in their audit events.

Term save applies a literal boundary-checked rule to the phrase's existing
`review.user_corrected_text`, falling back to model correction/recorded text only
when no user version exists. Each change is stored in `user_corrected_history`;
latest per-term match evidence is in `term_integration`. Longer matching forms
contain shorter forms as one occurrence. Multiple distinct occurrences, absent
matches and conflicting overlaps are not guessed. Quote and punctuation handling
uses escaped literals, not executable regex or recursive replacement. The previous
user term is included when editing the same term again. Transcript segment text
is unchanged until an explicit phrase save. Term saves do not complete a phrase
or implicitly stage a currently typed phrase draft.

Terms context shows source, recorded, raw model and stacked user sentence versions.
Sentence review preloads the stacked candidate when term review is pending and
uses the same themed button as its neighbors, with an inherited blue color style for Save current & mark done when a
user-corrected version exists. The model-accept shortcut and model transfer
continue to use raw model text, preserving a deliberate distinction from the
user-corrected candidate. Both term editors expose the five matching actions.
On Windows, the conditional blue style replaces only the native outer button
painter with a stretchable blue image element: Vista otherwise ignores background
colors. Normal focus/padding/label layout and the ordinary TButton style remain
unchanged. Hover/pressed/disabled backgrounds have matching blue variants.

All columns in the phrase, global-term and inline-term Treeviews have clickable
headers. Sorting moves existing item IDs rather than recreating rows, preserving
selection/drafts. Tables keep independent column/direction states and reapply them
after rebuilding/filtering/saving. Time uses the raw numeric start rather than the
formatted display; phrase counts use integers. Other columns use casefolded text.

Existing assessments require an explicit add-missing/recreate/cancel decision.
The terminal menu lists Cancel last and treats Enter/EOF as cancellation;
noninteractive invocations require `--existing-assessments`. Add-missing matches
semantic unit content/IDs/timings independently of newly assigned request IDs,
retains old results/review decisions, and batches only missing work with context
from the complete timeline. Retained provenance references previous runs. The
shared `saved_assessment_items` helper recovers omitted good results from validated
request/result artifacts and follows retained references with a memoized lookup;
speech review uses the same helper. Recreate clears only assessment history on
publication and bypasses cached outcomes, preserving source text, manual review
decisions and movie terminology. Neither path deletes raw attempt artifacts.

## Development setup

Use the virtual environment and editable installation described in the user guide.
The package uses the `src/` layout and setuptools through `pyproject.toml`.
Python >=3.11 is required; Python 3.13 is used on the development machine.
Current Kokoro runtime support ends at Python 3.13.

Optional dependency groups for manual setup:

```sh
python -m pip install -e ".[translation]"
python -m pip install -e ".[synthesis]"
python -m pip install -e ".[multilingual]"
python -m pip install -e ".[gpu]"
```

The `gpu` extra supplies transcription's CUDA 12 runtime, cuBLAS, and cuDNN 9
packages. It does not install CUDA-enabled PyTorch or ONNX Runtime GPU. Prefer
operation-specific `--auto-install` setup for those runtimes. Never install
system drivers automatically.

Keep downloaded weights, user media, generated outputs, `.venv/`, and `.tmp/`
out of version control. Existing exclusions cover `models/`, `media/`, and
`transcripts/`. Preserve user artifacts; do not commit unless requested.

## Separate desktop launcher

`gui_commands.form_actions` ranks settings for display independently of CLI parser
order: files/ranges, languages/devices, common processing controls, specialized
options, then backend/model/configuration/diagnostic controls. Command generation
still uses `actions` in parser order; pipeline pages retain their stage assignments.

`gui_settings.py` resolves the startup working directory in this order: explicit
bootstrap argument, existing saved directory, startup cwd. Source dialogs use
the current source's folder, otherwise working-directory `media/` if present,
otherwise working directory. The main screen shows an advisory warning if the
working directory lacks a `.venv` subfolder; `models`/`src` are explanatory hints,
not additional mandatory checks.
Valid choices are persisted after a short edit debounce and on close, using an
atomic replacement of `gui-settings.json` in the per-user history directory.
Invalid/incomplete edits preserve the last valid selection. Corrupt/missing
settings or missing saved folders use the normal default. Persistence failures
are reported in the main-screen status without preventing GUI use.

`gui_widgets.py` provides read-only Text widgets styled as selectable labels,
including dynamic text updates and wrapping/height adjustment. Section and
argument group captions use the same widgets. Mouse selection, native copy,
Ctrl/Command+A and context menus expose text without editing it. Buttons and
checkboxes retain their ttk behavior with an added copy-caption context menu.
Tk widget imports remain deferred until GUI widget creation.

Root `start_gui.bat` and `start_gui.sh` locate Python 3.11–3.13 or reuse the local
environment and invoke the standard-library-only `start_gui.py` bootstrap. It
creates `.venv` if needed, re-enters that interpreter, checks Tk, and checks
installed distribution versions against pyproject base/build/non-GPU extra
requirements. Missing requirements and their transitive dependencies are installed
with the environment's pip; the project is registered editable without dependency
resolution/build isolation after build tools are present. An editable install
pointing at another checkout is repaired. Complete environments launch offline
without pip calls. The bootstrap forwards GUI arguments and fixes cwd to the
project root, without activating a shell environment. Native GPU runtimes/models
retain normal operation-specific setup. `test_start_gui.py` verifies setup failure,
missing-package installation, environment reuse and the offline launch path using
mocks, without installing packages or starting inference.

`python -m video_audio_translator.gui` and the `video-audio-translator-gui`
GUI script launch a separate Tk application. The existing CLI entry points and
visual review implementation are unchanged. `review-video-text` is handed to
the existing CLI, which opens the existing review GUI in the child process.

`gui_commands.py` reads argparse actions from `cli.build_parser`, including
validated configuration defaults. It centralizes argparse introspection, wizard
page ownership, literal argv construction, and shell-specific display quoting.
Blank fields omit flags to preserve defaults and pipeline inheritance. Repeated
fields use one value per line; explicit append values replace configured lists
through the CLI's existing invocation-aware default handling. The preview is
for copying only; execution always uses a list of argv with `shell=False`.
Validation parses arguments without inference, dependency setup or downloads;
the CLI remains authoritative for semantic/runtime checks.

`gui_discovery.py` scans in a worker, excluding environments/models/cache trees,
directory symlinks and symlink files. Each scan is capped at 12,000 visited files;
JSON classification reads at most 32 MiB per file. Source/translated transcript,
visual-text and narration-report metadata distinguish otherwise similar JSONs.
Oversized/invalid/unknown JSON is omitted from suggestions but can be selected
manually. Ranking uses the chosen file, source metadata, generated-folder naming,
and target language. Only input fields may receive automatic suggestions; output
and reused-artifact fields require explicit selection. A scan generation ID and
cancellation event discard obsolete results. Tk widgets are updated on Tk's thread.

`gui_process.py` runs the active environment's Python with unbuffered UTF-8 output,
stdin disconnected, and stdout/stderr merged. A bounded event queue transfers
output to Tk. Optional logs are exclusively created and flushed while streaming;
an existing path fails before spawning a child. Windows uses a hidden child and
`taskkill /T` for cancellation (including runtime-setup restart children); POSIX
uses a new process group, TERM followed by KILL if needed. GUI close waits for
active jobs to stop. Output windows retain displayed history across runs. After
the terminal event is drained and the worker has closed its log, the button becomes
Start command. Restart creates a fresh CommandProcess with the same argv/cwd,
retains the window/output and records another history entry. Optional restart logs
use unused numbered `.restart-N` siblings with the same exclusive-create protection;
the original and prior logs remain intact. Closing disables restart while waiting
for shutdown. Installation/overwrite consent is expressed
through the existing explicit CLI options, since a pipe is not an interactive
terminal. GUI-only help needs no model setup.

Launcher checks, including all forms and wizard navigation with a withdrawn Tk
root, run with `python -m unittest discover -s tests -p test_gui.py -v`. Tests also
exercise actual CLI configuration validation, merged output/logging, cancellation,
configuration inheritance and the existing review-GUI command handoff. They do
not perform speech inference or manipulate a user's existing review session.

`gui_history.py` stores started GUI calls under per-user LocalAppData on Windows
or XDG state on Linux (default `~/.local/state`). A lock serializes appends to
plain command-history text and a JSONL companion containing exact argv, UTC start
time and cwd. Files use owner-only creation modes on POSIX. Newlines are escaped
in the readable text; JSONL preserves their exact values. History is written only
after successful process creation; history I/O failures warn without aborting the
operation. The list shows the latest 1,000 entries and tolerates invalid/truncated
records. Loading reconstructs explicit form values from argv without executing
shell strings, reusing the recorded cwd/config and current interpreter. It
restores BooleanOptionalAction values, repeats and wizard skips; log paths are
not reused, and loading suppresses automatic input replacement. Current CLI/config
defaults remain authoritative for flags omitted in the original call.

## Review save performance and editor races

The ordered review worker still publishes JSON after each completed save, with
the existing backup and external-file fingerprint checks. It uses the accelerated
`json.dumps` encoder rather than `json.dump`'s Python chunk iterator. A complete
encoded string temporarily increases memory use; this avoids millions of tiny
Python writes for large visual documents.

`visual_review_serialization.ReviewTimestampCache` reuses millisecond timestamp
formatting for unchanged tracks and top-level sections. It retains only the
preceding snapshot, including original object references to prevent object-ID
reuse. This cache is restricted to immutable review snapshots: edits must replace
touched tracks/metadata, never mutate a snapshot already submitted to the worker.
Standalone writers continue to normalize every value. Unchanged dictionary
assessments, OCR thresholds and evidence merges preserve track identity; changed
tracks are reassessed and normalized as before. Strict JSON validation and the
canonical saved timing format remain in force.

Frame text summaries and review search membership use the frame index directly;
they do not construct transfer geometry or similarity strings. Main-table refreshes
retain existing rows, updating values/tags and ordering as needed. Merge with
automatic translation refreshes once after queuing the request.

Family 1:1 transactions retain untouched track objects and deep-copy only changed
source/destination tracks and their undo snapshots. Copying every track would
also invalidate timestamp caches for unrelated edits. Parent propagation uses
`frame_regions(..., detached=False)` only for read-only rectangle matching;
the default remains detached for queued editable sources. Never mutate nested
fields in these read-only views. Transfer geometry can be restricted to named
family frames and can reuse a current membership inventory; it copies inventory
entries before adding matching data. Family-copy UI preparation reuses the review
membership cache instead of rebuilding the full index repeatedly. Position
matching normalizes each rectangle once per plan, preserving existing thresholds,
pair ordering and ambiguity handling. See the
[family performance follow-up](docs/family_copy_performance_2026-10-27.md).

Translate again leaves its result editable. Completion checks the originating
session, selected track, source/language and target editor contents. A result that
arrives after any of those changed cannot overwrite the current editor. Direct
editor translation and queued save translation both contribute to busy state.
Completed save translations also merge `translation_model_text`, including its
removal when the new result has no such metadata.

Measure a local document without changing it or loading models:

```sh
python tools/benchmark_review_save.py --input path/to/film.visual.en.json
```

This creates disposable files beside the JSON, separating byte writes with
`fsync`, hashing, serialization, timestamp formatting, staged saving and frame
summaries. Warm staging simulates replacing one track per edit. The small-file
write rate includes OS/device caching and is not a sustained-drive benchmark.
See [the October 2026 reliability report](docs/review_reliability_2026-10-26.md)
for measured results and validation limitations.

## Visual translation pivots and reverse synchronization

`visual_merge` implements reversible text-region merges. The source fallback uses
verified OCR line polygons to split multiline constituents. Each pair of fragments
in a row must overlap by at least half the shorter height, with vertical centers
within that distance. Rows are read top to bottom and fragments left to right.
Multiline blocks without matching line evidence stay intact and receive an
uncertain reading-order flag. Saved translations still use block ordering.
This spatial ordering precedes hyphen processing. Saved merges retain their text
when reactivated. `merged_from` stores ordered
direct source IDs; `merged_into` links hidden constituents to their active merge.
`merge_hidden` suppresses a record in review, effective display spans, rendering,
similarity candidates, dictionary assessment and translation inference without
changing its inclusion decision or deleting its text. New rectangles enclose all
source polygons. New merge IDs start at `m-00001` and increment above the maximum
`m-<number>` in the entire track inventory, including inactive/hidden records.
Existing IDs and references remain stable when reactivating a saved merge.
Display spans use the union of original intervals, retaining gaps.
Source text and available target text are joined with normalized single spaces.
`visual_merge_text.join_blocks` handles attached trailing hyphen/dash/tilde variants
at block boundaries separately for source and target languages. Per-JSON
`processing.visual_review.merge_text` stores boolean `remove_hyphen` and
`dictionary_check_after_removal`, both default true. Recognized trailing variants
normalize to ASCII `-`; joins never insert a space after an attached terminal hyphen,
even when removal is disabled or rejected. `LocalMergeDictionary` reuses the existing
configured dictionary adapter and parsed-dictionary cache with local-file/dependency
preflight and auto-install disabled. Unsupported/unavailable dictionaries retain the
hyphen. Outer token punctuation is excluded from lookup but retained in output.
New merges record settings and boundary decisions in `merge_text_preparation`;
raw OCR, constituent text and reactivated merged edits remain unchanged.
Splitting reactivates direct constituents and hides the merge. Matching source ID
sets reactivate the existing merge, preserving edits; nested merges split one level
at a time. Ordered review snapshots and undo retain all records. Raw frame OCR
summaries exclude synthetic merge observations so original OCR evidence is stable.
Candidate filters sweep effective time intervals and require signed overlap checks
on both axes (AND). `processing.visual_review.merge_overlap` stores `horizontal`
and `vertical` objects, each with finite numeric `value` and `unit` (`%` or `px`). Defaults
are `-1.2%` on each axis. A legacy shared value is ignored in
favor of these defaults; applying Configuration saves the new structure. Positive
values specify minimum overlap, negative values specify maximum gap, and zero
requires positive overlap. Percentage thresholds scale by the frame width or height.
Settings share the configuration dialog and ordered save queue.
Configured decimal values remain unchanged in JSON and in the configuration dialog.
`merge_detection_overlap` converts percentages to pixels and rounds the detached
detection settings to whole pixels. Both candidate filters
and Auto merge use these resolved detection settings.
The `--ocr-intelligent-phrase-merge` pass finds same-lifetime, single-line elements
whose top and bottom edges match the leftmost element within the configured
alignment tolerance and whose adjacent gaps fit the configured maximum. Each
threshold accepts pixels or a percentage of frame width or height. After
sorting, candidate checks are linear within each row. Codex receives numbered text;
its response must partition all IDs, and related groups must be consecutive so a
merged rectangle cannot span an unrelated item. The pass skips explicitly reviewed
elements, performs normal merge OCR, and applies OCR rejection afterwards. It is
enabled by default and uses the configured Codex OCR-correction model settings.
Before noninteractive automatic merging, `visual_merge_timing.partition_merge_timing`
finds spatially connected, simultaneously visible inputs and partitions them at
constituent visibility boundaries. Original tracks remain hidden as history;
independent fragments reference `merge_timing_source`, while their source records
`merge_timing_partitions`. Unreviewed fragments use their own sample geometry for
adjacency; reviewed/manual geometry is retained. Only equal-lifetime inputs are
automatically combined, preserving standalone tails and gaps. Splitting a merge
restores only its scoped fragments. Rerun replacement remaps partition references
alongside ordinary merge IDs. Explicit manual merging retains its selected timing.
Fresh translation is queued automatically after merging only when the JSON
declares distinct source and target languages and the per-JSON boolean
`processing.visual_review.auto_translate_after_merge` is true (default true).
The Merging checkbox controls this for manual and guided merges. Disabled mode
keeps saved merged translations without prompting. Requests use the existing queue.

`visual_auto_merge.AutoMergePlan` freezes visible row IDs/order and their effective
frame membership at start. It scans forward, finding connected threshold-matching
groups confined to one frame; processed IDs are excluded without skipping unrelated
rows between selected IDs. Both axes must match regardless of the active filter.
Every search resolves `visual_review.merge_overlap` from
the current document. Configuration updates recheck from the current selection,
never resetting the cursor upwards. The review table shows the original scope
plus newly created merges during this mode; filter-based scope is restored on exit.
`AutoMergeController` owns selection, skip/edit/continue/cancel state, restricted
context menus and mode buttons. Purple outlines are drawn on detached preview
copies after final-text rendering, without changing source images or export.
Merge/edit saves use the normal immutable queue and recorded review translation
backend. Editing stays on the merged record until Continue merge; normal
Discard edits restores its saved editor baseline. Cancellation preserves completed
merges and respects the existing pending-save and unsaved-edit handling.

`visual_merge_cli.auto_merge_document` uses the same plan and merge implementation
without Tk. It starts from all enabled, non-hidden regions in chronological order,
directly after OCR and before frame-family grouping. Both overlap axes (values include `px` or `%` units),
hyphen removal and dictionary checks are CLI parameters under
`defaults.translate-video-text`; `--ocr-auto-merge` defaults true. Detection resolves
and rounds thresholds in memory. Fresh and existing inputs share the independent-component
worker path. Existing visible merges are candidates in their own right; the new
merge retains them as nested children, preserving their history. When temporal
partitioning is needed, slices retain `merge_timing_source` pointing to the hidden
historical parent. Existing-file workers decode the original video when no cached
crop reading is available. Reviewed wording is retained, with new OCR recorded as
`merge_ocr_candidate`. `--merge-existing PATH` preserves overwrite checks, source
fingerprints and atomic publication.
The CLI `--merge-auto-translate` persists `auto_translate_after_merge` for subsequent GUI merges; it does not change pipeline stage selection.
Repeating a pass does not duplicate already active merges. Translation grouping and
inference include hidden merged constituents and excluded regions, preserving their
visibility/inclusion flags; copy backups remain archival and explicit review gating
still applies. Raw OCR checkpoints remain independent of merge settings.

`config_mirror` maps configuration namespaces rather than copying arbitrary movie
fields. Visual `processing.settings`, `dictionary_review` and whitelisted
`visual_review` controls map to application `video-translation`, `dictionary-review`
and `visual-review`. Merging controls also map bidirectionally to hyphenated
`defaults.translate-video-text` arguments. Generic settings/configuration/defaults
blocks copy matching leaves recursively. Render-language choices, frame IDs/groups,
text, translations and inclusion decisions never participate in the mapping.
`mirror-config` requires an existing destination, validates the result, checks its
original fingerprint and atomically publishes with tri-state overwrite approval.
Review sessions and new OCR outputs fill absent preferences from `visual-review`;
saved per-JSON preferences win. The launcher exposes a CLI-backed mirror-config form.

`visual_pivot.select_translation_source` resolves `--source-language` against
the primary source and translated target metadata before translation planning.
Selecting the target promotes `translated_text` to `text` and updates per-track
language plus top-level source metadata. `ocr_source_language` retains the raw
OCR language; raw_text, observations and frame_ocr are never rewritten. Native
target-language OCR regions use their source text. Review candidates are nonblocking:
saved stale/pending targets are promoted with a console warning; missing targets
retain original text, language and inclusion with `pivot_source_missing=true`.
Model planning and inference skip these missing-source tracks, so rendering leaves
their original pixels visible. `processing.visual_pivot` records included missing
and stale/pending track IDs. Excluded untranslated tracks retain their original
language as secondary source evidence. Model planning does not request translation
pairs solely for disabled or missing-pivot-source tracks.

`--mirror-back` dispatches before normal media/model setup. Both JSONs must pass
visual validation and have identical source identity/range metadata and one
shared language. Stable track IDs map existing tracks. By default only shared
text is mirrored; destination track order/membership, inclusion/review flags,
layout and processing.visual_review remain intact. Unmatched IDs abort before
overwrite approval/publication unless `--mirror-added-deleted-regions` is enabled.
`--mirror-attributes` requires `--mirror-back`
and additionally syncs technical attributes and processing.visual_review.
`--mirror-added-deleted-regions` requires both preceding flags; only then does
the input's track list define additions/deletions. New source-to-target regions require raw OCR in the
destination source language. Existing destination OCR and other-language text
stay intact in both modes. Dictionary metrics for changed text are invalidated; current frame
lengths are rebuilt. Output uses tri-state overwrite confirmation, a destination
fingerprint recheck and staged atomic JSON publication. The command alias
`translate-visual-text` shares canonical defaults; the GUI uses the canonical
name and parser-generated fields.

## Time ranges and optional pipeline visual text

`artifact_naming.py` places language directly after the media stem, then purpose and effective range in
default artifact names (`documentary.en.translation.100,123-120.json`). Nonzero milliseconds
use three comma-separated digits; whole seconds omit the fraction. Source metadata
preserves original `path`, full `media_duration_seconds`, selected `duration_seconds`
and absolute `time_range` start/end/duration with `is_partial` when known. This
distinguishes an oversized full-input request from a partial extraction. Nested
selections replace existing markers and compose original-media offsets. Explicit
output names are not changed. Visual intermediates use this range instead of the
old generic `.preview` marker; segment-count narration previews retain `.preview`
after the range (or `.voices` for full media).

Transcription decodes ranged input before resolving default paths, so final files
and recovery journals use the actual audio end. Pipeline names depending on that
duration are confirmed by their owning stages once resolved. Skipped transcription
discovers the matching language/range using saved full-duration metadata. Completed
transcripts retain their source range through translation and synthesis. No existing
files or clip identities are migrated.

`time_range.py` parses seconds/HH:MM:SS, validates mutually exclusive end/duration
controls and rebases selected artifacts. `source.time_range` stores original-media
start/end/duration; nested selections compose offsets. Transcription signatures
include ranges, and standalone diarization crops original audio using this metadata.
Translation/synthesis preserve complete intersecting segment text and IDs while
clipping/rebasing timestamps; word alignment is cleared at clipped boundaries and
rebased for fully included segments.
Clip identities remain compatible because range selection does not alter speech identity.

Time inputs, including the visual OCR sampling interval, accept `.` or `,`
fractional separators and resolve to milliseconds. Artifact writers normalize
numeric timeline seconds (including nested words, observations and timing reports)
to three decimal places through `output.millisecond_timestamps`. Integers in legacy
JSON remain whole seconds. PTS, sample counts, non-time metrics, backend configuration
and internal recovery/cache signatures retain their original precision.

`media_cut.py` makes accurate PyAV cuts using libx264/AAC; ordinary muxing retains
packet copying. Ranged muxing reads the narration report offset, cuts source video
and matching narration, stages temporary media, then atomically publishes the mux.
Visual OCR and rendering use a selected local timeline and preserve frame PTS for review.
Full-length visual rendering preserves the container timeline. Visual range identity
and original media duration are persisted and checked before reusing artifacts.

`run --translate-visual-text` accepts `no`, `extract`, `extract-and-integrate`.
Both enabled modes extract and translate into the run target language. The latter
renders a separate intermediate MP4 before final muxing. `preselected_video` avoids
cropping that video twice; narration offsets still refer to original source media.
Pipeline ranges belong to defaults.run and override transcription/visual/mux ranges;
translation/synthesis ranges are explicitly cleared, including standalone defaults.
Other visual configuration comes from defaults.translate-video-text. The old
--preview-seconds CLI/default is replaced by --sequence-length.

`mux --with-text PATH` delegates to `text_mux.py`. It validates a completed translated
visual JSON against media identity and mux language, checks requested coverage, and
clips/rebases a copy of its tracks for subrange rendering. Original review decisions
and files are retained. It uses `visual_render.preflight_render`/`render_video` with
the mux narration as translated_audio; no inference adapters or model setup run.
Pillow is added to mux dependencies only when with-text is selected. The MP4 and
adjacent render report are protected against all inputs and use existing atomic
publication/overwrite behavior. Plain mux remains a packet-copy path for full inputs.
The existing translate-video-text --translated-audio interface is retained.
Pipeline visual integration rejects a simultaneous defaults.mux.with-text selection
to prevent rendering twice.

## Architecture

| Module | Responsibility |
| --- | --- |
| `cli.py`, `__main__.py` | Argument parsing, command dispatch, error/pause handling. Heavy imports are deferred. |
| `pipeline.py` | Stage orchestration, runtime preflight, artifact selection, repeatable `--skip`. |
| `artifact_naming.py` | Default filenames with effective original-media ranges and comma-separated milliseconds. |
| `text_mux.py` | Assemble saved visual translations and narration through the shared renderer, with media/language/range checks. |
| `models.py`, `config.json` | Model resolution, language-pair mapping, download consent, local file checks. |
| `dependencies.py`, `runtime_setup.py`, `gpu.py` | Operation-specific packages, native runtime probes, GPU setup and process restart. |
| `media.py` | Audio track inspection, PyAV decoding, mono 16 kHz resampling, source metadata. |
| `backends/faster_whisper.py` | Local CTranslate2 Whisper adapter, option discovery, progress, transcription resume offsets/context. |
| `translation.py`, `backends/marian.py` | Translation units, local Marian generation, source preservation, batch recovery. |
| `language_detection.py`, `multilingual_translation.py` | Conservative segment language tagging and one-model-at-a-time translation by source language. |
| `synthesis.py`, `synthesis_audio.py`, `backends/kokoro.py`, `backends/silero.py`, `backends/piper.py` | Shared passage/cache/timeline handling, audio tempo processing, and isolated speech adapters. |
| `audio_encoding.py` | FLAC clip handling and streamed AAC/M4A output through PyAV. |
| `diarization.py`, `diarization_runtime.py` | Native Nemotron runner, model/runtime setup, RTTM parsing, speaker assignment. |
| `checkpoints.py` | Compact append-only journals, signatures, recovery, timed flushing. |
| `options.py` | Typed backend settings and validation; no arbitrary Python evaluation. |
| `backend_registry.py`, `cli_defaults.py` | Config-driven adapter lookup, dependencies, native parameter mappings, and validated CLI defaults. |
| `output.py` | Canonical JSON/SRT export, path normalization, staging, output protection. |
| `video_translation.py`, `visual_text.py`, `visual_render.py`, `visual_progress.py`, `backends/rapid_ocr.py` | Independent visual OCR/translation journals, text tracks, dictionary review, style estimation, progress, timestamp-preserving video rendering and optional narration replacement. |
| `visual_review.py` | Tk review GUI, atomic accept/edit/reject saves, backup, conflict detection and audit history. |

Default transcription output paths use output.default_transcription_output:
`<media-parent>/<media-stem>_generated/<media-stem>.<language>.transcript.json`. Standalone
transcription, detected-language filenames and pipeline discovery share this helper.
Translation and synthesis keep outputs beside their inputs. Explicit output paths
override defaults; existing outputs are not migrated.

Pipeline --device is an optional global override, independent of stage defaults.
Explicit stage-specific device flags win; otherwise a global selection wins over
configured stage defaults. Without it, each stage retains its own device default.
Use --transcription-device to override only pipeline recognition hardware.

Backend code handles inference; output formatting stays independent. Translation
uses PyTorch, synthesis uses ONNX Runtime, and transcription uses CTranslate2.
Do not assume a shared GPU inference library across all stages.

`run` executes transcription, text translation and synthesis in fresh interpreter
workers through `stage_worker.py`. The parent retains orchestration, overwrite
preflight, completed-artifact recording and final warning aggregation. Workers
inherit stdin/stdout/stderr and the prompt-bridge environment. A temporary JSON
request preserves resolved stage arguments (including Paths/sets/tuples) and the
active global/project config sources and precedence. Results return output paths,
GPU diagnostics and warnings; exceptions/cancellation return to the parent without
marking the stage complete. Interrupts terminate and wait for the worker. Each
stage exit releases its native DLLs/CUDA resources, preventing CTranslate2 and
PyTorch from mixing incompatible cuDNN libraries in one process. GPU package setup
restarts the same worker request via environment routing, preserving the original
invocation for provenance without restarting the full pipeline. Standalone commands
retain their normal execution path. Real speech inference is not part of worker
protocol tests; the local mixed-cuDNN parent/fresh-PyTorch-child diagnostic passed.

`run` passes artifact paths internally. It skips only named stages; enabled
consumers require existing completed artifacts from skipped producers. Skipped
stages do not install packages, download models, or write outputs. Runtime
preflight precedes inference so a setup restart does not repeat completed stages.
Diarization is nested in transcription, not a fifth independently skippable stage.

## Model configuration

### Transcript quality review

transcript_review.py runs after optional diarization/language tagging and before
transcription export strips word details. Analyze a deep copy; keep inference
checkpoints unchanged. Discard zero-duration segments and audit their original
text/timing. Compare NFKC/casefolded, punctuation-insensitive word tokens using
SequenceMatcher (autojunk=False), against earlier same-speaker/language segments
ending within the lookback gap. Default 20 seconds; validate (0,30], falling back
to 20 for absent/invalid config. All thresholds live in transcript-review.

Exact repeated spans need >=8 whole words, >=80% zero-duration words, and >=50%
word probabilities <0.2 for automatic deletion. Require valid probabilities for
every candidate word and word/text agreement. Examine contiguous zero-time runs
inside longer exact matches too. Never partially remove a word token. Keep
surrounding words, update remaining text/timing, and discard stale recognition
metrics/subtitle cues after edits. Preserve source IDs and audit removed text,
times, matched reference, counts/fractions under transcript_review.removed_passages.
Similarity >=0.85 or >=60% consecutive match coverage flags likely repetitions;
>=3 zero-time words comprising >=50% of words also flag. Persist per-segment review
reasons/evidence through compact export. Partially cleaned segments remain flagged.

review-transcript is standard-library-only and read-only for the input JSON.
Reanalyze existing transcripts without applying removals; include stored removals
and newly suggested removals in an annotated SRT-style console/file report. No
dependency or model setup. Preserve saved flags when compact JSON lacks words;
warn about limited word evidence for older transcripts without review metadata.
Report files use normal tri-state overwrite policy and atomic publication.

### Manual subtitle corrections and transcription details

`srt_sync.py` implements `sync-srt-to-json` using only the standard library.
Flatten the transcript through output.subtitle_cues, then align edited SRT cues
with difflib.SequenceMatcher (autojunk disabled). Anchors compare normalized literal
text and rounded millisecond timestamps, avoiding ambiguous repeated phrases at
different times. Equal complete segments retain their IDs and metadata. Changed
ranges and untouched fragments of partially edited segments become cue-sized
segments with collision-free IDs. Changed cues inherit the preceding emitted
segment's speaker/language; the initial fallback is the first affected original
segment. Discard stale word/recognition details on reconstructed segments.
Rebuild document.text and record correction provenance under processing.
Default JSON destination is the input transcript itself (the SRT's JSON sibling
unless --transcript overrides it). When overwrite is unset and the resolved output
equals that transcript, the command authorizes in-place replacement automatically.
Explicit false still refuses replacement. A distinct destination retains shared
tri-state overwrite approval; --output can select that destination.
Stage normalized input SRT alongside the JSON publication, then replace the input
SRT atomically after JSON publication. Each replacement is atomic; the pair is not
a transaction. SRT normalization is authorized by the command itself; overwrite
policy controls only JSON. Preserve cue text, line breaks and styling, renumber
from 1, and format timestamps with three comma-separated millisecond digits.
Parse by timing boundaries rather than strict
blank-line blocks: tolerate missing/duplicate/gapped indices, missing separators,
empty timed cues and orphan index lines. Skip empty artifacts with a notice;
reject malformed nonempty content with file/line context and the exact raw block.
Cue numbering is not used for alignment.
output.subtitle_layout tracks all source segment owners of each displayed cue.
Join a single-word cue to its predecessor across a gap of at most 0.2 seconds
(allow 1 ms rounding overlap), only with matching speaker/language, at most 8 s
combined duration and 126 characters. This is presentation only; retain original
JSON segments and word timing. SRT synchronization compares merged and raw layouts
and chooses the one with more exact timed-text anchors, supporting existing SRTs.
It also considers the older single-word-only merge layout. text_boundaries.py
shares conservative compound-boundary detection between translation and subtitle
presentation. On a hyphenated cue boundary with the same speaker/language and
<=0.5 s gap (50 ms overlap allowed), move the trailing token into the following
cue without whitespace. Keep the preceding remainder and existing timestamps;
if the preceding cue consists solely of that fragment, remove it and extend the
following cue's start to its start. Carry both source owners. This avoids joining
two long captions and is deterministic with and without retained word details.
Preserve original segments only when all their cues, including shared merged cues,
are unchanged; otherwise reconstruct affected fragments without stale details.

The `give-transcription-details` default belongs to defaults.transcribe and is
inherited by run. It controls final JSON export, not inference or checkpoint data.
Keep full internal words/metrics until SRT rendering and nested diarization finish.
Compact export removes words/metrics and records subtitle_cues only where needed
to reproduce generated cues without word timings. subtitle_cues takes priority
when rendering compact segments; missing words means no word-based splitting.

### Application configuration

Packaged defaults live in
[`src/video_audio_translator/config.json`](src/video_audio_translator/config.json)
and are included as package data. `--global-config PATH` selects an alternate
configuration. Relative directories resolve against cwd, including for alternate
configs. Stage-specific model-path arguments override directories.

All subcommands resolve configuration values in this order by default:
explicit CLI arguments, command-owned input JSON metadata, optional partial
`--project-config PATH`, then global configuration. `--config-precedence` accepts
all four source names exactly once, separated by hyphens or commas. Missing values
fall through per setting. A selected global config is overlaid on packaged config;
project config is then layered against it according to the requested order.
When no explicit project path is supplied, CLI bootstrap resolves
`config.project_default` from the global configuration only (default
`media/config.json`, relative to cwd). An existing file is passed through the same
project configuration path as an explicit selection; a missing file is ignored.
`null` disables discovery. Project configuration cannot redirect this selection.
Input metadata defaults live only under `processing.command_defaults.<command>` unless a
command has an established, explicitly mapped metadata contract.

The same file contains all public CLI defaults under `defaults.<command>`.
Use hyphenated keys matching the first CLI spelling, without `--`, such as
`"source-language"` and `"target-language"`. Parser declarations retain compiled
fallbacks. Validate JSON types, choices, language syntax, numerical bounds,
registered names, paths as strings, and repeatable argument arrays before setting
defaults. Missing/invalid entries keep compiled defaults; explicit CLI values win.
Required arguments become optional only when a valid configured value is present.
In particular, target language defaults are allowed, but null/absent/invalid values
keep the original requirement. --global-config is a bootstrap selector, not a recursively
configurable default. A selected config must still have valid JSON and structural
backend/model declarations; fallback of a CLI default does not repair a broken
adapter declaration. --global-config is available after every subcommand.

Apply standalone command defaults first. `run` inherits their validated values
through `RUN_DEFAULT_SOURCES` in cli_defaults.py: transcription controls come from
transcribe, translation controls from translate, and synthesis controls from
synthesize. Its defaults block contains only arguments unique to orchestration.
Namespaced overrides (such as synthesis-device) inherit the corresponding stage
value when unset. Shared setup/resume/overwrite settings remain specific to each
stage unless explicitly overridden for run.
This refactor uses only config.json and --global-config: no legacy filename or flag alias.

`validate-config` performs strict configuration validation even though ordinary
CLI parsing retains its documented fallback behavior for invalid defaults. It
checks all registered adapters without constructing engines, every declared
translation pair's resolved file manifest, default references, synthesis catalogs,
native model configuration hooks, dependency requirement syntax, numeric bounds,
parameter mapping collisions, diarization setup metadata and review thresholds.
Unknown CLI defaults, duplicated JSON keys and nonfinite config values fail.
It aggregates independent section errors and never installs, downloads or probes
remote model availability. It requires the application's core `packaging` dependency.

## Backend registration and parameter mappings

Register adapters in config.json under `backends.transcribe`, `backends.translate`,
or `backends.synthesize`. Each entry declares an installed Python adapter class:

```json
"my-engine": {
  "adapter": "my_package.adapter:MyAdapter",
  "runtime": "adapter",
  "version_distribution": "my-engine-package",
  "runtime_distributions": ["my-engine-package"],
  "dependencies": {
    "my-engine-package": {"module": "my_engine", "requirement": "my-engine-package>=1"}
  },
  "parameter_mappings": {"create": {"speed": "velocity"}},
  "options": {
    "temperature": {"target": "create", "type": "float", "default": 0.7}
  }
}
```

This is a structural example for an engine with those native parameters, not a
working additional engine shipped by this repository. Adapter paths refer to
trusted installed Python code, loaded lazily; the JSON is not a substitute for
implementing a new inference API. No arbitrary Python expressions are evaluated.
Registration replaces Python dictionaries and fixed argparse backend choices.
--list-backends reads names without importing engine libraries. --backend selects
transcription/translation adapters; run exposes --transcription-backend and
--translation-backend. Synthesis selection remains model-based: its model entry
references a registered backend.

Transcribe/translate top-level `backend` selects their default adapter. Each
registered transcription/translation adapter provides a `model` object in its
backend entry containing repository/revision/directory/files, or translation pair
templates and overrides. Downloading, validation, and checkpoint signatures use
the resolved model declaration rather than a separate hard-coded file manifest.
Every `files` entry is an object with `name` and an absolute HTTPS `url`.
There is no implicit host-specific download URL or separate file_urls mapping.
URLs may interpolate `{repository}`, `{revision}`, `{source}`, and `{target}`;
substitution occurs after translation pair overrides, with URL-escaped values
(repository retains its slash). Unknown or missing placeholders are errors.
Literal URLs work without repository/revision metadata. File names must be unique
relative paths without traversal. Download errors identify the configured URL.
A synthesis model lives under synthesize.models as before. Registering a class
does not imply that existing model files are compatible with it.

Adapters implement these common contracts:

| Stage | Required interface |
| --- | --- |
| Transcription | No-argument construction, configure(device, compute_type), validate(model_path, language, options), transcribe(...) returning canonical segments/metadata and invoking progress/checkpoint callbacks. Input is mono 16 kHz audio; preserve offsets and optional multilingual controls. |
| Translation | Class-level options and validate_model(path); construction with path, options, target_prefix, device; settings, target_prefix, token_count(text), translate_batch(texts). Return complete nonempty text in input order. |
| Synthesis | Class-level options and sample_rate; construction with directory, voice, language settings, speed, options, device; synthesize(text, voice=..., speed=...) returning mono float audio. Per-call speed supports automatic speed adjustment. |

Configuration supplies dependencies and runtime distribution identities. Runtime
selectors are ctranslate2, pytorch, onnxruntime, none (CPU only), or adapter
(adapter manages native setup). Heavy engine imports belong inside methods,
after dependency consent/setup. GPU preflight chooses runtime by registered entry,
not command name. Multilingual translation resolves each pair through the registry.
Backend declarations are included in inference checkpoint/cache signatures.

Adapters call `native_call(configuration, operation, controls, extras)` to map
stable controls to native parameter names. String mappings rename a parameter;
`{"name": "duration_scale", "transform": "reciprocal"}` also supports inverse
speed conventions. Only identity/reciprocal are implemented. Extras are native
API settings and cannot collide with mapped application controls. Thus --speed
remains the stable speed API while options such as native temperature are exposed
through --backend-option without adding CLI parser arguments.

Configured option declarations specify target, type, and default. Supported types
are int, float, bool, str, dict, any, and list[...] of those types. Existing adapters
retain compiled default option values as fallbacks; valid config values override
them. The transcription adapter also discovers options from installed native
function signatures and applies configured declarations. Target operations and
parameter mapping belong to the adapter, not output formatting or orchestration.

## Model details

### Transcription

Default repository: `Systran/faster-whisper-large-v3`; directory:
`models/faster-whisper-large-v3`. Required runtime files are `model.bin`,
`config.json`, `preprocessor_config.json`, `tokenizer.json`, and `vocabulary.json`.
The configured download also includes the model README. These are CTranslate2
files; PyTorch `.pt` and GGUF weights are incompatible with this adapter.

### Translation language pairs

`translation_cleanup.py` implements the global/project `translation-cleanup`
object with ordered `fixed` and `regex` search/replace arrays. Fixed matches are
literal; regex uses Python `re.sub` including replacement backreferences. Validation
requires nonempty searches/string replacements, compiles patterns and validates
references without inference imports. Cleanup producing empty text is rejected.
The packaged fixed example converts `&quot;` to `"`; regex examples convert
`&lt; &lt;`/`&gt; &gt;` and variable-space forms to `«`/`»`;
there is no blanket entity decoding or implicit whitespace normalization.

Ordinary and multilingual translation checkpoints retain raw model responses.
Cleanup runs once at export, so changing only cleanup rules can reuse the original
inference checkpoint. Exported segments contain `translation_model_text` (original
model response) only when it differs from cleaned `text`; source/timing and embedded originals are untouched.
`processing.translation_cleanup` records the effective rules. This processing-only
configuration is separate from model identity; it does not invalidate raw caches.
Visual caches similarly retain raw strings, with cleanup applied when assigning
model-generated `translated_text`; copied targets/remembered user text are exempt.
Visual tracks and review retranslation provenance retain `translation_model_text` only when it differs from the final translation.
Speech-review Apply propagates the raw response in the sentence-correction audit
and, for an entire translated segment, in that segment's backup field. Even an
unchanged cleaned sentence can receive a new raw backup without rebuilding its SRT.

Resolve a pair-specific override first, then the templates:

```json
{
  "repository_template": "Helsinki-NLP/opus-mt-{source}-{target}",
  "directory_template": "models/opus-mt-{source}-{target}",
  "language_support": [
    {"source_languages": ["en"], "target_languages": ["de", "ru", "uk"]},
    {"source_languages": ["de"], "target_languages": ["en", "uk"]}
  ],
  "language_pairs": {
    "en-rm": {
      "repository": "Helsinki-NLP/opus-mt-en-ROMANCE",
      "target_prefix": ">>rm<< "
    }
  }
}
```

These fields belong inside `backends.translate.marian.model` in config.json. Overrides can also
specify directory, revision, and file lists. Target prefixes are included in
model input/token counts, but not saved source text. Not all OPUS language pairs
exist; do not silently pivot or select an unrelated model. Downloads use the
resolved file URLs directly; HTTP failures report the unavailable file and URL.

`language_support` groups declare supported template combinations; their Cartesian
products are checked excluding identical languages. Existing `language_pairs`
entries also declare support, so their overrides need no duplicate support rule.
Pairs absent from both declarations fail before any setup/inference; add a group
or a verified pair override when adding another available model. Templates alone
are naming rules and do not establish that every possible pair exists.
The transcription model's `languages` list declares supported source codes;
diarization declares `language_independent: true` or its own `languages` list.
Keep capability declarations synchronized with the selected model artifacts.
There is no host-specific repository API preflight. Complete local models do not
require an online availability check.

The Marian adapter requires config/tokenizer files, source/target SentencePiece
models, vocabulary, and PyTorch or safetensors weights. It loads with
`local_files_only=True`. Current Transformers support is restricted to 4.x.

The paragraph-versus-sentence Marian experiment, edge cases, complete local model
outputs and conservative interval-mapping findings are documented in
[Paragraph translation research](doc/research-paragraph-translation.md).
The follow-up comparison of rare and numbered sentence separators is documented in
[Sentence separator research](doc/research-sentence-separators.md). Both experiments
use synthetic text and local model settings; neither changes the production
translation strategy.

### Synthesis

`number_harmonization.py` parses localized numeric tokens before verbalization,
using canonical decimal strings and `Decimal` rather than floats. Global/project
configuration follows the normal source precedence; movie language-config settings
and reviewed overrides are merged last. The Russian and Ukrainian adapters render
canonical values directly into words in one pass. Other frontends receive numeric
text formatted with the configured target-language decimal separator. The resolved
numeric settings participate in cache identity only for passages containing digits;
there is no cache version change. Original JSON/SRT text is preserved.

`prepare_passage_texts` prepares the complete selected input in memory before
engine construction, cache reads, audio writers or generation. It batches all
uncurated/curated passages separately to preserve the existing adapter contract.
Previews retain the original prefix grouping and also prepare/check the remaining
movie text. Explicit time ranges still bound the checked input. Backend setup and
required model data files may be needed for frontend/character-map validation;
preflight never constructs synthesis weights. Silero's `synthesize_prepared`
consumes the checked text directly, as Piper already does.

`synthesis_warnings.py` checks every final backend-prepared passage, including
saved `synthesis_text`, explicit pronunciation overrides and cached passages.
The per-model language boolean `requires_spoken_numbers` (default false; true for
Silero ru and Piper uk) enables residual Unicode-digit diagnostics. Native numeral
frontends remain exempt. `validate-config` validates this capability without
optional inference imports. Diagnostic-only metadata is excluded from model and
language clip-cache signatures to preserve existing audio-cache identities.
Findings use code `UNSPOKEN_DIGITS` and include passage/source IDs/timestamps,
tokens, original text and the final prepared sentence. An append-only UTF-8
`<audio-stem>.warnings.log` is written before inference so findings survive later
engine failures. Each dated check records its scope and clean/not-applicable
status as well; existing log history is retained. Completed timing reports store
`processing.warnings.synthesize`, the log path and complete-input/rendered passage
counts under `speech_preparation_check`. `--stop-on-prep-error` defaults true in
synthesize/run; the owner default is `defaults.synthesize.stop-on-prep-error`.
Residual digits abort before inference/cache/audio work and are logged as errors.
With explicit false they remain warnings: a final stderr summary follows all
synthesis progress/overlap output and is repeated at pipeline completion.
Backend validation failures/invalid text always abort and log `PREPARATION_ERROR`;
false does not authorize silently discarding unsupported text. The flag is absent
from audio-cache identity and routed to the main GUI's synthesis settings page.
Log write failure is visible but does not discard successful audio/report outputs.

The pronunciation review list also includes ambiguous numeric tokens, stored in
`number_candidates` in the language config. Manual interpretations are persisted
under `number-harmonization.overrides.<target>` as canonical strings; null overrides
preserve original tokens. Numeric candidates never become pronunciation-map entries,
preventing double interpretation of three-digit decimal fractions. Both application
and movie settings are validated without loading optional inference libraries.

Review candidates retain an ordered `contexts` array containing every occurrence's
`start`/`end` timestamps, `segment_id`, character span, and source/translated sentences.
Repeats inside one segment retain separate character spans. First-occurrence scalar
fields remain available for older readers; re-identification replaces occurrence
metadata while retaining user pronunciation, numeric interpretation and ignore
decisions. The GUI defaults to context 1 and offers numbered context selection.

`sentence_edits.py` plans confirmed language-aware corrections across sibling
schema-1.0 transcripts, translation source references and embedded originals for
the same media. Replacements preserve segment IDs/timing; source sentences spanning
several original segments distribute replacement words proportionally over those
segments. Changed text invalidates word timings, stored subtitle cues and prepared
speech. Retained translations of changed source text receive `translation_outdated`.
SRT regeneration tracks affected owners and overlapping cues, retaining unrelated
subtitle text/formatting. Publication checks original bytes, backs up originals
under `.speech-review-backups`, and atomically replaces individual files, rolling
back its own writes on failure. This is not a filesystem-wide transaction.
Declined propagation stores `contexts[].local_sentence_edits` with original/text
provenance; re-identification preserves these local-only sentence corrections.
Confirmed propagation also rechecks existing candidates with the shared pure
detector against the updated target text before saving the review config. Absent
entries are removed, surviving occurrences and first timestamps are refreshed,
and review decisions are retained. Source-only mentions do not keep a target
candidate alive. Candidate removal/reindexing preserves selection by kind/word
identity and then visible neighbor order, including Save/automatic navigation and
Translate again Apply. Failed persistence leaves the original review list intact;
declined propagation keeps local-only context corrections and the unchanged file's
candidate. New words are added only through explicit identification.

`speech_review_translation.py` reuses the recorded backend/model/options/device,
with configured translation defaults as fallback, in the existing serialized
preview worker. The translator caches its engine by resolved model/settings/pair.
Adapters may implement `translate_with_context(text, before=..., after=...)`;
sentence-only adapters use the ordinary token-safe `source_pieces`/`translate_batch`
path. Context is never concatenated into Marian input, avoiding neighboring output
being mistaken for the selected sentence. Editable popup Apply authorizes immediate
propagation; stale-source results are rejected. Model/dependency consent uses the
worker's Tk-thread consent queue and never restarts the review window.

`speech_review_preview.py` provides a serialized background worker, original-media
streaming playback and a reusable TTS session. PyAV seeks to source-segment links
and accounts for original range offsets and selected audio tracks; sounddevice
receives mono sample buffers directly. Neither original playback nor TTS previews
write audio files. The preview session shares `prepare_speech_text` with
prepare-speech and builds the current language config in memory from unsaved review
rows. Backend preparation and numeric overrides are applied before synthesis.
The model identity excludes per-call voice/speed and review-text edits, retaining
one loaded session until the model/device/backend configuration changes or the
window closes. Worker context propagation preserves project configuration sources;
queue-delivered consent and progress events keep Tk access on its owning thread.
Optional playback dependencies are declared under `speech-review.dependencies`.
Numeric rows include all tokens and a separate `accepted` review decision.

`synthesize.default_models_by_language` selects a registry entry by normalized
output language; `synthesize.default_model` is the fallback. Explicit CLI or
configured command-default model selections take precedence. `resolve_synthesis`
uses the same resolver in standalone synthesis and pipeline preflight, and the
pipeline retains the resolved model name for execution and output paths.
Each entry declares its backend, directory, files/URLs, language settings,
voice prefixes, defaults, and aliases. Kokoro uses `kokoro-onnx==0.6.1`,
`kokoro-v1.0.onnx`, and `voices-v1.0.bin` under `models/kokoro-82m`.
Configured explicit HTTPS release URLs support hosts other than Hugging Face.

Adding a model name alone does not implement a new engine. Register its installed
adapter under backends.synthesize in config.json, declare dependencies and runtime versions,
validate language/voice compatibility, and include generation settings in cache
identity. The Kokoro adapter rejects Russian. Its packaged espeak-ng supplies phonemization without hidden
model downloads. A manual espeak-ng installation can be selected through
`PHONEMIZER_ESPEAK_LIBRARY` if needed.

Russian translation uses explicit `en-ru` Marian pair configuration; `en-uk`
is registered similarly. Neither translation model is asked to produce stress
annotations. Translation output stays suitable for subtitles and review.

`silero-ru` loads `v5_6_ru.pt` directly through
`torch.package.PackageImporter(...).load_pickle("tts_models", "model")`.
No torch.hub repository execution/download or separate stress service is needed.
Its registered runtime is PyTorch, reusing CUDA setup and error context independently
of the ONNX engines. Native stress/ё/homograph switches, types and defaults are
declared in `backends.synthesize.silero.options`; `voice` maps to `speaker`.
The model manifest declares its native file, 24 kHz output and bounded input
chunk size. The adapter preserves all words, preferring sentence boundaries.
Its native interface lacks a documented continuous numeric speed multiplier;
`synthesis_audio.change_tempo` applies PyAV/FFmpeg `atempo` after concatenation,
including flushing delayed audio. No pitch shift or external FFmpeg is used.

`piper-ru` and `piper-uk` load approved local ONNX files with `piper-tts==1.3.0`.
They retain their native 22,050 Hz sample rate. Configured `speaker_ids` map
catalog IDs to native speaker indices; Ukrainian has three speakers. The native
frontend selects text input for Ukrainian and bundled espeak-ng for Russian.
`piper_text.py` prepares the Ukrainian character-model input using its configured
`text_normalization` profile. It applies case-insensitive pronunciation overrides,
lowercase conversion, configured presentation/phonetic character replacements,
Latin letter-name spelling, and num2words 0.5.14 cardinal/decimal/percentage
expansion. Latin accents fold before spelling; Ukrainian ї/й and stress marks
remain in the native NFD representation. Unknown remaining characters raise an
error, preventing Piper's native phoneme-to-ID helper from silently skipping them.
The dependency belongs to the normal registered Piper setup, including pipeline
`--auto-install`, and its version is recorded with other runtime distributions.

The optional adapter `prepare_texts(directory, texts, settings)` hook runs after
normal dependency/model setup and before model loading, caching or audio writes.
Piper checks every selected passage against the local native character map and
prints one summary of Latin tokens that need pronunciation review. Generation
consumes prepared text through `synthesize_prepared`, including speed retries,
without repeating replacements. Reports
add `synthesis_text`; input transcript/subtitle files remain untouched. Options
with target `prepare_text` are never passed to native SynthesisConfig. Existing
cache mechanisms apply without introducing a new cache version or migration.

`language_config.py` owns the shared default path
`<media-folder>/<media-stem>_generated/<media-stem>.language-config.json` for visual
review, merge dictionaries, remembered translations and speech preparation.
The optional `processing.language_config` path overrides discovery for a JSON.
Sidecar writes are atomic, serialized in-process and check external modifications.
`dictionary_extension` maps normalized language codes to word lists;
`translation_extension` is an array of multilingual objects. GUI saves match either
known language value, extend one matching object and reject ambiguous matches.
Each active language value contributes tokens to dictionary coverage and merge
hyphen checks; vocabulary participates in the review assessment cache key.
Remembered whole-text translations override inference/cache results. `_examples`
contains inactive examples and never contributes vocabulary or translations.
Existing schema 1.0 pronunciation maps remain accepted. `prepare-speech` discovers
the shared file when no map is selected; run also discovers it when pronunciation
dictionaries exist and preparation is enabled. Standalone synthesis also discovers the movie dictionary unless disabled with
`--pronunciation-map false`; missing discovered files are optional.

`pronunciation.py` loads documentary UTF-8 JSON with schema_version `1.0` and
`languages: {normalized_language: {original_word_or_phrase: pronunciation}}`.
It validates every dictionary, rejects duplicate JSON keys and unknown schema
fields, and selects the exact resolved synthesis language. Empty dictionaries
are allowed; absent requested languages are errors. Keys and values must be
nonempty strings, and keys cannot have surrounding whitespace. Paths resolve
against cwd. CLI `--pronunciation-map` belongs to defaults.synthesize and run
inherits it via RUN_DEFAULT_SOURCES. Standalone synthesis honors an explicit/configured path, otherwise discovers the
movie dictionary if present; `--pronunciation-map false` disables discovery. validate-config validates configured maps under both
defaults.synthesize and defaults.prepare-speech; pipeline preflight validates
the selected map before media/dependency setup, even with validate-config skipped.

prepare-speech (or standalone synthesis with a loaded map) applies documentary entries before adapter normalization,
with Unicode word boundaries, longest match first at each input position and
one nonrecursive regex pass. Documentary matches are case-sensitive. CLI/backend
pronunciation_overrides > documentary entries > model-profile entries; precedence
compares names case-insensitively, retaining existing case-insensitive matching
for backend/profile entries. Piper exposes `pronunciation_configuration()` for
its profile entries and accepts `pronunciations_applied=True` in prepare_texts
to normalize without another replacement pass. Other adapters can use the same
optional hooks; the map itself requires no Piper dependencies. The selected raw
dictionary is included in the existing signature only when a map is selected,
preserving cache_version and identities for runs without maps. Map file paths,
mtime and other language dictionaries do not affect clip identity. All reports
retain original text and the synthesis input. Preparation adds fields to the
input JSON in place; original text/timings and SRT remain unchanged.
This accepted-entry format supports future context-aware proposals only after
human review; automatic generation and universal transliteration are out of scope.

`prepare-speech` is a pure JSON stage between translation and synthesis in STAGES.
It is enabled in run only with a resolved pronunciation map and updates the
translated JSON in place. No separate speech JSON or preparation output flag exists.
Shared atomic publication applies. Standalone preparation uses confirm_overwrite
on the input JSON (tri-state confirmation, with no stdin access in scripts).
Pipeline preparation always sets overwrite=True, independent of run --overwrite;
other stages retain their own overwrite behavior. --skip prepare-speech reuses
saved synthesis_text in the translated JSON without reopening the map.
The stage resolves the configured adapter/profile and typed backend options but
never loads weights, sets up dependencies, downloads files or normalizes characters.
Per-segment synthesis_text contains the single-pass merged pronunciations; original
text, timings, IDs, speaker/language fields and SRT remain unchanged.

speech_preparation records schema_version, language, selected pronunciation_map
contents, profile_pronunciations, pronunciation_overrides and synth_model. This
metadata makes cache identity self-contained without needing the map file later.
Synthesis prefers segment synthesis_text, joins it alongside original passage text,
and suppresses further profile/backend pronunciation replacement for prepared
passages. Engine normalization still runs. Mixed prepared/unprepared segments
form separate passage groups. Prepared text and preparation metadata enter existing
clip identities; plain transcripts without maps retain legacy identities.
An explicit standalone synthesis map rebuilds from original text, replacing saved
preparation. To change overrides on prepared inputs, regenerate preparation or use
an explicit map; never recursively modify accepted pronunciation values.
run always sets synthesis.pronunciation_map=None and keeps narration output naming
based on the translated JSON. The stage
can run without synthesis for review and persists if subsequent inference fails.

The adapter does not add a separate accentuation model. `speed` maps reciprocally
to native `length_scale`; native noise/normalization/volume options live in config.
CUDA providers must initialize successfully; inference fallback is disabled.

Configured synthesis classes receive `model_configuration` separately from backend
registration. An optional model `sample_rate` overrides the adapter default without
loading weights. Shared synthesis has no required phonemizer field and delegates
option range checks to an optional adapter `validate_options(settings)` hook.
Numeric option declarations can provide inclusive `minimum`/`maximum` bounds;
the registry validates configured defaults and the shared option parser validates
CLI values. Piper's nonnegative settings use these config bounds. Native operation
targets select which settings each adapter forwards.
Existing Kokoro cache signatures are preserved; new native-file model settings,
language settings and speaker mappings participate in cache identity. Original
transcript/subtitle text is never rewritten during synthesis.
Adapters may supply `cache_configuration()` to contribute model-specific identity
without teaching shared synthesis about their native settings.
`validate_configuration()` is an optional class hook for native model settings;
the registry invokes it when attaching a resolved model, without importing engines.

`pipeline_preflight.check_translation_plan` checks declared target support before
automatic source detection, all known source pairs at startup and newly detected
source/tag pairs immediately after transcription. Language/model preflight precedes
media dependency setup, output confirmations and inference. Runtime preflight
still prepares enabled runtimes before transcription, preserving restart behavior.
Reused tagged transcripts are checked across all languages, including passthrough
target segments, and a single model-path override cannot select multiple pairs.

Silero Russian weights are CC BY-NC 4.0; Piper runtime is GPL-3.0 and voice terms
are independent. Release-specific Silero URLs are explicit, but are not a checksum
pin. Piper manifests use the configured revision placeholder; use a commit hash
and a fresh model directory when pinning a deployment.

Each synthesis language declares `voice_ids`, listing its available
voice IDs. Shared voice normalization uses this local catalog for full IDs and
unprefixed aliases, after explicit aliases. Apply it to pools and speaker
overrides before filenames/cache keys are built. Reject incompatible or ambiguous
catalog matches. `voice_prefixes` are descriptive only; inference never validates
against them, and models may omit them entirely.

Each language's `default_voice_ids` is an optional array of voice names in
preference order, normalized through the same validation as explicit CLI pools.
When absent, null or empty, use that language's `voice_ids` as the pool.
An explicit --voice replaces the array. Map integer speaker N to pool[N % len(pool)]
unless --speaker-voice overrides N; preserve speaker IDs rather than ranking their
order of appearance. Reject malformed defaults or an empty effective pool before inference.

### Diarization

The `diarize` entry selects NVIDIA Nemotron-3-Diarization Q8 GGUF at a pinned
repository revision and NeMo-Speech.cpp 0.2.0. The native runner avoids requiring
Transformers 5 or NeMo in the Marian environment. Model/runtime directories
default to `models/nemotron-3-diarization` and `models/runtimes`.

Runtime archives are selected by OS/architecture/device and verified against
pinned SHA256 values. Extraction validates paths, rejects escaping entries,
stages files under the configured parent, and atomically publishes the runtime
directory. Existing incomplete destinations produce guidance rather than deletion.
Native library paths are scoped to the child process; no system PATH changes.

### Download policy

`--auto-install` covers both packages and model/native runtime downloads.
Otherwise ask only in interactive terminals. Downloads stream through the Python
standard library to temporary files, check Content-Length when available, and
publish complete files. Skip existing nonempty files; replace empty files only
after authorization. Failed files restart from the beginning on retry.

Existing model files are not checksum-verified. Use a fresh directory for a
suspect model or changed revision. Whisper/Marian defaults use `main`, which can
change; pin a commit hash in the file URLs (or in revision when a URL uses
`{revision}`) and use a new directory for reproducible setup. Repository and
revision are descriptive metadata for literal URLs and do not redirect downloads.
`--overwrite` applies to operation outputs, not model weights.
Its parser value is tri-state: None asks on collisions in an interactive terminal,
True allows replacement, and False rejects existing outputs. Use nargs="?",
const=True, boolean_argument and default=None, with null in config defaults.
Shared output.check_outputs/confirm_overwrite return the resolved policy; callers
store it on the stage namespace for later publishing and repeated checks.
Do not prompt for nonexistent outputs or read stdin when noninteractive.
OperationCancelled escapes the stage and stops the whole pipeline; the CLI reports
cancellation without an additional error pause. Pipeline preflight confirms known
enabled-stage outputs before inference; language-dependent paths may be deferred.

## Runtime setup and GPU discovery

Check only the requested operation's dependencies. Interactive consent or
`--auto-install` authorizes pip using the current interpreter. Print exact
manual commands when setup fails. Noninteractive runs never read stdin.

- **Transcription:** CTranslate2 plus CUDA 12/cuBLAS/cuDNN 9 on GPU. Automatic
  Windows discovery registers NVIDIA pip-package DLL directories for the process.
  Existing compatible manual installations are accepted.
- **Translation:** CUDA-enabled PyTorch; setup selects PyTorch 2.8.0 from the
  official CUDA 12.8 wheel index when a CPU build needs replacement.
- **Synthesis:** ONNX Runtime GPU `>=1.21,<1.27` with CUDA/cuDNN dependencies.
  This range retains CUDA 12 compatibility. Replace conflicting CPU/GPU ONNX
  distributions only after consent. GPU ONNX also supports explicit CPU operation.
- **Diarization:** managed native executable or an explicit existing runtime.
  No model/runtime setup when diarization is disabled.

Probe native runtimes in child processes before modifying packages to avoid
loaded Windows DLL locks. Setup restarts the same command with a loop marker.
On Linux, automatic setup supplies NVIDIA library directories in the child
`LD_LIBRARY_PATH` before Python starts.

For **manual Linux transcription setup**, expose the installed libraries before
launching Python:

```sh
.venv/bin/python -m pip install -e '.[gpu]'
export LD_LIBRARY_PATH="$(.venv/bin/python -c 'from importlib.metadata import distribution; from pathlib import Path; packages=("nvidia-cuda-runtime-cu12", "nvidia-cublas-cu12", "nvidia-cudnn-cu12"); print(":".join(sorted({str(Path(distribution(p).locate_file(f)).parent) for p in packages for f in distribution(p).files or [] if ".so" in str(f) and "/lib/" in str(f)})))')${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
.venv/bin/python -m video_audio_translator check-gpu
```

Automatic installation/restart handles this discovery for the child process.
`check-gpu` does not load weights, test other engines, or guarantee VRAM capacity.
The development GPU is an RTX 3050 laptop with 4 GB VRAM. Keep Whisper workers
at one unless memory use has been considered. No silent device fallback.

## Data contracts and output publication

`stage_warnings.py` owns application warning provenance. Result documents use
`processing.warnings.<stage>` arrays of records with stable content-derived `id`,
`code`, `message` and optional source artifact/segment IDs, timestamps and evidence.
The collector is scoped with ContextVar rather than parsing arbitrary engine stdout.
Transcription review/removal, transliteration fallback, checkpoint cleanup,
synthesis residual digits/drift/overlap, visual pivot review and narration overruns
use the shared warning API. Fatal exceptions remain errors, not warning results.

`warning_stage` wraps transcription, diarization, ordinary/multilingual translation,
pronunciation/speech preparation, synthesis, visual processing and mux. It inherits
the input JSON, narration report, visual metadata and pipeline chain, resets only
the executing stage's bucket, and merges by stable ID. Shared findings from merged
inputs appear once; differing contexts retain separate records. Embedded original
transcripts retain their canonical warning groups. `processing.warnings` is the
only supported warning format; there are no legacy-field or string-entry adapters.
Explicit parent buckets, including empty arrays, override historical embedded
groups so resolved findings cannot be resurrected by reading an original transcript.
An existing unreviewed transliteration fallback is reassessed on each run rather
than disappearing just because its Cyrillic value was cached.

Normal publishers attach warnings before atomic JSON publication. Finalization
also captures late cleanup/overlap warnings and updates only warning metadata,
comparing original bytes before replacement to preserve concurrent external edits.
Subtitles, audio and source text are untouched. The pipeline forwards the merged
in-memory map between stages and emits a final grouped summary after all engine
output; standalone entry points emit their own final summary. Summaries and full
records append to output-adjacent `.warnings.log` files. Existing visual render
reports receive metadata; media-only mux creates no synthetic result JSON.
Warning metadata stays outside audio-cache/model identity.

Canonical artifacts are UTF-8 JSON, schema version `1.0`; SRT is a review/export
format. Timestamps are seconds from the start of the decoded audio stream.
Generated final JSON documents and reports use compact separators with no pretty
printing, matching journal record formatting, followed by one newline. This
applies to transcription, translation, speech preparation, synthesis reports,
visual OCR/translation/render reports, review saves/backups and OCR profiles.
Unusual container offsets/discontinuities can require a subtitle delay in VLC.

| Field | Contract |
| --- | --- |
| `schema_version`, `created_at` | Schema identifier and creation timestamp. |
| `timestamp_unit`, `timestamp_origin` | Seconds relative to decoded audio start. |
| `source` | Original media path, selected audio track, duration, decoded sample rate, and available codec/original sample rate/bitrate metadata. |
| `language` | Language of the current text. |
| `speakers` | Assumed speaker `0` or detected integer speaker IDs/labels; not verified personal identities. |
| `processing` | Backend/model identity, versions, effective settings, device, elapsed time, and recovery metadata. |
| `segments` | Sequential IDs, start/end, text, speaker ID, words where available, and recognition/source metadata. |
| `text` | Combined segment text. |

Word text preserves backend leading spaces; segment text is trimmed. Timestamp
values must be finite and valid. Nonfinite metadata/metrics are normalized to
JSON `null` before strict serialization; legitimate infinite VAD settings must
not prevent saving completed recognition. No-speech input produces empty outputs.

Translation retains `original_transcription`, source segment IDs/text, and speaker
IDs. Group adjacent fragments within sentence, pause, speaker, and token limits.
Before token splitting, join_compound_fragments joins trailing hyphen + leading
letter across adjacent segments with matching speaker/language and <=0.5 s gap
(up to 50 ms overlap). Preserve the hyphen and omit boundary whitespace. Exclude
coordination words (und/oder/sowie/beziehungsweise/bzw/and/or) to preserve suspended
compounds. Carry every source ID through the internal merged fragment; never edit
the saved input/original_transcription. Joined tokens are indivisible when enforcing
model input limits. Apply this within each contiguous run of multilingual input.
Split oversized units at word boundaries and mark proportional timing approximate.
Do not silently truncate input/output or attach source word timings to translated
words. Deterministic beam search is the default.

Marian detects missing EOS and EOS at the generation cap (which may be forced
by the model). It retries only incomplete rows using progressively smaller source
chunks, preferring sentence boundaries near the midpoint. Completed rows remain
unchanged; truncated attempts are discarded. Recursion stops at one source word
with an explicit error if still incomplete. Generation settings and cache
identities remain unchanged, so successful cached blocks stay reusable. The
`TRANSLATION_SPLIT_FOR_TOKEN_LIMIT` warnings record each affected input block,
full source text, successful source chunks, token cap and source region/segment
IDs and timing. Individual retries do not print warnings during inference; the
normal final stage warning summary lists the affected blocks after completion.
Visual cache values remain strings for ordinary translations; affected values
store `text` and `translation_splits`. Existing string records remain readable.
Reused diagnostic records rebind region IDs/timing to the current visual JSON.
Transcript checkpoints retain diagnostics on completed translated segments and
replay them on export. Older caches without diagnostics cannot reconstruct
historical split events; no cache identity change or forced regeneration is used.

SRT uses word timings where coverage is reliable, targeting 84 characters and six
seconds per cue with 42-character wrapping. Preserve all recognized text when
coverage is insufficient. These are heuristics, not guaranteed sentence boundaries.

`output.py` normalizes JSON/SRT suffixes case insensitively, preserving language
suffixes on base names. Protect source/model files and existing outputs. Stage
complete outputs before publishing; replacement is atomic **per file**, not a
transaction across JSON/SRT or audio/report pairs. Failure between publications
can require rerunning with `--overwrite`.

## Recovery and caching

### Multilingual source handling

Transcribe/run --multilingual-source is opt-in. --language-confidence-threshold
defaults to 0.85 and must be finite in [0,1]. Enable faster-whisper's multilingual
decoding windows, but never use their language as a label for every resulting
text segment. After optional diarization, copy the final document and classify
each segment's text with lingua-language-detector==2.1.1. Its models are bundled
with the optional package; install only when requested using existing consent.
This pin supports the project's Python 3.11–3.13 environment.

The overall language stays the explicit source code or initial audio detection.
It is the fallback and default filename code, not a per-window identity. Switch
away from it only when the top proposal confidence strictly exceeds the threshold;
equal/lower and unidentifiable proposals use fallback. Store segment language and
language_detection (proposed/selected language, confidence, fallback, threshold,
fallback_applied, review_recommended). Top-level languages lists selected tags;
language_detection records detector version, decision rule and counts. Scores
are not calibrated accuracy guarantees. No automatic splitting within one mixed
segment; language switches shorter than segment boundaries remain a limitation.

Raw ASR checkpoint signatures include multilingual_source when enabled; tagging
and threshold are postprocessing, preserving raw journal data on failure. A
changed threshold can reuse raw recognition under its normal overlap recovery.
Do not load the detector when multilingual tagging is disabled or transcribe is
skipped. An enabled flag with skipped transcription requires already tagged JSON.

Translation dispatches to multilingual_translation for detector metadata or
segment language tags, including manually edited tags. Segment tags override
the top-level fallback. Resolve/download all required pairs and prepare runtimes
before inference. --model-path is valid only with one non-target source pair;
multiple pairs require config directories. Build token-bounded units within
contiguous same-language runs, retaining speaker boundaries. Load a Marian model
once per required source pair, translate all that language's runs, then delete
the backend, collect garbage and empty CUDA cache before loading another. Target
language segments pass through with words=[] and source text/IDs retained. Restore
chronology by piece start with original segment order as a tie breaker and assign final IDs only
to copies, keeping checkpoint IDs unchanged.

Use one TranslationCheckpoint at <output-stem>.partial.<source-language>.jsonl
per translated language. Reuse the compact 60-second buffered journal format,
validate input/model/settings/unit signatures, flush each completed group, and
retain all journals until final JSON/SRT publication succeeds. Completed language
groups still load their model to reconstruct/validate units on resume, but do not
repeat generation. Processing records per-pair identity/settings/reuse counts;
translated segments record source_language and target language. If fallback and
target match, default to <stem>.<target>.translation.json to avoid input collision.

`checkpoints.py` stores compact append-only JSONL, with no indentation or separator
spaces. It buffers completed records and flushes/fsyncs about every 60 seconds
using a monotonic wall clock. Check the interval when results arrive; a long
inference call can delay a flush. Completion and graceful exceptions force a
flush. Torn final lines are truncated on recovery; corrupt complete records fail.
Keep journals until both final JSON/SRT files have been published.

### Transcription recovery

Automatic source detection resolves default final filenames to the detected code
(e.g. `.de.transcript.json`/`.de.transcript.srt`) when metadata arrives; explicit output names remain
unchanged. Keep the `.auto.transcript.partial.jsonl` journal name stable across restarts.
Check detected final paths before consuming transcription segments and again at
publication. The pipeline follows `result_json` and updates translation input;
when skipping transcription, discover a unique source JSON by media path and
audio track, excluding translations. Ambiguous matches require an explicit path.

Signature includes input path/size/mtime, model file identities, audio track,
language, prompt, settings, device/precision, and runtime versions. Retain a
prefix and restart at a safe segment boundary about 30 seconds before the saved
high-water mark, preferring a nearby pause. Pass the last 223 tokens of retained
text as Whisper context. Decode the original audio again and offset new timestamps
back to its timeline.

Replace the overlap tail rather than matching text. Keep the durable old tail
until replacement catches up or the resumed pass successfully ends. An interruption
during catch-up must not discard earlier saved work. Diarization changes only
the final copied document; its failure preserves raw recognition recovery data.

### Translation recovery

Signature includes input identity/content hash, model file identities, language
pair/prefix, effective generation settings, batch size, device, versions, and a
hash of grouped source units. Device is recorded as metadata but excluded from
compatibility comparisons, including for existing journals and multilingual
translation, so CPU/CUDA switches preserve completed batches. Validate an entire
completed batch before queuing it. Resume by skipping validated completed units.
Model loading and unit building
still occur to validate compatibility. Changing batch size/settings can require
`--no-resume` or another output path.

### Synthesis cache

Passages group adjacent text without crossing speakers. Stable SHA256 keys
include text, model path/file metadata, actual passage voice, language, speed,
settings, runtime versions, and device. Validate cached clips before reuse;
incomplete clips regenerate. Legacy WAV clips may be read and copied to FLAC
without deleting the original. Changing speed invalidates affected clips.

Default cache directory is `<output-stem>.clips/`. A different voice pool can
change the default output/cache name; an explicit stable output permits reuse
of unaffected per-voice clips. Rebuild the final audio after interruption.

## Speaker assignment and audio timeline

Nemotron reads a temporary mono 16 kHz PCM WAV and produces RTTM through the
`v3-offline` stateful chunked preset. Clean temporary WAV/RTTM on exit. Map RTTM
labels to integers in first-arrival order, maximum eight speakers. Assign words
by temporal overlap and split segments at speaker changes while preserving text.
Use approximate dominant/nearest assignment for unsplittable text. Retain
`recognition_segment_id`, `speaker_assignment_approximate`, and `overlapping_speech`.
IDs are local to the recording and not stable identities across recordings.

Synthesis cycles a comma-separated pool by numeric speaker ID modulo pool length.
Explicit speaker overrides take priority. Reject malformed/duplicate/unknown
speaker assignments and incompatible voices. Reuse one ONNX session with
per-passage voice selection. Reports record the mapping and actual passage voices.
Overlapping source speech is synthesized sequentially, not mixed.

Aligned synthesis inserts silence near source starts, moves later speech to avoid
overlap, and warns on drift. Never truncate narration or automatically change
speed unless the user explicitly enables --auto-speedup. Full aligned output is padded to source duration if shorter; previews are
not padded to the complete timeline.

After assembly, compute overlap diagnostics from grouped passage clip durations
at their original source starts: for each passage except the last,
`min(duration, max(0, source_start + duration - next_source_start))`. Sum these
seconds and divide by total generated clip duration, excluding inserted silence
and final padding. Do not use shifted playback ends, which would count accumulated
drift repeatedly. Include cached clips and restrict previews to generated passages.
Store per-passage duration/overlap and top-level `overlap_diagnostics` in the report.
After successful publication in aligned mode, warn when the fraction strictly
exceeds `--overlap-threshold` (default 0.05, finite range 0–1). Sequential mode
records diagnostics without warning. Estimate suggested speed as current speed
times (1 + fraction); without --auto-speedup do not change speed automatically. Never promise exact timing,
or recommend a value outside the adapter's 0.5–2.0 range. Threshold changes do not
invalidate clips, because this setting affects diagnostics only. Expose the same
flag in run and forward it to synthesis.

### Opt-in passage speed adjustment

`--auto-speedup [true|false]` defaults false on synthesize/run; a bare flag means
true. Reject sequential timing when enabled. Before writing a passage into AAC,
generate/reuse its base-speed clip and calculate overlap with the next source
start from its own source start, excluding inherited playback delay. If overlap is
positive, retry at
`candidate = current_speed * current_clip_duration / source_window_duration`,
then apply the selected model's `dynamic_speed_increase` correction once to that
**total candidate**, and cap the result at `--speedup-max` (default 2.0).
Validate a finite limit in [0.5, 2.0], at least the requested speed when
auto-speedup is enabled. `defaults.synthesize.speedup-max` is inherited by run
via RUN_DEFAULT_SOURCES; do not duplicate it under defaults.run. Stop retries
at the configured limit and record it as `auto_speedup_settings.maximum_speed`.
The limit is not part of clip identity; actual generated speed remains in the key. No hardcoded margin is added.

Each model may declare:
```json
"dynamic_speed_increase": {
  "fixed_factor": {"enabled": true, "value": 1.01},
  "lookup_table": {"enabled": false, "value": {}}
}
```

The methods are mutually exclusive; an absent section or both disabled means
no correction. Fixed factors must be finite numbers >=1. Lookup values are
positive finite numbers keyed by unique positive finite numeric strings. The
lookup table must be nonempty when enabled. Parse/sort keys numerically and
interpolate linearly; outside the table (including above its maximum), or when
the interpolated value is <=1, use factor 1. Never re-lookup the corrected speed.
Kokoro enables the measured 1.00–1.46 lookup table; Silero enables fixed 1.01.
Piper models have no correction by default. `validate-config` and synthesis
validate settings without loading inference libraries.

The report records the resolved settings under
`auto_speedup_settings.dynamic_speed_increase`, the formula, and the speed cap.
Each retry records `method`, `uncorrected_total_speed`, `lookup_value` (null
outside the table), `correction_factor`, `corrected_total_speed`, `speed`, and
`speed_capped`. Correction configuration is excluded from clip identity;
actual selected speed remains part of each clip key.

By default apply the formula once using requested base speed and original clip
duration. --retry-speedup [true|false] defaults false and requires --auto-speedup;
only when enabled allow up to three adjustments, with subsequent attempts using
current selected speed/duration and remaining own overlap. Stop on a fit,
maximum speed, nonpositive available window, or no duration improvement. Keep
the shorter previous clip if a candidate is not shorter. Do not truncate text.
The last passage has no following boundary and is not automatically accelerated.

The adapter accepts a per-call speed override while reusing its ONNX session.
Refactor clip generation/cache access into one helper for base and adjusted
speeds. Hash each variant with its actual speed, retaining original cache keys
for base-speed clips; timeline/auto-speedup diagnostic settings are not generation
keys. On restart, replay selection using cached base/variant clips. Store selected
speed, initial duration, retry candidates, own source-timeline overlap, inherited
delay, inherited overlap (actual overlap minus own overlap), actual-timeline overlap and
stop reason per passage. The top-level speed stays the requested base speed.
The final overlap summary is calculated from selected clip durations. Its
recommended speed starts with `requested_speed * (1 + overlap_fraction)` and
applies the same model correction once to the total estimate. Store the
calculation under `overlap_diagnostics.suggested_speed_correction`; retain the
uncapped corrected estimate in `suggested_speed` so warnings can explain values
above 2.0 instead of suggesting unsupported commands. Residual
overruns still shift later speech and retain the usual warning behavior. Warning
threshold is independent of whether auto-speedup retries a passage.

Clip audio is lossless FLAC with 24 kHz PCM16 samples. Stream final mono AAC into
M4A using PyAV; no full temporary WAV track is needed. Bitrate precedence is CLI,
then positive valid `source.audio_bit_rate_bps`, then **125000 bits/s (125 kb/s)**.
Do not use container/video bitrate. The report records the target and its source;
actual average AAC bitrate can differ.

## Video assembly

Remux video packets, unselected original audio, and replacement AAC audio into MP4
through PyAV. Replace only the selected audio track, preserving stream order,
metadata and dispositions for retained streams and the original selected track's
disposition on its replacement. Preserve picture timestamps and place narration
at the selected original audio stream's timestamp origin. Omit subtitle and data
streams. Interleave by DTS; a missing DTS alone must not discard a valid video packet.

The selected zero-based track is stored in `source.audio_stream` by transcription,
preserved in translated JSON, and copied into the synthesis report. Standalone
mux reads the report beside the M4A; explicit --audio-stream overrides metadata,
otherwise fall back to 0 if absent. Validate report task, audio/media paths and
track type/range; mismatched paths require an explicit override after moving files.
Standalone mux resolves language from `--language`/configured defaults, then the
adjacent synthesis report's `language`, then legacy English fallback when absent.
The shipped `defaults.mux.language` is null. Validate inferred report task/audio
path; use one resolved language for filenames, stream metadata, visual JSON checks
and ranged mux recursion. An explicit audio-track override does not disable language
inference. A rendered/renamed video still needs an explicit replacement track when
its path differs from the synthesis source; language inference checks the audio path.
Pipeline mux also reads metadata when no track override was explicitly supplied,
so skipped stages can reuse narration from a nonzero original track. Separate
music/narration tracks are preserved as alternatives, not mixed for simultaneous
playback. Copied audio codecs, as well as video, must be MP4-compatible.

Use MP4 faststart. Reject incompatible codecs rather than silently re-encoding.
Keep unequal stream durations; do not trim to shortest or generate freeze frames.
Container duration follows the longest stream, with player-dependent behavior
after the picture ends. Stage output and atomically publish after successful mux.

## Maintenance and validation

### Visual text translation

`translate-video-text` is independent of the speech `run` pipeline. The optional
`--translated-audio` replaces one audio stream in the same encoding pass as the
visual overlays. It shares `muxing.copy_stream`, audio-report track selection,
timestamp offset rules and DTS-ordered packet merging. Other audio streams retain
their original packets, order and dispositions. A separate source demuxer feeds
audio while video decoding/encoding yields delayed packets; `heapq.merge` keeps
memory bounded. Video is encoded through PyAV; no FFmpeg executable is invoked.
The renderer currently supports one unrotated 8-bit video, even dimensions,
H.264/yuv420p, and horizontal opaque text boxes at sampled positions. It omits subtitle/data streams.

Register OCR adapters under `backends.ocr.<name>` with `validate_model(path)` and
`recognize(PIL_RGB_image)` methods. A result is a list of `{text, confidence,
polygon}` lines with four original-resolution points in top-left, top-right,
bottom-right, bottom-left order. Heavy imports belong inside initialization.
`ocr.backend` selects the default; model files, declared languages, dependencies,
options and native parameter mappings live in the registry. Native mapping names
may use dotted paths (RapidOCR's parameter convention).

The shipped adapter uses RapidOCR 3.8.1 and explicit PP-OCRv5 ONNX model paths:
mobile detection, Latin recognition and the orientation classifier. RapidOCR
initializes its classifier even when orientation classification is disabled, so
its file remains in the consented manifest. All files use explicit versioned URLs
from [the upstream model manifest](https://github.com/RapidAI/RapidOCR/blob/v3.8.1/python/rapidocr/default_models.yaml).
The recognizer dictionary is embedded in the ONNX model. No engine-managed model
downloads are needed. OCR is deliberately CPU-only in the initial adapter;
CLI translation defaults to CUDA and retains explicit CPU/CUDA controls and
error context. Visual and speech review translation use CPU regardless of the
recorded inference device or CLI defaults.

Visual export supports `--render-threads` on `translate-video-text`, `mux` with
`--with-text`, and `run`. The default is 75% of available logical CPUs, rounded
down with a minimum of one worker. Prefer `os.process_cpu_count()`, then process
affinity, then `os.cpu_count()` (unknown counts use one). A null configured
`render-threads` selects this hardware default. Explicit counts and CPU percentages
are accepted. Percentages use the process-available logical CPUs and round to the
nearest whole thread, with a minimum of one. OCR, merge workers, and text request
concurrency use the same percentage calculation.
Run inherits the visual command's validated default. Values above one select
spawned worker processes that independently seek, decode, composite and encode
video-only MP4 chunks. One worker retains sequential rendering with automatic
native codec threading. Multiworker decoding/encoding uses one native thread per
process to avoid oversubscription. Dynamic patch cache memory is divided across
workers. The scheduler normally creates three chunks per worker, extends the count
to keep long jobs near two minutes, and limits short previews to approximately one
chunk per two seconds. Effective workers are capped by the chunk count. The render
report records requested `render_threads`, actual `render_workers`, chunk intervals
and frame counts, codec thread limits, initialization and encoding timings.
Worker failure/cancellation signals running workers, cancels queued jobs and joins
the pool before temporary files are removed. Rendering/muxing failures preserve
existing final outputs. Video/report publication remains individually atomic,
rather than a transaction spanning both files.

Patch preparation uses the selected thread count without percentage progress.
Frame-rendering elapsed time starts after patch preparation and process-worker
initialization. Rendering
updates progress only when the completed integer percentage increases.
Motion and patch preparation timings
are recorded separately in the render report. Font coverage is checked once at
the selected size, while bounded thread-local font/measurement caches reuse
repeated layout work. Expected excluded/hidden regions stay in report diagnostics
and print individually only in verbose mode; layout errors still print normally.

After patch preparation determines actual renderable intervals, the console prints
estimated text-bearing frames, moving-text frames/percentage and static-only text
frames before worker initialization. `text_motion_statistics` stores the same summary
in the render report. Counts project unions of half-open visibility/motion intervals
onto the video's nominal frame clock, accounting for range offsets; they require no
extra picture decode and are explicitly estimated for variable frame rates. Hidden,
excluded, review-filtered and failed-layout tracks do not contribute. Overlapping
labels count each frame once. Nonzero interpolated movement, including subpixel
movement, counts as motion; paths clamped stationary at picture edges and later
static holds do not. These are frame-coverage statistics, not a timing profile or
a count of frames that resample background colors.

Workers receive prepared text layouts and grayscale glyph masks. Color changes
fill a small background patch and composite the cached mask in the selected text
color, without repeating font fitting, wrapping or glyph rasterization. Export
composites directly onto its owned decoded RGB picture after all sampling; review
previews retain copy-on-write behavior to preserve their source picture. Static motion intervals reuse
position calculations until a movement/anchor event or visible-region change.
Overlap-group and composition plans use geometry keys, allowing reuse across
new region IDs on otherwise identical slides. Moving text invalidates static
position reuse, but colors during motion are interpolated from sampled endpoints.

Before frame rendering, `motion_colors.py` samples each needed source/target motion
anchor picture once, at the element's exact clamped endpoint geometry. It decodes
forward between nearby anchors, seeks across gaps, converts only requested pictures
to RGB, and retains only the current picture. At media end it uses the final source
picture. This adds preparation decoding; its time, unique anchor-frame count and
motion-interval count are recorded separately. Workers receive only small RGB
endpoint tables, shared across chunk boundaries. Each channel interpolates linearly
using the motion interval's actual time; readable foreground selection still runs
on the resulting color. A moving overlap group's members share the interpolated
color (multiple moving members combine colors by median). Full timeline visibility
is retained for endpoint grouping even when an excerpt's endpoints lie outside the
selected window. Review previews use the same source-video endpoints when available.
Abrupt background changes between anchors are approximated by a gradual color
transition; this is an intentional accuracy/performance tradeoff, not exact per-frame
sampling. Nonmoving resampling and ordinary saved-color behavior remain unchanged.

`--render-text-motion [true|false]` defaults to true on `translate-video-text`,
`mux --with-text` and `run`. Standalone defaults live in their respective command
defaults; `run` inherits the visual command through `RUN_DEFAULT_SOURCES` and forwards
overrides to the visual and mux stages. False initializes an empty motion adapter
without frame matching, uses saved positions and visibility instead of motion-based
timeline changes, and skips endpoint-color preparation. Normal explicit/grouped
background resampling remains available. The report records `render_text_motion`,
zero moving-frame counts and zero anchor-color counts when disabled. Saved visual
JSON, manual geometry, hidden spans and review decisions are not modified.

`tools/benchmark_render_chunks.py` compares sequential rendering, the former
shared-memory frame-worker implementation and the current chunk renderer. The script
runs the selected modes sequentially, limits excerpts to 120 seconds, and deletes its
temporary media. It checks identical video frame timestamps and narration/retained
audio packet contents and timestamps across modes. All benchmark modes use one native
decoder/encoder thread and the configured preset's B-frame settings. The benchmark
alone accepts `--b-frames N` for controlled comparisons; `0` disables B frames. It
records final file size and the actual decoded B-frame count.
Chunk workers seek backward to a nearby keyframe, own disjoint half-open presentation
intervals, and encode video-only MP4s. They use the same prepared global motion and
visibility timeline without independently cropping visual JSON. Ranged muxing builds
motion from the complete saved timeline before rebasing timestamps and clipping
display/hidden spans; anchors outside the window still define boundary motion. Packet
concatenation restores original timestamps, checks codec compatibility and initial
keyframes, and attaches audio once without another video encode. Process startup is
excluded from rendering ETA and recorded separately. Temporary chunks remain until
final muxing, so disk space must accommodate both chunks and the staged final video.
Chunk rendering supports libx264 only; preflight directs other encoders to
`--render-threads 1`. B frames follow the configured preset, as in sequential
rendering. Each worker records its input presentation clock and measures actual
packet reordering depth. Concatenation preserves packet order and presentation
timestamps, and assigns DTS from one global frame clock delayed by the maximum
measured depth. This handles variable frame spacing and short chunks with fewer
reordered frames without a second encode or changing audio. Frame clocks remain
transient; reports record B-frame enablement and decode reordering depth. First-packet
keyframes, matching codec extradata, dimensions/time bases, packet counts, DTS <= PTS
and strictly increasing DTS are checked before publication. Independent keyframes
and encoder restarts can still make compression differ from a sequential encode.

Example from Windows CMD (the package must be installed in the virtual environment):

```cmd
set "STEM=PlasmaVersum - Der Film"
set "DIR=media\%STEM%_generated"
.\.venv\Scripts\python.exe tools\benchmark_render_chunks.py --input "media\%STEM%.mp4" --visual "%DIR%\%STEM%.en.visuals.json" --audio "%DIR%\%STEM%.en.kokoro.am_liam.m4a" --seconds 30 --workers 4 --chunks 12 --repeats 2 --result chunk-benchmark.json
```

The following early trials disabled B frames in all modes. One sequential
30-second/750-frame trial of the initial implementation on 2026-10-26 measured rendering plus final
mux at 25.8 s serial, 18.6 s with four frame workers, and 14.7 s with four independent
chunk workers serving twelve chunks. Total render calls, including preparation and
startup, took 39.1/37.9/32.8 s respectively. These are short-run observations, not
full-film speedup guarantees; preparation times varied and the trial was not repeated.
Lossless fixture checks additionally compare decoded pictures, motion/layout reports,
hidden/manual elements, non-frame-aligned range boundaries and both audio tracks.
A subsequent 20-second excerpt starting at 6006 seconds, with complete motion
context and automatic chunk sizing, matched all 500 frame timestamps and audio
packets between sequential rendering and four chunk workers. Rendering plus mux
took 28.3/17.4 seconds respectively in that single trial; temporary media was removed.

`video-translation` holds validated processing/style defaults; `defaults.translate-video-text`
holds only CLI arguments. OCR sampling defaults to one second. A bounded deque of
recent grayscale thumbnails supports onset backtracking; thumbnail/region probes
default to 100 ms. Region changes are diagnostic; only cuts or the next OCR sample
close/replace an active overlay. Cuts require both thumbnail-pixel and histogram
distribution changes so moving texture alone does not create overlay gaps. Unchanged frames
reuse detections, with periodic OCR rechecks and stricter checks on existing text
crops so whole-frame differences cannot alone hide changed labels. Persistent
tracks use one interval, not separately scheduled sample overlays. Boundaries are
estimates; brief text or subtle changes can be missed. The probe does not eliminate
decoding cost. Geometry drift produces a new fixed-position interval at sample
time, holding the previous box until then; no optical flow is performed.

Full-frame OCR review export is controlled by `--ocr-save-review-frames`
(`defaults.translate-video-text.ocr-save-review-frames`, default `all`). `all`
retains one annotated JPEG per actual OCR event. `none` skips full-frame image
copies/annotations/writes. `parent` defers JPEG export until families are built,
then decodes the source a second time and writes only parents and ungrouped
samples, including unchanged samples selected as parents. Text crops, OCR cache
identity, sampled geometry, frame IDs and text evidence remain independent.
`processing.ocr_save_review_frames` records the policy and is retained through
translation. Review thumbnails and previews read this metadata: `all` checks a
referenced JPEG before falling back to source video; `parent`/`none` use source
video by default. A missing mode defaults to `all`; a null image reference skips
disk lookup regardless of mode. Omitted image references are null.
Existing review files are not deleted. Modern documents do not guess
context images from crop modification times. Review falls back to source-video
context, or a visible unavailable-image message while retaining text controls.

`progress.format_progress` gives console progress a shared prefix:
`PPP% | HH:MM | elapsed SSSSs | ETA SSSSs, HH:MM`, followed by the stage and its own counters.
Both times are local and use 24-hour format. The first is the update time and the
second is the estimated finish time.
Fields reserve three percentage digits and four second digits, right-aligned;
larger times expand rather than saturating. Unknown progress/remaining time uses
`---%`/`----s, --:--`. ETA is ceil(elapsed*(100-percent)/(percent-initial_percent));
zero/newly resumed work has unknown ETA and completion has zero ETA. Initial
resumed percentages are excluded from the current-run processing rate. Each
translation language pair has its own timer. Wall-clock elapsed time is distinct
from the audio/video timeline. Downloads count bytes, muxing uses retained stream
and replacement audio time ranges, synthesis counts passages and pipeline updates
count completed stages. Percentage updates print only when the completed integer
percentage increases, per operation/language pair/file, including cached work.
Unknown totals print one unknown-progress line and then completion.

`visual_progress.py` reports OCR/rendering progress using elapsed picture time,
not frame counts (which can be unreliable with variable frame rates). OCR prefers
video stream duration, then frame/rate metadata or container duration, bounded by
the preview limit. Missing duration yields one unknown percentage/ETA update. Video updates
require increasing integer percentages, capped at 99%
until explicit completion; rendering completes after encoding/muxing/publication.
Translation reports unique-block percentages and initializes from reused blocks,
including a visible 100% when all translations are cached.

Wordfreq provides local language-aware frequency evidence for language selection,
letter concatenation and confusable-character suggestions. Its unknown-word hints
remain informational. CLI `--ocr-review-confidence` overrides
`defaults.translate-video-text.ocr-review-confidence` when non-null, then
`video-translation.ocr_review_confidence` (compiled fallback 0.85). Threshold
changes rebuild review flags on an OCR rerun while retaining raw OCR cache identity;
skipping OCR retains saved decisions. The backend's `text_score` remains a separate
recognition-result cutoff.
`visual_dictionary.py` separately assesses source-word coverage through the
`WordDictionary.accepts` protocol and a fixed engine registry. The first adapter
uses Spylls 0.1.7 (pure Python Hunspell lookup); spelling suggestions and custom
compound splitting are not invoked. Root `dictionary-review` config owns enable,
coverage/numeric thresholds, lookup length limit, engine dependencies and per-language
dictionary manifests. The shipped German frami .aff/.dic files, README and GPL
licenses use pinned LibreOffice URLs and normal setup consent/atomic download
publication. Other language codes are explicitly unassessed until configured.
Missing section in older custom configs disables this new check. Validation needs
neither dictionary files nor Spylls imports. Dictionary parsing is cached by engine,
absolute path and file size/mtime; up to two dictionaries and 50,000 lookup results
per dictionary are retained. Words over the configured length are unknown without
compound lookup; this bounds input length, not the library's worst-case complexity.

Assess the prepared source OCR after auto-concatenation, before crop retry. Exact
glossary entries and automatically discarded short blocks bypass coverage. Split
on whitespace, Unicode punctuation and `+|=÷×`, preserving internal apostrophes
(`'`, `’`, `ʼ`) between Unicode letters/marks and embedded `@#%`. Normalize NFC
before splitting and strip Unicode outer punctuation/symbols; retain other internal corruption,
exclude tokens without letters, and count each remaining token once. Strictly
greater numeric fraction skips coverage; strictly lower word coverage flags
`low-dictionary-coverage`. Save assessed text, dictionary/revision, counts, unknown
words, percentage and assessment status in each track's `dictionary_review`, and
snapshot settings in processing metadata. This flag appears in Needs review and
the source-coverage filter but alone triggers neither crop retries nor translation gating;
translated output remains useful for judging OCR. OCR caches keep their identity,
so a rerun can rebuild coverage from raw recognitions without a fresh model pass.
After translation, reassess both source and target. Keep source evidence in
`dictionary_review` for compatibility and target evidence in
`translation_dictionary_review`; the latter uses the document's target language.
`low-translation-dictionary-coverage` is an independent pending-review reason.
Explicit accepted/rejected decisions remain resolved during reassessment.
`review-video-text --dictionary-check` (default true) refreshes both before showing
rows, then after saved edits and retranslation. False preserves saved metrics and
avoids dictionary loading; edits invalidate their obsolete metrics. The GUI supplies
independent sortable coverage columns, low-coverage filters and clickable evidence.
Track metric statuses distinguish numeric, empty, unsupported and disabled from 0%.
Limited I/l/1 and O/o/0 substitutions
produce suggestions, never blanket correction. Low-confidence/ambiguous blocks
get a bounded higher-resolution crop retry (configurable budget/scale); independent
recognition disagreements remain reviewable. Exact-block `--glossary` corrections
are authoritative, nonrecursive source-text overrides. The glossary and original
recognitions remain in the output. Text normalization for cache keys uses NFC and
collapsed whitespace; case, punctuation, digits and diacritics are preserved.

`--ocr-min-length` (default 3, owning CLI default in config.json) counts NFC
Unicode letters/digits, ignoring whitespace/punctuation. Apply it to grouped
blocks before dictionary review and crop retries. Keep tracks/crops/context images
for short blocks with `enabled: false`, `reviewed: true`, `review_status: rejected`
and empty pending reasons. `automatic_discard` records the reason, threshold and
letter/digit count, retaining provenance after manual acceptance. Initial language
is the primary language with `not-assessed` evidence; the GUI can correct it.
Keep discarded tracks separate during matching/onset calculations so they cannot
truncate accepted tracks. `0` disables the filter. Aggregate
`discarded_short_blocks` counts still count detections across samples; raw cached backend responses are retained so a
different cutoff can reuse inference. Existing final JSON is not filtered by a
skipped OCR stage. Content-hashed crop names and explicit `review_crop` /
`review_image` fields make references direct and preserve old crops when IDs shift.
Image references store filenames only; `processing.review_directory` stores their
shared root directory once, relative to the JSON where possible. Copies written
to another directory rebase that reference. Review still accepts older absolute roots.
Each OCR track also records `review_frame` with the sample timestamp, source PTS,
time base and context image path. New merges and manual regions store only the
frame reference and seek fields. The GUI shows a sortable Frame column, so tracks
from the same analyzed sample can be selected together and rejected in one batch.

`defaults.translate-video-text.ocr-rotation` is a string (`"90,270"` by default,
also accepting `"90,-90"`; `"none"` disables). Detected regions at least 16 pixels
high and at least 1.5 times taller than wide receive the configured quarter-turn
recognition passes. RapidOCR recognizes these crops directly without another
detection/classification pass, restoring its full-frame flags afterward. Select
direction using recognition confidence plus source-language dictionary evidence;
retain candidate text/scores under each line's `rotation_recognition`. Spaced
lettering's joined form contributes only to direction scoring, without changing
recognized text. Cache each crop/direction independently in the existing journal;
raw full-frame cache identities remain compatible. Processing stats record
`rotation_calls` and `cached_rotations`.

Tall/rotated detections are not merged with horizontal lines (or each other).
Tracks store `rotation` as the counterclockwise angle used to make text upright
(0/90/270, missing means 0). The renderer lays out in the upright coordinate
system and inversely rotates the patch and its bounds, including enlarged
overlays. This does not search full rotated frames for missed detections or
implement stacked-letter layouts. Existing completed OCR JSON must be rebuilt
by rerunning OCR to gain the new recognition and grouping behavior.

`defaults.translate-video-text.ocr-auto-concat` defaults to boolean `true`;
`--ocr-auto-concat false` disables it. After source-language selection and before
dictionary review, consider letter-only word tokens with adjacent single-letter
runs on either side, separated by spaces/tabs. Do not cross digits, punctuation
or line breaks, or merge an all-single-letter sequence without a word anchor.
Common original words (Zipf >= max(4.0, dictionary_min_zipf)) remain unchanged.
Require a joined word to meet dictionary_min_zipf and exceed its original word
by >=0.75 Zipf. Resolve overlapping proposals by strongest dictionary gain and
then longest span, applying accepted replacements once. Explicit exact glossary
entries take precedence. Preserve raw_text and original OCR lines; store each
join's original offsets, from/to text, language and dictionary scores under
suggestions with reason `auto-concat`. No extra inference or raw-cache identity
change is needed; toggling this option can reuse the same OCR journal.

`--secondary-source-language` is opt-in. The Latin recognizer already reads the
configured primary/secondary scripts in one pass; there is no second language
model or fabricated alternate recognition score. `select_source_language` scores
alphabetic tokens against each wordfreq dictionary using length-weighted mean
Zipf frequency and known-word coverage. Prefer secondary only when it exceeds
primary by `secondary_language_min_margin` (default 0.8) and meets
`secondary_language_min_coverage` (0.7), with a larger margin required if primary
coverage is already good. Otherwise keep primary, including numeric-only text.
Record the heuristic and its scores under `language_evidence`, independently of
OCR `confidence`. Names/short/shared words can be ambiguous; the review GUI lets
the operator override `language` within the declared source pair.
See the upstream [Latin model route](https://rapidai.github.io/RapidOCRDocs/main/model_list/)
and [wordfreq frequency lookup](https://github.com/rspeer/wordfreq).

OCR capability checks validate both declared languages before setup. Each selected
translation pair is resolved before model inference, including tags in reused
JSON. Primary and secondary language must differ, and primary and target must
differ as before. A secondary language equal to target passes through without
model setup; it is tagged `translation_status: "already-target-language"`, and
rendering preserves the original region. Other language groups run through the
existing bounded adapter logic, with unique-text reuse inside each pair. Primary
translation cache names/identities remain compatible; another source pair uses
`<translated-stem>.<source>-<target>.translation-cache.jsonl`. Explicit primary
model-path override does not select an unrelated secondary-language model.

`review-video-text` defers Tk/Pillow imports until launch; its initial dictionary
check uses local dictionary data, not OCR or translation inference models.
Translated files display labeled source and target editors side by side. Dirty checks
compare against the loaded editor values so background translation results do not
look like user edits. `ReviewSession.decide_editors` publishes both edits once and
records one undo entry. Source-only corrections queue translation; an edited target
is accepted as the user's wording without inference. Untouched target drafts cannot
overwrite newer background results. OCR files show only the source editor;
`--field` chooses initial focus rather than switching the visible field.

Normal GUI sessions use `visual_review_save.ReviewSaveQueue`, a single-worker
executor for dictionary assessment, serialization, backup creation and publication.
ReviewSession mutations use copy-on-write for edited tracks, track lists and mutable
processing metadata so queued snapshots stay immutable without copying all frame
observations on every click. Edits/undo update the UI immediately. Ordered snapshots
cannot overwrite newer saves out of order; a failure blocks subsequent writes until
retry, preserving all pending in-memory edits. Source/target assessment results are
merged on Tk's thread only when their text/language still match the current item;
they never replace newer edits or decisions. Sentence assessments and word lookups
are cached. All Tk calls, including status/error updates, remain on the UI thread.
Pending saves delay close/file switching without blocking Tk. Backups are deleted
only after successful completion, including on normal final cleanup. Unexpected
window destruction drains the executor and retains backups if a save failed.
Synchronous ReviewSession persistence remains available for non-GUI callers/tests.
Production review startup also parses/validates ReviewSession in a read-only
background loader. Generation IDs suppress replaced/closed load results. Tk polls
both loader and save activity; an indeterminate indicator appears during startup
and actual translation, with backend/model/inference explanations. Ordinary saves
use their text status only. Worker activity is plain state; workers never call Tk.
Table tags use black text for items requiring attention and black text on light
green for okay items,
including explicitly accepted low-dictionary-coverage rows.

`visual_frame_text.update_frame_text_lengths` builds a separate top-level
`frame_text_lengths` version-1 snapshot keyed by sample filename. Each frame records
`source_text_length` and `translation_text_length`: enabled regions only, duplicate
labels retained, Unicode code points plus newline separators, and pending targets
excluded. Retained outdated targets are included, matching preview/export behavior;
the snapshot records `exclude_outdated_translations: false`.
Recompute after queued translations/edits/decisions/transfers/undo
and before OCR/translation publication. Original `frame_ocr.raw_text` and
`raw_text_length` remain immutable and solely drive Levenshtein matching. Queue
results merge length snapshots only when current text/enabled/request signatures
still match, so an older completed save cannot install stale lengths. Live selected
frame counts use the same rules without rewriting raw evidence.
The text table also has Incl. and Short columns. Short recomputes NFC Unicode
letter/digit count against processing.ocr_min_length (owning CLI config fallback);
it is independent of confidence and enabled status. A native Included checkbox
persists an explicit accepted/rejected inclusion decision while retaining unsaved
editor contents. This overrides automatic short-text exclusion, preserves its
automatic_discard audit, and only requests missing/outdated translation on enable.
Temporary OCR profiling is opt-in through the `VAT_OCR_PROFILE` environment
variable, set to a new JSON report path before `translate-video-text`. Existing
report paths are refused before analysis; unset the variable for ordinary runs.
`visual_profiling.py` wraps only OCR analysis, preserving raw cache identities and
OCR behavior. Reports include wall/process CPU time, explicit category timers
(decode, frame conversion, model load, full-frame OCR, crop retries, language
selection, dictionary review, background estimation, crop/context saves), counters,
effective model/settings and the full cProfile function table. Category times
cover those calls; unassigned work is visible in the function table. Cumulative
function times overlap and must not be summed. Final JSON publication after
analysis, translation and rendering are outside this profile. cProfile adds
overhead, so compare equally instrumented runs, not profiled versus normal runs.
For a primary/secondary comparison use the same preview, interval, thresholds,
thread count and separate fresh output/cache paths, with OCR-only execution and
alternating run order. Use `--ocr-scan-workers 1` to profile inference in the
main process. The isolated local runner is `.tmp/profile_visual_ocr.py`.

`translate-video-text --ocr-scan-workers N|PERCENT` defaults to 75% of available logical CPUs.
Each scans a contiguous range with its own decoder, local OCR engine, and tracking state.
Short ranges use fewer workers. A single process is used if the stream start time
or duration cannot be established. Worker checkpoints and OCR caches are stored
under `.ocr-parts` beside the output and can be resumed independently. Workers
write uniquely named images into the shared review directory.
The orchestrator assembles samples in timeline order and compares adjacent probes
for scene cuts. When samples meet at a split, it joins unambiguous continuing
tracks that match in text, language, orientation, inclusion and position. The
normal merge pipeline then processes the combined tracks for the whole video.

`translate-video-text --ocr-threads N|PERCENT` defaults to 75% of available logical CPUs.
Resolve the available count before model setup,
using `os.process_cpu_count()` when present, then process affinity on supported
systems, then `os.cpu_count()`, with a final fallback of 1. Cap native inference
threads to the logical CPUs available per scan worker.
The existing `--ocr-backend-option threads=N` overrides the configured command
default; an explicitly supplied dedicated flag takes precedence in either order.
Record requested/available/effective counts in `processing.ocr_threads` and print
the effective selection. OCR cache compatibility ignores only the execution
thread count and its registered default, including older headers with default 2.
Other options, model/runtime/media identities and translation caches retain their
existing validation. Cache headers need no rewrite or version change.

`ReviewSession` loads/validates completed visual JSON without requiring the original
media to exist. The Tk window supplies pending/low-OCR/coverage/all/accepted/rejected
filters, search, crop/context previews, source or translation editing, source
language selection, immediate save/advance and session undo. Explicit image
references are preferred; old `<id>.png` crops and the first subsequent annotated
frame by file modification time provide compatibility for existing artifacts.
The GUI labels inferred context accordingly. `--review-directory` handles moved
image folders, including artifacts originating on another OS.

Column headers sort complete text/IDs, numeric OCR confidence or numeric **Chars**
(full source string length including whitespace), preserving the
current selection where possible. Search matches casefolded partial IDs/proposed
text and every recorded frame filename; confidence has independent below/at-least percentage filtering and does not
alter processing flags or configuration. The extended Treeview supports native
range/toggle selection plus select-all for visible rows. Context-menu batch
decisions require an explicit count confirmation, validate every selected entry,
publish once and roll back the entire in-memory batch on validation/save failure.
The session undo stack stores whole batches so one undo restores all their tracks.
Bulk actions use stored text; the single-entry save applies editor changes.

Frame-row double-click and **Show all in this frame** use the same explicit
selected-frame membership scope as **View all text elements in frame**, replacing
previous frame/family scope and clearing search. They do not search filenames in
text fields. Retained manual-merge rows can bypass review/search filters until a
review decision, but must still belong to an explicit frame scope.

The main Proposed text column, sorting and character counts always use track.text.
Saved translated_text is a separate Translated reference, using reference_preview
and the same full-text dialog. The retranslate button is available for differing
source/target languages, including when source editing has invalidated the previous
translation. visual_retranslation resolves recorded language-group or flat identity
metadata; newer visual translations also store retranslation backend/model_path,
effective options, device, target_prefix and batch_size next to identity (without
changing existing cache keys). Legacy paths are recovered from recorded model-file
parents. Adapter imports come from the current trusted registry and must match the
recorded adapter path; recorded configuration restores parameter mappings/options.
Existing local weights are validated and dependencies checked before inference.
No text cache is consulted; source_pieces preserves token-limit handling.

Automatic source acceptance and manual retranslations run in the ordered save
worker through visual_review_translation.py. A per-edit request token correlates
fresh results with the current source version; overlapping save snapshots reuse a
completed request instead of translating it again. Merge on Tk's thread only when
that request/source/language still match. Source acceptance, translation and saved
history form one undoable action. Translation failure still publishes corrected
source with an outdated target and review_translation_error, and reports a separate
translation-error event; it does not poison subsequent file saves. Save failures
continue to retain pending edits and preserve external-file changes. Pending work
delays close/file switching. Moving to another dirty editor preserves its unsaved
text. Missing translation dependencies never read terminal input from
the worker; only explicit review auto-install authorizes package installation.

The Configuration gear dialog saves an optional configured font name or absolute file path under
`processing.visual_review.target_font` through the same ordered save queue.
Blank restores application/automatic font selection. Preview requests snapshot the
saved font; export resolves explicit `--font`, then saved font, then application
font/default candidates. Font selection is validated with Pillow before saving.
The `models.fonts` registry maps case-insensitive family names to `path` and an
optional HTTPS `url`. Paths resolve against cwd. Downloads reuse `ensure_model`
and its staged publication, missing/empty-file checks and consent controls;
`validate-config` validates registry structure without downloading or loading Pillow.
Review metadata retains canonical names, while render reports record resolved files.
GUI downloads run on a worker after confirmation; previews only use local fonts.
The Review thresholds for this JSON section stores validated 0–100 decimal percentages in
processing.visual_review.thresholds: ocr_confidence_percent, source_coverage_percent,
translation_coverage_percent and numeric_skip_percent. Per-document values override
application defaults on reopening and in source/target dictionary assessment. Numeric
thresholds participate in the assessment cache key; evidence records the appropriate
source or target cutoff. Threshold changes recompute pending OCR flags and dictionary
metrics in the save worker, preserving explicit decisions. Low OCR score filters raw
track.confidence against that file's cutoff independently of review status. The old
Dictionary warnings filter was removed; wordfreq remains in language selection,
orientation ranking, letter concatenation and confusable-character suggestions.

Discard reloads the selected entry from the last saved session state without
writing the JSON. References update against the editor contents on Tk modified
events; identical text is hidden. The shared preview rule truncates to 100
characters plus `...` only above 200 characters or two newlines. Bold underlined
labels open selectable read-only full text. Missing target text disables the
translation selector for that entry. The top-right help button provides a hover
hint and a command guide using the opened JSON as the skipped OCR input.

`frame_references` indexes review_image/review_frame plus observations.sample_image,
deduplicating each track per filename. `frame_index` aggregates tracks across all
saved observations without filtering their review state. `FrameReviewWindow` shares
the main session, uses independent filters, and lazily loads viewport thumbnails
plus a buffer of 15 displayed rows above and below
from the existing sample directory (including moved-directory overrides). Frame
batch rejection deduplicates track IDs and calls the existing atomic decide_many
path; the main refresh updates both windows, including after undo. Reopening a JSON
closes the old frame browser. Missing images leave rows/counts available and show
an unavailable-image message rather than triggering extraction or inference.

Optional **Render text** previews in both review windows use
`visual_review_render.FinalTextPreview`. A single background worker per window
keeps only the latest pending request; generation checks discard stale results
after navigation, checkbox changes or window closure. Export and preview share
`track_render_reason`, `make_patch` and time-aware overlap detection. For the
current feature test, `visual_render.BLOCK_OVERLAPPING_TEXT = False` bypasses
overlap checks in both paths. Export retains each eligible track's full lifetime;
overlapping rectangles do not produce skipped intervals or preview errors.
The time-aware implementation remains available behind that flag.
Text patches are
cached by content, geometry, style, font and render settings, bounded to 64 entries
and 32 MiB per window. Only the displayed context image is composited; thumbnails
and JSON are untouched. Rendering uses current application render settings and
saved track values, preserves sample scaling, and makes enlarged previews use the
same composited image. Cached annotated sample outlines may remain visible.

Both windows share the owner's BooleanVars for Render text and Hide children.
`ReviewPreviewLayout` sizes preview rows from native image dimensions and the
available pane width, capped at 1:1 pixels. It reserves the editors' requested
minimum height, shrinks pictures proportionally when space is short, and assigns
remaining vertical space to the editor container. The right pane uses a single
vertical pack stack; the last container expands to the bottom padding independently
of the left pane's action/status/loading footer. Translation hints belong above
the editor headers and collapse when empty, with no reserved rows below the editors. Missing-picture placeholders use a
compact height. Content, pane resize and detail-toggle updates recalculate sizes
on Tk's idle queue; editor contents remain untouched.

Review information uses the shared `SelectableLabel` read-only Text widget for
mouse selection, keyboard copying and context menus. Variable-backed status
labels update through Tcl variable traces, removed on destruction. Width/wrap
updates preserve a selection when the text is unchanged. Clickable labels and
button captions retain their existing actions and offer a copy-caption menu.

The text-review action buttons, navigation, footer and activity status belong
to the same left-pane container as the text table. Navigation occupies the left
of the first action row. `HorizontalActionGroup` right-aligns Reject/Save/Accept
in one horizontal row and confines overflow to a local canvas/scrollbar, keeping
Accept initially visible at the right. Flags and Undo/Discard use the next row.
 The right
pane's Hide details / Show details button toggles its track metadata without
refreshing editors or discarding drafts. `processing.visual_review.show_details`
persists this boolean per JSON (default true for older files), using the ordered
save queue and view-preference preservation on undo. Hidden metadata stays hidden
during navigation. A failed immediate save restores the previous toggle state.

Checkbox commands save both booleans under `processing.visual_review.show_final_text`
and `.hide_children` through `ReviewSession.save_view_settings`, then refresh the
affected previews/tables. Session installation restores saved values with current
memory values as defaults for older files. Preference saves use the ordered queue
without adding decision undo entries; metadata undo preserves the current view
preferences. Explicit frame navigation reveals its target without changing Hide
children; a manual checkbox change clears that temporary target. Frame rows show
`[child]` and leave the parent identifier in the Family column; parent markers
also use lowercase.

New OCR exports persist `frame_ocr` version 1 for subsequent similarity review.
Every sampled frame (including reused and empty samples) has an id, timestamp,
source PTS/time_base and image path (null when no new context image was saved).
`raw_texts` contains raw grouped readings sorted by casefold then original text;
duplicates and original spacing/case are preserved. `raw_text` joins them with
a newline; `raw_text_length` counts Unicode characters including separators.
The container records the sort/separator conventions. Values precede glossary,
automatic joins, translation and manual corrections and include short/disabled
detections. Cached OCR runs export these too without invalidating journals or
generating extra images. Translation retains this source snapshot unchanged.
Review similarity and batch transfer are separate from this export preparation.

`visual_transfer.py` consumes these immutable summaries (falling back to raw
observations for older artifacts). Membership also includes reused samples with
null image paths, identified by timestamp. Raw strings exclude synthetic regions
created by layout transfers. The length prefilter uses strict <20% relative to
source length; normalized Levenshtein is distance / mean(lengths) * 100, inclusive
of the configured threshold. Empty source strings match nothing. A banded exact
Levenshtein implementation uses the threshold-derived integer cutoff and removes
common edges; no additional inference or edit-distance dependency is installed.

`processing.visual_review.frame_transfer_threshold_percent` defaults to 3 and is
published when the Apply/review action is chosen, independently of undoable track changes.
The dialog accepts decimal points/commas and finite 0–100 percentages. Search runs
in a daemon worker and returns via a polled queue; generation IDs discard stale
results and destroy cancels pending Tk jobs. The source region snapshot stays
fixed for the batch. Candidate navigation/exclusion performs no writes; acceptance
publishes that candidate. Without-review mode stages all candidates in one working
copy and publishes once. The default exact raw-text matching preserves rectangles; equal-cost
duplicate assignments are marked ambiguous and require reviewed acceptance.
Replace-layout mode assigns remaining regions by proximity, copies source geometry,
disables extras and creates `tr-*` IDs for additions. Existing `transfer-*` IDs
remain valid. Original destination
raw text/observations and precomputed raw frame summaries are preserved. Added
regions have empty destination raw_text plus transfer_source_raw_text provenance.

Session transfer publication validates the complete visual document and rolls back
on failure. GUI candidate acceptance copies, transfers and validates in a worker;
Tk commits the prepared snapshot only if the current document is unchanged,
otherwise preparation restarts against the latest edits/translation results.
Publication uses the ordered background save queue. Closing/switching the main
review waits for pending transfer preparation and saves. Candidate review closes
automatically when all frames are accepted or excluded; failed transfers remain
available for retry. The default GridCandidateReview loads thumbnails in daemon
workers and publishes PhotoImages only on Tk; generation IDs discard stale pages.
CandidateReview retains the former detailed view as a code fallback.
Undo entries support original track snapshots and null sentinels for
newly created tracks, removing additions on undo. Matching shared source/target
continuous IDs is a no-op; shared source tracks are never overwritten. Transfers
retain source reviewed/enabled flags instead of silently approving unresolved
source detections. History records the source ID, destination frame, mode and
previous values. `visual_transfer_ui.py` provides the visible information tooltips,
side-by-side frame/layout previews and independent candidate acceptance states.

Frame/text navigation resolves an exact sample search before the initial crop
reference. Opening the frame browser resets its filters and focuses that source.
Double-clicking a frame row returns to the main table with an exact filename
search, All review states and confidence >=0; main sample search also indexes
frame_ocr timestamp membership for reused samples without JPEGs. Such previews
can be decoded in memory and expanded without writing image files. The similar
view requires one source selection on activation, freezes its source/name set
and threshold, and allows subsequent multiselection. A background search uses
the existing matcher and generation cancellation. Committed edits refresh live
track membership via the session fingerprint without changing the frozen filter.

Accept/reject clears pending reasons and saves explicit `review_status` together
with `enabled` and `reviewed`. Original text, flags and language are retained in
per-track `review_history`; rejection preserves the text and marks it disabled.
The first write creates a `.review-backup.json` if absent. The GUI tracks backup
paths for every successfully opened document and removes them on accepted window
close, with idempotent cleanup also in the mainloop's finally block. Cancelling
close keeps the backups; unlink failure reports an error and keeps the window open.
Writes use staged
UTF-8 JSON, flush/fsync and atomic publication, with source-content fingerprints
checked before staging and immediately before replacement. Optimistic conflict
detection preserves edits from another process. Failed background saves retain
pending edits in memory and expose Retry save / Save copy to a new JSON filename.
A source-text/language edit retains translated text with
`translation_outdated: true` and `translation_status: needs-translation`. Preview
and export render that saved target when the user keeps it; the flag remains as
an editing notice until retranslation or target acceptance. Active queued requests
still suppress pending target text. Review
modifies only the chosen JSON; source changes are applied to downstream artifacts
by rerunning translation with OCR skipped, and target-only changes by skipping
both OCR and translation. Rerunning OCR regenerates its review decisions.
A previously translated JSON is accepted as `--input` for another target.
Visual JSON input automatically skips OCR, inherits its saved range and writes
default outputs beside that JSON. Translation-only JSON input validates the saved
artifact without requiring or opening the original video; rendering resolves and
validates the recorded source.path. Conflicting reused JSON selectors are rejected.
The original video-input and explicit skip/artifact flags remain compatible. Corrected source text drives inference/cache keys; previous
target text/status is cleared before routing, including disabled/unclear tracks.
Choose a distinct translation output; normal protected-input preflight prevents
replacement of the reviewed source. Old audit history and original OCR survive.
Model-free tests exercise session persistence/conflicts/undo and real Tk buttons;
the Tk smoke test skips gracefully on machines without a graphical display.

Visual JSON uses `schema_version: "1.0"`, `kind: "visual-text"` and `stage: "ocr"`
or `"translated"`. It is separate from speech JSON and produces no SRT. `source`
stores file identity, dimensions, stream, picture time origin and analyzed duration.
Track times are seconds relative to picture start; observations retain native PTS
and time base. Tracks store raw/accepted text, original line polygons, bbox,
confidence, style, review evidence, `enabled` and `reviewed`; translations add
`translated_text`. Saved JSON is validated before reuse and against the media's
path/stat identity. Editing `text` requires rerunning translation; editing
`translated_text` requires only rendering. Manual geometric edits must keep bbox
and polygon consistent. Translation/export now include enabled, unreviewed text
by default without clearing review evidence or changing acceptance decisions.
`--hide-text-for-review [true|false]` (default false) on `translate-video-text`
restores the former low-confidence/ambiguity translation gate and blocking-review
overlay gate; `mux --with-text` supports the overlay gate too. The main GUI
discovers these boolean fields from the CLI; `run` shows it on its visual-text page
and inherits the standalone visual default through `RUN_DEFAULT_SOURCES`.
Explicit run overrides also reach text-enabled mux; otherwise mux retains its own
configured policy. Render reports store `hide_text_for_review`. Review previews
follow the inclusive default. Disabled regions and pending/missing translations
retain their original pixels in either mode. Enabled already-target-language
tracks retain their original pixels unless covered by the completed overlay layout
or its source erasures. Covered tracks join rendering with their saved target text;
layout restarts and checks the remaining originals again until no more are covered.
Preview and export use the same per-frame selection, including motion and erasure
geometry in the layout cache. `overlap_layouts` records drawn placements and
`preserved_ids` for untouched originals. The existing bounded layout and minimum
font-size fallback still apply to crowded frames.
Explicit `reviewed: true` accepts the operator's corrections. Moving text,
complex backgrounds, low estimated contrast and angled source lettering are
informational notes that do not block rendering.

Rendering defaults to `text_background_sampling: "grouped"` under
`video-translation`. `--text-background-sampling single|grouped` overrides this
for `translate-video-text` and `mux --with-text`. On each frame, connected
overlaps of active rendered source bounding boxes share one style, estimated
from all their polygon corners and border midpoints on the unmodified frame. Sampling pools border
colors before taking the channel-wise median, including the existing group-wide
inside fallback when outside samples disagree. Isolated ordinary tracks retain
their saved style; transferred regions retain per-frame sampling in both modes.
Review previews use the same helper and configuration. Groups are rebuilt each
frame; there is no temporal color smoothing. Render reports record the selected
mode as `text_background_sampling`.

`visual_manual.add_region` creates a unique `manual_created: true` track with
numbered IDs `mn-00001`, `mn-00002`, and so on. Manual and merge IDs use
`visual_ids.next_numbered_id`, starting at one and advancing above the highest
existing number for their own prefix, including hidden elements. Legacy IDs remain
valid and unchanged. The new track has
video-pixel geometry, selected rotation, and a single sample window or the full
family duration. Only manual tracks may have empty source text while awaiting
OCR or user input. All text rendering uses the current rendered text's explicit
line count, after rotating into upright coordinates, rather than the raw OCR
detection count; correcting fragmented OCR therefore restores normal font sizing.
Original OCR lines and `line_count` metadata remain intact.
`_manual_ocr_request` is an immutable request ID processed by
`ManualOCR` in `ReviewSaveQueue` before translation and dictionary assessment.
The frame-image context menu offers `Load original frame`, decoding off Tk's
thread with the recorded video stream, timestamp and time origin. Missing video
errors include the recorded path. Successful loads are retained in the session's
transient `original_frames` map; they bypass saved JPEGs in previews and manual
OCR, without changing files or JSON. Navigation/session checks discard stale UI
results. Without an explicit load, manual OCR uses the normal saved-picture/video
fallback policy and rescales saved pictures to source coordinates. It applies
the selected quarter-turn to the crop, and reuses the recorded local OCR adapter,
model and options. Zero degrees leaves ordinary horizontal text upright. Manual
OCR groups detections with at least half-height vertical overlap into reading
rows, joins each row left to right with spaces, and separates rows with newlines.
Every row member must overlap every other member to avoid chaining distinct rows.
It retains individual detection polygons; manual `line_count` counts reading rows.
Complete request results are reused across queued snapshots.
After recognition, manual OCR uses `select_source_language` with the document's
primary/secondary languages and recorded dictionary thresholds (current config
fills missing thresholds). Language and `language_evidence` are cached with the
OCR result before translation and dictionary assessment. Primary-only documents
do not load word frequencies; ambiguous evidence retains the primary language.
Pending explicit language selections survive result merging. Text already in
the target language passes through review translation without model setup.
Successful text queues the normal translation request; empty/error results keep
the editable region. Result merging checks the request ID and preserves later
edits, inclusion decisions and deletions. Undo supports both adding and removing
tracks; external JSON fingerprint and atomic publication protections are shared
with ordinary edits. No optional packages or models are installed by this job.
`visual_manual_ui.AddTextTool` binds the main context preview, frame browser, and
enlarged context popup; canvas image bounds handle scaling and letterboxing.
Manual single-frame windows end at the next actual sample timestamp, or source
duration for the last sample, without a configured-interval cap. Hard family
copying extends their effective `display_spans` with those same full sample
windows; creation `start`/`end` metadata and undo are preserved.

`visual_motion.TextMotion` derives an ephemeral motion plan from adjacent sample
frames and observation geometry. It normalizes line breaks, uses bounded relative
Levenshtein distance (mean character count denominator), and greedily consumes
candidate pairs ordered by distance, squared top-left pixel distance, then stable
element indices. A zero threshold uses direct equality without calling distance.
`video-translation.text_motion_distance_percent` and the corresponding
`--text-motion-distance-percent` flag default to 3%, independently of review frame
similarity. The flag is available for visual translation, visual mux, and run.
Before text scoring, reject pairs whose absolute top-left displacement exceeds
`video-translation.text_motion_max_position_percent` (default 15) on either axis:
`abs(dx) <= width * N / 100` and `abs(dy) <= height * N / 100`. The independent
`--text-motion-max-position-percent` override is exposed on the same commands and
inherited by run. Validate finite percentages in [0, 100]; zero permits stationary
matches only. Preview, selection highlighting, frame filters and export use this
same limit. Unmatched pairs add no motion records or visibility extensions. Render
reports record the effective limit as `text_motion_max_position_percent`.
Both preview and export use the same derived timeline and linear position helper;
equal timestamps never create velocity records. Matched source overlays span
the interval up to the following observation; incoming backdated tracks are
suppressed there. Hidden spans remain in force. Final observations retain their
positions. Width, height and rotation are not interpolated. Moving background
sampling uses current source pixels; patch caching retains stable geometry and
shifts layouts, avoiding font reflow as subpixel positions change. Render reports
include the threshold, paired IDs, times, relative distances and x/y velocities
in video pixels per second. Input JSON/OCR evidence is unchanged by rendering.

Color estimation pools eight deterministic 3x3-pixel patches per polygon: outside
its four corners and four border midpoints, offset according to text height.
Each patch is translated just far enough along x/y to fit entirely inside the
picture; positions are neither dropped nor clipped. Pictures smaller than 3 pixels
use their available width/height. The channel-wise median of all 72 sampled pixels
per polygon supplies the background (`outside-border-median-3x3` in style metadata).
Overlapping groups pool all member polygons' samples. There are no color bins,
per-patch modes, consistency tests or inside fallback. RGB pictures are sampled
through small crops without first copying the whole frame into a pixel array.
Old config keys `background_patch`, `color_bin_size`, `color_tolerance` and
`minimum_dominance` remain accepted for compatibility but no longer affect sampling.
New OCR no longer adds `complex-background` based on sampling; saved review reasons
and decisions are preserved.
The foreground palette is ranked by sRGB relative-luminance contrast. If the
palette cannot meet minimum_contrast, black/white is used; if necessary, the box
itself becomes black with white text. Rendering rechecks saved colors, including
manually edited JSON. Actual RGB colors/contrast and fallback are recorded in the
render report. Ordinary OCR tracks use a fixed style per interval. Child propagation
and full-layout copies set `sample_background: true`: outside interpolated motion
intervals, preview and export sample the current picture before any overlays, using
the track polygon (scaled for previews). During motion they use the endpoint RGB table.
Export caches patches by track and sampled colors, bounded to 64 entries/32 MiB.
This also handles newly created regions and continuous tracks shared between frames.
The background estimate
is a heuristic, not an inpainting/masking model; uncertainty does not prevent
drawing the opaque box. A median background color does not establish that the
interior is uniform. Overlapping patches are currently allowed during the feature test.

Layout first tries wrapping at progressively smaller font sizes in the padded
source box. If none fits, fallback keeps exactly `minimum_font_size` and enlarges
the box uniformly on all four sides. A binary search finds the smallest fitting
integer growth, keeping layout work logarithmic in frame dimensions. The box is
centered on the original; frame-edge clamping transfers unavailable growth to the
opposite side, still covering the original region. Dimensions stop at frame size.
After fitting, `compact_text_patch` removes surplus vertical margins around the
actual glyph extent, retaining configured padding and the selected font size.
Compaction runs in upright coordinates before quarter-turn rotation. Overlap
arrangement, label footers and selection outlines use these tighter bounds.
`erase_bbox` separately retains the full source region to clear before drawing
any patches, even when a compact box is not relocated. Motion transforms both
drawing and erasure bounds. `fit_bbox` records the fallback's uniform growth before
compaction; `enlarged`, `original_bbox`, `growth_pixels`, `bbox` and `font_size`
describe its result. Missing glyphs, impossibly long unbreakable words,
text that cannot fit the frame, and collisions with other active labels remain
reported layout failures; source JSON geometry and text remain unchanged.

`<ocr-stem>.ocr-cache.jsonl` journals complete OCR results, keyed by frame
PTS/time-base/pixel hash or retry crop hash. Identity includes source path/stat,
adapter/model configuration and files, effective OCR options and runtime versions.
`<translated-stem>.translation-cache.jsonl` journals unique accepted-text results;
keys include the conservative text normalization, source/target languages,
model/configuration/files, settings, device and runtime versions. Changing text
adds a new translation; it does not invalidate unrelated accepted translations.
An oversized block uses existing token-boundary splitting and is committed only
after every piece completes. Unrelated labels are never joined as narration.

Both journals reuse the existing buffered 60-second flush/fsync primitives, force
flush on successful completion or graceful failure, reject changed identities or
corrupt complete records, and ignore only a torn final record. `--no-resume`
resets caches. OCR caches remain after success for review-driven reruns. Translation
caches are removed after the final translated JSON is published, including all
language-pair journals. They remain if inference, dictionary assessment or JSON
publication fails. Inference reaching 100% precedes those finalization steps.
`--overwrite` independently protects completed JSON/video/report files. OCR review images can
be regenerated. Final video/report files are fully staged before publication;
each replacement is atomic, the pair is not a transaction. Rendering restarts
from the beginning, reusing saved tracks/translations. Previews use distinct
default names and preserve the original timestamp origin. Audio ends are clipped
only for explicit previews, at encoded packet boundaries.

Validation on Windows/Python 3.13 includes real PP-OCRv5 inference on synthetic
German labels, local Marian translation, actual H.264/AAC rendering, two-track
audio replacement and preservation, nonzero PTS, sample continuity, cache reuse,
review suggestions, background sampling and skipped-backend behavior. This does
not establish quality on moving documentary footage; review representative
documentary crops and previews before a full render. Optional test packages and
smoke artifacts were isolated under ignored `.tmp/`.

Review GUI validation also loads the existing documentary's 3,673 tracks and legacy
images in a read-only-source smoke check, saving decisions only on a temporary
JSON copy. GUI button tests verify accept/edit/reject/undo; native OCR tests cover
German/English dictionary selection and minimum-length filtering using already
installed local models (skipped when model files are unavailable).

When changing CLI arguments, update the relevant user table, defaults, and example
in README.md. Keep internals here rather than adding them to ordinary usage flows.
Keep AGENTS.md consistent with accepted project decisions.

Validation status changes over time. Record dated, scoped verification results in
the change or release notes rather than treating this guide as a permanent test
log. Runtime readiness checks do not establish inference correctness or model
quality; report those limits with the relevant verification.

Follow the repository convention: do not add or run tests unless requested. Do
not download weights or perform lengthy inference merely to check documentation.

## Dictionary language inventory

The [dictionary inventory](docs/dictionary_inventory.md) lists pinned resources
against all 100 configured transcription language codes and every synthesis
language, separates tested configurations from additional candidates, and explains
the tokenizer/lexicon work required for Chinese. Twelve exact language-code entries
are configured, covering all current synthesis languages. Only dictionaries needed
for a requested assessment are loaded/downloaded, with normal installation consent.


Rectangle similarity and narration naming
-----------------------------------------
The transfer dialog defaults to normalized rectangle geometry; the text metric
is independently selectable. Show similar frames uses the saved combined settings.
`frames_for_transfer` attaches per-sample observed bboxes (track bbox fallback),
including disabled regions, and source image dimensions. Rectangle count differs
by at most 20% of source count by default. Every rectangle pair uses the mean of
eight absolute corner-axis differences (four x/frame-width and four y/frame-height,
expressed as percentages), strictly below the position threshold (default 3).
For axis-aligned bboxes this equals the mean of the four normalized edge-coordinate
differences, since each edge coordinate occurs twice among the corners. A bipartite matching
prevents reuse of one destination rectangle and handles ordering/ambiguous
neighbors. At least 100 minus count-tolerance percent of source rectangles must
match. `frame_rectangle_threshold_percent` and
`frame_rectangle_count_threshold_percent` live in processing.visual_review,
independent of the existing text threshold. Transfer semantics are unchanged.

The contact sheet defaults to 4x4, with unchecked selections retained across
pages. Accept selected and close and Accept for all remaining share the existing background
transaction/save path; exclusions and navigation do not edit the document. Window
geometry/state is held on the owning ReviewWindow for that session. Image double
click cancels the pending single-click toggle and opens a resizable preview.

The grid's footer has a transfer-mode combobox and a drawn cog icon. The combobox
updates mode/caption without regenerating tiles. The cog opens TransferDialog in
grid settings mode, pinned to the grid's frozen source instead of browser focus.
Closing via Apply, Close, Escape or the window manager validates the latest controls,
waits for the matching search generation, saves frame/region thresholds, and updates
the existing grid. Ordered candidate names determine whether the filter result changed;
only then prune invisible selections, reset position to zero and regenerate tiles.
Unchanged results retain page and selections, including region-matching-only edits.
Invalid controls keep settings open for correction; stale search generations are ignored.

Default narration paths are `<media-stem>.<language>.voices.m4a` and matching JSON,
with `.preview` appended for previews and `.clips/` for cached passages. Voice and
model names remain in reports rather than generated path names. Explicit output
paths are preserved. Reports and synthesis status list only voices assigned to
nonempty passages in the requested preview/full input. Cache signatures preserve
the configured pool identity; existing artifacts are neither moved nor renamed.


Combined similarity and track search
-----------------------------------
`processing.visual_review.frame_similarity` stores rectangles/text booleans,
operator (And/Or), position_percent, count_percent, text_percent and length_percent.
Missing settings inherit the original per-metric threshold fields and compiled
3/20 percentage defaults. The Apply/review action validates and publishes all settings in one
metadata save; the original threshold fields remain synchronized. Cancel and
search previews never save. At least one metric is required. Disabled fields
preserve their last valid values; invalid disabled inputs are ignored.
`combined_similar_frames` intersects/unions result names, preserving chronological
order and per-metric passing distances/matched_metrics. And mode narrows the text
search to rectangle matches. Show similar frames shares this function/settings.
Text length tolerance preserves the original strict upper boundary; zero tolerance
allows equal lengths. Rectangle count tolerance remains inclusive.

`visual_review_search.track_search` compiles the track-table matcher once per
refresh. Plain mode preserves casefold substring matching unless Match case is
selected. Whole word escapes literal input and surrounds it with Unicode-aware
negative word lookarounds. Regex uses re.compile with re.IGNORECASE unless Match
case is selected. Whole word and Regex are mutually exclusive via guarded Tk
variable traces. All modes search IDs, source/target text and sample membership.
Invalid regex leaves the current table/selection/editors untouched and reports the
error in status. Frame-to-text navigation resets pattern flags before setting the
literal frame query. Search options remain session-local and never edit JSON.


Similar-frame parent groups
---------------------------
`visual_harmonization.harmonize_document` now runs after automatic spatial OCR
merging and before family grouping. It is independent of inference and media.
Harmonization and gap-fill thresholds live separately in top-level `text-harmonization`, with CLI overrides on
`translate-video-text` and `harmonize-video-text`. The latter preserves its input,
writes a complete `.harmonized.json` visual artifact and rebuilds families.

Temporal matching requires the same language/rotation and each observation's
average normalized corner-coordinate difference within the position threshold.
The mean of eight corner-axis deltas equals the mean of the four bbox-edge deltas;
horizontal coordinates use frame width and vertical coordinates use frame height.
Individual corners can exceed the threshold when their average passes. Text is
NFC-normalized, line breaks/whitespace become spaces, punctuation/symbols are
removed, repeated spaces collapse and leading/trailing spaces are stripped before
Levenshtein distance is calculated. Only letters, numbers and word spaces remain;
case is retained. This changes comparison strings only, never saved OCR/source or
translation text. Original digit sequences must match exactly before punctuation
removal, so `20.5` cannot accidentally become equivalent to `205`.
Matches are anchored to the first element to prevent cumulative spatial
or spelling drift, and assigned exclusively in timestamp/distance/ID order.
Consecutive detections must satisfy the harmonization sample and seconds bounds;
only bracketed gaps are filled. Gap-fill independently checks its own sample and
seconds bounds, then records every inferred sampled frame on the root as an
`inserted_observations` entry. Known cuts and protected/numerically different intervening regions
stop bridging. Concurrent labels remain separate. Explicit review/history, manual
regions, hidden intervals and incompatible translations are protected. Automatic
spatial merges carry `automatic_merge`, distinguishing their merge-only history
from manual merges; only contiguous automatic merge spans are eligible.
Untouched fragments created by automatic merge-timing partitioning are also eligible
when their single display span matches their full interval. Reviewed or manually
changed fragments remain protected.
When a harmonized full label spans automatic fragments contained more than 95%
inside its nearby observed box, suppress those fragments over the overlapping
interval before they can form redundant groups. Use the observed enclosing box
before median stabilization; preserve language, rotation, digit and review guards.
Store original/applied states and containment reasons in the group for reversal.

Each root retains its ID, text and raw observations, uses coordinate medians as its
fixed bbox/polygon, and extends to the last member's end. Its `harmonization`
records member IDs, `disabled_element_ids`, inferred gap intervals and conflicting
regions' suppressed intervals. Full audit groups/settings are also stored under
`processing.visual_review.text_harmonization`. Absorbed members keep their original
data with `enabled=false`/`harmonized_into`; conflicting regions retain any unaffected
`display_spans`. The low-level matcher retains existing groups by default;
`prepare_harmonization` (GUI and standalone command) requests recalculation.
It restores automatic groups from their saved states before rematching with new
thresholds, retaining manual groups and any group with later review/history or
geometry/timing changes. The report's `recalculated_roots` identifies released
groups so candidate-list roles can replace the old applied roles even when a
candidate reuses the same root ID. Raw
`frame_ocr` remains unchanged. `family_frames` replaces only harmonized geometry
and suppressed membership for grouping; `TextMotion` excludes stable roots from
interpolation so rendering cannot reintroduce jitter.

Harmonization and gap-fill each have independent sampled-frame and seconds limits,
stored as `harmonization_lookahead_frames/seconds` and `gap_fill_lookahead_frames/seconds`
under `text-harmonization`. Each frame limit defaults to 999999; the harmonization
seconds limit defaults to 10 and gap-fill to 3. Both seconds comparisons include
0.01 seconds for timestamp rounding.
For every joined pair, gap-fill adds `inserted_observations` to the root for every
`frame_ocr` sample strictly between their observed timestamps when both gap-fill
limits pass. Each record carries the stable root bbox/text and `inserted: true`.
These inferred records drive frame membership while original OCR observations and
the raw `frame_ocr` summaries remain unchanged. The gap-fill records are included
in the harmonization group's applied state so undo/recalculation can remove them.

Actual groups require at least two distinct member elements; observation count
alone is insufficient. A lone track with varying sampled bboxes instead gets a
`geometry_stabilization` marker and a reversible record in the report's
`stabilizations` array, without a group ID or candidate/master role. If all sampled
boxes equal its saved bbox, no geometry change is made, including polygon shape.
Recalculation restores/matches these records too and migrates legacy singleton
groups out of `groups`. Role lookup also ignores legacy singleton groups. Manual
grouping releases any intersecting geometry-stabilization records first, avoiding
two competing restoration baselines. Motion/family geometry honor both markers.

`visual_harmonization_ui` calls the shared Python preparation function in a worker
thread, including family rebuilding, validation and JSON proposal serialization.
Tk polling alone updates controls. Applying checks session/document identity,
uses ordered persistence and records changed tracks plus processing metadata in
one undo batch. Analysis cannot overwrite edits/translations that finish while it
runs; cancelled dialogs discard results. Pending analysis participates in the
existing close/switch wait mechanism. No CLI subprocess or model setup is used.

`visual_harmonization_groups` implements reversible manual master selection,
subordinate removal and group dissolution. Groups have stable `group_id` values;
reassigning a complete group retains its ID. Original/applied state maps live
once in the processing report, while track markers omit these maps. Restoration
changes a field only if it still matches the applied state, preserving later
review edits. Source/target text is never copied into or deleted from subordinate
records. Legacy groups without maps use OCR observations for recovery. Manual
operations add review-history entries so automatic matching does not reverse
the user's decisions. Selecting a subset detaches exactly those elements,
rebuilding any remaining group separately, and a lone remainder is released.

The review list appends a `harmonization` column and offers candidate/master/
subordinate filters independent of frame-child hiding. Candidate-only proposals
are frozen in working memory by the analysis dialog's Show candidates action;
document identity invalidates stale proposals. Right-click preserves a selection
when its clicked row is already selected, and stores that row as the master.
Single selection expands only its preidentified group; multi-selection is exact.
Manual operations, validation and family rebuilding run in a worker; Tk commits
through the normal queue with processing metadata in the undo snapshot. Pending
editor changes or a newer document reject the result. Selecting a group applies
a shared tint to its visible members, preserving status tags; dictionary cell
refreshes retain this highlight. Detection settings carry through from candidate
analysis to manual application.

Frame families and similar-text grouping serve different purposes:

Family comparison filters out disabled tracks and tracks hidden at the sampled
timestamp before counting or pairing rectangles. A frame with no included visible
rectangles is treated as empty; raw OCR frame summaries remain unchanged.

Consecutive sampled frames without text rectangles form one family in either
builder, without a lookahead time limit. A frame with text or an unselected frame
ends the run; families contain at least two frames and use the configured parent position.

| Rule | Frame-family creation | Automatic text harmonization | Text → similar texts review |
| --- | --- | --- | --- |
| Unit | Entire sampled frame | Repeated detections of one stationary label | Independent individual text elements |
| Default position tolerance | Below 3% | At most 3%, configured separately | Below 3% when position checking is enabled |
| Text check | Required for each paired rectangle; at most 10% difference | Required; at most 10% difference | Enabled by default; at most 3% difference plus 20% length tolerance |
| Search reference | Previous matching frame in dynamic mode; first frame in static mode | First text element, preventing accumulated position/spelling drift | Each selected reference compared independently with candidates |
| Time limits | Dynamic: 60 seconds from the starting frame; static: 60 seconds, extended if needed to compare 60 following samples | Each next detection must be within 10.01 seconds by default (10 seconds plus rounding tolerance) and the optional sampled-frame cap, default 999999 | No time limit or early stop at an intervening mismatch |
| Result | Disjoint parent/child frame families | One root text element with stable geometry and redundant detections suppressed | User-selected copying of reference text/review decisions |

For family creation, normalize horizontal coordinates by frame width and vertical
coordinates by frame height, then average the absolute corner-coordinate differences.
A rectangle pair counts only if **both** this position test and its text-distance
test pass. Pairings are one-to-one: a destination box cannot satisfy two source
boxes. Rectangle counts may differ by at most 20% of the reference count, and
**more than 80% of reference boxes** must have valid position-and-text matches.
Exactly 4/5 is insufficient; 5/6 qualifies. The count tolerance controls both count
difference and the required coverage (`coverage > 100 - tolerance`); zero tolerance
requires a perfect 100% match. The independent family text threshold defaults to
10%; **100% disables the text check**, retaining position/count/coverage checks.

Family text distance is Levenshtein character edits divided by the average of the
two text lengths, expressed as a percentage. Comparison uses trimmed, original
sampled OCR where available, falling back to stored source text. Harmonized roots
use their consolidated source wording. Case and internal punctuation/whitespace
remain significant; family building does not change the text. Both static and
dynamic family builders use the same paired-box rule. Dynamic stops at the first
failing frame and never extends its time window; static can skip failing frames.
A family needs at least two members. The second member becomes the parent by
default (configurable); all other members, including the first, become children.

Automatic text harmonization uses a separate text comparison: NFC normalization,
letters/numbers and collapsed word spaces, with punctuation removed and case
retained; Levenshtein edits are divided by the longer normalized text length.
Original digit sequences must match exactly, as must language and rotation.
Existing translations must agree when both are present. It does not join
simultaneous labels or cross known scene cuts/protected conflicting regions.
Reviewed/manual/protected edits are preserved. It retains the first element's
wording, uses median observed box coordinates, and fills only short gaps bounded
by actual detections. The interval between matching detections defaults to 10 seconds,
with 0.01 seconds added for timestamp rounding. The optional frame limit defaults to
999999, so it is effectively inactive unless set lower.
Its 3% position default is independent of family/review position settings and remains
adjustable through `--text-position-percent`.

The review-window **Text → similar texts** search is separate from automatic
harmonization. It can compare rectangle position, text, or both using And/Or;
**Source text** compares original OCR, **Final text** compares corrected source
with OCR fallback, and **Translation** compares target text. Include already
accepted and Hide children control candidate visibility. Every candidate is
checked independently; dynamic frame-family settings do not restrict this search.

`visual_frame_similarity.group_similar_frames` supplies aligned `rectangle_texts`
to `similar_rectangle_frames(..., text_threshold=...)`. Text constraints filter
edges before the one-to-one assignment; this avoids accepting a positional pairing
and then comparing unrelated frame-level text. Other rectangle-only review/copy
comparisons retain their existing behavior when the optional threshold is absent.
The resolved threshold is recorded as `text_percent` in each family's `settings`.
`video-translation.similar_frame_text_percent` supplies the compiled/config default
10; `--family-text-threshold` overrides it for OCR and regrouping, and the regroup
dialog exposes the same value. Harmonization-triggered rebuilding, inserted frames
and rerun OCR also use the resolved family threshold. Harmonization position uses
its separate `text-harmonization.position_percent` key (default 3), with saved
per-document settings and `--text-position-percent` overrides retained.

`group-similar-frames` and `translate-video-text --regroup` rebuild families from
existing OCR/translated JSON before media, dependencies or model setup. They support
in-place tri-state overwrite protection or a separate output. Text, translations
and review decisions are retained; family metadata records the matching settings.

Releasing children records frame-name → parent-frame-name links under
`processing.visual_review.former_parents`, in the same undoable publication.
`visual_parent_unlink.prepare_unlink_parent_text` subtracts released frame windows
from former-parent tracks' `display_spans`, without family propagation. It rejects
selections containing current children, preserves unrelated intervals and tracks,
and snaps sub-millisecond sample-boundary gaps to avoid residual text flashes.
Releasing does not change text content or review decisions.
Image element menus use native-video coordinates after accounting for preview
scaling and padding. `visual_extension.prepare_extension` adds selected sample
windows to one track's `display_spans` and removes local hiding in those windows;
it never copies other regions or propagates family decisions. Extension mode
freezes the source session/element while target selection changes.
Completed manual OCR merges only recognition and translation result fields into
the current track. It preserves current merge membership, geometry, display
windows and review decisions, so older worker results cannot resurrect merged
constituents. A new merge does not inherit a constituent's pending OCR request.
During initial OCR and frame reruns, merged rectangle OCR runs against the clean
native-resolution frame already in memory, using the active OCR engine. Only its
recognition evidence is retained in memory, keyed by frame timing and rectangle;
unchanged tracked groups reuse that evidence. After temporal partitioning, each
fresh-OCR worker plans from the first sample of each distinct set of co-visible
track IDs in its component. Each fragment has a fixed planning rectangle. The
worker selects the earliest matching crop across layouts containing the group,
retaining that crop's actual frame reference. A missing crop uses ordered
constituent text. All sample observations are retained for review and grouping.
Later GUI/JSON merges and manual OCR can decode the
original video (or reuse an explicitly loaded clean original); annotated review
JPEGs never feed recognition. Missing media follows the existing visible OCR
error/fallback handling. Newly saved review snapshots retain rectangle outlines
without element ID labels; existing JPEGs are not rewritten.
Splitting queues only missing translations on restored, nonempty direct constituents
in the split transaction, retaining existing request IDs and user translations.
Already-target-language constituents receive literal passthrough. The ordinary
ordered CPU review translation queue executes these requests.

Timing partitions must not turn overlapping OCR end-padding boundaries into
independent visible detections. When a generated interval has no recorded sample,
partitioning omits the redundant fragment and preserves its evidence on the original
track. Manual regions and explicit review/show decisions are preserved.
`suppress_unsampled_fragments` still disables legacy or newly unsampled tracks
encountered after timing edits, retaining their lineage for review.

`visual_ocr_quality` runs after the normal OCR/merge/harmonization/family pass,
before translation. `--ocr-auto-reject` and `--ocr-auto-correct` default true;
bare flags, empty strings and configured null/empty values enable them. The
threshold stage reassesses source dictionary coverage, then rejects only assessed
coverage below the configured 20% boundary with confidence strictly below 80%.
Coverage strictly below 10% sets reviewed/done rejection. The intermediate band
sets `enabled=false`, `review_status=rejected`, `reviewed=false`, `done=false`,
and `auto_rejection_review=true`. `needs_review` includes these excluded rows;
explicit user decisions clear that flag. Existing rejected/hidden/backup and
user-reviewed/done tracks are preserved. Unavailable or skipped dictionary
assessments never act as zero scores.

Correction adapters register under `backends.ocr-correction`; they provide
`token_count(text)` and `correct_batch(texts, language)`, returning one nonempty
string per input in order. The common result protocol reserves exact
`%$%junk%$%` and `%$%original%$%` values. Other results replace editable `text`
only. `raw_text`, raw frame OCR, IDs, timing, geometry and confidence are retained.
Per-track `ocr_correction` stores original editable text, result, outcome, language,
backend and identity. Corrections are review candidates; model junk is excluded
as a completed rejection (`reviewed=true`, `done=true`, no pending review).
Existing translations are retained but marked
outdated after source correction. Dictionary assessments and frame text lengths
are refreshed without OCR or translation inference.

`CodexCorrectionBackend` shares the translation adapter's isolated CLI transport,
UTF-8 answer file, timeout, exact numbered-ID validation and three-attempt response
repair loop. Its prompt is source-language OCR assessment/correction rather than
translation. Explicit correction context wins; otherwise it can inherit supplied
translation context, recorded correction/translation context, or the configured
Codex translation context. An explicitly empty context or `none` disables context;
unset context fails with guidance. Backend/model/options and protocol version are
part of correction journal identity. Requests are deduplicated by exact text and
language. Codex correction reuses `visual_batch_size`: the configured batch size
is a baseline, with short passages increasing the count up to 32 against an
estimated 1,200-character budget (including eight characters per passage for
numbering). Calculate this per language over uncached requests; the existing
backend byte limit further caps each batch without truncation. Other adapters
retain their configured count. Results are
persisted in `<output-stem>.correction-cache.jsonl`. Completed requests survive
later failures. With resume, unchanged per-track decisions with matching identity
are not sent again. `--no-resume` resets the journal and reassesses eligible text.
Normal OCR and threshold rejections are published before correction, so correction
failure preserves those completed stages. On pipeline resume, a matching OCR
checkpoint goes directly to unfinished correction without rebuilding tracks or
prompting to replace the checkpoint. Pipeline state tracks the checkpoint separately
from completed OCR. Older checkpoints can resume when their source and correction
journal match. `correct-visual-text` runs correction
alone on existing visual JSON with in-place tri-state overwrite protection or a
separate output. It verifies that input bytes did not change during inference
before atomic publication. `--list-backend-options` requires no input or inference.

OCR inclusion defaults to `[a-zA-Z]` at the `single` stage. CLI options
`--ocr-include` and `--ocr-include-stage single|merged` are recorded as
`processing.ocr_include` (string or null) and `processing.ocr_include_stage`.
`false`, an empty CLI value, and false/null configuration values disable the regex.
The single stage tests raw detections before merges, while the merged stage tests
all final visible blocks, including unmerged text, after automatic merging.
Minimum OCR length remains separate. Nonmatching text is retained in JSON with
`automatic_discard.reason=ocr-include-no-match`, its pattern and character count.
Per-JSON threshold controls update the recorded pattern/stage, reassessing automatic
decisions without reopening explicit review decisions or rerunning inference.
Rebuilding merge structure for a changed stage requires OCR rerun. Manual-box OCR
uses the saved settings, retains empty/error placeholders for editing, and does not
override explicit inclusion decisions. Configuration mirroring round-trips both settings.

Image left-click hit testing shares the native-coordinate element menu resolver.
It selects visible table rows without lifting filters and explains a filtered-out
target. A scoped image-selection context retains the clicked sample for shared text.
Previous/next frame navigation uses the full chronological inventory and sets the
existing selected-frame filter, remaining navigable when a sample has no elements.
Containing-element frame navigation includes raw timing, recorded observations and
review references regardless of rejection/local hiding; display-only navigation
continues to use effective motion/visibility spans.

Preview playback speed (0.5–2.0) is saved under `video_preview.playback_speed`.
The source-time clock scales by speed; streaming PyAV `atempo` preserves pitch and
stereo at a constant output rate. Changing speed restarts at the current source
position without loading the whole preview into memory.

`visual_insert_frames` locates an unused native video frame near each consecutive
selected pair's midpoint. Added `f-######` samples retain exact source PTS/time bases
for clean decoding despite millisecond JSON timestamps. Only additions are OCRed;
existing endpoint edits survive, and shared text loses only the inserted windows.
`group_similar_frames(frame_names=...)` regroups selected endpoints plus additions,
preserving outside families and promoting outside members where needed. The rerun
worker supplies cancellation, stale-result protection, saving, and one-step undo
of both the new inventory and timing/family changes.

`visual_rerun.recognize_frames` supplies exact selected samples to `analyze_video`
with the saved CPU adapter definition, local model manifest/options, rotation,
retry, language and minimum-length settings. Sparse gaps reset temporal matching;
merging, text harmonization and frame grouping reuse the CLI routines on this
selected-only document. `replace_frames` removes selected windows, promotes an
unselected family member when necessary, allocates fresh IDs, clips new tracks to
selected windows, replaces raw frame OCR evidence and queues translations. Shared
tracks retain their outside spans and gain hidden windows to prevent motion from
reintroducing removed text. New frame/track `rerun_ocr` markers make previews decode
clean original frames instead of stale annotated JPEGs. Temporary crops/caches are
discarded. No model download or package installation is authorized by this action.
The modal worker waits for prior saves, publishes through the ordered save queue,
rejects stale-document results, and supports cancellation before publication. One
`__visual_review_rerun__` undo snapshot restores tracks, raw frame evidence and
family metadata together while retaining current view choices.
Both entry points expose builder, lookahead, minimum samples (static only), parent
position, rectangle position and count thresholds. `--parent-position` aliases
`--similar-frame-parent-position` on `translate-video-text`; the same overrides
also apply when families are initially built after OCR.

Regrouping accepts the common `--from`/`--to`/`--sequence-length` syntax on both
CLI entry points. It selects sampled timestamps in `[start, end)` without rebasing
or cropping the document and caps the end at its saved duration. Selected members
are detached from existing families before new groups are built; unaffected
groups survive verbatim, crossing groups retain their outside members and choose
a remaining parent if necessary, and singleton leftovers are dissolved. Static
minimum-sample extension cannot escape the selected interval. New groups record
the effective interval in their settings.

`visual_regroup_ui.RegroupDialog` is opened by the bottom-left Review frames
button (hidden in selected-copy mode). The dialog exposes all grouping controls
and start/end fields through the shared time parser. Background preparation
retries against current document identity if edits/translations arrive, then
commits only groups and `processing.visual_review.regroup_settings` through the
existing save queue. The processing undo entry restores groups and settings in
one operation; normal save failure and external-file protections remain active.

`--family-builder` on both OCR and regrouping selects `dynamic` (default) or
`static`, backed by `video-translation.family_builder`. Dynamic grouping compares
consecutive samples, advances its reference after each match and stops at the
first mismatch. `lookahead_seconds` is a hard cap from the first member in dynamic
mode; the static minimum-sample extension remains unchanged. Each saved group's
settings record its builder.

`processing.visual_review.frame_similarity` also stores `family_builder`,
`lookahead_seconds` and `text_source` (`original`/`corrected`); missing keys in older
documents receive dynamic/60/original defaults. Explicit saved settings retain
their selected algorithm. The copy dialog saves these with
its existing similarity settings. Dynamic similarity searches outwards from the
selected reference. Batch copying advances through updated destination content,
using sampled geometry for region matching even after layout copying. Automatic
parent propagation follows adjacent child-region correspondences with the
independent `child_track_matching` settings; only changed parent regions propagate.
Automatic propagation resolves `family_builder` and `lookahead_seconds` from the
matching `similar_frame_groups[].settings`, with `frame_similarity` as the legacy
fallback. This keeps each family's saved detection method independent of later
copy-search preferences. The parent's initial reference and subsequent child
references use sampled geometry; copied parent layout is never the next position
reference. Parent sample discovery also uses frame IDs/timestamps when JPEGs are
absent.
Earlier and later children form separate branches from the parent. Detached
transactions, background saves and one-batch undo retain their existing behavior.
`frames_for_transfer` exposes a current `corrected_text` aggregate beside immutable
raw OCR summaries. Levenshtein uses the selected aggregate; exact-string region
pairing continues to use original OCR.

The review UIs hide child-only samples by default. Parent edits copy review/text/
layout fields to geometrically paired child regions in the same undoable save;
dictionary evidence is recalculated by the save queue. Parent promotion and group
release are metadata saves and can be undone. The complete-frame browser confirms
only when releasing all children.

The grid's Accept all shown button only checks pending candidates on the current
page, preserving selections elsewhere; it performs no transfer or save. Accept
selected and close passes close_on_success to the shared batch acceptance path,
closing after successful publication even if unchecked candidates remain. Failed
or cancelled transfers leave the grid open. The legacy acceptance path retains its
existing completion behavior.


Individual rectangle matching for transfer
------------------------------------------
`processing.visual_review.frame_region_matching` holds exact_text, position,
operator (And/Or) and position_percent. Defaults are exact original OCR only,
And, and 3 percent. At least one method is required. `validate_region_matching`
is dependency-free; invalid persisted settings fall back to these defaults.
Frame similarity and transfer pairing have separate controls and settings.
`save_transfer_search` optionally validates/publishes both sets in one metadata
transaction. Cancel leaves both unchanged. The visible action is Apply to similar
frames (review in the next step); the direct-apply button remains unmounted.

`transfer_plan` filters eligible pairs by the chosen exact/position methods.
Position uses the same mean of eight corner-axis differences, normalized by
document width/height, and an inclusive tolerance (zero allows identical bboxes). Eligible pairs retain
existing one-to-one proximity ordering, shared-track priority and ambiguity
checks. Full layout replacement still pairs remaining regions by proximity,
adds missing regions and disables extra destination regions. Matched modes retain
or disable unmatched regions according to their mode. Matching settings are
frozen for preview and passed explicitly through grid/legacy acceptance,
background preparation, rebase retries, and synchronous application. Transfer
history records the chosen pairing settings. Raw OCR and target timing survive;
position-only pairing can transfer exclusion to differently recognized text.

`visual_video_preview.VideoPreviewDialog` plays the original source inside a Tk
popup from Review frames. Selection defaults use ±3 seconds for one frame and
`visual_timeline.frame_window` boundaries for multiple frames; nonadjacent
selections produce a continuous range with a notice. PyAV seeks using the recorded
video stream and `source.time_origin`. An independent audio decoder trims/pads
original mono/stereo audio on that same timeline, feeding a sounddevice stream.
Video follows the audio device clock (monotonic time for silent videos). Decoding
and playback stay off Tk, with a one-picture mailbox and generation-tagged status
events. Stop/replay/close cancel old work; a single executor serializes requests
and workers release media/audio handles. Playback dependencies and install consent
reuse the configured `speech-review` dependency registry.
Text controls persist independently under
`processing.visual_review.video_preview` (`with_text`, `force_text`, `language`)
through the ordered review save queue, without adding undo entries; family undo
preserves the latest preview choices. Each Play freezes a detached document and
preference snapshot. `VideoTextRenderer` uses a windowless `FinalTextPreview`
compositor, precomputes `TextMotion` timelines and samples current frame colors
before overlays at native resolution. It never reruns OCR or translation. With
text defaults true and force defaults false; same-language OCR tracks are omitted
unless forced, including overriding the compositor's already-target preservation
rule. The language inventory includes source/secondary/target metadata and track
languages, also for untranslated JSON. Missing translations remain unrendered.
Preview transport publishes timestamped images. Pause cancels the active
generation and aborts queued audio, retaining the displayed frame's timestamp;
Resume opens synchronized video/audio decoders at that position. Step controls
use validated `processing.interval` (fallback 1 second), clamp to the entered
range, and preserve playing versus paused state. Paused/stopped seeks use a
video-only still decoder, including the final in-range picture at the end
boundary. Generation tags suppress stale pictures/status after rapid controls.

In Review frames, right-clicking a selected row preserves the existing
multi-selection. The rejection menu label switches between this frame and
selected frames, and the existing reject path deduplicates all selected frame
track IDs into one undoable batch. Before global rejection, `visual_rejection`
simulates normal parent propagation on a detached, non-persisted session and
checks enabled occurrences using the complete frame inventory, effective
`display_spans` and `hidden_spans`. Additional frames outside the requested scope
trigger a scrollable three-choice warning. Hide instead merges only scoped
sample windows into `hidden_spans`, validates/recalculates frame text lengths,
and publishes one batch through `commit_frame_transfer(propagate=False)`.
Source/target wording, enabled state and unselected child tracks are retained.
The main review's frame rejection follows the same rule. Individual, bulk,
Delete and reject-before-similarity actions use each text's displayed context
frame or the active selected-frames scope. Inclusion exclusions saved on navigation
also use the guard. Cancel preserves decisions; local hides preserve editor drafts.
The frame browser's
Undo and Redo beside Close use the same SQLite history as the text reviewer.
Original batch snapshots take precedence over propagation snapshots for tracks
included explicitly and also reached through parent-to-child propagation.
Right-clicking an unselected row
selects it alone. The similar-frame transfer source remains the focused row.

Both review lists use `nearest_visible_item` to retain focus after filtering or
choose the closest visible predecessor, falling forward only when no earlier row
remains. Text refresh reuses its existing full sorted track order; frame refresh
uses its existing frame order. Incremental Needs review pruning uses the previous
visible order and keeps the existing no-rebuild path. A replacement focus is
selected and scrolled into view, including when other previously selected rows
remain visible.
Both lists also use `bind_table_range_selection` for anchored Shift+Up/Down and
Home/End selection. Plain clicks/arrows reset the anchor; reversing Shift-arrow
direction contracts the range and crossing the anchor extends it on the other
side. Widget bindings return break to prevent the native class binding from
replacing the extended selection. Tests exercise actual Tk key events in both GUIs.
Frame refresh reveals the retained selection by default, including after saves
and both Hide children transitions. Saving editor values without a table refresh
also reveals the selected rows without refiltering. Unsaved-edit guards ask
Save edits before continuing? with Yes/No/Cancel: Yes uses the ordered save path
without changing the action's target, No resets the editors, Cancel stops the
action. A successful save updates the editor baseline to avoid repeated prompts;
close waits for the queued save as usual.

Text selected-copy mode records its source and filter signature before saving,
so both full refreshes and incremental decision pruning preserve visible rows.
Explicit filter actions rebuild the list and establish the next frozen signature;
background saves with the same signature leave it unchanged. Save & apply to
selected uses the current editor, independent of any stale context-menu target.
Success, cancellation and document switches clear the mode. Cancellation preserves
unsaved editor drafts, deferring the refresh until navigation/save when necessary.

FrameReviewWindow's selected-frame copy mode freezes the focused source regions
and uses shared gapped display spans for `replace_layout`. Optional per-track
`display_spans` arrays contain ordered `{start, end}` intervals; absent arrays use
the original `[start, end)` lifetime. `visual_timeline.prepare_hard_copy` unions
source display spans with selected frame windows and subtracts those windows from
every other track, preserving unselected gaps and appearances. Original start/end,
text and OCR evidence remain intact. Fully suppressed tracks have `enabled: false`,
`copy_backup: true`, and an empty span array; `copy_backup_state` retains their
prior inclusion and display spans. Backups are excluded from review lists, matching,
dictionary assessment, translation requests and rendering. Partial suppression
leaves the track live outside destination windows. No new element IDs are created.
The source's inclusion choices, layout and sampling choice are authoritative.
One existing transaction/undo entry contains all source and destination changes.
Validation checks span ordering, finiteness and video bounds. Preview and export
both use the same intervals, including gaps; export reports list effective spans.
`frame_index` uses a timeline event sweep to make ordinary frame search,
selected-frame filtering and rendering agree. Cache signatures include spans.

Per-track `hidden_spans` stores ordered, finite, bounded `{start, end}` visibility
exclusions separately from `display_spans`. `display_spans()` subtracts these for
preview/export and frame character counts; review membership explicitly requests
`include_hidden=True`, retaining hidden occurrences for restoration. The checkbox
uses the displayed sample's timestamp through the next sample, capped by the
configured sampling interval and video duration. Changes use the ordered save
queue and one undo entry without family propagation or changing `enabled`, text,
translation, timing or OCR evidence. Unhiding subtracts only that sample window
from the exclusions. These frame-local exclusions are not text-transfer fields.

`visual_review_overlap.overlapping_frames` shares motion-adjusted timelines with
the preview and sweeps sample membership before testing positive-area rectangle
intersections. Disabled, hidden, merged-away and copy-backup regions cannot trigger
matches. Both review filters share one cached result per document snapshot/save;
the element view includes all members of each matching frame. This tests saved
element geometry before automatic overlap correction, independently of labels.
`Framed` is saved as the boolean `processing.visual_review.framed`, alongside
`labelled`, and preserved through decision/family Undo. Selection outlines draw
after preview composition using final placement bounds, including label footers;
original-picture previews use the selected track's motion-adjusted geometry.

For the matching modes, selected-frame copying freezes the focused source regions
and rectangle matching settings, then applies the chosen `MODES` transfer mode to
the selected destinations, excluding the source. Its mode dropdown appears beside
Cancel copy only during copy mode. `processing.visual_review.frame_transfer_mode`
stores one per-JSON default shared by selected copying, TransferDialog and the
similar-frame review grid. Without a saved preference, both copy actions use
`matched_keep`. Selected-copy and grid dropdown changes save the preference;
TransferDialog saves it atomically with its search settings on Apply/review.
The selected dropdown is disabled during asynchronous transfers. It reuses the existing transfer preparation,
ordered save queue and batch undo. Copy controls remain available after errors
for retry; successful application or Cancel clears the session-only mode.
Fully accepted frames use the same light green row background as okay text rows.
Frame-list thumbnails use the same saved-JPEG/source-video fallback as the large
preview, including child samples without exported pictures. A single background
worker loads visible rows first, then up to 15 displayed siblings above and below,
alternating nearest neighbors. Tk publishes completed images and retains them in
that buffer. Each poll requeues waiting work in current viewport priority order;
requests and cached images outside the buffer are discarded. Table refreshes and
window destruction cancel pending requests and discard stale results.
During copy mode, the frozen source instead uses a yellow row background and a
`[COPY SOURCE]` suffix, retaining its identity through selection and refresh.


Similar-text acceptance review
------------------------------
Manual family selection freezes `(session, parent_frame)` independently of focus.
The parent uses the yellow highlight and `[FAMILY PARENT]` marker; **Declare
children** and **Cancel family selection** appear only during that mode. Copy and
family selection cancel one another. `ReviewSession.declare_frame_children` expands
selected parent families, retains the destination's children, detaches reassigned
members from old groups, and saves disjoint flattened groups through
`update_similar_frame_groups(sync_parent=...)` as one transaction. Declaration also
runs `propagate_parent_edits` scoped to that parent and all its children using
`child_track_matching`; matching tracks receive text/translation, inclusion/review
and Done fields plus geometry. Child sampled style is retained independently of
the parent, including background, foreground and background-estimation metadata.
Automatic propagation retains child styles and enables per-picture sampling.
Explicit full-layout transfers instead use the authoritative source elements and
their source rendering fields, including the source's sampling choice.
Metadata and original child track snapshots share one undo entry and publication.
Only touched tracks are detached, even with synchronous saves, so failures restore
both grouping and track attributes. Propagation reuses a track index across children.
The GUI always dispatches declaration through `declare_frame_children_async`,
including when dictionary review/background saves were initially disabled.
`prepare_frame_children` and `prepare_similar_frame_groups` operate on an immutable
snapshot in a worker: family expansion, matching, propagation, validation and undo
preparation all happen there. The Tk poller checks snapshot identity and rebuilds
against the latest snapshot when edits or completed translations arrive meanwhile.
`commit_family_update` only swaps the prepared document, queues persistence and
appends its undo entry on Tk; the synchronous session API remains available for
non-GUI callers. Pending declarations share close/switch guards with frame transfers.
An activity indicator covers preparation, and duplicate declarations are disabled.
Preparation or queue-submission failures keep the selection available for retry;
later disk failures use the normal retained-edit save recovery controls.
If the user types during preparation, completion retains the editors and defers
the full text-table refresh until those edits are saved or a normal refresh occurs.
Widget changes still happen on Tk, including the final list refresh.
**Set as parent within family**
continues to promote a child within its existing family.

Explicit main-review frame navigation passes the resolved context frame to
FrameReviewWindow.focus_frame. It clears browser search/family/similarity filters
and reveals the requested child without changing the shared Hide children preference. The
frame-transfer shortcut uses this same route without a second table rebuild;
it opens TransferDialog only when the requested frame exists and has focus.

In the main Needs review filter, single/bulk acceptance and rejection prune resolved
rows (including propagated child edits) without rebuilding/sorting the table. Save
completion merges evidence and reports changed track IDs; unchanged saves skip table
refresh. New unresolved evidence, filter/search changes, undo and other views retain
the full filtering path. The unresolved-ID set is initialized by full refresh and
updated when resolved rows are removed.

Frame review refreshes reconcile existing Treeview rows instead of deleting and
reinserting every frame. Unchanged rows retain selection and thumbnails; only
changed values/tags reach Tk. Cache frame membership using the session's timeline
signature, invalidating it when display spans or frame inventory change. Main-table
sorting evaluates only the selected sort key, and family filtering computes track
families only when that filter is active. Save completion with unchanged evidence
skips table refreshes, including coverage-cell updates while an editor is dirty.

The main text context menu's Text -> similar text(s) opens TextSimilarityReview.
visual_text_similarity adapts track strings and one track bbox per item to the
existing combined frame-metric functions. Source text compares the track's original
`raw_text` (falling back to `text` for legacy tracks); Translation uses `translated_text`.
All comparison strings strip leading/trailing whitespace. OCR line validation trims
fresh and cached recognition results before grouping and export; grouping also trims
line boundaries, preserving internal spacing and line breaks.
Rectangle count tolerance is zero because each item has
one rectangle. The reference is included if eligible. Default metrics are text
only, position/text 3%, length 20%. Searches snapshot tracks and run in daemon
workers; generations discard stale results, and Tk alone updates widgets.
Threshold preferences live on the owning ReviewWindow for the session.

The last comparison option, Final text, resolves each track's current source `text`
with a `raw_text` fallback for missing/blank source text; translations are never used
for this option. The same resolver supplies search and result-table text. Apply maps
this comparison mode to source decisions. Opening the dialog flushes current editor
changes through the normal save queue before taking its reference snapshot.

Include already accepted defaults to true and its Boolean choice is stored on the
owning ReviewWindow immediately, so reopening the dialog restores both on/off choices
for the app session. Include already accepted
puts them on the left, never initially on the right. The right side is only staged
choices, and switching the filter off prunes any accepted choices/signatures.
Per-track saved status remains visible. Single-click (mouse release), Return, context menus and
multi-selection move choices without saving. Decisions survive changes to metrics;
right-hand choices no longer matching stay visible until removed. Source/target
field selection is disabled while choices are staged.

Apply checks session identity and track signatures (texts, bbox, language,
inclusion/review state, target staleness) before using existing decide_many.
The reference's rejected/excluded state selects rejection; otherwise acceptance.
Only explicitly selected eligible items change. Rejection can change included
accepted items but skips already rejected references/no-ops and never requests
translation. Acceptance skips already accepted items unless explicitly reviewing
an outdated target. Source acceptance reuses auto-translation when enabled. The existing ordered save queue, immutable snapshots, external-file
protection, backup, rollback and one-batch undo apply unchanged. Cancel never saves.
A file switch destroys the dialog. No inference occurs during similarity search.

Similar-text action is frozen at dialog opening from reference_action: disabled
or explicitly rejected references propagate rejection; others use acceptance.
The reference signature is checked before Apply even if that row was not selected.
Header and context menu name the action. The right-list title is Copy targets;
the Apply button reads Copy to selected and save for both actions. Hidden
accepted rows are excluded from both choices and application in either mode.

Translation attention filters are offered only when a visual document declares
source and target languages. Missing translation matches included non-target
regions without nonblank target text; Outdated translation matches the same
eligible regions with `translation_outdated`. Review acceptance does not exempt
a region, while ordinary table search/confidence/family filters still apply.
Switching to source-only JSON resets either unavailable filter to Needs review.
Visual translation copies target-language `text` literally to `translated_text`
before review/inclusion filtering, records `already-target-language`, clears old
target review metadata, and preserves inclusion/review flags. No model is used
for these copies, and rendering retains the original target-language picture.

Review windows bind Escape on key press at the toplevel so focused editors and
tables can cancel temporary modes. Main review cancels pending text copy; frame
review prioritizes frame copy, family selection, similar-only search and family
view, using existing cancellation paths. Handlers consume the event without
closing either window or saving drafts. Already-submitted frame transfers keep
their completion handling; Escape does not interrupt publication.

`processing.visual_review.render_language` stores the optional language selected
for review previews. It must occur in the document's primary/secondary/target
language catalog and survives decision/family undo alongside other view choices.
Both preview windows share the variable; source-only JSON hides the selector.
Target previews use existing export rules. Source-language previews project the
matching track's corrected `text` into an isolated render snapshot, ignoring
pending target translation/status while preserving inclusion and timing. Cache
identity includes selected text and request generations discard stale results.
Save confirmation checks Done before the existing single decision publication;
failed immediate saves restore the UI checkbox and normal undo restores the data.

Per-frame textbox movement is shared by export and preview through
`visual_overlap.compose_patches`. It consumes patches only after the existing
`frame_sampled_tracks` sampler has used original pixels/geometry. Freeze rankings
for both axes from the original rendered boxes. Rounds of two vertical passes then
two horizontal passes rebuild connected components of current overlaps assigned
to that axis (intersection height < width means vertical; ties horizontal).
Within each component, frozen order determines which lower/right box is pushed
past preceding intersecting boxes. Frame-edge overflow shifts the whole component
back; excessive component span uniformly scales patch pixels, positions and font
size together. Below-minimum-size plans restore their related group to original
positions. Repeat rounds while overlaps remain and geometry changes; stop on a
repeated geometry state (rounded to nine decimals) or eight passes per axis.
This revisits collisions introduced by later movements, including across axes.
Residual overlaps in layouts that cannot settle are reported without fallback.
Composition first erases every moved patch's original region using its sampled
background, then pastes all patches. Cached patch images/layouts and JSON geometry
are untouched. Export caches up to 64 geometry plans and records layout changes
under `overlap_layouts` in the render report (start time, per-axis pass counts,
placements/scales, fallback reasons and remaining overlap ID pairs). Review notes
surface original-position fallbacks and residual overlaps. The legacy
`BLOCK_OVERLAPPING_TEXT` blocker remains disabled by default.


### External Codex translation adapter

`backends/codex.py` implements the existing translation adapter contract using the same executable resolution as assessment. Its explicit `external: true` translation manifest permits an empty file list and bypasses downloads; runtime `adapter` avoids local CUDA setup. Transcript checkpoint signatures tolerate an absent external model directory and retain backend/model/options identity. Calls run in an isolated temporary directory with project instructions disabled, a read-only sandbox and a timeout. The final response file contains plain numbered lines, validated for exact ID coverage, uniqueness and nonempty values before accepting any batch. Reordered lines are mapped by ID. Input whitespace is flattened so embedded source newlines cannot create new protocol rows. `max_input_tokens` uses a conservative byte count rather than a tokenizer. Document context is explicit in backend options. Narration batches prepend the previous source unit as numbered item 1 and discard its returned translation; resume restores that source context. The last new item is retained and becomes context for the following batch. Review places neighboring source sentences in the same numbered sequence and returns only the edited sentence. No separate Before/After fields or JSON batch metadata are sent. Terminology is snapshotted per engine from movie translation_extension and approved translation_suggestions, scoped to the language pair. Relevant whole words/phrases are matched case-insensitively after NFC/whitespace normalization and included as source >>> target lines; automatic/rejected suggestions are excluded. Conflicting approved terms fail explicitly. Transcript checkpoint signatures and visual cache identities include terminology. Visual block metadata selects the concise label prompt. JSON remains the application's storage format, not the model response format.

Validation uses simulated CLI responses; live Codex translation quality and account availability require a separate sample review.


`parallel_translation.translate_blocks` partitions remaining source units into contiguous blocks differing by at most one element. Each thread uses its own shallow adapter instance with independent context. Worker journals use TranslationCheckpoint with local IDs and a signature including the block plan. Publication merges by global index through the canonical sequential checkpoint. Journals retain completed later blocks if an earlier block fails. Visual block journals are removed once the raw visual cache is durably flushed.

`--text-correction-translation-threads` defaults to 1 through `defaults.translate`. OCR correction keeps an ordered cache of completed batches on the main thread and preserves the same cache identity across thread counts. Marian caps request concurrency at 1 and retains its existing batch inference.


The terminology panel (`terminology_ui.py`) is embedded in pronunciation review.
Dictionary edits use the shared language-config atomic updater. Cleanup edits write
only `translation-cleanup` in the chosen application configuration, preserve unrelated
keys and reject external-file changes. Literal and regex lists retain their order;
preview and save use the same `TranslationCleanup` validator as inference.

Cleanup rule objects accept optional `language` (one normalized language code).
Omitted, null or empty values apply to all output languages. All translation export
and review callers pass the target language to `TranslationCleanup`; scoped rules
are skipped when the target is unknown. Rule ordering and raw checkpoints are unchanged.
The terminology dropdown enumerates source/target declarations and explicit pairs
from registered translation models without loading model weights.

Visual translation filters `enabled=false` or `review_status=rejected` tracks before grouping and engine queue construction, unless `translate_rejected` is true. Both the group routing and direct group fast path enforce this rule. Literal target-language copies require no inference. Existing normalized-text deduplication remains per source/target pair and precedes batch/worker partitioning; cached results and shared terminology are then applied to eligible copies. `defaults.translate-video-text.translate-rejected` defaults false and is inherited by run.

Standalone map resolution uses `resolve_pronunciation_map`: explicit/configured
path > conventional movie language config if present > none. The reserved CLI
path value `false` (also JSON false in synthesize/run defaults) disables discovery.
Pipeline synthesis passes an internal false sentinel because prepare-speech owns
map application; skipped preparation continues to use saved synthesis_text.

Speech preparation now shares `TranslationCleanup` with translation. `prepare-speech`,
speech review previews and synthesis apply the selected language-filtered rules
before pronunciation replacement and engine normalization. Synthesis changes passage
copies only. When cleanup changes an input passage, its configuration is included
in the existing cache identity (`speech_cleanup`), without a cache version change;
unchanged inputs keep their previous identities. Rules may be reapplied to previously
cleaned translation/prepared text, including non-idempotent user rules.

Visual review workspace persistence lives in `visual_review_workspace.py`.
`processing.visual_review.workspace` (version 1) records text filters/search
options/sort/scopes/selection and the open state, geometry, filters/scopes and
selection of Review frames. Closing waits for edits/transfers, commits an immutable
processing snapshot through the existing save queue, then waits again before
shutdown. Restore runs after startup dictionary assessment and rebuilds lists
before selecting surviving IDs and revealing the first selected row. Workspace
changes do not enter the text-decision undo stack; transient edit/copy dialogs
are not reopened.

Synthesis timing reports include `window_overrun_diagnostics`: individual source
windows (next passage start minus current source start; final passage uses its
source end), initial/final synthesized durations, overruns, and initial/final
mean and median proportional speed factors (`synthesized duration / window`).
Statistics include only overrunning passages at the corresponding phase; zero
windows have null factors and are counted separately. Cached clips are included;
inherited delays, inserted silence and padding are excluded. The console prints
these statistics after successful publication. Synthesis always writes a timing
JSON, so no additional warnings log is needed for these diagnostics.

Local CPU Kokoro/am_liam experiment (2026-11-01), default pauses, requested speed
1.0, target window 80% of initial duration:

| Sentences | Initial seconds | Window seconds | Old speed / seconds | Corrected speed / seconds |
| --- | --- | --- | --- | --- |
| 1 | 5.28867 | 4.23093 | 1.26 / 4.60729 | 1.2625 / 4.60729 |
| 2 | 10.78400 | 8.62720 | 1.26 / 9.34329 | 1.2625 / 9.33333 |

Text: "This sentence is meant to test the formula to increase the voice
synthetizaion speed automatically." The two-sentence case repeats that sentence.
Old calculation: `(1 + (duration-window)/duration)*1.05`.
Correct proportional calculation: `(duration/window)*1.01`.
Neither fits the target window. Engine duration scaling is not exactly reciprocal;
this experiment does not isolate fixed pauses from model duration effects.
These measurements preceded the model-specific correction implementation above;
the old hardcoded 1.05 margin has since been replaced.


### Optional mux pause noise

`white_noise.py` decodes AAC narration and adds uniform white noise only to blocks below 1e-5 peak amplitude (approximately -100 dBFS). A five-minute float32 sample is generated in memory and reused for each pause, without looping within a pause. The detector retains its sample position across frames and resets on non-silent blocks (nominally 10 ms). The temporary AAC/M4A and copied timing metadata are cleaned up on success or failure; the original narration stays intact. Noise uses linear peak amplitude, with omission and a bare CLI flag both selecting the resolved `defaults.mux.white-noise` value (packaged default 0.00001). Explicit 0 disables noise. Re-encoding is required when enabled; Bluetooth behavior and audibility require device listening tests.


Synthesis `window_overrun_diagnostics.recommendations` records the mean/median
of individually model-corrected total speeds for final overruns, using each
passage's selected speed (requested speed is the baseline for percentage changes).
Zero-length windows are excluded from speed estimates. Per-passage corrections
are stored in `final_speed_recommendation`. For aligned output, emit a structured
`SYNTHESIS_SPEED_RECOMMENDATION` independently of `overlap-threshold`; the stage
warning collector persists it in the JSON and consolidated warnings log, and
repeats it in the final console summary. No additional TTS inference is needed.
