# Video/audio translator

Create a translated version of a local video or audio file using local models:  
**transcribe → translate → synthesize speech → assemble video**.

Run the whole pipeline or review and rerun each step separately. The replacement
audio contains narration only; music and ambience mixed into the replaced track
are not recreated. Other original audio tracks are preserved in the final video.
For architecture and contributor information, see [README_dev.md](README_dev.md).

## Current default models

| Purpose | Current default |
| --- | --- |
| Transcription | Whisper large-v3 through the `faster-whisper` backend |
| Speaker detection (optional) | NVIDIA Nemotron-3-Diarization |
| Text language detection (optional) | Lingua, used with `--multilingual-source` to label transcript segments |
| Translation | Marian OPUS-MT models selected by language pair |
| Text-to-speech (TTS) | Kokoro-82M through `kokoro-onnx`; default English voice: Liam (`am_liam`). [Available voices](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md) · [Listen to voices online](https://huggingface.co/spaces/hexgrad/Kokoro-TTS) |

Russian uses OPUS-MT English→Russian translation and the optional Silero
`v5_6_ru` speech model (`--synth-model silero-ru`, default voice `aidar`).
Piper provides alternative Russian speech (`piper-ru`, Dmitri) and Ukrainian
speech (`piper-uk`, Mykyta; also Lada and Tetiana). English→Ukrainian uses OPUS-MT.

The instructions below use general terms such as “transcription model” and
“TTS engine”. Exact identifiers and paths are shown where needed to run commands.
Available models, languages, and settings depend on the installed backend.

## Installation

Use Python **3.11–3.13** and run these commands from the repository root.
The project requires Python >=3.11; the current TTS engine dependency supports up to 3.13.

**Windows PowerShell:**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\Activate.ps1
```

**Linux/macOS:**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
source .venv/bin/activate
```

Examples below use `python` from the activated environment. Without activation,
replace it with `.\.venv\Scripts\python.exe` on Windows or `.venv/bin/python`
on Linux/macOS. Quote paths containing spaces. Relative paths use the current
working directory. Place inputs in `media/` or provide any other local path.

Missing models and operation-specific dependencies are offered for installation
in interactive terminals. Add **`--auto-install`** to authorize both dependency
installation and model downloads without questions. Downloads can be large.
After setup, inference runs locally. No separate FFmpeg executable is needed.

**Hardware:** transcription and synthesis default to NVIDIA CUDA; translation
defaults to CPU. Without a compatible NVIDIA GPU, including on macOS, select CPU
explicitly. There is no silent switch to CPU. Automatic setup does not install
NVIDIA drivers.

## Command reference

Individual commands have argument tables and examples. The run section references
those tables and explains pipeline-specific differences.
Tables show the shipped defaults. Every command accepts `--config PATH` to select
an application configuration; otherwise it uses
[`src/video_audio_translator/config.json`](src/video_audio_translator/config.json).
Its `defaults` section uses exact CLI names without `--`, grouped by command:
`"source-language"`, `"language-confidence-threshold"`, and so on. Explicit CLI
arguments override config defaults. Missing or invalid values fall back to the
hard-coded defaults shown here. “Required” means no usable configured default is
present; “None” means no override or feature is selected.

For example, edit these entries in the supplied config to choose your usual
language and confidence settings (keep the rest of the file):

```json
"defaults": {
  "transcribe": {
    "source-language": "auto",
    "language-confidence-threshold": 0.85
  },
  "translate": {"target-language": "en"}
}
```

`run` inherits defaults from the individual commands, including the target language
from `translate`. Its own defaults block contains only pipeline-specific arguments,
such as `skip` and stage-specific output overrides. You can configure previously
required values, including target language
and input paths. A missing, null, or invalid target-language default still requires
`--target-language`. Use JSON booleans for switches and arrays for repeatable flags.
The configuration selector itself must be supplied as `--config PATH` when using
another file; it is not recursively read from `defaults`.

For every command that writes output, `--overwrite` accepts these states:

- Omitted (config default `null`): if output exists, ask `Replace these files? [y,N]`
  in an interactive terminal. `N`, Enter, or end of input cancels the whole operation
  or pipeline. Noninteractive runs fail with guidance without reading stdin.
- `--overwrite` or `--overwrite true`: replace existing outputs without asking.
- `--overwrite false`: abort when an output already exists, without asking.

`run` checks known output paths before inference; paths that depend on automatic
language detection are checked when resolved. Confirmation applies to the listed
operation outputs. Earlier completed stages are kept if a later prompt is declined.
Original media/model input protection still applies even when replacement is allowed.

Model repositories, revisions, directories, and download file lists are also
configurable. For example, transcription files are listed under
`backends.transcribe.faster-whisper.model.files`; translation files are under
`backends.translate.marian.model.files`. Synthesis model files are under
`synthesize.models.<model>.files`. Downloading and local model validation use
these lists; Markdown documentation files are optional for inference.
Each file is an object with `name` (the local relative filename) and `url`:

```json
"files": [
  {
    "name": "model.bin",
    "url": "https://huggingface.co/Systran/faster-whisper-large-v3/resolve/main/model.bin?download=true"
  }
]
```

Downloads use these URLs directly. Translation URL entries can contain
`{repository}`, `{revision}`, `{source}`, and `{target}` placeholders, resolved
after selecting the language pair. For literal URLs, changing repository/revision
metadata does not change the download location; edit the URLs themselves.

- [transcribe](#transcribe): media to timed JSON and subtitles.
- [validate-config](#validate-config): validate backends, model settings, language routing and command defaults.
- [review-transcript](#review-transcript): inspect suspicious recognition and removed passages.
- [sync-srt-to-json](#sync-srt-to-json): import manual subtitle corrections into JSON.
- [diarize](#diarize): add speaker numbers to an existing transcript.
- [translate](#translate): transcript JSON to another language.
- [synthesize](#synthesize): timed JSON to narration audio.
- [prepare-speech](#prepare-speech): add reviewable pronunciation text before synthesis.
- [mux](#mux): assemble original video with replacement audio.
- [run](#run): the whole pipeline.
- [list-audio-tracks](#list-audio-tracks): discover audio track numbers.
- [check-gpu](#check-gpu): check transcription CUDA readiness.

Global options are `--version` to print the version and `-h` / `--help` to list
commands. Every subcommand also accepts `-h` / `--help`. After activation, the
installed `video-audio-translator` command can replace
`python -m video_audio_translator` in all examples.

### transcribe


Read audio/video and save source-language JSON plus matching SRT subtitles.
Single-word subtitle cues are joined to the preceding cue when the gap is at most
0.2 seconds and the speaker/language match. The preceding cue's end time is
extended to include the word. Merges stay within 8 seconds and 126 characters;
longer pauses and speaker/language changes keep separate cues. This affects subtitle
display only; JSON segment text and timing are unchanged.
Hyphenated words are also kept together across cue or transcription-segment
boundaries. For example, a trailing `Pinch-` moves into the next cue as
`Pinch-Effekt`, preserving the hyphen without inserting a space. This requires
the same speaker/language and a gap no longer than 0.5 seconds. If the earlier
cue contains only the fragment, it is absorbed into the following cue, which
starts at the earlier cue's start time. Otherwise existing cue times are kept.
Forms such as `Ein- und Ausgang` remain separate.
You can review the SRT subtitles in a video player to check recognition accuracy
before translating.
If the selected audio track contains background music, it is passed to the
transcription model together with the speech, without separation.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Local video/audio. Required unless listing backend options. | None |
| `--output PATH` | Output base filename, `.json`, or `.srt` path; always writes both formats. | `<input-folder>/<input-stem>_generated/<input-stem>.<language>.json` |
| `--backend NAME` | Registered transcription adapter; available names come from the config. | Configured backend: `faster-whisper` |
| `--list-backends` | List registered transcription adapters without input, installation, or model loading. | Disabled |
| `--model-path DIR` | Local transcription model directory in the format required by the backend (currently CTranslate2). | `models/faster-whisper-large-v3` |
| `--config PATH` | Application defaults, registered backends, and model configuration. | Packaged `config.json` |
| `--source-language CODE`, `--language CODE` | Spoken language, such as `de`, or `auto` for detection. `--language` is a compatibility alias. Default filenames use the detected language code. | `auto` |
| `--multilingual-source` | Enable multilingual audio decoding and text-based language tags per transcript segment, with the overall source language as fallback. | Disabled |
| `--language-confidence-threshold FRACTION` | With multilingual input, switch a segment to another language only when its confidence is strictly above this value. Range `0`–`1`. | `0.85` |
| `--device DEVICE` | `cuda` or `cpu`. | `cuda` |
| `--compute-type TYPE` | Precision: `auto`, `int8`, `int8_float16`, `int8_float32`, `int8_bfloat16`, `int16`, `float16`, `float32`, or `bfloat16`; hardware support varies. | `auto`: INT8 on CPU, INT8/FP16 on CUDA |
| `--audio-stream N` | Zero-based audio track number, separate from container stream indexes. Discover tracks with `list-audio-tracks`. | `0` |
| `--vad` / `--no-vad` | Enable/disable speech detection to skip likely nonspeech regions. | Enabled |
| `--initial-prompt TEXT` | Source-language names, vocabulary, or terminology hints. | None |
| `--diarize` | Detect speakers and add integer speaker IDs starting at 0. | Disabled |
| `--diarization-model-path DIR` | Local speaker detection model directory (currently GGUF format); used only with `--diarize`. | `models/nemotron-3-diarization` |
| `--diarization-runtime-path PATH` | Existing `nemo-speech` executable; otherwise offer installation of the configured runtime. | Managed runtime under `models/runtimes` |
| `--diarization-device DEVICE` | Speaker detection device: `cuda` or `cpu`, independent of transcription. | `cuda` |
| `--resume` / `--no-resume` | Resume a matching partial transcript, or start recognition again. | Enabled |
| `--backend-option KEY=VALUE` | Repeatable recognition/model-loading setting. See [backend options](#backend-options). | Backend defaults |
| `--list-backend-options` | List backend settings, types, and defaults, then exit without loading weights. No input required. | Disabled |
| `--overwrite [true\|false]` | Replace existing final JSON/SRT outputs. Bare flag means `true`; explicit `false` refuses replacement. | Ask interactively if output exists; otherwise fail with guidance |
| `--give-transcription-details` | Include word timings, word probabilities, and recognition metrics in JSON. Segment timing, text, language and speaker information remain available without this flag. | Disabled |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--auto-install [true\|false]` | Bare flag or `true` permits missing dependencies and model/runtime downloads; `false` declines without asking. | Ask interactively; otherwise fail with guidance |
| `--pause-on-error MODE` | `auto` pauses after interactive errors; `never` disables pauses. Noninteractive commands never pause. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

**Example — transcribe using the default GPU:**

```sh
python -m video_audio_translator transcribe --input media/documentary.mp4 --auto-install
```

For German audio, writes `media/documentary_generated/documentary.de.json` and `.srt`.
The transcription model detects the language automatically by default and uses
its code in the filename. Use `--source-language de`, for example, to specify German
explicitly. Add `--device cpu` for CPU execution. Explicit `--output` names are
preserved, regardless of the detected language.
For interviews, add `--diarize`. An explicit `--device cpu` also selects CPU for
speaker detection unless `--diarization-device` overrides it.

**Mixed-language input:** add `--multilingual-source`. The overall source language
remains the fallback: specify it with `--source-language de`, for example, or let
the transcription model detect it initially with `auto`. A local text detector
then evaluates each transcript segment independently of the audio decoding window.
It switches to another language only when confidence is **greater than 0.85**.
An English proposal at `0.55` or exactly `0.85` therefore keeps German as fallback;
an English proposal at `0.92` uses English. Override the threshold with
`--language-confidence-threshold 0.9` to require more than 90%.

```sh
python -m video_audio_translator transcribe --input media/interview.mp4 --source-language de --multilingual-source --language-confidence-threshold 0.85 --auto-install
```

Each segment records its selected `language` plus `language_detection` details:
the proposed language, confidence, fallback decision, and review flag. You can
edit the segment's `language` before translation. Confidence scores are model
scores, not calibrated guarantees of correctness. Short phrases, borrowed words,
and switches inside a single segment can still be misclassified; one language
is selected per segment, and automatic within-segment language splitting is not
performed. Text detection cannot recover speech that was transcribed incorrectly.
The detector runs on CPU using models bundled with its optional package, installed
through the usual prompts or `--auto-install`; no separate model download is needed.

### validate-config

Check configuration without downloading files or loading inference dependencies.
Checks include backend registrations and dependency declarations, native parameter
mappings, typed option defaults/bounds, model file manifests/HTTPS URLs, declared
language capabilities, synthesis voice catalogs and speaker mappings, language
routing references, command defaults, diarization runtime settings and transcript
review thresholds. Duplicate JSON keys and nonfinite numbers are rejected.
Independent section errors are reported together.

```sh
python -m video_audio_translator validate-config
```

Use `--config PATH` to validate another configuration file. `run` performs this
check before its other stages by default; pass `--skip validate-config` to bypass it.
Pipeline language compatibility checks still apply when this stage is skipped.
Validation checks declarations; it does not check remote file availability,
download weights, probe GPUs or assess model quality.

### review-transcript

Print suspicious source transcript segments as numbered SRT-style entries with
timestamps, text, review reasons, and segment IDs. The command reads existing JSON
without modifying it or running a transcription model. It includes automatic
removals recorded by transcription and labels any newly identified removal
candidates as **suggested removal**; reviewing never applies those suggestions.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Source transcript JSON to inspect. | Required |
| `--output PATH` | Write the SRT-style review report to this file. | Console |
| `--config PATH` | Application configuration JSON, including review thresholds. | Packaged `config.json` |
| `--overwrite [true\|false]` | Allow replacing an existing report, or explicitly refuse replacement. | Ask interactively on conflicts; otherwise fail with guidance |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--pause-on-error MODE` | `auto` pauses on interactive errors; `never` disables pauses. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

**Example — inspect a transcript:**

```sh
python -m video_audio_translator review-transcript --input media/documentary_generated/documentary.de.json
```

Add `--output media/documentary_generated/documentary.de.review.srt` to save the same report.
Reports include explanatory text as subtitle text. If no issues are found, console
mode says so; file mode creates an empty report.

New transcriptions run these checks before saving JSON/SRT. They discard segments
whose entire duration is zero. Repeated passages are removed only when at least
8 consecutive words match earlier text, at least 80% have zero duration, and at
least 50% have word probabilities below 0.2. Every removed word must have a valid
probability; missing details prevent automatic repetition removal. The algorithm
also checks zero-duration runs within a longer match, so valid surrounding text
can remain. Removed text, original timestamps, evidence and reference segment IDs
are retained in the JSON's `transcript_review.removed_passages` audit list.

Other suspicious segments retain their text and receive `review` annotations.
Checks compare the same speaker/language and look back **20 seconds**, measured
from the current segment's start to an earlier segment's end. The maximum allowed
window is **30 seconds**. Similarity alone flags text; it never authorizes deletion.
The rules are heuristics: repeated speech may be intentional, and flags need review.
Stored review annotations remain available even when full transcription details
are omitted. Existing JSON without those details can still be checked for text
repetition, but cannot supply missing word-timing/probability evidence.

Configure these settings in the top-level `transcript-review` block in `config.json`:

| Setting | Description | Default |
| --- | --- | --- |
| `lookback-seconds` | Maximum gap to an earlier segment; greater than 0 and at most 30. | `20.0` |
| `minimum-matching-words` | Minimum consecutive matching words for removal or strong exact-match flags. | `8` |
| `zero-duration-word-fraction` | Fraction of zero-duration words that triggers a flag. | `0.5` |
| `minimum-zero-duration-words` | Minimum number of zero-duration words before flagging. | `3` |
| `repetition-word-coverage` | Fraction of current normalized words covered by a consecutive earlier match before flagging. | `0.6` |
| `repetition-similarity` | Word-sequence similarity threshold for flagging altered repetitions. | `0.85` |
| `removal-zero-duration-word-fraction` | Required zero-duration word fraction for removal. | `0.8` |
| `low-word-probability` | Probabilities strictly below this count as low. | `0.2` |
| `removal-low-probability-word-fraction` | Required low-probability word fraction for removal. | `0.5` |
| `auto-remove-repetitions` | Apply qualifying repetition removals to new transcriptions; false keeps them for review. Zero-duration segments are still discarded. | `true` |

Missing or invalid settings use the shipped hard-coded defaults. Review command
argument defaults remain under `defaults.review-transcript` as with other commands.

### sync-srt-to-json

Edit the generated SRT in a text editor or subtitle editor, then import the changes
into the JSON used by translation and synthesis. Cue numbers may change; matching
uses text (ignoring line wrapping and styling) plus millisecond timestamps.
Unchanged cues anchor the surrounding edits, including inserted/deleted cues.
Each replacement cue becomes one segment with its SRT start, end, and text.
Untouched complete JSON segments retain their metadata. If only part of a segment
changes, its remaining cues become separate segments without word-level details.

New/replaced segments inherit language and speaker from the preceding retained
segment. At the beginning, they use the first affected original segment, or the
document language and speaker `0` when the original is empty. Review these assignments
around language/speaker changes. Recognition scores and word timings cannot remain
valid after edits and are discarded for affected segments. This does not rerun
transcription, language detection, diarization, translation, or synthesis.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Edited UTF-8 SRT file. Keep cues in chronological order. | Required |
| `--transcript PATH` | Original transcript JSON to update. | Same path as SRT with `.json` suffix |
| `--output PATH` | JSON destination; `.json` is appended when missing. | Update the transcript JSON in place |
| `--overwrite [true\|false]` | Allow replacing an existing JSON, including the original when selected explicitly. Bare flag means `true`; explicit `false` refuses replacement. | Ask interactively if output exists; otherwise fail with guidance |
| `--config PATH` | Application configuration JSON. | Packaged `config.json` |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--pause-on-error MODE` | `auto` pauses on interactive errors; `never` disables pauses. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

**Example — import corrections:**

```sh
python -m video_audio_translator sync-srt-to-json --input media/documentary_generated/documentary.de.srt
```

Updates `media/documentary_generated/documentary.de.json` and normalizes the given SRT
in place: cue numbers run consecutively from 1, timestamps use comma-separated
three-digit milliseconds, and blocks have blank separators. Subtitle text, line
breaks, and styling are preserved. This SRT normalization requires no overwrite
confirmation; `--overwrite` controls the JSON output only. Existing JSON requires
interactive confirmation unless `--overwrite` is given; `--overwrite false` refuses
replacement. Noninteractive runs require explicit authorization. Use `--output`
to save to a different JSON path. Translate the updated JSON next,
or select it using `run --skip transcribe --transcription-output PATH`.
An empty SRT removes all segments from the corrected output.
Missing, repeated, or nonconsecutive cue numbers are accepted and renumbered.
Empty cues and leftover index lines after deleting or
merging subtitles are skipped with a notice. Missing blank separators and missing
cue indices are accepted when timing lines identify the boundaries. Invalid
timestamps or unrecognizable blocks still stop processing; errors show the file,
line numbers, and exact block that needs correction. The input SRT stays unchanged.

Transcription omits word timings/probabilities and recognition scores from final
JSON by default. Small `subtitle_cues` records preserve subtitle splitting for
later synchronization. Add `--give-transcription-details` to `transcribe` or `run`
to retain full details. Word timings are still used internally for subtitles and
speaker assignment during transcription. Standalone `diarize` can assign speakers
without them, but splitting an existing segment at speaker changes needs retained
word timings. Translation and synthesis do not require recognition scores.

### diarize

Add speaker numbers to a completed source transcript using its original media.
This avoids repeating completed recognition. Alternatively, enable `--diarize`
on `transcribe` or `run` from the start.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Completed source transcription JSON. | Required |
| `--output PATH` | Output base, JSON, or SRT path; writes both formats. | `<input-folder>/<input-stem>.diarized.json` |
| `--media PATH` | Override original media location, e.g. after moving it. | `source.path` from JSON |
| `--audio-stream N` | Override original zero-based audio track. | `source.audio_stream` from JSON, otherwise `0` |
| `--config PATH` | Application configuration JSON. | Packaged `config.json` |
| `--diarization-model-path DIR` | Local speaker detection model directory (currently GGUF format). | `models/nemotron-3-diarization` |
| `--diarization-runtime-path PATH` | Existing `nemo-speech` executable. | Managed runtime under `models/runtimes` |
| `--diarization-device DEVICE` | Speaker detection device: `cuda` or `cpu`. | `cuda` |
| `--device DEVICE` | Select `cpu` or `cuda` for this command; an explicit `--diarization-device` takes precedence. | Use the speaker detection default |
| `--overwrite [true\|false]` | Replace final JSON/SRT outputs; original input remains protected. Bare flag means `true`; explicit `false` refuses replacement. | Ask interactively if output exists; otherwise fail with guidance |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--auto-install [true\|false]` | Authorize missing dependencies, model and native runtime downloads. Bare flag means `true`; `false` declines. | Ask interactively; otherwise fail with guidance |
| `--pause-on-error MODE` | `auto` pauses on interactive errors; `never` disables pauses. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

**Example — detect speakers in an existing German interview:**

```sh
python -m video_audio_translator diarize --input media/interview_generated/interview.de.json --auto-install
```

Writes `interview.de.diarized.json` and `.srt` beside the input. Translate the new
JSON to preserve its speaker IDs. IDs start at 0 and identify voices within this
recording, not named people. The model supports up to eight speakers. Ambiguous
assignments and overlapping speech are flagged; review interview output.
This integration has not yet been verified with real inference on the development
machine. Interrupted speaker detection reruns; it has no independent checkpoint.

### translate

Read a completed transcript **JSON**, not an SRT or video. Translation model
selection uses the source and target languages. Unavailable pairs produce an
error with guidance.
Select the output language with `--target-language`, or configure a default for
`translate`. Only the source language can be detected automatically.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Completed transcript JSON. Required unless listing backend options. | None |
| `--output PATH` | Output base, `.json`, or `.srt` path; writes both formats. | Beside input, replacing a trailing source-language suffix with the target language |
| `--backend NAME` | Registered translation adapter; available names come from the config. | Configured backend: `marian` |
| `--list-backends` | List registered translation adapters without input, installation, or model loading. | Disabled |
| `--model-path DIR` | Local translation model for one source/target pair. For multiple pairs use per-pair directories in `--config`. | `models/opus-mt-<source>-<target>`, subject to config overrides |
| `--config PATH` | Application configuration JSON. | Packaged `config.json` |
| `--source-language CODE` | Optional assertion of the source language; must match the JSON. | Read from input JSON |
| `--target-language CODE` | Requested output language. Required unless configured in defaults or listing backend options/backends. No automatic target detection. | None |
| `--device DEVICE` | `cpu` or `cuda`. Required GPU dependencies are checked during setup. | `cpu` |
| `--batch-size N` | Number of grouped text units per batch; lower it if memory is limited. | `4` |
| `--resume` / `--no-resume` | Reuse completed batches from a matching checkpoint, or start again. | Enabled |
| `--backend-option KEY=VALUE` | Repeatable translation setting, such as `num_beams=5`. | Backend defaults |
| `--list-backend-options` | List settings, types, and defaults without loading weights. No input required. | Disabled |
| `--overwrite [true\|false]` | Replace existing final JSON/SRT outputs. Bare flag means `true`; explicit `false` refuses replacement. | Ask interactively if output exists; otherwise fail with guidance |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--auto-install [true\|false]` | Authorize missing dependencies and model downloads. Bare flag means `true`; `false` declines. | Ask interactively; otherwise fail with guidance |
| `--pause-on-error MODE` | `auto` pauses on interactive errors; `never` disables pauses. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

**Example — translate the German transcript into English on CPU:**

```sh
python -m video_audio_translator translate --input media/documentary_generated/documentary.de.json --target-language en --auto-install
```

Writes `media/documentary_generated/documentary.en.json` and `.srt`. The detected source
language is read from the JSON. Review names, technical terms, and meaning;
the default translation model is a compact baseline.

For a language-tagged transcript, translation automatically groups work by the
selected segment language. It loads each required source/target model once per
run, processes all its segments, and releases it before loading the next.
Before translation, hyphenated words split across adjacent segments are joined:
`Pinch-` followed by `Effekt` becomes `Pinch-Effekt`, without an extra space.
This also works with existing transcripts. It requires the same speaker/language
and a gap no longer than 0.5 seconds. Forms such as `Ein- und Ausgang` keep their
space. The combined word stays together when splitting input for the model's token
limit; original transcript text and source segment IDs remain available.

Grouping never crosses language or speaker boundaries, and the final output is
restored to its original order. Segments already in the requested language are
copied unchanged without loading a translation model. Each translated segment
records its source language; the original transcript and detection details remain
in `original_transcription`. The output language must still be selected by the
user, either as a CLI argument or a config default.

Model downloads follow the normal prompts/`--auto-install` behavior for every
required pair. Unsupported pairs fail with guidance rather than using another
language. If the overall source language equals the target, multilingual output
uses `<stem>.translated.<target>.json` to protect the input.

### prepare-speech

Update the existing JSON in place with a `synthesis_text` field on every segment,
using a manually reviewed documentary map. Original `text`, timings, speaker IDs
and metadata are retained. SRT files are untouched. Standalone preparation asks
before replacing the JSON; use `--overwrite true` for scripts. Within `run`,
this update is automatic, independent of `--overwrite`. Preparation
needs no inference libraries, model weights, downloads or audio generation.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Timed transcript or translation JSON. | Required |
| `--pronunciation-map PATH` | Dictionary selected by the input JSON's resolved narration language. | Required unless configured |
| `--synth-model NAME` | Select the model pronunciation profile used for precedence. | Selected by language |
| `--backend-option KEY=VALUE` | Backend settings; pronunciation overrides take precedence over map/profile entries. Repeatable. | No overrides |
| `--voice IDS` / `--speaker-voice NUMBER=VOICE` | Validate voice choices for the selected model; no voices are loaded. | Model voice defaults / no speaker overrides |
| `--config PATH` | Application configuration. Command defaults live under `defaults.prepare-speech`. | Packaged config |
| `--overwrite [true\|false]` | Confirm replacement of the input JSON: true allows it; false refuses. | Ask interactively; fail in scripts |
| `--verbose` | Enable detailed error logging. | False |
| `--pause-on-error auto\|never` | Interactive error pause behavior. | `auto` |

```powershell
python -m video_audio_translator prepare-speech --input media/documentary_generated/documentary.uk.json --pronunciation-map media/documentary_generated/pronunciations.json
python -m video_audio_translator synthesize --input media/documentary_generated/documentary.uk.json --device cpu
```

Review or edit the saved `synthesis_text` before synthesis. Regenerating preparation
always starts from original `text`, so map values are never recursively replaced.
Number expansion and engine character normalization still happen during synthesis.

### synthesize

Read timed JSON and generate AAC narration in M4A, a JSON timing report, and
reusable FLAC clips in a separate `.clips/` directory.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Completed transcript or translation JSON. Required unless listing backend options. | None |
| `--output PATH` | M4A, JSON report, or base path. Legacy `.wav` suffixes are normalized to `.m4a`. | `<input-folder>/<input-stem>.<model>.<voice>.m4a`; previews add `.preview` |
| `--synth-model NAME` | Configured synthesis model: `kokoro`, `silero-ru`, `piper-ru`, or `piper-uk`. Independent of the voice. | Language routing: `ru` → `silero-ru`, `uk` → `piper-uk`; otherwise `kokoro` |
| `--list-backends` | List registered synthesis adapters without input, installation, or model loading. | Disabled |
| `--voice VOICES` | One voice ID/alias or comma-separated pool, e.g. `liam,michael`. Speaker N uses pool index N modulo pool length. | Language-specific ranked `default_voice_ids` array; English: `am_liam,am_michael` |
| `--speaker-voice NUMBER=VOICE` | Override one speaker's voice. Repeat for multiple speakers. | No overrides |
| `--pronunciation-map PATH` | Explicitly apply a documentary map during this synthesis call, rebuilding from original text. Relative paths resolve against cwd. | None; configured map default is used by `run` for preparation |
| `--model-path DIR` | Local files for the selected synthesis model. | Selected model's directory in config; `models/kokoro-82m` for the default model |
| `--config PATH` | Application configuration JSON. | Packaged `config.json` |
| `--device DEVICE` | `cuda` or `cpu`. Required GPU dependencies are checked during setup. | `cuda` |
| `--speed NUMBER` | Speaking rate multiplier, `0.5`–`2.0`. `1.2` is faster; `0.8` is slower. Use numbers, not percentage strings. | `1.0` (100%) |
| `--auto-speedup [true\|false]` | Regenerate overrunning passages at a higher speed before assembling aligned audio. Bare flag means `true`. Requires aligned timing. | `false` |
| `--retry-speedup [true\|false]` | Allow up to three speed adjustments per passage instead of one. Requires `--auto-speedup`; bare flag means `true`. | `false` |
| `--audio-bitrate RATE` | AAC bitrate. `125`, `125k`, `125K`, and `125000` mean 125 kb/s. Bare integers <=1000 mean kb/s; larger ones mean bits/s. | Source audio bitrate from JSON; otherwise 125 kb/s |
| `--timing MODE` | `aligned` inserts source pauses and shifts overlapping passages later; `sequential` ignores source positions. Speech is never cut to fit. | `aligned` |
| `--max-segments N` | Preview only the first N input segments. | All segments |
| `--max-drift SECONDS` | Warn when narration drifts beyond this distance from source timing. | `3.0` |
| `--overlap-threshold FRACTION` | Warn after aligned synthesis if the share of generated speech overrunning the next passage's source start exceeds this value. Range `0`–`1`; `0.05` means 5%. | `0.05` |
| `--resume` / `--no-resume` | Reuse valid matching clips, or regenerate them. Final audio is assembled again. | Enabled |
| `--backend-option KEY=VALUE` | Repeatable synthesis setting, such as `sentence_pause=0.3`. | Backend defaults |
| `--list-backend-options` | List settings, types, and defaults without loading weights. No input required. | Disabled |
| `--overwrite [true\|false]` | Replace final audio/report; matching clips can still be reused. Bare flag means `true`; explicit `false` refuses replacement. | Ask interactively if output exists; otherwise fail with guidance |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--auto-install [true\|false]` | Authorize missing dependencies and model downloads. Bare flag means `true`; `false` declines. | Ask interactively; otherwise fail with guidance |
| `--pause-on-error MODE` | `auto` pauses on interactive errors; `never` disables pauses. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

**Example — synthesize English narration with Liam:**

```sh
python -m video_audio_translator synthesize --input media/documentary_generated/documentary.en.json --voice liam --speed 1.0 --auto-install
```

Writes `documentary.en.kokoro.am_liam.m4a` and its report beside the input.
Add `--max-segments 5` for a preview. For detected speakers use
`--voice liam,michael`, optionally with `--speaker-voice 2=am_adam`.
These are TTS voices, not imitations of the original speakers. Overlapping speakers
are spoken sequentially.

Without `--voice`, the language's `default_voice_ids` array in `config.json` supplies
the ordered pool. For example, `["am_liam", "am_michael"]` assigns speakers 0, 1,
2 and 3 to Liam, Michael, Liam and Michael. Each language's `voice_ids`
lists all its available voices and supplies the pool when `default_voice_ids` is
missing or empty. Add preferred voices to `default_voice_ids` to set their order.
Explicit `--voice` replaces the list, and `--speaker-voice`
overrides individual assignments. Default filenames include the pool joined by `+`.

The default TTS model supports `en`, `en-us`, `en-gb`, `es`, `fr`, `it`,
`pt-br`, and `hi`. Russian automatically selects `silero-ru`; Ukrainian selects
`piper-uk`. Override the choice with `--synth-model`, for example `piper-ru` for
alternative Russian speech. Voices must match the selected model and language.

Language routing is configured once for standalone synthesis and `run`:

```json
"synthesize": {
  "default_model": "kokoro",
  "default_models_by_language": {
    "ru": "silero-ru",
    "uk": "piper-uk"
  }
}
```

Keep the existing `models` catalog alongside these fields. An explicit CLI model
selection wins, followed by a configured `defaults.synthesize.synth-model`, then
the language-specific mapping, then `default_model`. Translation keeps one default
backend and selects its model from the source/target pair; no routing permutation
table is required. Startup output prints the selected models and languages.

**Example — translate an English transcript and synthesize Russian:**

```sh
python -m video_audio_translator translate --input media/documentary_generated/documentary.en.json --target-language ru --auto-install
python -m video_audio_translator synthesize --input media/documentary_generated/documentary.ru.json --auto-install
```

Translation writes ordinary Russian text. The speech model adds stress internally
and resolves homographs (words spelled alike but pronounced differently).
The settings `put_accent`, `put_yo`, `put_stress_homo`, and `put_yo_homo` are enabled
in config.json. For example, pass `--backend-option put_yo=false` to disable
automatic ё restoration. These settings affect speech and its cache, not the
translated JSON or subtitles. Names and technical vocabulary may still need
pronunciation review. Numeric speed changes preserve pitch through audio processing.

The Russian speech model is [CC BY-NC 4.0](https://github.com/snakers4/silero-models/blob/master/LICENSE).
The alternative speech engine is [GPL-3.0](https://github.com/OHF-Voice/piper1-gpl/blob/main/COPYING),
with separate voice terms in each upstream model card (also downloaded alongside
its voice files). Use `--synth-model piper-ru --voice dmitri` to select it.

For Ukrainian, translate with `--target-language uk`, then synthesize with
`--synth-model piper-uk --voice mykyta`. That voice pack also contains `lada`
and `tetiana`, usable as a speaker pool. Its native frontend accepts text directly;
it does not provide the Russian model's automatic stress/homograph handling.
This character-based voice needs speech-specific text preparation. The adapter
lowercases Ukrainian, normalizes punctuation and spells out numbers and percentages
using `num2words`, included in normal Piper setup through `--auto-install`.
Foreign Latin tokens default to English letter names spoken in Ukrainian. For
natural name pronunciation, add entries to the model's
`text_normalization.pronunciation_overrides` in config.json, or override them per run:

```powershell
--backend-option 'pronunciation_overrides={"Hubble":"Габбл"}'
```

In `run`, use `--synthesis-backend-option` instead. The model's
`text_normalization` section also configures character replacements and Latin
letter names. All passages are checked against the local voice's character map
before model loading; unsupported content fails rather than being silently dropped.
Input JSON/SRT stays unchanged. The timing report retains original `text` and the
prepared `synthesis_text`. This preparation does not add Ukrainian stress prediction
or infer grammatical number forms from sentence context. Review names and dates.
Pronunciation and stress need listening review. Speech dependencies and weights
are installed/downloaded only for the selected model, with the usual consent.

For documentary-specific names, keep a manually reviewed UTF-8 map beside the
transcripts, for example `media/documentary_generated/pronunciations.json`:

```json
{
  "schema_version": "1.0",
  "languages": {
    "uk": {"Hubble": "Габбл", "Pinch": "пінч"},
    "ru": {"Hubble": "Хаббл", "Pinch": "пинч"}
  }
}
```

```powershell
python -m video_audio_translator synthesize --input media/documentary_generated/documentary.uk.json --pronunciation-map media/documentary_generated/pronunciations.json --device cpu
```

`run` accepts the same `--pronunciation-map PATH` and inherits its default from
`defaults.synthesize.pronunciation-map`. It inserts `prepare-speech` after translation,
adding `synthesis_text` directly to the translated JSON without an overwrite prompt,
then passes that same JSON to synthesis without passing the map.
With `--skip prepare-speech`, synthesis requires saved `synthesis_text` in that JSON;
the map file is unnecessary for that skipped stage. Without a map, preparation
is omitted. Standalone `synthesize` applies a map only when its command explicitly
includes `--pronunciation-map`; otherwise saved segment `synthesis_text` takes
precedence over `text`. The resolved synthesis language must have
an exact dictionary in the map; missing files, invalid maps and missing languages
fail before inference. `validate-config` checks configured map paths too.
All synthesis backends can use the map. Whole words and phrases match
case-sensitively, preferring the longest match at each position. Replacements run
once before engine normalization and Latin spelling; replacement values are not
matched again. Backend-option `pronunciation_overrides` entries override documentary
entries, which override model-profile entries for the same name (including case
variants). Existing backend/profile entries remain case-insensitive.
Original `text` and SRT stay unchanged; timing reports retain original `text` and prepared
`synthesis_text`. Changing the selected language dictionary invalidates matching
clip identities through the existing cache. Other language dictionaries do not.
Choose pronunciations using the original language and documentary context; this
does not automatically transliterate names or generate entries. Future model
proposals must be reviewed manually before adding them to this accepted map.

Saved `synthesis_text` is authoritative for pronunciations. Engine normalization
still runs, but profile/backend pronunciation replacements are not applied again.
To change pronunciation overrides, rerun preparation from the original translation,
or explicitly supply a map to standalone synthesis to rebuild spoken text.

**Example — English video to Russian narration and video:**

```sh
python -m video_audio_translator run --input media/english.mp4 --source-language en --target-language ru --synthesis-backend-option put_accent=true --auto-install
```

Use `--list-backend-options --synth-model silero-ru` (or `piper-ru`/`piper-uk`)
on `synthesize` to list the selected adapter's configured settings without loading
a model. Pipeline options use the existing `--synthesis-backend-option` and
`--translation-backend-option` names.

With the default TTS model, you can omit voice prefixes for every supported
language: `adam` resolves to `am_adam` in English, `siwis` to `ff_siwis` in French,
and `alex` to `em_alex` in Spanish or `pm_alex` in Brazilian Portuguese.
This works for both `--voice` pools and `--speaker-voice` overrides. Full IDs
remain supported; other synthesis models use their own configured voice names.
The configured names follow the [model's voice catalog](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md).

After aligned synthesis, an overlap summary warns if more than 5% of generated
speech would run past following passages' intended starts. Change this threshold
with `--overlap-threshold 0.1`, for example, to warn above 10%. The warning reports
the total overlap seconds and affected passage boundaries, and suggests
`--speed A`, calculated as **current speed × (1 + overlap fraction)**. For example,
speed `1.0` with 10% overlap suggests `--speed 1.1`.

This is an estimate, not a guarantee that every passage will fit. The saved track
already shifts passages later to prevent simultaneous speech. The calculation
uses each passage's generated duration at its source start, without counting
accumulated drift again. It excludes inserted silence, includes cached clips,
and measures grouped synthesis passages rather than individual input segments.
The JSON report includes these diagnostics even in sequential mode, where no
source-timing warning is issued. Previews cover only their generated passages.
If the estimate exceeds the supported speed maximum of `2.0`, the warning reports
that limit instead of suggesting an unsupported command.

To automatically shorten overrunning passages, enable `--auto-speedup` (or
`--auto-speedup true`) on `synthesize` or `run`:

```sh
python -m video_audio_translator synthesize --input media/documentary_generated/documentary.en.json --auto-speedup --auto-install
```

Each passage first uses your requested `--speed`. If it would overrun the next
passage when placed at its own intended source start, it is regenerated **once** at
**requested speed × (1 + own overlap seconds / original clip duration seconds)**,
capped at `2.0`. Delay inherited from previous passages is excluded: a passage
that fits its own window is not accelerated merely because it starts late.
If the adjustment does not shorten the audio, the shorter version is retained.
Small remaining overlaps do not trigger another adjustment by default.

For repeated attempts, add `--retry-speedup` (or `--retry-speedup true`) alongside
`--auto-speedup`. This allows up to three adjustments per passage, using its
current selected speed and remaining own overlap for subsequent attempts.

Only affected passages speed up. The last passage has no following start to fit.
The option requires aligned timing and is independent of `--overlap-threshold`:
that threshold controls warnings, not which passages are retried. Any remaining
overlap is reported, and later speech shifts rather than being truncated.
Adjusted clips are cached by their actual speed, so retries can reuse them after
interruption. The JSON report records selected speeds, adjustment details, own
overlap, and delay/overlap inherited from earlier passages separately.
Use `--auto-speedup false` or omit the flag to keep the supplied speed throughout.
Existing final outputs prompt before replacement in an interactive terminal. Use
`--overwrite true` to allow replacement or `--overwrite false` to abort on conflicts.

### mux

“Mux” is short for **multiplexing**: combining audio and video streams in one
media container. This command copies original
video streams and replaces only the selected original audio track with the supplied
AAC narration. Other original audio tracks are copied unchanged, in their original
order, with their metadata and default-track flags preserved.
It does not re-encode the picture or embed subtitles.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Original video. | Required |
| `--audio PATH` | Replacement AAC audio in M4A, normally produced by `synthesize`. | Required |
| `--output PATH` | Final MP4 path. | `<audio-folder>/<original-video-stem>.<language>.mp4` |
| `--language CODE` | Narration language, used for the audio track tag and default filename. | `en` |
| `--config PATH` | Application configuration JSON. | Packaged `config.json` |
| `--audio-stream N` | Original zero-based audio track to replace and use for timing alignment. Overrides the recorded selection. | `source.audio_stream` from the narration's adjacent JSON report; otherwise `0` |
| `--overwrite [true\|false]` | Replace existing output; original video/audio inputs remain protected. Bare flag means `true`; explicit `false` refuses replacement. | Ask interactively if output exists; otherwise fail with guidance |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--auto-install [true\|false]` | Authorize missing media dependencies. Bare flag means `true`; `false` declines. | Ask interactively; otherwise fail with guidance |
| `--pause-on-error MODE` | `auto` pauses on interactive errors; `never` disables pauses. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

**Example — assemble English video from existing narration:**

```sh
python -m video_audio_translator mux --input media/documentary.mp4 --audio media/documentary_generated/documentary.en.kokoro.am_liam.m4a --language en --auto-install
```

Writes `media/documentary_generated/documentary.en.mp4`. The video codec must be compatible
with MP4, as must retained audio codecs. Existing subtitle/data tracks are omitted. Unequal audio/video durations
are preserved: speech is not trimmed and the picture is not extended. If narration
outlasts the picture, playback after the last frame depends on the player.

The track chosen during transcription is stored as `source.audio_stream` in JSON
and carried through translation into the synthesis report beside the M4A.
`mux` reads that report automatically. If no selection is recorded, it uses track
0. Use `--audio-stream N` to override it, including when media files have moved
and their paths no longer match the report.

For example, if track 0 contains music and track 1 contains narration, transcribe
track 1 and mux will replace track 1 while retaining track 0. These remain
**separate audio tracks**: most video players play one at a time. Hearing music
and narration together requires mixing them into one track; mux does not mix.

### run

Run [transcribe](#transcribe), optional [diarize](#diarize),
[translate](#translate), [synthesize](#synthesize), and [mux](#mux) together.
See those sections for the stage settings and defaults. Outputs are saved between
steps so you can review or reuse them.

The following differences apply when combining the stages:

- **Input and languages:** `--input PATH` is the original media and is required.
  `--source-language CODE` (alias `--language`) selects its spoken language,
  defaulting to `auto` for language detection. As with standalone translation,
  `--target-language CODE` is required unless `defaults.translate.target-language` supplies
  a valid value. It also supplies the final audio language tag.
- **Mixed-language input:** `--multilingual-source` enables transcription language
  tagging; `--language-confidence-threshold` defaults to `0.85`, with the same
  strict comparison and fallback rules as [transcribe](#transcribe). Translation
  follows the saved segment tags automatically. With `--skip transcribe`, an
  enabled `--multilingual-source` requires an already language-tagged transcript.
- **Output paths:** `--transcription-output PATH` selects the source JSON/SRT;
  `--output PATH` selects translated JSON/SRT; `--speech-output PATH` selects the
  narration M4A/base; `--video-output PATH` selects the final MP4. Defaults follow
  the individual commands. The MP4 defaults to
  `<narration-folder>/<original-video-stem>.<target>.mp4`. An explicit video output
  requires video input, enabled mux, and no synthesis preview.
- **Model paths:** use `--transcription-model-path DIR`,
  `--translation-model-path DIR`, and `--synthesis-model-path DIR` instead of
  `--model-path`. `--config PATH` applies across stages. Diarization retains
  its `--diarization-model-path` and `--diarization-runtime-path` names.
- **Backends:** use `--transcription-backend NAME` and `--translation-backend NAME`
  instead of standalone `--backend`. Omitted values use the configured backend.
  The selected `--synth-model` declares its registered synthesis backend.
  When omitted, synthesis uses the target language's configured default model.
  Before media/dependency setup, `run` checks the declared language capabilities
  of every enabled model stage, including all tags in a reused source transcript.
  Unsupported combinations fail immediately. With source `auto`, source-specific
  checks are deferred until transcription supplies its language; newly detected
  multilingual pairs are also checked before translation model setup. Completed
  transcription is preserved if a newly discovered pair is unsupported.
- **Devices:** `--device cpu|cuda` selects a device for all inference stages.
  Explicit `--transcription-device`, `--translation-device`, `--synthesis-device`,
  and `--diarization-device` override it for their respective stages, regardless
  of argument order. Without a global selection, stage defaults remain:
  transcription, synthesis and speaker detection `cuda`; translation `cpu`.
- **Synthesis timing:** use `--synthesis-timing aligned|sequential` instead of
  `--timing`; the default is `aligned`. Other synthesis controls, including
  `--voice`, `--speaker-voice`, `--synth-model`, `--pronunciation-map`, `--speed`, `--audio-bitrate`,
  `--max-segments`, `--max-drift`, `--overlap-threshold`, `--auto-speedup`, and `--retry-speedup`,
  retain their names and defaults.
  A `--max-segments` preview automatically skips video assembly.
- **Backend settings:** use repeatable `--transcription-backend-option KEY=VALUE`,
  `--translation-backend-option KEY=VALUE`, and
  `--synthesis-backend-option KEY=VALUE` instead of `--backend-option`. Backends
  use the registry entries selected above. To list available settings,
  use the individual command's `--list-backend-options`.
- **Speech preparation:** a pronunciation map enables `prepare-speech` between
  translation and synthesis. It updates the translated JSON in place automatically,
  without requiring `--overwrite`; other stages retain their overwrite protection.
  Synthesis receives this same JSON without a map. Preparation
  runs even when synthesis is skipped, so its output can be reviewed separately.
- **Skipping stages (`run` only):** repeat `--skip STAGE` with `validate-config`, `transcribe`, `translate`,
  `prepare-speech`, `synthesize`, or `mux`; preparation is omitted without a map.
  Other stages run by default. Unknown names are
  errors. Enabled later stages need completed artifacts from skipped stages;
  use the output-path options above to select them. Diarization is enabled with
  `--diarize` and runs within transcription, not as an independently skippable stage.
- **Shared controls:** `--resume` / `--no-resume` applies to transcription and
  translation checkpoints and synthesis clips (enabled by default).
  `--overwrite`, `--verbose`, `--auto-install`, and `--pause-on-error` apply across
  enabled stages, with the same defaults as the individual commands.
  `--audio-stream` selects the source track for both transcription and mux timing.
  Transcription's `--compute-type`, `--vad` / `--no-vad`, and `--initial-prompt`,
  plus translation's `--batch-size`, retain their names and defaults.

**Example — German video to English video with automatic setup:**

```sh
python -m video_audio_translator run --input "media/PlasmaVersum - Der Film.mp4" --target-language en --auto-install
```

On a machine without NVIDIA CUDA:

```sh
python -m video_audio_translator run --input media/documentary.mp4 --target-language en --device cpu --auto-install
```

This selects CPU for all enabled inference stages, including optional speaker detection.

To reuse a completed automatically detected transcript and stop after narration:

```sh
python -m video_audio_translator run --input media/documentary.mp4 --target-language en --skip transcribe --skip mux --auto-install
```

Skipping a step skips only that step. Use its output argument to select an
existing artifact at a custom path. With `--diarize --skip transcribe`, the
existing transcript must already contain speaker detection results.
Audio-only inputs automatically skip video assembly.
With automatic language detection and `--skip transcribe`, the pipeline finds
an existing source transcript matching the media and audio track. If several
match, select one with `--transcription-output`.

### list-audio-tracks

Find the audio track to transcribe. Numbers start at **0 among audio tracks**,
not among all container streams. Output includes available language, title,
codec, channels, and bitrate information.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Video/audio file to inspect. | Required |
| `--config PATH` | Application configuration JSON. | Packaged `config.json` |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--auto-install [true\|false]` | Authorize missing media dependencies. Bare flag means `true`; `false` declines. | Ask interactively; otherwise fail with guidance |
| `--pause-on-error MODE` | `auto` pauses on interactive errors; `never` disables pauses. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

**Example — inspect a video's audio tracks:**

```sh
python -m video_audio_translator list-audio-tracks --input media/documentary.mp4 --auto-install
```

Then use `--audio-stream 1` on `transcribe` or `run` to select the second track.

### check-gpu

Check CUDA device availability, supported transcription precision, and cuBLAS/cuDNN
loading without loading model weights. This checks the transcription runtime;
translation and synthesis check their own runtimes when requested. It does not
guarantee sufficient GPU memory for inference.

| Argument | Description | Default |
| --- | --- | --- |
| `--device-index N` | Zero-based NVIDIA CUDA device index to check. | `0` |
| `--config PATH` | Application configuration JSON. | Packaged `config.json` |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--auto-install [true\|false]` | Authorize missing recognition/GPU dependencies; never installs drivers. Bare flag means `true`; `false` declines. | Ask interactively; otherwise fail with guidance |
| `--pause-on-error MODE` | `auto` pauses on interactive errors; `never` disables pauses. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

**Example — check the first GPU with automatic setup:**

```sh
python -m video_audio_translator check-gpu --device-index 0 --auto-install
```

## Output files and subtitle review

For German audio in `media/documentary.mp4`, a default run targeting English creates:

```text
media/documentary_generated/
  documentary.de.json                         Source transcript
  documentary.de.srt                          Source subtitles
  documentary.en.json                         Translation
  documentary.en.srt                          Translated subtitles
  documentary.en.kokoro.am_liam.m4a            Narration
  documentary.en.kokoro.am_liam.json           Timing/encoding report
  documentary.en.kokoro.am_liam.clips/         Reusable FLAC clips
  documentary.en.mp4                          Video with replacement audio
```

Transcription creates `<input-stem>_generated/` beside the input media. Translation and synthesis write beside
their input. Explicit output paths override these defaults; parent directories
are created as needed. JSON/SRT paths accept either suffix (case insensitive) or
a base name: `--output interview.de` creates `interview.de.json` and `.srt`.

You can open the original video in a video player that supports SRT and load the
source `.srt` through its subtitle menu. Some video players automatically load
nearby matching subtitles, including for a dubbed MP4; subtitles are not stored
in the narration audio.
Timing is approximate; this pipeline does not provide lip sync or exact word
alignment across languages. Recognition and translation can contain errors.

## Interrupting and restarting

Press Ctrl+C to stop. Rerunning the same command resumes available work by default:

| Step | Saved work | Restart behavior |
| --- | --- | --- |
| Transcription | `<output-stem>.partial.jsonl`; automatic naming uses `<media-stem>.auto.partial.jsonl` | Keeps completed prefix and reprocesses about 30 seconds of overlap for context. Replaces the old tail to avoid duplicated text. |
| Translation | `<output-stem>.partial.jsonl` | Reuses completed batches; repeats the unfinished batch. |
| Multilingual translation | `<output-stem>.partial.<source-language>.jsonl` per translated language | Reuses completed batches for each model; restores original ordering after all languages complete. |
| Synthesis | `<output-stem>.clips/` | Reuses matching complete clips; rebuilds the final M4A. |
| Diarization / video assembly | No independent checkpoint | Repeat that operation. Completed earlier artifacts remain available. |

Transcription/translation write checkpoints about every **60 seconds of processing
time**, when results arrive. Completion and graceful interruption flush pending
eligible results. Forced termination may lose work since the last write. Partial
journals are internal recovery files; downstream steps require completed JSON.
Journals are removed after successful final JSON/SRT publication.

Inputs, models, and relevant settings must match the checkpoint. A mismatch is an
error; choose a new output or `--no-resume` to start again. Translation allows
switching between CPU and CUDA when resuming, retaining completed batches.
`--no-resume` does not permit replacing final files: replacement requires interactive confirmation or
`--overwrite true` separately.

In `run`, keep transcription enabled to resume a partial transcript. If
transcription completed and translation failed, add `--skip transcribe` to reuse
its existing JSON. Skip both completed text stages to resume synthesis. A skipped
stage requires its completed output, not a partial file.

## Backend options

Backends are registered under `backends.transcribe`, `backends.translate`, and
`backends.synthesize` in `config.json`. To see the available adapters:

```sh
python -m video_audio_translator transcribe --list-backends
python -m video_audio_translator translate --list-backends
python -m video_audio_translator synthesize --list-backends
```

Engine-specific parameter declarations and mappings also live in the config;
see the [developer guide](README_dev.md#backend-registration-and-parameter-mappings)
for adding an adapter or mapping the stable `speed` control to another engine's
parameter name. A different engine still needs an installed adapter implementing
the pipeline's transcription, translation, or synthesis contract.

For engine-specific settings, repeat `--backend-option KEY=VALUE`. Use JSON for
numbers, lowercase booleans, arrays, objects, and `null`; plain strings are accepted.
Quote values as required by your shell. Unknown/duplicate keys and invalid types
are rejected. To see all supported keys and defaults for your installed backend:

```sh
python -m video_audio_translator transcribe --list-backend-options
python -m video_audio_translator translate --list-backend-options
python -m video_audio_translator synthesize --list-backend-options
```

Example:

```sh
python -m video_audio_translator transcribe --input media/documentary.mp4 --backend-option beam_size=5 --backend-option 'temperature=[0.0,0.2,0.4]' --auto-install
```

In `run`, use `--transcription-backend-option`, `--translation-backend-option`,
or `--synthesis-backend-option` instead. Shared CLI/timeline controls cannot be
overridden through backend options.

## Common problems

| Problem | What to do |
| --- | --- |
| Missing packages/models | Rerun with `--auto-install`, or follow the exact installation command printed by the CLI. `--auto-install false` prohibits setup and prompts. |
| CUDA unavailable | Check the NVIDIA driver, run `check-gpu` for transcription, or explicitly select CPU for the affected stage. macOS uses CPU. |
| GPU memory exhausted | Close other GPU applications, lower translation `--batch-size`, or select CPU. The transcription model's default CUDA precision already uses INT8/FP16. |
| Output already exists | Confirm replacement interactively, choose another output path, or add `--overwrite true`. Explicit `--overwrite false` aborts on conflicts. |
| Unsupported language/model | Translation needs a compatible model for the language pair; the TTS engine needs a supported model and voice. See [model configuration](README_dev.md#model-configuration). |
| Script exits instead of asking | Authorize setup with `--auto-install`; noninteractive commands never wait for keyboard input. |
| Narration outlasts video | Review the timing report, try a higher `--speed`, or revise the translation. Speech is preserved rather than truncated. |

GPU failures print the exact CPU option for the affected operation:

| Operation | Standalone command | Within `run` |
| --- | --- | --- |
| Transcription | `--device cpu` | `--device cpu` |
| Translation | `--device cpu` | `--translation-device cpu` |
| Synthesis | `--device cpu` | `--synthesis-device cpu` |
| Speaker detection | `--diarization-device cpu` | `--diarization-device cpu` |

Rerun with the suggested option to choose CPU explicitly; GPU failures do not
silently switch devices. `check-gpu` only diagnoses CUDA; to transcribe on CPU,
use `transcribe --device cpu`.

For manual GPU setup, model revisions, JSON schema, and implementation details,
see [README_dev.md](README_dev.md).
