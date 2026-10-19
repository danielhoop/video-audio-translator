# Developer guide

User installation, command arguments, examples, and troubleshooting are in
[README.md](README.md). This guide covers implementation and extension points.
Project decisions and working conventions are maintained in [AGENTS.md](AGENTS.md).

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

## Architecture

| Module | Responsibility |
| --- | --- |
| `cli.py`, `__main__.py` | Argument parsing, command dispatch, error/pause handling. Heavy imports are deferred. |
| `pipeline.py` | Stage orchestration, runtime preflight, artifact selection, repeatable `--skip`. |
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

Default transcription output paths use output.default_transcription_output:
`<media-parent>/<media-stem>_generated/<media-stem>.<language>.json`. Standalone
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
unless --transcript overrides it). Shared tri-state overwrite approval is required
before replacing it; --output can select a distinct destination.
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
and are included as package data. `--config PATH` selects an alternate
configuration. Relative directories resolve against cwd, including for alternate
configs. Stage-specific model-path arguments override directories.

The same file contains all public CLI defaults under `defaults.<command>`.
Use hyphenated keys matching the first CLI spelling, without `--`, such as
`"source-language"` and `"target-language"`. Parser declarations retain compiled
fallbacks. Validate JSON types, choices, language syntax, numerical bounds,
registered names, paths as strings, and repeatable argument arrays before setting
defaults. Missing/invalid entries keep compiled defaults; explicit CLI values win.
Required arguments become optional only when a valid configured value is present.
In particular, target language defaults are allowed, but null/absent/invalid values
keep the original requirement. --config is a bootstrap selector, not a recursively
configurable default. A selected config must still have valid JSON and structural
backend/model declarations; fallback of a CLI default does not repair a broken
adapter declaration. --config is available after every subcommand.

Apply standalone command defaults first. `run` inherits their validated values
through `RUN_DEFAULT_SOURCES` in cli_defaults.py: transcription controls come from
transcribe, translation controls from translate, and synthesis controls from
synthesize. Its defaults block contains only arguments unique to orchestration.
Namespaced overrides (such as synthesis-device) inherit the corresponding stage
value when unset. Shared setup/resume/overwrite settings remain specific to each
stage unless explicitly overridden for run.
This refactor uses only config.json and --config: no legacy filename or flag alias.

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

### Synthesis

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

`pronunciation.py` loads documentary UTF-8 JSON with schema_version `1.0` and
`languages: {normalized_language: {original_word_or_phrase: pronunciation}}`.
It validates every dictionary, rejects duplicate JSON keys and unknown schema
fields, and selects the exact resolved synthesis language. Empty dictionaries
are allowed; absent requested languages are errors. Keys and values must be
nonempty strings, and keys cannot have surrounding whitespace. Paths resolve
against cwd. CLI `--pronunciation-map` belongs to defaults.synthesize and run
inherits it via RUN_DEFAULT_SOURCES. Standalone synthesize requires an explicit
--pronunciation-map flag to apply a map; its configured map default is retained
for pipeline inheritance. validate-config validates configured maps under both
defaults.synthesize and defaults.prepare-speech; pipeline preflight validates
the selected map before media/dependency setup, even with validate-config skipped.

prepare-speech (or standalone synthesis with an explicit map) applies documentary entries before adapter normalization,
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

Canonical artifacts are UTF-8 JSON, schema version `1.0`; SRT is a review/export
format. Timestamps are seconds from the start of the decoded audio stream.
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
target match, default to <stem>.translated.<target>.json to avoid input collision.

`checkpoints.py` stores compact append-only JSONL, with no indentation or separator
spaces. It buffers completed records and flushes/fsyncs about every 60 seconds
using a monotonic wall clock. Check the interval when results arrive; a long
inference call can delay a flush. Completion and graceful exceptions force a
flush. Torn final lines are truncated on recovery; corrupt complete records fail.
Keep journals until both final JSON/SRT files have been published.

### Transcription recovery

Automatic source detection resolves default final filenames to the detected code
(e.g. `.de.json`/`.de.srt`) when metadata arrives; explicit output names remain
unchanged. Keep the `.auto.partial.jsonl` journal name stable across restarts.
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
`min(2.0, current_speed * (1 + overlap_seconds / current_clip_duration))`.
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
The final overlap summary is calculated from selected clip durations. Residual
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
Pipeline mux also reads metadata when no track override was explicitly supplied,
so skipped stages can reuse narration from a nonzero original track. Separate
music/narration tracks are preserved as alternatives, not mixed for simultaneous
playback. Copied audio codecs, as well as video, must be MP4-compatible.

Use MP4 faststart. Reject incompatible codecs rather than silently re-encoding.
Keep unequal stream durations; do not trim to shortest or generate freeze frames.
Container duration follows the longest stream, with player-dependent behavior
after the picture ends. Stage output and atomically publish after successful mux.

## Maintenance and validation

When changing CLI arguments, update the relevant user table, defaults, and example
in README.md. Keep internals here rather than adding them to ordinary usage flows.
Keep AGENTS.md consistent with accepted project decisions.

Validation status changes over time. Record dated, scoped verification results in
the change or release notes rather than treating this guide as a permanent test
log. Runtime readiness checks do not establish inference correctness or model
quality; report those limits with the relevant verification.

Follow the repository convention: do not add or run tests unless requested. Do
not download weights or perform lengthy inference merely to check documentation.
