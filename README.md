# Video/audio translator

Create a translated version of a local video or audio file using local models:  
**transcribe → translate → synthesize speech → assemble video**.

Run the whole pipeline or review and rerun each step separately. The replacement
audio contains narration only; music and ambience mixed into the replaced track
are not recreated. Other original audio tracks are preserved in the final video.
For architecture and contributor information, see [README_dev.md](README_dev.md).

## Desktop GUI

See [GUI screenshots and video preview](doc/screenshots.md).

**Easy start:** on Windows, double-click **`start_gui.bat`** in the main project
folder. On Linux/macOS, run **`start_gui.sh`** in a terminal (file managers may offer
**Run in Terminal**). These launchers create/reuse `.venv`, install missing Python
libraries, and open the separate GUI. No environment activation is needed. First
setup needs Internet access and can download large speech/translation libraries;
later launches skip pip when the installation is complete. Python 3.11–3.13 with
Tk and venv support must already be installed. Setup errors remain visible.

The launchers install the project's non-GPU optional libraries, including visual
review, translation and all configured speech-engine families. Models and
device-specific CUDA runtime setup still use the CLI's existing operation setup;
select `--auto-install=true` in the GUI when needed. System packages such as Tk,
Python itself and GPU drivers are not installed by pip. Linux users may need
their distribution's `python3-tk` and `python3-venv` packages.

You can also start the GUI from an activated environment with:

```powershell
python -m video_audio_translator.gui
```

After installing the package, you can also use `video-audio-translator-gui`
(reinstall with `python -m pip install -e .` to register this new entry point).
Tk is included with standard Windows Python installations; Linux distributions
may require their Python Tk package. The launcher adds no third-party dependencies.

Choose a **file** or **folder**, then **Run complete translation pipeline** or an
individual subcommand. Individual commands follow pipeline order, with review
helpers beside their related stages and utilities (including `validate-config`)
at the bottom. The **Command history** section below Utilities contains the
**Show command history...** button. A folder is a
search scope: each launch processes one selected input, rather than a batch.
Search includes subfolders and skips model, environment, Git and clip-cache
directories. Suggestions identify files by their standard names without reading
their contents, prioritizing related names such as
`<stem>_generated/<stem>.<language>.transcript.json` and `<stem>.<language>.voices.m4a`.
Legacy language-only JSON names appear for both transcript and translation inputs;
visual filenames alone do not distinguish source from translated text. For custom
names, use **Browse…** or type the path.
Use the editable input dropdown, **Suggestions…**, or **Browse…** to choose a file.
Output fields do not offer existing-file suggestions. Leave them blank to use
the command's standard output location and naming (or configured overrides),
including time intervals for partial selections. Use **Browse…** or type an
explicit path to override naming or reuse an existing output for a skipped step. For any command with `--output`, an existing directory can also be supplied; the command places its conventionally named output there. Create the directory first. Commands that update an existing destination still require the conventionally named destination file in that directory.

Descriptions, headings, argument names, help, defaults and status messages are
selectable: drag to mark text and use **Ctrl+C** (macOS: **Command+C**), or
right-click for **Copy** / **Select all**. Right-click a button or checkbox to
**Copy label text** without activating it. This applies to the separate launcher
and its wizard/output windows.

Hover over **ⓘ** to the right of any command (including the complete pipeline) for
a detailed explanation of when to use it, which files it reads/writes, and what
to do next. A tooltip appears beside the icon without opening a normal window.
Keep the pointer over the tooltip to read, scroll, select and copy its text;
move away to dismiss it. Clicking the icon also shows the tooltip.

The pipeline wizard visits general settings and each pipeline stage. **Skip this
step** generates the matching `--skip` argument. When reusing completed stages,
choose existing source JSON in **Transcription output**, target JSON in
**Output**, or narration in **Speech output** using **Suggestions…**. Optional
speech preparation needs a pronunciation map; visual-text processing needs
`extract` or `extract-and-integrate`. The CLI still applies its automatic skips
for audio-only inputs and previews. The **review-video-text** command opens the
existing visual review GUI; all review/editing actions take place in that window.

Blank parameter fields inherit CLI/configuration defaults, shown below each
field. Repeated parameters accept **one value per line**, without shell quoting.
The execution context selects the working directory (used for relative model and
argument paths) and optional configuration. If you change `--global-config` within a
form, click **Reload config defaults** to refresh the displayed default hints.
On first startup, Working directory defaults to the startup project folder.
The source field starts with that folder's `media` subfolder if it exists, or the
working directory otherwise, and searches it for inputs. After selecting a source, subsequent
source dialogs start there. A working directory without `.venv` shows a warning:
the project folder usually contains `.venv`, `models` and `src`, with the default
configuration at `src/video_audio_translator/config.json`. The warning is advisory.
Your last valid working-directory choice is
saved as `gui-settings.json` beside command history in the user AppData/XDG state
folder and restored on startup. Missing saved folders fall back to the normal
default. An explicit `--working-directory` overrides the saved choice.
The exact command updates while editing and remains visible on the final review
page. On Windows, **Powershell <> cmd**, beside **Reload config defaults**, switches
the preview and **Copy command** between PowerShell and Command Prompt syntax.
The preview heading shows the selected syntax; PowerShell is the initial default.
Other platforms use POSIX shell syntax. Run copied commands from the displayed
working directory.

Settings pages put input/output files and time ranges first, followed by languages,
devices and common processing controls. Specialized options, model paths,
configuration overrides and diagnostic flags appear further down.

**Start command** is available on every settings page, so you can launch directly
without pressing **Next**. It invokes the CLI as a child process and opens an additional
window with its merged output, completion/exit status, **Copy output**, and
**Stop command**. Optionally choose a **new log filename** on the review page to
record the complete CLI output; existing logs are protected. **Suggest...** fills
in a log path beside the input, retaining its base name and language suffix and
adding the subcommand name and `.log` (for example,
`documentary.de.review-transcript.log`). If that path exists, it adds a number.
The live window
retains output across restarts. After a command stops, completes or fails,
**Stop command** becomes **Start command**, which reruns the same command in the
same window with a restart marker and all earlier output preserved. With file
logging enabled, restarts create numbered `.restart-N.log` files beside the
original log; existing files are never overwritten. The GUI shows CLI questions in input dialogs, with recent output for context.
Enter the requested answer (for example, `y` to approve); cancelling declines the
request. This covers output replacement, dependency installation, model downloads
and other CLI choices, including setup restarts. Explicit `--auto-install` and
`--overwrite` settings still take precedence. Stopping a command keeps
already completed files and resumable caches; incomplete final outputs follow
the CLI's existing staged-publication rules.

**Show command history...** lists previously started operations, newest first.
Repeated commands in the same working directory retain only their latest execution.
Select a call and choose **Load settings** (or double-click it) to restore its command,
parameters, skipped stages, configuration path and working directory into an
editable form/wizard. It does not execute until you review and start it. The CLI
runs with the current environment's Python; blank fields still inherit the current
configuration defaults. Log destinations are not reused automatically.

History is stored outside your media/project folders, in
`%LOCALAPPDATA%\VideoAudioTranslator` on Windows (falling back to `%APPDATA%`),
or `$XDG_STATE_HOME/video-audio-translator` on Linux, defaulting to
`~/.local/state/video-audio-translator`. `command-history.txt` stores one CLI
command per line; `command-history.jsonl` retains exact arguments and execution
context for loading. These files stay local and include supplied paths and option
values. The history window shows their location. Inference failures still leave
the started call in history; failures to start a process do not.

To start with a search scope or a different execution context:

```powershell
python -m video_audio_translator.gui "media/documentary.mp4"
python -m video_audio_translator.gui "media" --global-config "src/video_audio_translator/config.json" --working-directory "."
```

## Current default models

| Purpose | Current default |
| --- | --- |
| Transcription | Whisper large-v3 through the `faster-whisper` backend |
| Speaker detection (optional) | NVIDIA Nemotron-3-Diarization |
| Text language detection (optional) | Lingua, used with `--multilingual-source` to label transcript segments |
| Translation | Marian OPUS-MT models selected by language pair |
| Video text OCR (optional) | PP-OCRv5 mobile detection and Latin recognition through RapidOCR 3.8.1 on CPU |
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

**Hardware:** transcription, translation and synthesis default to NVIDIA CUDA.
Translation inside the visual and speech review GUIs uses CPU. Without a compatible NVIDIA GPU, including on macOS, select CPU
explicitly. There is no silent switch to CPU. Automatic setup does not install
NVIDIA drivers.

## Command reference

Individual commands have argument tables and examples. The run section references
those tables and explains pipeline-specific differences.
Tables show the shipped defaults. Every command accepts `--global-config PATH` to select
the global application configuration; otherwise it uses
[`src/video_audio_translator/config.json`](src/video_audio_translator/config.json).
Every command also accepts `--project-config PATH` for a partial project configuration.
When omitted, the CLI uses the global configuration's `config.project_default`
(shipped as `"media/config.json"`) if that file exists. Paths resolve against the
working directory. A missing default file is ignored; set this field to `null` to
disable discovery. An explicit `--project-config` always selects that file instead.
Missing entries in the project config fall back to the global config, and missing entries
in a selected global config fall back to the packaged config. Precedence defaults to
`arguments-metadata-project-global`; `--config-precedence` accepts those four source names
exactly once, separated by hyphens or commas. Explicit command-line arguments remain first.

Command-owned input JSON metadata can set defaults under
`processing.command_defaults.<command>` using exact CLI names without `--`. For example:

```json
"processing": {
  "command_defaults": {
    "synthesize": {"speed": 1.05}
  }
}
```

The global config `defaults` section uses the same CLI names without `--`, grouped by command:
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
The configuration selector itself must be supplied as `--global-config PATH` when using
another file; it is not recursively read from `defaults`.

For every command that writes output, `--overwrite` accepts these states:

- Omitted (config default `null`): if output exists, ask `Replace these files? [y,N]`
  in an interactive terminal. `N`, Enter, or end of input cancels the whole operation
  or pipeline. Noninteractive runs fail with guidance without reading stdin.
- `--overwrite` or `--overwrite true`: replace existing outputs without asking.
- `--overwrite false`: abort when an output already exists, without asking.

`sync-srt-to-json` allows its intended in-place transcript update automatically
when overwrite is omitted. A different existing JSON output retains the policy
above, and explicit `--overwrite false` also prevents in-place replacement.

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
- [mirror-config](#mirror-config): share settings between JSON files or promote them to application defaults.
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

Time selection is relative to the input of each command. Time controls accept
milliseconds with either decimal separator:
`--from "01:23:32.432" --to "01:23:53,456"`, or
`--sequence-length "234,342"`. Seconds such as `234.932` also work.
JSON timeline timestamps remain numeric seconds, rounded to milliseconds;
older integer timestamps mean whole seconds (`1` means `1.000`). No migration is needed.
Default filenames for partial processing insert the effective original-media range
immediately after the media stem. For `documentary.mp4` with
`--from "00:01:40.123" --to "00:02:00"`, examples are
`documentary.de.transcript.100,123-120.json`, `documentary.en.translation.100,123-120.json`, and
`documentary.en.voices.100,123-120.m4a` with its matching JSON report. SRT,
visual intermediates, recovery journals and generated video clips follow the same naming.
Whole seconds have no decimal part; nonzero milliseconds use a comma and three
digits. Names use the actual capped end, including for `--sequence-length` or an
omitted `--to`. A request covering the whole input keeps the ordinary full-input
name. Selecting a smaller range from an intermediate replaces its range marker
using original-media times. Explicit output names and existing files are preserved.
Selected transcript and synthesis timelines start at zero; JSON records the original media offset so muxing
can align narration from an extracted range. An end beyond the input is capped;
a start at or beyond its end is an error. For transcript inputs, intersecting
segments retain their complete text, IDs and speaker labels, with clipped/rebased
timings; boundary text is not cut mid-sentence. Source JSON files remain unchanged.
Range-limited SRT starts at zero too; review it against the matching extracted clip.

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
| `--from TIME` | Start time in seconds or `HH:MM:SS` (fractional seconds accepted). | `0` |
| `--to TIME` | Exclusive end time; stop at input end if larger. Cannot combine with `--sequence-length`. | Input end |
| `--sequence-length TIME` | Duration from `--from`, in seconds or `HH:MM:SS`. Cannot combine with `--to`. | None |
| `--input PATH` | Local video/audio. Required unless listing backend options. | None |
| `--output PATH` | Output base filename, `.json`, or `.srt` path; always writes both formats. | `<input-folder>/<input-stem>_generated/<input-stem>.<language>.transcript.json` |
| `--backend NAME` | Registered transcription adapter; available names come from the config. | Configured backend: `faster-whisper` |
| `--list-backends` | List registered transcription adapters without input, installation, or model loading. | Disabled |
| `--model-path DIR` | Local transcription model directory in the format required by the backend (currently CTranslate2). | `models/faster-whisper-large-v3` |
| `--global-config PATH` | Application defaults, registered backends, and model configuration. | Packaged `config.json` |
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

For German audio, writes `media/documentary_generated/documentary.de.transcript.json` and `.srt`.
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

Use `--global-config PATH` to validate another configuration file. `run` performs this
check before its other stages by default; pass `--skip validate-config` to bypass it.
Pipeline language compatibility checks still apply when this stage is skipped.
Validation checks declarations; it does not check remote file availability,
download weights, probe GPUs or assess model quality.

### mirror-config

Copy overlapping configuration settings from one JSON into an existing destination.
The main GUI includes a **mirror-config** entry with Input and Output file selectors.
Visual JSONs share rendering, review, dictionary and merging preferences; application
configuration files share their matching configuration sections and command defaults.
Other JSON files can share matching `settings`, `config`, `configuration` or `defaults`
objects. Only overlapping keys are copied, with recognized visual review settings
also supported in older files that have not saved them yet. Movie text, translations,
language metadata, frame groups and inclusion decisions are preserved.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | JSON containing the settings to copy. | Required |
| `--output PATH` | Existing destination JSON or application configuration. | Required |
| `--overwrite [true\|false]` | Approve replacement, or explicitly refuse it. | Ask interactively; otherwise fail with guidance |
| `--global-config PATH` | Application configuration for command defaults. | Packaged `config.json` |
| `--verbose` | Show error tracebacks. | Disabled |
| `--pause-on-error auto\|never` | Pause after errors in an interactive terminal. | `auto` |

```powershell
python -m video_audio_translator mirror-config --input movie.en.visuals.json --output movie.fr.visuals.json --overwrite
python -m video_audio_translator mirror-config --input movie.en.visuals.json --output src/video_audio_translator/config.json --overwrite
```

Changes to the packaged `config.json` become defaults for later processes. If using
a separate configuration file, select it with `--global-config PATH` or in the launcher.
Merge controls map to `defaults.translate-video-text`; review preferences are saved
under `visual-review`. New OCR outputs and review windows inherit those preferences,
while existing per-JSON review settings take precedence. Mirroring validates settings
before writing, publishes atomically, and preserves externally changed destinations.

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
| `--global-config PATH` | Application configuration JSON, including review thresholds. | Packaged `config.json` |
| `--overwrite [true\|false]` | Allow replacing an existing report, or explicitly refuse replacement. | Ask interactively on conflicts; otherwise fail with guidance |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--pause-on-error MODE` | `auto` pauses on interactive errors; `never` disables pauses. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

**Example — inspect a transcript:**

```sh
python -m video_audio_translator review-transcript --input media/documentary_generated/documentary.de.transcript.json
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
valid after edits and are discarded for affected segments. By default, dependent
translations in the same folder are discovered from their recorded source JSON
and refreshed for changed passages, including translations derived from those
translations. Their JSON and SRT files are updated together, using each file's
recorded translation model settings. All translations finish before files are
published; originals are backed up. Synthesis must be rerun separately.
Already synced source corrections are also detected by comparing each translation's
saved source text with the current source JSON; no artificial SRT edits are needed.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Edited UTF-8 SRT file. Keep cues in chronological order. | Required |
| `--transcript PATH` | Original transcript JSON to update. | Same path as SRT with `.json` suffix |
| `--translate [true\|false]` | Refresh dependent language JSON/SRT files. Bare flag means `true`. | `true` |
| `--auto-install [true\|false]` | Authorize missing translation dependencies and model downloads. | Ask interactively |
| `--output PATH` | JSON destination; `.json` is appended when missing. | Update the transcript JSON in place |
| `--overwrite [true\|false]` | Allow replacing another existing JSON. Bare flag means `true`; explicit `false` also refuses in-place replacement. | In-place update allowed; different existing output asks interactively or fails noninteractively |
| `--global-config PATH` | Application configuration JSON. | Packaged `config.json` |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--pause-on-error MODE` | `auto` pauses on interactive errors; `never` disables pauses. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

**Example — import corrections:**

```sh
python -m video_audio_translator sync-srt-to-json --input media/documentary_generated/documentary.de.transcript.srt
```

Updates `media/documentary_generated/documentary.de.transcript.json` and normalizes the given SRT
in place: cue numbers run consecutively from 1, timestamps use comma-separated
three-digit milliseconds, and blocks have blank separators. Subtitle text, line
breaks, and styling are preserved. This SRT normalization requires no overwrite
confirmation; `--overwrite` controls the JSON output only. Updating the input
transcript JSON in place needs no overwrite flag, including from the GUI or scripts.
A different existing output requires interactive confirmation or `--overwrite true`;
`--overwrite false` refuses all existing JSON replacements. Use `--output`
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
| `--output PATH` | Output base, JSON, or SRT path; writes both formats. | `<input-folder>/<media-stem>.<language>.transcript.diarized.json` |
| `--media PATH` | Override original media location, e.g. after moving it. | `source.path` from JSON |
| `--audio-stream N` | Override original zero-based audio track. | `source.audio_stream` from JSON, otherwise `0` |
| `--global-config PATH` | Application configuration JSON. | Packaged `config.json` |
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
python -m video_audio_translator diarize --input media/interview_generated/interview.de.transcript.json --auto-install
```

Writes `interview.de.diarized.json` and `.srt` beside the input. Translate the new
JSON to preserve its speaker IDs. IDs start at 0 and identify voices within this
recording, not named people. The model supports up to eight speakers. Ambiguous
assignments and overlapping speech are flagged; review interview output.
This integration has not yet been verified with real inference on the development
machine. Interrupted speaker detection reruns; it has no independent checkpoint.

#
### Codex translation

Select `--backend codex` for `translate`, or `--translation-backend codex` for `run` and visual translation. Codex requires documentary context via `--backend-option "context=..."` (use `context=none` to disable it). This uses the installed, signed-in Codex CLI and sends source text/context to Codex; it needs no local translation weights or translation GPU. Existing local defaults remain unchanged.

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator translate --input transcripts/documentary.de.json --target-language en --backend codex --backend-option 'context=A nature documentary about Alpine wildlife'
```

The translator receives numbered source units and returns `1: translated text` lines. Every ID must occur exactly once with nonempty text; malformed batches fail and completed transcript batches remain resumable. Sentence timing still follows the existing approximate translation units.

Codex backend options (use `--translation-backend-option` in `run`):

| Argument | Description | Default |
| --- | --- | --- |
| `model` | Codex model identifier | `gpt-6-luna` |
| `effort` | Reasoning effort | `low` |
| `executable` | Installed Codex CLI executable | `codex` |
| `context` | Required documentary background, terminology and style; use `none` (or `""`) to opt out | required |
| `text_kind` | `speech` narration or concise `visual` words/labels | `speech` |
| `max_input_tokens` | Conservative UTF-8 byte budget per unit | `4096` |
| `timeout` | Maximum seconds per batch | `600` |

For visual text, select `text_kind=visual`; normal visual batches also identify themselves through their block metadata. Single words remain independent items. Narration batches repeat the previous source sentence as numbered context and discard its new translation. New sentences are all retained. Speech review places neighboring sentences in the same numbered sequence. Saved terminology from the movie language configuration is loaded once per engine; only terms found in the numbered input are included as `source >>> target` context. This uses saved translations and approved suggestions, excluding unreviewed automatic suggestions. Supported language pairs are explicitly configured under `backends.translate.codex.model.language_support`; extend that list only after checking quality for the languages concerned. No automatic translation-quality guarantee is implied.

## translate

Read a completed transcript **JSON**, not an SRT or video. Translation model
selection uses the source and target languages. Unavailable pairs produce an
error with guidance.
Select the output language with `--target-language`, or configure a default for
`translate`. Only the source language can be detected automatically.

| Argument | Description | Default |
| --- | --- | --- |
| `--from TIME` | Start time in seconds or `HH:MM:SS` (fractional seconds accepted). | `0` |
| `--to TIME` | Exclusive end time; stop at input end if larger. Cannot combine with `--sequence-length`. | Input end |
| `--sequence-length TIME` | Duration from `--from`, in seconds or `HH:MM:SS`. Cannot combine with `--to`. | None |
| `--input PATH` | Completed transcript JSON. Required unless listing backend options. | None |
| `--output PATH` | Output base, `.json`, or `.srt` path; writes both formats. | Beside input, replacing a trailing source-language suffix with the target language |
| `--backend NAME` | Registered translation adapter; available names come from the config. | Configured backend: `marian` |
| `--list-backends` | List registered translation adapters without input, installation, or model loading. | Disabled |
| `--model-path DIR` | Local translation model for one source/target pair. For multiple pairs use per-pair directories in `--global-config`. | `models/opus-mt-<source>-<target>`, subject to config overrides |
| `--global-config PATH` | Application configuration JSON. | Packaged `config.json` |
| `--source-language CODE` | Optional assertion of the source language; must match the JSON. | Read from input JSON |
| `--target-language CODE` | Requested output language. Required unless configured in defaults or listing backend options/backends. No automatic target detection. | None |
| `--device DEVICE` | `cpu` or `cuda`. Required GPU dependencies are checked during setup. | `cuda` |
| `--batch-size N` | Number of grouped text units per batch; lower it if memory is limited. | `4` |
| `--text-correction-translation-threads N\|PERCENT` | Maximum concurrent text requests. Marian processes one batch at a time. | `1` |
| `--resume` / `--no-resume` | Reuse completed batches from a matching checkpoint, or start again. | Enabled |
| `--backend-option KEY=VALUE` | Repeatable translation setting, such as `num_beams=5`. | Backend defaults |
| `--list-backend-options` | List settings, types, and defaults without loading weights. No input required. | Disabled |
| `--overwrite [true\|false]` | Replace existing final JSON/SRT outputs. Bare flag means `true`; explicit `false` refuses replacement. | Ask interactively if output exists; otherwise fail with guidance |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--auto-install [true\|false]` | Authorize missing dependencies and model downloads. Bare flag means `true`; `false` declines. | Ask interactively; otherwise fail with guidance |
| `--pause-on-error MODE` | `auto` pauses on interactive errors; `never` disables pauses. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

If a translation reaches its output-token limit, the translation engine retries
only affected blocks as smaller source chunks, preferring nearby sentence
boundaries. It discards incomplete attempts and preserves all source words.
If even a single-word chunk cannot finish, translation stops with guidance.
This also applies to visual-text and review translation. Rerunning a failed
command with unchanged settings reuses its completed translation cache.
Affected blocks appear in the final console warning summary and JSON
`processing.warnings`, with source text, region/segment IDs, timing and retry
chunks. New cache records retain these diagnostics for resumed runs; older
cache records created without split diagnostics cannot identify past retries.

**Example — translate the German transcript into English on CPU:**

```sh
python -m video_audio_translator translate --input media/documentary_generated/documentary.de.transcript.json --target-language en --auto-install
```

Writes `media/documentary_generated/documentary.en.translation.json` and `.srt`. The detected source
language is read from the JSON. Review names, technical terms, and meaning;
the default translation model is a compact baseline.

Translation applies the configured `translation-cleanup` rules before saving its
result. The packaged `config.json` includes both literal and regex examples:

```json
{
  "translation-cleanup": {
    "fixed": [
      {"search": "&quot;", "replace": "\""}
    ],
    "regex": [
      {"search": "&lt; *&lt;", "replace": "«"},
      {"search": "&gt; *&gt;", "replace": "»"}
    ]
  }
}
```

Fixed replacements run first, then regex replacements, each in listed order.
These defaults convert `&quot;` to a straight double quote and doubled HTML-encoded
angle brackets to guillemets, including variants with no spaces or several spaces.
Other entities and punctuation
are left alone. Configure the same object in a `--project-config` file to override
the global rules; set both arrays to `[]` to disable cleanup. Invalid patterns or
replacement references are rejected by `validate-config`.

Generated segments save **`translation_model_text`** only when the original model
response differs from the final **`text`**. Identical copies are omitted. Its `source_text` and
timing remain unchanged. SRT and speech preparation use the cleaned text. The
effective mapping is recorded under `processing.translation_cleanup`. Resumed
translations apply current cleanup to raw checkpoint output without rerunning
inference. Newly generated visual translations and review-GUI retranslations use
the same rules and retain model output only when it differs; visual tracks use
`translated_text` for the cleaned value. Copied target-language passages and
remembered user translations are preserved without being labeled model output.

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
uses `<stem>.<target>.translation.json` to protect the input.

### assess-translation

Assess translated speech or visual text for mistranslated technical terms, idioms,
names and changes of meaning. This is a separate, optional LLM review step after
translation. It appends advisory results to the target JSON; it does not apply
corrections or alter subtitles, speech preparation, audio or video.

The preliminary default is Codex CLI with `gpt-6-luna` and reasoning effort `low`.
`low` is the lowest effort supported by the installed Codex catalog for this model;
`minimal` is not a supported setting. Install Codex CLI and sign in separately.
Assessment sends the selected text and documentary context through that CLI and
uses its account/usage allowance. No translation or speech model is loaded.

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator assess-translation --source-input media/documentary_generated/documentary.de.json --input media/documentary_generated/documentary.ru.json --source-language de --target-language ru --context-file documentary-context.txt --overwrite true
```

For visual text, supply the corresponding visual JSON files instead. Source and
target can come from different files, allowing direct DE-versus-RU assessment
after a DE → EN → RU translation chain. Omit `--source-input` when the selected
source text is already present in the target JSON or its embedded speech history.
Language arguments select and validate text; they never relabel a language.

`--context-file` is a UTF-8 plain-text file. Describe the documentary topic and
include preferred terminology, for example: “This documentary concerns galaxies.
German Milchstraße means the astronomical Milky Way; use Млечный Путь in Russian.”
These hints guide assessment; they do not change Marian translation settings.

You can also supply context directly or select a file through `--context`:

```powershell
--context text="This documentary discusses plasma physics, galaxies and magnetic fields."
--context file="C:/My documents/documentary-context.txt"
```

Use one form per call. `--context file=...` is equivalent to `--context-file ...`;
both read UTF-8 (including an optional BOM). Relative file paths resolve against
the working directory. Explicit CLI context overrides the other form's configured
default. Context text is included in every batch and in the saved assessment report.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Target speech/visual JSON. | Required, except option listing |
| `--source-input PATH` | Source-language speech/visual JSON for the same media/track. | `--input` and its saved history |
| `--source-language CODE` | Explicit comparison language. | Required, except option listing |
| `--target-language CODE` | Explicit language being assessed. | Required, except option listing |
| `--output PATH` | JSON receiving annotations. | Update `--input` in place |
| `--adapter-directory PATH` | Folder containing trusted adapter scripts. | Bundled adapter folder |
| `--adapter FILENAME` | Exact selected Python filename, without a directory. | `codex.py` |
| `--context-file PATH` | UTF-8 documentary context and terminology hints. | None |
| `--context text=DESCRIPTION\|file=PATH` | Inline context or a UTF-8 context file. Quote values containing spaces. Cannot be combined explicitly with `--context-file`. | None |
| `--batch-size N` | Maximum assessment units in one call. | `20` |
| `--context-units N` | Preceding assessment units provided as context. | `3` |
| `--max-batch-characters N` | Character budget for batch text, context and instructions; oversized units are reported without a call. | `24000` |
| `--timeout SECONDS` | Maximum duration of an adapter call. | `300` |
| `--backend-option KEY=VALUE` | Repeatable typed adapter option. Codex supports `model`, `effort`, `executable`. | Configured adapter defaults |
| `--list-backend-options` | List selected adapter options without running it or requiring input/languages. | Disabled |
| `--resume`, `--no-resume` | Reuse matching saved batch outcomes, or assess again. | Resume enabled |
| `--retry-failed` | Explicitly retry matching failed batches once; successful batches remain reusable. | Disabled |
| `--omit-good [true\|false]` | Omit good assessment entries from this run's saved JSON. Original transcript sentences and full batch caches remain intact. | `false` |
| `--language-config PATH` | Movie terminology config receiving deduplicated automatic term suggestions. | Recorded path or `<movie-folder>/<movie-stem>_generated/<movie-stem>.language-config.json` |
| `--existing-assessments add-missing\|recreate\|cancel` | Explicit choice when assessments already exist; also available in the GUI form. | Ask interactively; scripts must supply a choice |
| `--overwrite [true\|false]` | Existing JSON replacement: omitted asks interactively; true authorizes; false refuses. | Ask; noninteractive runs require authorization |
| `--global-config PATH` | Application configuration, including adapter option declarations and command defaults. | Packaged `config.json` |
| `--project-config PATH` | Partial project configuration. | None |
| `--config-precedence ORDER` | Standard configuration precedence order. | `arguments-metadata-project-global` |
| `--verbose` | Detailed error logging. | Disabled |
| `--pause-on-error auto\|never` | Standard interactive error pause. | `auto` |

Speech uses recorded source segment ancestry. Joined or split passages sharing
source segments are assessed together. Visual text uses region IDs and recorded
merge constituents. Array positions and approximate timestamps never create a
match. Disabled, hidden or pending visual regions are reported separately.

An unmatched region is printed immediately, before LLM calls begin. For visual
JSON, the console explains that you might first need to mirror back to the source
and prints a copyable command using the actual file paths. When a saved compatible
English pivot JSON is found beside the inputs, it prints the sequence through
that file. The commands sync text/layout and added/deleted regions back toward
the source. They are suggestions and are never run automatically. If no compatible
shared-language route exists, the console explains which intermediate evidence is
missing rather than suggesting a command that cannot work. Original-language OCR
evidence may still need manual repair for newly created regions.

Results are under `translation_assessment.runs`, with `latest_run` identifying
the latest run. Each assessed unit records `poor`, `medium` or `good`, source/target
IDs and text, timing, and any term suggestions. Medium/poor results also contain
`corrected_text`, a rewritten version of the whole phrase in the target language,
including every sentence in a grouped assessment unit. Good results omit the
reason and correction. `--omit-good` filters annotations only; it never deletes
transcript segments or sentences. Older historical runs and full batch artifacts
remain available. Changing only this flag reuses the same complete batch results.
Unmatched/ambiguous regions have a status and no quality rating. Treat assessments
as advisory: even a good rating can miss terminology errors.

If the input JSON already contains assessments, interactive runs first ask:

```text
The file already contains translation assessments. Please choose:
1: Add missing
2: Delete existing & recreate
3: Cancel
```

Enter/EOF cancels. **Add missing** keeps matching completed assessments for the
selected language pair, including older-schema results and available omitted-good
results. It assesses uncovered, changed or previously failed phrases, preserving
full preceding context. If everything is covered, it makes no model calls.
**Delete existing & recreate** replaces the JSON's assessment history and makes
fresh calls even when batch caches exist. It preserves transcript text and the
movie config's manual terminology decisions. Existing history is replaced only
when new assessment results are published; Cancel never changes the file.
For the default in-place output, the menu choice also authorizes that update
unless `--overwrite false` was supplied. A different existing output still uses
the normal overwrite check. Noninteractive runs never read stdin; select an
explicit `--existing-assessments` value in scripts or the GUI command form.

Requests, raw responses, errors and validated batch outcomes live beside the
output in `<output-stem>.assessment/<run-fingerprint>/`. A malformed or incomplete
response records `unreadable` and “LLM answer unreadable”; execution failures record
`adapter_error`. Remaining batches still run. The command exits with status 1 if
any phrase still has an error at completion, after saving the available results.
Unreadable JSON/structured responses are queued for one automatic retry pass
after the entire original queue finishes. New batches contain only affected
phrases, with half the original batch-size limit (minimum one) and their preceding
context. A phrase that fails again is left for manual inspection; there is no
third automatic attempt. Both attempts' artifacts are retained, and recovered
results replace the unreadable annotations without duplication. `retry_summary`
records queued, recovered and still-failed counts. Process errors, timeouts and
oversized inputs are not retried by this JSON-recovery pass. Failures are reused on a
normal batch-cache resume; add `--retry-failed` to retry them. Choosing **Add
missing** also explicitly authorizes a new run for failed/missing phrases, with
the same one-retry limit for unreadable output.
`--no-resume` disables reuse of outstanding batch outcomes; existing JSON
assessments selected by Add missing are still kept. Use **Recreate** to assess
everything again. Raw evidence from earlier attempts remains available.

Changes to assessed text, context, grouping, adapter code or options prevent reuse
of old batch results. Stored text fingerprints allow consumers to identify stale
annotations after edits. Use `review-translation` to inspect speech assessments.
JSON publication checks for external edits, so close/save review
windows before assessment. Adapter scripts are trusted executable Python code;
the JSON protocol is documented in [README_dev.md](README_dev.md#translation-assessment-adapters).

At the end of assessment, `terminology` contains a complete deduplicated list of
the run's suggested terms. The same list is merged into the movie language config's
`translation_suggestions`. Entries are marked `status: "automatic"` and are usable
in later visual translation without waiting for manual approval. Existing manual
`translation_extension` entries take precedence, then approved suggestions, then
automatic suggestions. Rejected suggestions are inactive. Conflicting automatic
translations of the same source term remain stored for review but are not selected
automatically. Reassessment never overwrites approval/rejection decisions.

Exact whole visual labels can use these terms directly. Within a longer label,
an automatic correction is applied only if the source term and its recorded wrong
target wording both occur at word/phrase boundaries. There is no stemming,
inflection guessing, recursive replacement, or automatic composition across
language pairs. Both normal visual translation and retranslation in visual review
use the current movie config; raw model outputs remain available.

The rewritten-sentence requirement changes the model response schema. Results
from an older assessment schema are retained in history; obtaining full rewrites
requires new model calls. This does not affect the same-schema `--omit-good` reuse.

### review-translation

Open the dedicated speech translation review window from the main GUI, or run:

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator review-translation --input "media/PlasmaVersum - Der Film_generated/PlasmaVersum - Der Film.en.json"
```

The main launcher lists **assess-translation** and **review-translation** next to
**translate**, with CLI-backed forms and file suggestions. Review itself needs no
LLM call, model setup or optional inference dependencies.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Translated speech JSON to review. | Choose a file in the window |
| `--language-config PATH` | Override the shared movie terminology config. | Assessment's saved path, then recorded/media default |
| `--run-key KEY` | Assessment run to inspect. | Latest run |
| `--filter VALUE` | Initial filter: `Needs review`, `All`, `Poor`, `Medium`, `Good`, `Unmatched / errors`, `Reviewed`, `Unassessed`. | `Needs review` |
| `--update-srt [true\|false]` | Regenerate the adjacent SRT on Save; false preserves separately edited subtitles. | `true` |
| `--global-config PATH` | Global application configuration. | Packaged configuration |
| `--project-config PATH` | Partial project configuration. | None |
| `--config-precedence ORDER` | Standard argument/metadata/project/global precedence. | `arguments-metadata-project-global` |
| `--verbose` | Detailed CLI error logging. | Disabled |
| `--pause-on-error auto\|never` | Standard interactive error pause. | `auto` |

Start with **Needs review**, search text or reasons, and use **Next needing review**.
Click any column header to sort ascending; click it again for descending order.
This works in the Phrases table, Terms table and the phrase's term-suggestion list.
Times and phrase counts sort numerically; text sorts without case sensitivity.
The arrow shows the active direction. Each table keeps its own sort while you
filter, switch phrases or save, preserving selection and unsaved editor text.
When a done phrase or term disappears from the current filter, selection advances
to the next row below it in the displayed sort order. At the end of the list it
selects the closest previous row; it does not jump back to the first entry.
The **Home** and **End** keyboard keys select and reveal the first or last visible
row in the current sort order when the table has focus. Inside text editors they retain normal caret
navigation. Moving to another row preserves/stages drafts as ordinary selection does.
Read the source, model explanation and full correction. The editor initially
shows the existing translation. Five actions appear together on one line:

- **Save current & mark done** saves the editor text and marks the phrase reviewed.
- **Accept model suggestion / save / done** copies the saved model correction
  into the editor, accepts and marks done all model term suggestions belonging
  to that phrase, and saves the phrase plus term decisions together. This chooses
  the model term translations even when you had previously edited/rejected them;
  use Save current to retain your curated version. No new model call is made. This is a
  shortcut and remains available when the editor already matches; it is disabled
  when no full correction is available or it spans multiple timed segments.
- **Reject model suggestion / save / done** restores the original pre-review
  wording, saves it, and marks the finding rejected/done.
- **Transfer model text** overwrites the editable field with the model text. It
  does not change the clipboard, save the transcript or mark done.
- **Recover original** restores the original wording in the editor only. Use
  Save current & mark done afterward if you want to publish the restoration.

The first three actions save immediately, including pending term decisions.
Save all or Ctrl+S remains available for other pending edits. Switching rows
stages draft phrase edits; closing/switching files offers to save or discard them.
When closing, Yes saves pending edits and closes automatically after a successful
save; a failed save keeps the window open with edits retained for retry.
Original wording is retained across save/reopen, with older review backups used
when available. Existing source text, segment IDs and timings are preserved.

Review data records original text, untouched model text, user-entered text,
chosen action, done state, timestamps and decision history per phrase and term.
Phrase metadata is under each assessment item's `review` and under
`processing.translation_review.decisions`; term metadata is also saved in the
movie config's `translation_suggestions[].review` and in the transcript's
`processing.translation_review.terms`. Raw editor input is retained separately
from normalized saved text, including drafts discarded by Accept/Reject shortcuts.

For assessments spanning several timed segments, select and edit each segment
independently. Copy the full correction as a reference. The window preserves every
segment ID and timestamp and never guesses how to distribute a rewrite across
segments. **Open original media** opens the associated media player for checking.

The **Terms** tab searches individual terms without navigating sentences. It lists
deduplicated terms for the current language pair from the assessment and movie
config, including entries with no associated phrase. Search source wording, wrong
translations or corrected translations, and filter by Automatic, Approved or
Rejected status. Edit and approve/reject terms directly; **Show associated phrase**
is optional. Edited terms are staged when switching rows/tabs or saving. **Save
all** publishes decisions to the same shared movie config. Term edits do not
silently replace words throughout the transcript.

The Terms tab shows full source, recorded translation, model correction and
user-corrected sentence context for the selected term, including all associated
phrases. The term editor has the same five actions as the phrase editor. Its first
three save the term decision immediately; Transfer model text and Recover original
only affect the editor. Transfer model text overwrites the input with model
wording, including after Recover original, without changing the clipboard; it does not save
or mark done. Needs review/Done filters complement term-status
filters. Approving a manually edited term retains the original model spelling and
your chosen spelling separately; accepting the model later restores its original
proposal rather than losing that distinction.

Recommended workflow: review the terms first, then review the sentences. Saving a
term creates a separate `user_corrected_text` for each associated phrase, starting
from the model's full correction (or recorded translation when no full correction
exists). Later term edits operate on that user-corrected sentence, preserving
earlier corrections. Revising the same term replaces its previous user wording.
The current transcript sentence is not silently published by term review.

Replacement is literal, case-sensitive and uses Unicode word boundaries. For
example, `Birkeland currents` can become `"Birkeland" currents`, while a short
term such as `art` never matches inside `Earth`. Regex metacharacters in terms are
treated literally. Only a single unambiguous occurrence is changed; absent,
repeated or conflicting matches are flagged for manual sentence editing. The
original/model sentences remain available, with before/after substitution evidence
saved in `user_corrected_history` and `term_integration`.

Sentence review loads the user-corrected version for phrases needing term review.
**Save current & mark done** is highlighted blue whenever a user-corrected sentence
exists. Use that action to publish the accumulated corrections. **Accept model
suggestion / save / done** deliberately chooses the untouched model sentence and
can overwrite those term edits; its decision is recorded. For grouped assessments,
edit each timed segment explicitly rather than guessing how to distribute a full
user-corrected paragraph.

Term decisions remain independent of sentence completion. Save writes approved
terms into the movie config's active `translation_extension`, marks the suggestion
approved, and preserves rejection history. There is no separate
`translation-config.json`; speech and visual review share `.language-config.json`.
Editing a model term retains its former wording as rejected history, so All/Rejected
may show two translations for one source term. Replaced candidates are explicitly
marked rejected and done, with a reference to the replacement. A rejected candidate with
an approved replacement is read-only: it cannot overwrite the approved translation.
To deliberately change the preferred wording, select the approved entry instead.

The window remembers decisions, detects target text that has changed since review,
and shows such findings again. Translations without assessments are also editable.
If good annotations were omitted, available batch artifacts restore them for the
All/Good filters without new inference. Missing artifacts leave those entries
unassessed. JSON and optional SRT saves are individually atomic, with first-save
`.review.bak` backups and external-file checks. Movie-config updates are also atomic;
the three files are not one transaction, and errors retain staged edits for retry.
Parsing/saves run in the background; wait for pending work before closing.

### dictionary

Manage translation dictionaries and prevent speech synthesis problems with names, Latin words and numbers. Speech preparation joins spaced thousands such as `10 000`, including nonbreaking spaces, in synthesis text while preserving the transcript and subtitles.

The GUI is titled **Manage terminology**, with **Transl: words / cleanup**,
**Synth: names / Latin words**, and **Synth: numbers** tabs. In the translation
tab, choose **Dictionary words**, **Literal replacements**, or **Regex replacements**.
Dictionary words are saved by language in the movie language configuration.
Cleanup rules edit the selected project settings or global defaults; the exact
file path is shown. Add or update an entry, reorder replacements with Move up/down,
and choose Save terminology. The preview runs literal rules before regex rules and
shows spaces as `·`. For dash spacing, use regex ` *— *` → ` — `.
Literal and regex replacements have an optional Language column. Leave the language
selector blank for all languages, or choose one language declared by the configured
translation models. Rules run only for their selected output language. Existing
rules without a language remain universal. New entry clears the selection; Add
creates the entry, while existing rows show Update selected and ordering controls.
Changes affect future translation and speech preparation; existing translations are not rewritten.
Synthesis and speech previews run these same language-filtered literal/regex rules
before pronunciation and engine normalization. Speech cleanup leaves source JSON
and SRT text unchanged. Rules can run again on previously cleaned text, so prefer
idempotent replacements when possible.
Translation words and cleanup are available for every transcript language. The synthesis
review tabs currently support Russian and Ukrainian and are disabled for other languages.
The old `prevent-sync-problems` command remains a compatibility alias.


Use this on a Russian or Ukrainian translated JSON to find individual Latin words and letter–digit identifiers such as `М61` and `1978A`,
ordered by first timestamp. With `--use-gui false` and no mode flags, it identifies candidates and fills
missing pronunciations using the exact configured source-target transliteration map,
falling back to the configured `de-ru` map. Generated
entries are marked `fallback` for review and saved in the movie language config;
existing pronunciations are preserved. `--identify-problems` alone only lists and
saves candidates, while `--transliterate` applies the selected configured map.
In `run`, this stage runs automatically for the target languages listed in
`synthesize.prevent_sync_problems_languages`, after translation and before
`prepare-speech`.

```powershell
python -m video_audio_translator dictionary --input path\to\film.ru.json
```

The standalone command opens the review GUI by default. Use `--use-gui false` for
headless processing. The **Speech preparation review** window has **Names / Latin
words** and **Numbers** tabs, sharing the sentence context and audio controls. Names
have separate Latin and Cyrillic pronunciation fields. Use **Identify
problems** to refresh the list, **Transliterate all** to fill only empty Cyrillic
pronunciations, or **Transliterate** to regenerate and overwrite the selected item's
Cyrillic pronunciation using its current Latin pronunciation (or original word).
Edited entries are
automatically saved after a short typing pause (750 ms) and when you navigate to
another entry or tab. A separate save indicator reports pending/saved changes.
Invalid edits stay in the editor and are marked unsaved until corrected.
**Save** marks the current synthesis entry accepted and selects the next entry in
the current visible order before saving and re-sorting; **Save and close** accepts
the current synthesis entry, saves immediately and exits. Autosave preserves edits
without accepting unchecked entries. Accepted decisions survive reopening unless
the reviewed context changes. Closing
with unsaved changes asks **Save changes?**, with **Yes** selected by default;
**No** discards those pending changes and **Cancel** keeps the window open.
`run` disables the GUI and processes candidates in the
pipeline.

Adjacent names are split into individual entries: `Georges Lemaitre` produces
`Georges` and `Lemaitre`, each listed once with all its occurrences. Detection does
not add a combined phrase entry. Re-identification also retires old automatically
generated phrase overrides; manually curated phrase dictionaries remain supported.

The list and both editable pronunciation fields share one window. **Ignore / keep
original** marks a candidate to retain its original text and skip automatic
transliteration. Save to remember the decision across identification and pipeline
runs; select **Restore candidate** to undo it. Existing pronunciation fields are
retained while the candidate is ignored.
Each unique candidate stores all occurrences with their timestamps and source and
translated sentences. The selected-candidate panel shows the first context by
default. **Occurrence/context** offers choices numbered 1–N; choosing another
loads its sentences and, for candidates with multiple contexts, its timestamp.
Single-context entries use the timestamp already shown in the word list.
Both sentence fields are editable. On leaving a sentence field, saving or navigating,
changed sentences require confirmation before propagation, with **Yes** selected by
default. **Yes** updates matching source/target language text in sibling transcript
and translation JSON files for the same media, including embedded source transcripts.
Affected SRT blocks are regenerated with their existing timing; wrapped lines need
no manual synchronization. **No** saves only the review context; **Cancel** retains
the pending edits. Original files are backed up in `.speech-review-backups`.
Source corrections mark retained translations as outdated; existing generated audio
must be synthesized again to reflect text corrections.
After a sentence correction is propagated, the review list automatically rechecks
existing candidates against the updated translation. It removes entries with no
remaining occurrences and refreshes contexts/timestamps for entries that still
occur elsewhere. Selection stays on the surviving selected entry or advances to
the next visible entry. **Identify problems** detects any newly introduced words.

**Translate again** runs the selected source sentence through the recorded translation
backend and opens an editable result dialog. **Apply to translation files** propagates
the approved translation to matching JSON/SRT files immediately, without another Save.
The model is reused while its settings remain unchanged. Neighboring sentences are
provided separately when an adapter supports context; the current Marian adapter
translates only the selected sentence, with neighbors shown in the dialog for reference.

Click a column header to sort either tab; click it again to reverse the order.
Times and numeric values sort numerically. Each tab retains its sorting while
filtering or saving, and **Accept / next unchecked** follows the displayed order.
**Home** and **End** buttons, and the corresponding keys when the list has focus,
select the first/last visible entry in the current sort/filter order. Transliteration
and numeric interpretation actions update entries in place without jumping to a
different position in a status-sorted list.
Identification refreshes the contexts while preserving pronunciation edits and
ignore decisions; older JSON without source text shows an unavailable notice.

The Numbers tab lists all numeric tokens, including values whose punctuation is
unambiguous. It shows the heuristic interpretation and offers **Unchecked only**
and **Changed by heuristics only** filters. The latter compares the original token
with its normalized numeric text in the target language, including removed grouping
characters and changed decimal punctuation, independently of manual overrides.
**Accept / next unchecked** records that you checked an entry and moves
to the next, saving pending edits when it advances. Editing an accepted value or
refreshing changed sentence contexts makes it unchecked again.

**Play original sentence** streams the matching sentence directly from the original
media and recorded audio track, with a small amount of surrounding audio. No audio
clips are saved. **Synthesize sentence** applies the same speech-preparation rules
in memory, using current unsaved pronunciation and number edits, and plays the
generated audio from memory. Missing pronunciations in the preview sentence use
the configured transliteration fallback in memory; review rows are not changed.
It does not rewrite the translated JSON, create
narration outputs, or populate the synthesis clip cache. **Stop** stops playback;
changing the selected candidate or occurrence also stops a preview.
The **Prepared sentence (last synthesis)** field remains visible after playback
finishes or is stopped, so it can be compared with the sentence before speech
preparation above. The activity indicator is shown only while a preview is being loaded,
synthesized or played and is completely hidden when idle.

Preview model, voice, device and speed start from synthesis defaults and can be
changed in the window. The synthesis model stays loaded across previews; changing
model/device/backend settings replaces it. Loading and inference run off Tk's
thread. Playback packages and missing model downloads require approval in the GUI,
unless `--auto-install true` was supplied; `--auto-install false` prohibits setup.
Playback dependencies, padding and sample rate are configured under `speech-review`.

Numeric text is harmonized before synthesis: apostrophes and spaces used for
thousands grouping are removed. A single comma or period followed by exactly
three digits is treated as grouping, except when the integer part is zero.
Thus `100.345` becomes `100345`, `100.23` remains decimal, and `0.125` remains
decimal. With both comma and period present, the rightmost marker is decimal:
`1.234.567,89` becomes `1234567.89` internally. Decimal arithmetic preserves
precision; Russian and Ukrainian number conversion receive the canonical value
directly. Other TTS frontends receive the target language's decimal punctuation.
Original transcript and SRT text are preserved.

Configure this under `number-harmonization` in the global/project config or movie
language config; omitted settings inherit from the next configuration source.
`mirror-config` can copy these settings. For example, this partial configuration
uses commas for Russian and interprets three-digit fractions as decimals:

```json
{
  "number-harmonization": {
    "three-digit-separator": "decimal",
    "zero-integer-is-decimal": true,
    "decimal-separators": {"ru": ",", "uk": ",", "en": "."},
    "overrides": {"ru": {"100.345": "100.345"}}
  }
}
```

Override values always use a decimal point and no grouping characters; `null`
keeps a token unchanged. The review window's Numbers tab flags ambiguous numeric
tokens and offers **Use decimal**, **Use thousands**, and an editable
numeric value. Saved choices are used by standalone synthesis and `run`.
Dates, version strings and malformed groupings are not guessed at; correct or
override them when necessary.

Maps are arrays of objects with `source`, `target`, and `map` fields. A single
map can cover multiple source and target language codes. Map entries must not
overlap for any source-target pair. Maps in the movie `.language-config.json`
override global maps for matching pairs; `mirror-config` copies maps between
those files.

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
| `--pronunciation-map PATH` | Language config selected by the input JSON's resolved narration language. | Movie's `.language-config.json`, unless configured explicitly |
| `--synth-model NAME` | Select the model pronunciation profile used for precedence. | Selected by language |
| `--backend-option KEY=VALUE` | Backend settings; pronunciation overrides take precedence over map/profile entries. Repeatable. | No overrides |
| `--voice IDS` / `--speaker-voice NUMBER=VOICE` | Validate voice choices for the selected model; no voices are loaded. | Model voice defaults / no speaker overrides |
| `--global-config PATH` | Application configuration. Command defaults live under `defaults.prepare-speech`. | Packaged config |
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
| `--from TIME` | Start time in seconds or `HH:MM:SS` (fractional seconds accepted). | `0` |
| `--to TIME` | Exclusive end time; stop at input end if larger. Cannot combine with `--sequence-length`. | Input end |
| `--sequence-length TIME` | Duration from `--from`, in seconds or `HH:MM:SS`. Cannot combine with `--to`. | None |
| `--input PATH` | Completed transcript or translation JSON. Required unless listing backend options. | None |
| `--output PATH` | M4A, JSON report, or base path. Legacy `.wav` suffixes are normalized to `.m4a`. | `<input-folder>/<media-stem>.<language>.voices.m4a`; previews add `.preview` |
| `--synth-model NAME` | Configured synthesis model: `kokoro`, `silero-ru`, `piper-ru`, or `piper-uk`. Independent of the voice. | Language routing: `ru` → `silero-ru`, `uk` → `piper-uk`; otherwise `kokoro` |
| `--list-backends` | List registered synthesis adapters without input, installation, or model loading. | Disabled |
| `--voice VOICES` | One voice ID/alias or comma-separated pool, e.g. `liam,michael`. Speaker N uses pool index N modulo pool length. | Language-specific ranked `default_voice_ids` array; English: `am_liam,am_michael` |
| `--speaker-voice NUMBER=VOICE` | Override one speaker's voice. Repeat for multiple speakers. | No overrides |
| `--pronunciation-map PATH\|false` | Apply the selected pronunciation dictionary, rebuilding from original text. `false` disables automatic dictionary loading. Relative paths resolve against cwd. | Discover the movie’s `.language-config.json` if present; otherwise no map |
| `--model-path DIR` | Local files for the selected synthesis model. | Selected model's directory in config; `models/kokoro-82m` for the default model |
| `--global-config PATH` | Application configuration JSON. | Packaged `config.json` |
| `--device DEVICE` | `cuda` or `cpu`. Required GPU dependencies are checked during setup. | `cuda` |
| `--speed NUMBER` | Speaking rate multiplier, `0.5`–`2.0`. `1.2` is faster; `0.8` is slower. Use numbers, not percentage strings. | `1.0` (100%) |
| `--stop-on-prep-error [true\|false]` | Prepare/check all input text in memory before synthesis; stop on preparation diagnostics such as unspoken digits. Bare flag means `true`; `false` allows residual-digit warnings. | `true` |
| `--auto-speedup [true\|false]` | Regenerate overrunning passages at a higher speed before assembling aligned audio. Bare flag means `true`. Requires aligned timing. | `false` |
| `--retry-speedup [true\|false]` | Allow up to three speed adjustments per passage instead of one. Requires `--auto-speedup`; bare flag means `true`. | `false` |
| `--speedup-max FLOAT` | Maximum total speed for automatic adjustments, including retries. Range 0.5–2.0; must be at least `--speed` when auto-speedup is enabled. | `2.0` |
| `--audio-bitrate RATE` | AAC bitrate. `125`, `125k`, `125K`, and `125000` mean 125 kb/s. Bare integers <=1000 mean kb/s; larger ones mean bits/s. | Source audio bitrate from JSON; otherwise 125 kb/s |
| `--timing MODE` | `aligned` inserts source pauses and shifts overlapping passages later; `sequential` ignores source positions. Speech is never cut to fit. | `aligned` |
| `--max-segments N` | Render only the first N input segments; preparation still checks the whole selected input. | All segments |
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
python -m video_audio_translator synthesize --input media/documentary_generated/documentary.en.translation.json --voice liam --speed 1.0 --auto-install
```

Writes `documentary.en.voices.m4a` and its report beside the input.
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
python -m video_audio_translator translate --input media/documentary_generated/documentary.en.translation.json --target-language ru --auto-install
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
For voices requiring numbers written as words (currently Silero Russian and Piper
Ukrainian), synthesis checks the final backend-prepared text for remaining digits.
All text for the complete selected input is prepared in memory before loading the
synthesis engine, reading cached clips or creating audio. This includes passages
beyond a `--max-segments` preview; explicit time-range selection still limits the
input being checked. By default, **`--stop-on-prep-error true`** stops immediately
if digits remain, with **ERROR [UNSPOKEN_DIGITS]** and no new narration generated.
The same flag is available in `run` and the main GUI, inheriting
`defaults.synthesize.stop-on-prep-error` through normal config precedence.

Use `--stop-on-prep-error false` to continue despite residual digits. In that case,
**WARNING [UNSPOKEN_DIGITS]** appears after synthesis output and again at the end
of `run`. Details are saved beside the narration in
`<narration-stem>.warnings.log`: passage number, source segment IDs/timestamps,
remaining digit tokens, original text and final synthesis text. Search for
`UNSPOKEN_DIGITS`. The log appends dated preparation-check entries; a clean rerun
records that no digits remain. The timing JSON also stores
`processing.warnings.synthesize`, with the checked/rendered scope under
`speech_preparation_check`. Changing the stop flag does not invalidate cached clips.
Invalid prepared text or unsupported characters remain fatal even with the flag
set to false, and are logged as **PREPARATION_ERROR** before inference.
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
`defaults.synthesize.pronunciation-map`. If neither is supplied, it discovers the
movie's shared `.language-config.json` at the default path described below when
that file contains pronunciation dictionaries. It inserts `prepare-speech` after translation,
adding `synthesis_text` directly to the translated JSON without an overwrite prompt,
then passes that same JSON to synthesis without passing the map.
With `--skip prepare-speech`, synthesis requires saved `synthesis_text` in that JSON;
the map file is unnecessary for that skipped stage. Without a map, preparation
is omitted. Standalone `synthesize` uses an explicit or configured map, otherwise
looks for the movie's standard `.language-config.json`. A missing discovered file
means no map; `--pronunciation-map false` disables lookup. `run` also accepts false
to disable automatic map preparation. When no map is loaded, saved segment
`synthesis_text` takes precedence over `text`. Pronunciation helpers are optional:
an empty map or a missing language dictionary applies no replacements. Explicitly
selected missing files and invalid maps still fail before inference. The TTS engine's
unsupported-character checks still apply. `validate-config` checks configured map paths too.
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
`--speed A`, first calculated as **current speed × (1 + overlap fraction)**,
then corrected once using the selected model’s dynamic speed settings, just like
automatic adjustment. For example, Kokoro at speed `1.0` with 10% overlap has
a candidate of `1.1`; its lookup correction of `1.06` suggests `--speed 1.166`.
Silero applies its configured fixed factor of `1.01` instead.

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
python -m video_audio_translator synthesize --input media/documentary_generated/documentary.en.translation.json --auto-speedup --auto-install
```

Each passage first uses your requested `--speed`. If it would overrun the next
passage when placed at its own intended source start, it is regenerated **once** at
**current speed × synthesized duration / available source window**,
then corrected using the TTS model’s configuration and capped at `--speedup-max`
(default `2.0`).
The source window runs from this passage’s source start to the next passage’s
source start. Kokoro uses an interpolated speed correction table; Silero uses
a fixed factor of `1.01`. Models without a correction use the proportional
calculation directly. Delay inherited from previous passages is excluded: a passage
that fits its own window is not accelerated merely because it starts late.
If the adjustment does not shorten the audio, the shorter version is retained.
Small remaining overlaps do not trigger another adjustment by default.

For repeated attempts, add `--retry-speedup` (or `--retry-speedup true`) alongside
`--auto-speedup`. This allows up to three adjustments per passage, using its
current selected speed and measured duration for subsequent attempts. Each
correction is looked up using the **total candidate speed**, rather than the
incremental multiplier. For Kokoro, candidates above `1.46` or lookup values
at or below `1` receive no additional correction.

Limit all automatic adjustments with `--speedup-max 1.25`, for example:

```sh
python -m video_audio_translator synthesize --input media/documentary_generated/documentary.en.translation.json --auto-speedup --retry-speedup --speedup-max 1.25
```

Set the persistent default under `defaults.synthesize` in `config.json`:

```json
"speedup-max": 1.25
```

`run` inherits this default; an explicit `--speedup-max` overrides it. This caps
the total speed after model correction, including the first adjustment and every
retry. Residual overruns shift later speech to preserve the text. The limit does
not restrict manually requested speeds when automatic adjustment is disabled.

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
Full-length muxing copies packets unless `--white-noise` is enabled. Selecting a time range encodes the selected
picture and audio to make cuts between keyframes accurate. It does not embed subtitles.

White noise defaults to `0.00001` through `defaults.mux.white-noise`; use `--white-noise 0` to disable it or supply another level to try keeping Bluetooth speakers awake between narration blocks. This level is not guaranteed to be inaudible or to keep every speaker awake; test your device. Noise is limited to five minutes of each continuous digital-silence pause; the rest stays silent. The five-minute sample stays in memory, and the temporary encoded track is deleted afterwards. The supplied narration file is preserved.

Add `--with-text PATH` to render an existing translated visual JSON while attaching
the narration. This encodes the picture once and copies the replacement AAC and
other audio tracks. It uses the same rendering and review rules as
`translate-video-text --translated-audio`; both entry points remain available.
This assembly step performs no OCR, translation or speech synthesis.

Preparation runs without percentage progress. The **Rendering visual text**
timer starts after patch preparation and worker initialization. Progress
updates only when the completed integer percentage increases.

| Argument | Description | Default |
| --- | --- | --- |
| `--from TIME` | Start time in seconds or `HH:MM:SS` (fractional seconds accepted). | `0` |
| `--to TIME` | Exclusive end time; stop at input end if larger. Cannot combine with `--sequence-length`. | Input end |
| `--sequence-length TIME` | Duration from `--from`, in seconds or `HH:MM:SS`. Cannot combine with `--to`. | None |
| `--input PATH` | Original video. | Required |
| `--white-noise [VOLUME]` | Add white noise to digital silence, at most five minutes per continuous pause. Linear peak amplitude from 0 to 1; bare flag uses the configured default. Re-encodes narration. Also available on `run`, inheriting `defaults.mux.white-noise`. | `defaults.mux.white-noise` (`0.00001`); `0` disables |
| `--audio PATH` | Replacement AAC audio in M4A, normally produced by `synthesize`. | Required |
| `--with-text PATH` | Prepared translated visual JSON to render while replacing audio. Must match the input video and `--language`. Writes an adjacent `.render.json` report. | None |
| `--render-threads N\|PERCENT` | Independent video-chunk processes with `--with-text`; try `4` or `75%`. Each process decodes, paints and encodes with one native codec thread. `1` uses sequential rendering with automatic codec threading. | 75% of available logical CPUs, rounded down; minimum 1 |
| `--font NAME_OR_PATH` | Configured font name or file for visual text when using `--with-text`. | Visual rendering configuration, then system font |
| `--text-background-sampling single\|grouped` | Sample overlapping rendered text backgrounds together on each frame, or independently with `single`. Used with `--with-text`. | `grouped` |
| `--text-motion-distance-percent N` | With `--with-text`, maximum relative text distance for motion matching between consecutive OCR samples. At `0`, compare normalized strings directly. | `video-translation.text_motion_distance_percent` (`3`) |
| `--text-motion-max-position-percent N` | With `--with-text`, reject motion pairs exceeding this top-left displacement on either axis, relative to video width/height. The limit is inclusive; `0` allows stationary matches only. | `video-translation.text_motion_max_position_percent` (`15`) |
| `--render-text-motion [true\|false]` | With `--with-text`, animate text positions and interpolate colors between motion anchors. `false` uses saved static positions and visibility, skipping motion matching and anchor-color preparation. | `true` |
| `--hide-text-for-review [true\|false]` | With `--with-text`, hide overlays with unresolved blocking review flags. Rejected/excluded regions always stay hidden. | `false` |
| `--output PATH` | Final MP4 path. | `<audio-folder>/<original-video-stem>.<language>.video.mp4` |
| `--language CODE` | Override narration language for the audio track tag and default filename. | Adjacent synthesis report's language, otherwise `en` |
| `--global-config PATH` | Application configuration JSON. | Packaged `config.json` |
| `--audio-stream N` | Original zero-based audio track to replace and use for timing alignment. Overrides the recorded selection. | `source.audio_stream` from the narration's adjacent JSON report; otherwise `0` |
| `--overwrite [true\|false]` | Replace existing output; original video/audio inputs remain protected. Bare flag means `true`; explicit `false` refuses replacement. | Ask interactively if output exists; otherwise fail with guidance |
| `--verbose` | Show debug logs and error tracebacks. | Disabled |
| `--auto-install [true\|false]` | Authorize missing media dependencies. Bare flag means `true`; `false` declines. | Ask interactively; otherwise fail with guidance |
| `--pause-on-error MODE` | `auto` pauses on interactive errors; `never` disables pauses. | `auto` |
| `-h`, `--help` | Print command help and exit. | — |

**Example — assemble English video from existing narration:**

```sh
python -m video_audio_translator mux --input media/documentary.mp4 --audio media/documentary_generated/documentary.en.voices.m4a --language en --auto-install
```

**Example — assemble reviewed visual text and narration together:**

```sh
python -m video_audio_translator mux --input media/documentary.mp4 --audio media/documentary_generated/documentary.en.voices.m4a --with-text media/documentary_generated/documentary.en.visuals.json --language en --output media/documentary_generated/documentary.en.video.mp4
```

`--from`, `--to` and `--sequence-length` can select a covered portion of the visual
JSON. A partial visual JSON requires a range within its saved coverage. Input JSON,
video and narration remain unchanged. Video and render report each follow the
normal overwrite controls. Only media decoding and image/font dependencies are
needed; missing packages follow `--auto-install` consent.

Writes `media/documentary_generated/documentary.en.video.mp4`. For packet-copy muxing, the video codec must be compatible
with MP4. Retained audio codecs must be compatible in both modes. Existing subtitle/data tracks are omitted. Unequal audio/video durations
are preserved for full-length muxing: speech is not trimmed and the picture is not extended.
An explicit time range cuts both picture and narration at the selected boundaries. If narration
outlasts the picture, playback after the last frame depends on the player.

The track chosen during transcription is stored as `source.audio_stream` in JSON
and carried through translation into the synthesis report beside the M4A.
`mux` reads that report automatically. If no selection is recorded, it uses track
0. Use `--audio-stream N` to override it, including when media files have moved
and their paths no longer match the report.
This also applies when supplying a separately rendered or renamed video: confirm
its replacement track with `--audio-stream N`. The narration language is resolved
independently from the report's `language`, so Russian narration automatically
produces a `.ru.mp4` filename and Russian audio tag. `--language` or a configured
`defaults.mux.language` overrides the report; the shipped default is null.

For example, if track 0 contains music and track 1 contains narration, transcribe
track 1 and mux will replace track 1 while retaining track 0. These remain
**separate audio tracks**: most video players play one at a time. Hearing music
and narration together requires mixing them into one track; mux does not mix.

### translate-video-text

`translate-visual-text` is an alias of this command, using the same configuration defaults.

Auto merge runs immediately after OCR by default, before frame grouping and translation.
Automatic merges respect changes in which fragments are present. A number or word
that continues into the next frame can join that frame's label without keeping the
entire previous label visible. Remaining fragments stay visible outside merged
intervals. Existing saved merges are regenerated by **Rerun OCR** on affected frames.
It scans enabled regions chronologically, merging connected candidates within the same
frame when both overlap thresholds match. Merges create sequential `m-00001` elements;
originals remain in the JSON with `merge_hidden: true` for later splitting.
Translation includes merged elements and their hidden originals. Rejected or disabled
regions are skipped unless `--translate-rejected true` is supplied; their inclusion
and merge visibility decisions remain unchanged. An explicit
`--hide-text-for-review` still skips unresolved low-confidence/ambiguous OCR.

Merge an existing OCR or translated JSON without running OCR, translation or rendering:

```powershell
python -m video_audio_translator translate-visual-text --merge-existing movie.en.visuals.json --overwrite
python -m video_audio_translator translate-visual-text --merge-existing movie.en.visuals.json --output merged.json --ocr-auto-merge-horizontal-overlap 15px --ocr-auto-merge-vertical-overlap=-8px
python -m video_audio_translator translate-visual-text --merge-existing movie.de.visuals.json --output phrases.json --ocr-intelligent-phrase-merge --ocr-phrase-merge-horizontal-distance 5% --ocr-phrase-merge-vertical-tolerance 1%
```

The first form updates the input in place; `--output` selects another JSON. Standard
overwrite approval applies. CLI merge settings, including configured defaults, are
saved with the resulting JSON. For fresh OCR, the scan reads merge crops while each
sample is in memory. Before frame families are built, workers check each distinct
set of co-visible candidate tracks once. Six samples with the same candidates
therefore need one merge decision. The merge uses the earliest sample with a
captured reading for the final rectangle. If none exists, it uses the
constituent text in reading order. Existing-file merges use the same workers and
read new crops from the original video. Existing visible merged elements participate
as candidates; their constituent history is retained. Use `--ocr-auto-merge false` to disable merging.
For each sampled frame, an OCR element more than 95% contained in a larger active
element is excluded for that interval before merging. It remains available for
review and can be accepted again. The context menus offer Accept, Reject, Hide and
Unhide actions as applicable to the selected elements.

For German → English → Russian, first create and review the English visual JSON.
Reuse it with English selected as the source language:

```powershell
python -m video_audio_translator translate-video-text --input media/documentary_generated/documentary.en.visuals.json --source-language en --target-language ru --stop-after translate
```

The resulting `documentary.ru.visuals.json` stores English as corrected source text
and Russian as target text. Raw German OCR, observations and frame OCR remain
unchanged. Review candidates do not block this command. Outdated or pending English
translations are reused with a console warning. Regions without saved English text
retain their original language and inclusion decision, skip translation, and leave
the original video text visible without a target overlay. Native English regions
use their source text. Use the same time-range arguments
as the existing visual JSON when processing a range.

After editing English text in the Russian file, sync back:

```powershell
python -m video_audio_translator translate-visual-text --mirror-back --input media/documentary_generated/documentary.ru.visuals.json --output media/documentary_generated/documentary.en.visuals.json
```

This detects English as the unique shared language and copies English source
text into English target fields. By default, only text is synced for matching
track IDs; destination inclusion/review flags, layout, regions and parent/child
families stay unchanged. Mismatched region IDs stop the operation before saving.
Text-dependent translation status, dictionary metrics
and frame text lengths are updated as needed.

Add `--mirror-attributes` alongside `--mirror-back` to also sync inclusion (Incl.),
review flags, technical layout attributes and parent/child families.
To explicitly sync added/deleted regions, also add `--mirror-added-deleted-regions`;
this requires `--mirror-attributes`. New regions use their original
German OCR as destination source text. All modes preserve existing German source
text and raw OCR in the destination.
Files must describe the same media and range. Ambiguous shared languages, pending
target translations and new regions lacking original-language evidence fail
before saving. Save and close active review sessions before mirroring.
`--mirror-back` authorizes destination replacement without prompting, including
in scripts. Explicit `--overwrite false` still refuses replacement.
With `--mirror-added-deleted-regions`, a destination containing more merged or
manually created text regions than the source requires a separate safety
confirmation, even with `--overwrite`. Hidden and excluded regions count too;
regions that are both manual and merged count once. Enter, No or EOF cancels.
Noninteractive runs stop without reading stdin when this confirmation is needed.

Mirroring a translated file back to its original OCR JSON copies corrected source
text, including native secondary-language regions. Added source regions can be
copied with `--mirror-attributes --mirror-added-deleted-regions`; their declared
source-language text is retained without requiring raw OCR for manually added regions.
Sub-microsecond rounding differences in saved timeline metadata are tolerated.

The GUI's **translate-video-text** form exposes **mirror-back**, **mirror-attributes**,
**mirror-added-deleted-regions**, **input**,
**output**, **source-language**, **ocr-output** and **translation-output**;
input suggestions include visual JSONs and videos.

Translate text embedded in a video, including moving labels and complex
backgrounds, using readable solid text boxes. This is an independent three-stage pipeline:
**OCR and review → translate unique text blocks → render continuous overlays**.
It does not run speech transcription or synthesis and is not automatically enabled
by `run`. Use the narration generated by `synthesize` with `--translated-audio`
to combine visual translation and audio replacement in a single output pass.

```powershell
python -m video_audio_translator translate-video-text --input media/documentary.mp4 --source-language de --target-language en --video-translation-interval 1 --sequence-length 30 --auto-install
```

OCR and visual rendering use CPU. CLI text translation defaults to CUDA; use
`--translation-device cpu` for CPU execution. Review-GUI translation uses CPU. First use offers the optional packages and OCR model
files through the usual setup prompts. For manual package installation, use
`python -m pip install -e ".[video-text]"`. Existing GPU ONNX Runtime installations
are accepted by automatic dependency checks; do not install a second ONNX Runtime
distribution alongside one already used for synthesis.

| Argument | Description | Default |
| --- | --- | --- |
| `--from TIME` | Start time in seconds or `HH:MM:SS` (fractional seconds accepted). | `0` |
| `--to TIME` | Exclusive end time; stop at input end if larger. Cannot combine with `--sequence-length`. | Input end |
| `--sequence-length TIME` | Duration from `--from`, in seconds or `HH:MM:SS`. Cannot combine with `--to`. | None |
| `--input PATH` | Original video or saved visual JSON. JSON input automatically skips OCR; rendering uses the recorded video path. | Required unless `--merge-existing` is used |
| `--merge-existing PATH` | Merge an existing visual JSON in place or into `--output`. New merge crops use OCR from the original video; no translation or rendering is performed. | Disabled |
| `--ocr-auto-merge [true\|false]` | Automatically merge matching regions immediately after OCR. | `true` |
| `--ocr-merge-workers N\|PERCENT` | Worker processes for merging OCR tracks, including existing JSON. Use `1` for serial processing. The `run` command inherits `defaults.translate-video-text.ocr-merge-workers`, with local project settings overriding global settings by default. | `75%`, capped by available CPUs and independent groups |
| `--ocr-auto-merge-horizontal-overlap NUMBERpx\|NUMBER%` | Minimum horizontal overlap; `%` uses frame width. Negative values allow gaps; bare numbers use pixels. | `-1.2%` |
| `--ocr-auto-merge-vertical-overlap NUMBERpx\|NUMBER%` | Minimum vertical overlap; `%` uses frame height. Negative values allow gaps; bare numbers use pixels. | `-1.2%` |
| `--ocr-intelligent-phrase-merge [true\|false]` | Ask Codex to group eligible same-line text across wider gaps and automatically merge accepted groups. Set false to skip Codex. | `true` |
| `--ocr-phrase-merge-horizontal-distance NUMBERpx\|NUMBER%` | Maximum gap between neighboring elements, in pixels or as a percentage of frame width. Bare numbers use pixels. | `5%` |
| `--ocr-phrase-merge-vertical-tolerance NUMBERpx\|NUMBER%` | Maximum top and bottom edge differences from the leftmost element, in pixels or as a percentage of frame height. Bare numbers use pixels. | `1%` |
| `--merge-remove-hyphen [true\|false]` | Remove attached trailing hyphens during merging. | `true` |
| `--merge-dictionary-check [true\|false]` | Require dictionary acceptance before removing a hyphen; includes the movie language config. | `true` |
| `--merge-auto-translate [true\|false]` | Save the GUI auto-translate-after-merge setting in visual JSON. Pipeline translation follows stage selection. | `true` |
| `--output PATH` | Rendered MP4; with `--regroup`, destination JSON; with `--mirror-back`, existing JSON to update. | `<input-folder>/<stem>_generated/<stem>.<target>.visuals.mp4`; regroup defaults to input |
| `--regroup` | Rebuild saved frame families only, without OCR, translation or rendering. Normal overwrite approval applies, including in-place updates. | Disabled |
| `--mirror-back` | Sync shared source text for matching track IDs from `--input` into existing `--output`. Authorizes replacement without prompting. No inference; cannot combine with `--regroup`. | Disabled |
| `--mirror-attributes` | With `--mirror-back`, also sync inclusion (Incl.), review/layout attributes and parent/child frame families. Region IDs must still match. | Disabled |
| `--mirror-added-deleted-regions` | Explicitly allow added/deleted region IDs to follow the input's layout. Requires `--mirror-back --mirror-attributes`; otherwise mismatches abort before saving. | Disabled |
| `--ocr-output PATH` | Output path for editable source visual-text JSON when running OCR. | Same folder, `<stem>.<source>.visuals.json.gz` |
| `--translation-output PATH` | Editable translated visual-text JSON. | Same folder, `<stem>.<target>.visuals.json.gz` |
| `--translated-audio PATH` | Optional AAC/M4A narration to replace the selected original audio track during rendering. Other audio tracks are copied. | None; copy original audio |
| `--render-threads N\|PERCENT` | Independent video-chunk processes; try `4` or `75%`. Chunks are concatenated without another video encode; audio is attached once. `1` uses sequential rendering. | 75% of available logical CPUs, rounded down; minimum 1 |
| `--audio-stream N` | Zero-based original audio track to replace; requires `--translated-audio`. | Narration report's `source.audio_stream`, otherwise `0` |
| `--source-language CODE` | Explicit OCR language, or the primary source/saved target language to read from reused JSON. The shipped OCR model declares `de`, `en`, `fr`, `it`, `es`, `pt`, `nl`. | `de` |
| `--secondary-source-language CODE` | Optional second source language. Select the more plausible language per block using dictionary evidence. Must differ from primary. | None |
| `--target-language CODE` | Translation/rendering language; source and target must differ. | Required except with `--stop-after ocr`, `--regroup` or `--mirror-back` |
| `--video-translation-interval SECONDS` | Positive time between OCR samples, with milliseconds using `.` or `,` (for example `0.125` or `0,125`). Actual samples use available video frames. | `1` |
| `--similar-frame-parent-position N`, `--parent-position N` | Choose the 1-based member of each similar-frame group as its parent. Groups use paired rectangle position and text checks. | `2`, configurable under `video-translation.similar_frame_parent_position` |
| `--family-builder static\|dynamic` | Choose a fixed first-frame reference or chain consecutive matching frames when building families. | `dynamic`, from `video-translation.family_builder` |
| `--lookahead-seconds N` | Family comparison window; dynamic mode never extends past this limit. | `60`, from `video-translation.similar_frame_lookahead_seconds` |
| `--minimum-frames N` | Minimum following samples compared in static mode; may extend its time window. Ignored in dynamic mode. | `60`, from `video-translation.similar_frame_minimum_frames` |
| `--position-threshold PERCENT` | Average rectangle corner difference as a percentage of frame width/height, from 0 to 100, for either grouping method. | `3`, from `video-translation.similar_frame_position_percent` |
| `--count-threshold PERCENT` | Rectangle count difference tolerance; also requires coverage strictly above `100 - tolerance` (zero requires all boxes). | `20`, from `video-translation.similar_frame_count_percent` |
| `--family-text-threshold PERCENT` | Maximum text difference for each coordinate-matched box; `100` disables this check. Separate from text harmonization. | `10`, from `video-translation.similar_frame_text_percent` |
| `--ocr-backend NAME` | Registered OCR adapter. | `rapidocr` |
| `--ocr-auto-reject [true\|false]` | After merging/suppression, reject OCR below 80% confidence with dictionary coverage below 20%; coverage from 10% to below 20% remains flagged for review. Missing dictionary scores do not trigger rejection. Bare/blank enables. Also available on `run`. | `true` |
| `--ocr-auto-correct [true\|false]` | Send remaining unreviewed, included text to a correction backend. Corrections use the manual-edit text field; original OCR stays unchanged. Bare/blank enables. Also available on `run`. | `true` |
| `--ocr-correction-backend NAME` | Registered correction adapter, independent of the translation backend. Also available on `run`. | `codex` |
| `--ocr-correction-backend-option KEY=VALUE` | Repeatable typed correction settings include `context`, `model`, `effort`, `retry_effort_1`, `retry_effort_2`, `executable`, `timeout`, `max_input_tokens`. Also available on `run`. | Initial effort `low`, retries `medium` and `high` |
| `--ocr-model-path PATH` | Local OCR model directory. | `models/pp-ocrv5-latin` |
| `--ocr-scan-workers N\|PERCENT` | Processes that decode and scan separate time ranges in parallel. Use `1` for a single scan process. Also available on `run`. | `75%`, capped by available CPUs and the number of samples |
| `--ocr-threads N\|PERCENT` | CPU inference threads per OCR process, capped by the CPU budget per worker. Also available on `run`. | `75%`, configured under `defaults.translate-video-text.ocr-threads` |
| `--ocr-rotation ANGLES` | Extra recognition for tall detected text crops. Use `"90,270"` (equivalently `"90,-90"`), a single direction, or `none` to disable. Horizontal/vertical regions stay separate; translated overlays preserve the selected orientation. | `"90,270"`, configured under `defaults.translate-video-text.ocr-rotation` |
| `--ocr-auto-concat [true\|false]` | Join leading/trailing single-letter OCR fragments when dictionary evidence supports the combined word, for all orientations. Preserve digits, punctuation boundaries and common intact words. Keep raw OCR and correction evidence. | `true`, configured under `defaults.translate-video-text.ocr-auto-concat` |
| `--ocr-backend-option KEY=VALUE` | Repeatable typed OCR settings: `text_score` and `box_thresh` (fractions, default `0.5`). `threads` accepts a count (1–64) or a CPU percentage. An explicit `--ocr-threads` wins. | None |
| `--ocr-review-confidence FRACTION` | Confidence below which OCR needs review or a confirming higher-confidence crop retry. Accepts `0`–`1`; e.g. `0.9` means 90%. | `video-translation.ocr_review_confidence` (`0.85`) |
| `--ocr-save-review-frames all\|parent\|none` | Save full-frame review JPEGs: `all` saves each actual OCR event; `parent` saves family parents and ungrouped samples; `none` saves no full frames. Text crops are retained. | `all`, configurable under `defaults.translate-video-text.ocr-save-review-frames` |
| `--ocr-min-length N` | Automatically discard blocks with fewer than N letters/digits, retaining JSON entries and review images; `0` disables. Whitespace/punctuation do not count. | `3` |
| `--ocr-include REGEX` | Require a regex match to include OCR text. The default requires an ASCII letter, excluding number-only detections. `false` or `""` disables this rule; minimum length remains independent. | `[a-zA-Z]` |
| `--ocr-include-stage single\|merged` | `single` tests each detected block before merging. `merged` tests final merged blocks and final unmerged blocks, allowing numbers to join a label containing letters. | `single` |
| `--translation-backend NAME` | Existing registered text translation adapter. | Configured translation backend |
| `--translation-model-path PATH` | Local translation model directory. | Resolved language-pair directory |
| `--translation-backend-option KEY=VALUE` | Repeatable translation settings, as in `translate`. | None |
| `--translation-device cpu\|cuda` | Text translation hardware. | `cuda` |
| `--batch-size N` | Maximum translation batch size. | `4` |
| `--text-correction-translation-threads N\|PERCENT` | Maximum concurrent OCR correction or visual translation requests. | `1` |
| `--translate-rejected [true\|false]` | Include rejected/disabled visual elements in translation; available in `run` too. | `false` |
| `--font NAME_OR_PATH` | Configured font name or file with glyphs for the target language. | Configured font, then Arial/DejaVu Sans |
| `--text-background-sampling single\|grouped` | Share one median background across the corners and border midpoints of overlapping rendered elements on each frame. Chains of overlaps form one group. `single` retains independent sampling. | `grouped` |
| `--text-motion-distance-percent N` | Maximum relative Levenshtein distance (0–100%) for matching moving text between consecutive OCR samples. At `0`, use exact strings after normalizing line breaks. Also available on `run`. | `video-translation.text_motion_distance_percent` (`3`) |
| `--text-motion-max-position-percent N` | Maximum top-left displacement per axis between consecutive OCR samples, relative to video width/height. Reject pairs exceeding either limit. Also available on `run`; `0` allows stationary matches only. | `video-translation.text_motion_max_position_percent` (`15`) |
| `--render-text-motion [true\|false]` | Animate text positions and interpolate motion colors. `false` uses saved static positions and visibility. Also available on `run`, which inherits this command's default. | `true` |
| `--hide-text-for-review [true\|false]` | Restore review filtering: skip low-confidence/ambiguous unaccepted OCR during translation and hide overlays with unresolved blocking review flags. Bare flag means `true`. | `false` |
| `--glossary PATH` | UTF-8 JSON object mapping exact recognized blocks to accepted source-language corrections. | None |
| `--skip STAGE` | Reuse saved artifacts; repeat for `ocr`, `translate`, `render`. Skipped backends are not initialized. | None |
| `--stop-after STAGE` | Stop after `ocr`, `translate`, or `render`. | `render` |
| `--resume` / `--no-resume` | Reuse/reset matching OCR and translation caches. Independent of final-output replacement. | Enabled |
| `--overwrite [true\|false]` | Existing outputs: omitted asks interactively; bare/true replaces; false aborts. Scripts never prompt. | Ask |
| `--auto-install [true\|false]` | Consent for missing packages and model downloads. | Ask interactively |
| `--pause-on-error auto\|never` | Error pause behavior; scripts never pause. | `auto` |
| `--global-config PATH` | Application configuration. Uses `defaults.translate-video-text` and `video-translation` settings. | Packaged configuration |
| `--verbose` | Debug logging and exception details. | Disabled |

The correction stage uses Codex CLI (default model `gpt-6-luna`, effort `low`).
Install and sign into that CLI separately. Supply documentary context through
`--ocr-correction-backend-option "context=..."`, or explicitly use `context=none`.
When correction context is unset, supplied translation context is reused; correction
of an existing JSON can also reuse its recorded context. Use `--ocr-auto-correct false`
to keep OCR entirely local. Completed OCR and rejection decisions are saved before
correction, and successful requests are cached for resume if a later request fails.

Corrected text remains included and flagged for review. Model-classified junk is
excluded as a completed rejection without requesting review. User-reviewed text, rejected regions and suppressed
constituents are not sent. Dictionary-unavailable and predominantly numeric text
are not treated as zero dictionary coverage. Rejection thresholds live under
`ocr-auto-reject` in configuration; the correction backend and batch size live under
`ocr-correction`. Codex correction uses the same character-based batch sizing as
visual translation: short passages increase the default batch from 4 to up to 32,
targeting approximately 1,200 characters. The backend input-size limit still applies.

For review, stop after OCR (including the enabled quality steps):

```powershell
python -m video_audio_translator translate-video-text --input media/documentary.mp4 --source-language de --stop-after ocr
```

To run only correction on an existing OCR or translated visual JSON:

```powershell
python -m video_audio_translator correct-visual-text --input "media/documentary_generated/documentary.de.visuals.json" --backend-option "context=A documentary about ancient history" --overwrite
```

| Argument | Description | Default |
|---|---|---|
| `--input PATH` | Existing visual JSON. Required unless listing options. | Configured input or required |
| `--output PATH` | Separate output JSON. | Update input in place |
| `--backend NAME` | Registered correction adapter. | `ocr-correction.backend` (`codex`) |
| `--backend-option KEY=VALUE` | Repeatable correction options, including documentary context. | Backend configuration |
| `--list-backend-options` | List supported names/types without inference or input. | Disabled |
| `--resume` / `--no-resume` | Reuse matching requests and unchanged correction decisions, or reassess. | Enabled |
| `--overwrite [true\|false]` | Existing output approval, including in-place updates. | Ask interactively; scripts fail without approval |
| `--auto-install [true\|false]` | Package setup consent. Codex CLI installation remains manual. | Ask interactively |
| `--pause-on-error auto\|never` | Error pause behavior. | `auto` |
| `--global-config PATH` | Application configuration and `defaults.correct-visual-text`. | Packaged configuration |
| `--text-correction-translation-threads N\|PERCENT` | Maximum concurrent OCR correction requests. | `1` |
| `--verbose` | Debug logging. | Disabled |

This command runs neither OCR nor translation nor automatic threshold rejection.
In translated JSON, corrected source text retains the existing target text with
an outdated notice until it is translated again or accepted. Timing and raw OCR
are retained. Close the JSON in the review GUI before updating it externally.

After OCR, sampled frames are grouped using paired rectangle-position and text
matches. The default dynamic builder compares consecutive frames for up to 60
seconds. Groups are saved in the visual JSON and carried into translated JSON.
See the comparison of family creation, text harmonization and review search below.

Use `--ocr-save-review-frames none` to avoid exporting full-frame review pictures,
or `parent` to save only family parents and ungrouped samples. Text crops remain
available. The visual JSON records this choice. Review uses referenced JPEGs
first for `all` (also the default for older JSON without this metadata), then
extracts from the original video if the file is missing. Null image references
go straight to video without a disk search. `parent` and `none` use video by default.
Review can load missing context pictures from the original video;
when neither is available it shows a message and keeps text review usable.

Repeated text is harmonized **before frame-family grouping** during a normal OCR run.
Small spelling and box differences become one text element with one fixed box over
the matching detections and short gaps between them. Harmonization uses its own
frame and elapsed-time limits. Gap-fill has separate limits and copies the stable
text box into every sampled frame strictly between matching detections when both
gap-fill limits allow it. Intervening
conflicting detections at the same position are disabled only within the bridged
interval. Changed digits, known scene cuts, different languages/rotations and
manual review decisions prevent automatic merging. Original OCR observations and
suppressed elements remain in the JSON.

To process an existing visual JSON, without OCR or model setup:

```powershell
python -m video_audio_translator harmonize-video-text --input "media/documentary_generated/documentary.en.visuals.json"
```

This writes `<input-stem>.harmonized.json`, containing the spanning elements and
their `disabled_element_ids` lists, and rebuilds frame families using stable geometry.
The original JSON is preserved. Existing output files follow normal overwrite rules.
In the review GUI, click **Recalculate harmonization…**, adjust thresholds, then **Recalculate**.
Analysis runs in the background and displays a JSON proposal. **Apply proposal**
saves the spans and rebuilt families as one undoable batch. Cancel leaves the file
unchanged. If edits or translations arrive during analysis, analyze again before
applying. Save/finish your text edits before starting this action.

Use **Show candidates in list** to inspect the proposal without applying it. The
**Harmonization candidates**, **Harmonization masters** and **Harmonization subordinates** filters show those
roles; masters/subordinates refer to applied groups. These filters bypass **Hide
children**, and disabled subordinates remain accessible. The **Harmonization**
column shows a role and group ID, such as `Master · H1`. Selecting an element
gives its visible group members a shared blue background while retaining their
review-status tags. Candidate proposals are session-only and expire when the
underlying review document changes.

A harmonization group requires at least two distinct text elements. Multiple
observations of one existing element (for example, one ID detected in 17 frames)
do not make it a group or candidate. Box jitter within that one element is recorded
separately as geometry stabilization, without an `H` group ID. Unchanging sampled
boxes do not cause its original polygon to be replaced. Recalculate to clean up
singleton groups produced by older versions.

Right-click an element and open **Harmonization → Define as master element**.
The clicked element supplies the text, translation and fixed box. When multiple
rows are selected, only those rows join the group. With only the clicked row
selected, all its detected group members join. The menu shows the affected count.
Changed digits, language or rotation cannot be joined. Use Ctrl/Shift selection
to choose a subset or combine elements manually. **Remove from harmonization
group** releases selected subordinates and adjusts the remaining span; **Dissolve
group** releases the entire clicked group. These actions rebuild frame families
in the background, use normal review persistence and form one Undo step each.
New groups store original timing, geometry and inclusion for exact release;
later source/translation edits remain intact. Older harmonized files recover
their original geometry/timing from saved OCR observations where necessary.

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Existing OCR or translated visual JSON | Required |
| `--output PATH` | Separate output JSON | `<input-stem>.harmonized.json` |
| `--text-position-percent N` | Maximum average corner-coordinate difference, normalized by frame width/height | `3` |
| `--text-difference-percent N` | Levenshtein edits divided by longer normalized text length, percent; comparison strips punctuation/symbols, replaces line breaks with spaces, collapses spaces and trims both ends; digits must match | `10` |
| `--text-harmonization-lookahead-frames N` | Maximum sampled-frame distance between matching detections when joining one stable text element | `999999` |
| `--text-harmonization-lookahead-seconds N` | Maximum elapsed time between matching detections when joining one stable text element; an extra 0.01 seconds is allowed for timestamp rounding | `10` |
| `--text-gap-fill-lookahead-frames N` | Maximum sampled-frame distance across a gap to add inferred detections to every intervening sampled frame | `999999` |
| `--text-gap-fill-lookahead-seconds N` | Maximum elapsed time across a gap to add inferred detections; an extra 0.01 seconds is allowed for timestamp rounding | `3` |
| `--overwrite [true\|false]` | Replace an existing output; omitted asks only in interactive terminals | Ask |
| `--verbose` | Enable detailed logging | `false` |
| `--pause-on-error auto\|never` | Pause after errors in an interactive terminal | `auto` |

All six threshold arguments also work on `translate-video-text`. Use
`--harmonize-text false` there to disable the automatic step (default `true`).
Application defaults live under `text-harmonization`; per-command argument defaults
remain under `defaults.<command>`. Saved harmonization settings are reused by the
standalone command and review dialog. Recalculation restores unreviewed automatic
groups to their saved original OCR elements, then matches them again with the new
thresholds and rebuilds frame families. It can split old groups or join additional
elements without rerunning OCR. Gap-fill separately records inferred per-frame detections
for each sampled frame strictly between matching observations when both configured
gap-fill limits pass. These entries are marked as inferred and do not alter the saved
raw OCR summary. Manually defined groups and groups with later review
edits remain protected. Inspect the proposal and use **Apply proposal** to save it;
Cancel leaves the JSON unchanged, and Undo restores the preceding result.

Frame family comparisons use included text elements that are visible in each frame.
Excluded and frame-hidden elements do not contribute rectangles or text; a frame
with no included visible elements counts as empty for family building.

Frame families and similar-text grouping serve different purposes:

| Rule | Frame-family creation | Automatic text harmonization | Text → similar texts review |
| --- | --- | --- | --- |
| Unit | Entire sampled frame | Repeated detections of one stationary label | Independent individual text elements |
| Default position tolerance | Below 3% | At most 3%, configured separately | Below 3% when position checking is enabled |
| Text check | Required for each paired rectangle; at most 10% difference | Required; at most 10% difference | Enabled by default; at most 3% difference plus 20% length tolerance |
| Search reference | Previous matching frame in dynamic mode; first frame in static mode | First text element, preventing accumulated position/spelling drift | Each selected reference compared independently with candidates |
| Time limits | Dynamic: 60 seconds from the starting frame; static: 60 seconds, extended if needed to compare 60 following samples | Each next detection must be within 10.01 seconds by default (10 seconds plus rounding tolerance) and the optional sampled-frame cap, which defaults to 999999 | No time limit or early stop at an intervening mismatch |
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

The default `--family-builder dynamic` compares the first sample with the next, then
each matching child with the following sample. The first mismatch completes the
family. Dynamic families stop at the lookahead limit (60 seconds by default),
without extending it for the minimum sample count. `static` preserves the original
fixed-reference algorithm. Both algorithms retain the configured parent position.
Consecutive sampled frames with no text elements form one family, regardless of
the lookahead window. A frame containing text ends that empty-frame family.

You can rebuild the groups on an existing OCR or translated JSON with custom
thresholds. The command updates the input by default and follows the usual
overwrite confirmation; `--output` can write a separate JSON.

```powershell
python -m video_audio_translator translate-video-text --regroup --input "media/documentary_generated/documentary.en.visuals.json" --family-builder dynamic --lookahead-seconds 60 --position-threshold 2.5 --family-text-threshold 10 --count-threshold 15 --parent-position 2 --overwrite
```

Add `--output "regrouped.en.visuals.json"` to keep the original JSON. Regrouping
preserves text, translations and review decisions; it replaces only family groups.
No target language, original video or model setup is needed. Static grouping also
accepts `--minimum-frames N`; dynamic grouping ignores this minimum. The existing
`group-similar-frames` command remains available with the same grouping controls.

Limit regrouping with `--from`, `--to` or `--sequence-length`, using seconds or
`HH:MM:SS` with `.` or `,` milliseconds. These refer to the JSON's saved frame
timestamps. The end is exclusive and capped at the JSON's duration; timestamps
and media are preserved. Families outside the interval are retained. Crossing
families lose their selected members, which are regrouped independently; remaining
families with fewer than two members are dissolved.

```powershell
python -m video_audio_translator translate-video-text --regroup --input "media/documentary_generated/documentary.en.visuals.json" --from "00:01:40.123" --to "00:02:00,456" --family-builder dynamic --parent-position 2 --overwrite
```

In **Review frames**, use **Regroup families…** at the bottom left. It is hidden
while **Copy -> selected** mode is active. Its dialog exposes the method, parent
position, lookahead, minimum frame count (enabled only for static), position/count
tolerances, and start/end times. Regrouping runs in the background, saves through
the review save queue, and supports **Undo**. The dialog remembers its
settings in the reviewed JSON.

In **Copy OCR to similar frames**, open the similarity settings to select
**Family / copy algorithm** (`static` or `dynamic`) and the dynamic time limit.
Dynamic search walks consecutive samples until a mismatch; copying passes the
updated first child's text/review decisions to the next selected child, and so on.
When the parent is inside the family, earlier children are visited backwards and
later children forwards, each starting from the parent. Automatic parent-edit
propagation uses the algorithm and time limit saved in each family's detection
metadata, falling back to the copy settings for older families without them.
The child-region matching thresholds come from the review settings. Dynamic
position matching compares each child with the preceding matched sample, using
original sampled rectangles even after earlier edits copied a different layout.
A mismatch stops that direction; the other direction proceeds independently.
Static copying continues to use the original parent for every
destination. These choices are saved per JSON when you apply the settings.

**Comparison text** selects `original` OCR (the default) or `corrected` current
source text for Levenshtein matching. Raw OCR evidence is retained in either case;
this choice does not change the separate exact-string rectangle pairing rule.

The OCR JSON records source text, timestamps/PTS, polygons and bounding boxes in
original-frame pixels, lines, confidence, background/foreground colors, and review
reasons. Its adjacent `.review` directory contains annotated sampled images and
text crops. If OCR was interrupted before writing its JSON, rerun with the same
settings. The default `--resume` uses the matching OCR cache, keeps existing review
images, and writes any missing images without `--overwrite`. When the video duration
is known, the app updates a single `.ocr-scan.json.gz` checkpoint after crossing each
3% mark. A restart can continue scanning from the last saved sample. The app also
saves the completed scan before merging, so an interruption after OCR can skip the
scan altogether. If there is no usable scan checkpoint, the app rebuilds tracks from
the beginning while reusing saved OCR readings. A nonempty review
directory outside this resume case still requires `--overwrite true` or a new
`--ocr-output`. To restart in place with a fresh cache, use `--no-resume --overwrite true`.
Future OCR runs use `f-000001` frame IDs/`f-000001.jpg` images and
`t-000001` text IDs (with `t-` crop filenames). Existing names remain readable.
Use [review-video-text](#review-video-text) to accept, edit or reject
regions in a local GUI. New tracks store direct `review_crop` and `review_image`
references; crop filenames include a content hash to preserve historical crops
when filtering changes track IDs. Existing ID-based crop names remain supported.
Manual JSON edits also work: correct `text`, disable unwanted blocks with
`enabled: false`, and set `reviewed: true` after resolving a flagged track. Keep
`raw_text` as the audit record. If adjusting geometry, update both `polygon` and
its enclosing `bbox`.
Source and translation dictionary coverage use local Hunspell-format dictionaries through Spylls.
The German dictionary recognizes inflected forms and compounds, including novel
combinations such as `Tischbeinkorrektur`. Coverage counts whole words equally;
`In ein@m Haus` has 66.7% coverage. Source and target checks split on whitespace,
Unicode punctuation (including hyphens, dashes, slashes, periods and brackets),
and `+`, `|`, `=`, `÷`, `×`. Internal apostrophes stay within words; embedded
`@`, `#`, `%` remain visible to the dictionary as potential OCR errors.
Outer punctuation/symbols are ignored. Pure numbers are not assessed words.
Names and technical terms can still be unknown; this check preserves the text.
The movie's shared language file is
`<movie-folder>/<movie-name>_generated/<movie-name>.language-config.json`.
It contains optional pronunciation `languages`, `dictionary_extension` (language
codes mapped to word lists), and `translation_extension` (multilingual objects,
such as `{"de":"Plasmafilament","en":"plasma filament","fr":"filament de plasma"}`).
Right-click selected text in either review editor to **Add to dictionary**.
In a translated JSON, right-click without selecting text to **Remember translation**;
phrases open an editable source/target dialog with **Save** and **Discard**.
Adding another language extends the matching object, preserving its other languages.
Both extension sections contribute words to dictionary checks, including hyphen
removal during merging. Remembered translations are reused for matching whole text.
The file is created on the first saved entry. The template
[examples/movie.language-config.json](examples/movie.language-config.json)
contains inactive examples under `_examples`, since JSON does not support comments.
Low coverage adds `low-dictionary-coverage` to **Needs review**. The separate source
and translation coverage filters show low scores. The GUI shows counts and unknown words. Translation
remains available for this flag so its result can help review. By default,
ambiguous and low-confidence OCR is also translated, and review flags do not
hide translated overlays. Enable `--hide-text-for-review` to restore acceptance
requirements. This option is available in the main GUI's `translate-video-text`,
`mux` and `run` forms (`run`: Visual Text step). It does not mark text as reviewed
or clear warnings. Rejected/excluded regions stay excluded in either mode.

Configure the check under `dictionary-review` in `config.json`:

| Setting | Description | Default |
|---|---|---|
| `enabled` | Enable dictionary coverage assessment. | `true` |
| `minimum_coverage_percent` | Flag coverage strictly below this percentage. | `80` |
| `numeric_skip_percent` | Skip assessment when digits divided by the full string length, including spaces and punctuation, is strictly above this percentage. | `75` |
| `maximum_word_length` | Longer tokens count as unknown without running compound lookup. | `64` |
| `engines` | Dictionary engines and their installation requirements. | Spylls `0.1.7` |
| `dictionaries` | Language-code mapping to engine, directory, filename stem and HTTPS file manifest. | German, English (US/GB), French, Spanish, Italian, Russian, Ukrainian, Portuguese (Portugal/Brazil), Hindi |

Missing packages and dictionary files use normal `--auto-install` consent. The
German dictionary is downloaded into `models/dictionaries/de-DE-frami`, alongside
its README and GPL license files. Loaded dictionaries and repeated word results
are cached. Other languages are explicitly marked unassessed until their dictionary
is configured; language selection still uses its existing frequency evidence.
Translation also assesses the target text after generation. To assess an existing
JSON without rerunning OCR or translation, open it in `review-video-text`: its
default opening check refreshes both metrics and saves them while preserving your
corrections and accepted/rejected decisions. Disable that check with
`--dictionary-check false`. See the [dictionary inventory](README_dev.md#dictionary-language-inventory)
for additional transcription-language resources and the Chinese limitation.

Set the usual threshold with `"ocr_review_confidence": 0.9` under
`"video-translation"` in `config.json`, or override one invocation with
`--ocr-review-confidence 0.9`. A non-null
`defaults.translate-video-text.ocr-review-confidence` overrides the processing setting;
an explicit CLI value wins over both. To apply a changed threshold, rerun with OCR
enabled: existing OCR cache entries are reused and review flags are rebuilt.
Using visual JSON as `--input` retains saved review decisions. The review threshold is separate from
the backend's `text_score`, which discards recognition results below its cutoff.

Short-text filtering happens before dictionary review and OCR crop retries.
At the default of three letters/digits, readings such as `8`, `d` and `©` are
automatically marked discarded, with their crops and context images retained.
Find them under **Rejected** in the review GUI and accept/edit them to restore
them. They are excluded from translation/rendering until accepted. Short real
labels such as `O2` are also filtered: use `--ocr-min-length 2`
to keep them, or `0` to disable filtering. Configure the default under
`defaults.translate-video-text.ocr-min-length`. Raw OCR cache results remain
reusable; changing this filter does not repeat matching inference. Visual JSON input
retains saved tracks, so rerun OCR to apply the new filter.

For mixed German/English frames, add `--secondary-source-language en`:

```powershell
python -m video_audio_translator translate-video-text --input media/documentary.mp4 --source-language de --secondary-source-language en --target-language en --ocr-min-length 3 --stop-after ocr
```

The OCR model reads both languages through its Latin recognition route; English
does not require a redundant second pass. Dictionary evidence selects English
when it is substantially more plausible, otherwise preferring the primary
language. This is a heuristic, **not a second OCR accuracy score**: names, short
words and shared terms may remain ambiguous. Each track stores `language` and
`language_evidence`; the GUI lets you override the selected language. Text already
in the target language is copied exactly into `translated_text`, without model
inference, and preserves its original video region without an overlay. This copy
also applies to review-filtered and excluded regions without changing their
inclusion or review decisions. Other languages use their configured translation pairs; unavailable
pairs fail before inference. Secondary-language models use configured directories;
`--translation-model-path` overrides the primary pair only. Saved secondary-language
settings are inherited when reusing JSON.

Continue without repeating OCR, including optional narration replacement:

```powershell
python -m video_audio_translator translate-video-text --input media/documentary_generated/documentary.de.visuals.json --target-language en --translated-audio media/documentary_generated/documentary.en.voices.m4a
```

To review translations before encoding, add `--stop-after translate`. Edit
`translated_text` in the translated JSON, then render with `--input documentary.en.visuals.json --skip translate`.
Use `--translation-output` to choose the new translation JSON destination.
Range-limited visual outputs include their effective range before `.visual` in default artifact names.
Visual JSON input inherits its saved time range unless you explicitly select a range.
Translation-only JSON input does not require the original video to be present.
Default outputs go beside the input JSON, named from its recorded video and target language.
`--sequence-length` replaces the former `--preview-seconds` flag.

Commands print progress only when the completed integer percentage increases,
including cached work. Unknown totals show one progress line and then completion.
Each progress line includes the current local time in 24-hour `HH:MM` format
immediately after the percentage, followed by elapsed time and ETA. The ETA shows
remaining seconds and the estimated local finish time, for example `2342s, 14:05`.
OCR, text translation and rendering each report percentage progress. OCR/rendering
use video timestamps relative to the picture start and the analyzed video duration;
previews use the shorter preview range. OCR also shows calls, tracks and reused
cached samples. Translation counts unique blocks, including cached results. If
video duration is unavailable, OCR shows unknown percentage and ETA until completion.
Video percentages stay below 100% until completion.

Unchanged samples reuse OCR, with periodic rechecks; translations are cached once
per unique accepted block and model/settings/language identity. Cheap thumbnail
and region comparisons refine first appearance and detect changes. A persistent
block is one continuous interval, rendered on every output frame. A moving block
keeps a fixed box until its next sampled position replaces it, without a blank gap.
The original lettering may move outside the box between samples. Detected cuts and
replacement text end the previous overlay. Text shorter than the sampling interval can
still be missed. Decrease the interval when brief labels matter. Video decoding
and final encoding still process the video stream.

Background estimation samples eight areas per polygon: its four corners and the
midpoint of each of its four borders. It prioritizes patches just outside, groups
similar colors to tolerate compression, and falls back to inside patches when
outside patches disagree. Exact background matching is optional: the opaque box
uses the estimate even on complex backgrounds. The configured foreground palette
supplies a contrasting color, with black/white fallback if needed. Movement,
background uncertainty and angled source lettering are informational notes and
do not block rendering. Translation first wraps/shrinks within its original region.
If it still does not fit, the font stays at the configured `minimum_font_size`
(default 10 pixels) and the box grows by the smallest fitting equal amount on all
four sides. At frame edges, growth moves to the opposite side; the box stays within
the frame. The render report records enlargement, font size and final box bounds.
After fitting, surplus vertical space is removed around the lettering while
retaining padding. Overlap prevention uses the tighter boxes, with or without
labels; clearing the original text uses its full source area separately.
Text that cannot fit even in the full frame or has missing glyphs can still
leave the original region unchanged. With `--hide-text-for-review`, unresolved
blocking review flags also preserve the original region. Text is never silently
clipped. Manual acceptance can resolve OCR review flags; inspect the preview.

The initial renderer supports one unrotated, even-sized, ordinary 8-bit video
stream. Translations are horizontal boxes at sampled positions, without continuous
motion or perspective tracking. It re-encodes video to H.264/yuv420p,
preserving presentation timing, and copies retained audio packets. MP4-incompatible
audio codecs fail clearly. Subtitle/data streams are omitted. Full renders keep
all narration even if it extends past picture; previews trim audio to the preview
end at packet boundaries. Continuous motion/perspective tracking, inpainting, HDR,
and exact style reconstruction require further work.

### review-video-text

Visual review accepts plain `.json`, compressed `.json.gz`, and the app's
`.review.sqlite` workspaces. Edits save to SQLite while the reviewer is open.
On normal close, the app exports gzip JSON at level 1 and removes the workspace
after verifying the export. If review is interrupted, reopen the original file
or select its workspace to recover committed edits. When reviewing an older
plain JSON file, the app writes a compressed sibling. If that name already
exists, it chooses a separate `.reviewed.json.gz` name.

Use **Undo** and **Redo** in the text or frame reviewer to step through the
last 20 saved review actions. A merge or an edit propagated to child frames
counts as one action. Making a new edit after undoing clears the actions
available to redo. Reopening an interrupted review recovers the history.
Closing normally exports the current state and clears the history.

Open a local desktop GUI to review completed visual OCR or translated JSON. It
uses Python's cross-platform Tk interface and Pillow, with no server or account.
Opening performs no OCR or translation inference; the enabled dictionary check
may need dictionary package/file setup. Python must include Tcl/Tk support (normally included
with Windows/macOS Python; Linux distributions may require `python3-tk`).

```powershell
python -m video_audio_translator review-video-text --input "media/documentary_generated/documentary.de.visuals.json"
```

| Argument | Description | Default |
| --- | --- | --- |
| `--input PATH` | Completed visual-text JSON. | Choose a file in the GUI |
| `--review-directory PATH` | Folder containing saved crops and context images; useful if files moved. | Recorded folder, then adjacent review folder |
| `--field source\|translation` | Initially focus the source or translation editor. Translated files show both. | From JSON stage |
| `--dictionary-check [true\|false]` | Reassess source and translated text before review and after edits. Preserve explicit decisions. | `true`, configured under `defaults.review-video-text.dictionary-check` |
| `--global-config PATH` | Application config; defaults live under `defaults.review-video-text`. | Packaged config |
| `--auto-install [true\|false]` | Consent for missing GUI/dictionary packages and dictionary downloads; also applies to explicit Translate again. Does not install the OS Tk toolkit. | Ask interactively |
| `--pause-on-error auto\|never` | Pause errors interactively. | `auto` |
| `--verbose` | Debug traceback for command errors. | Disabled |

Select an item to see its crop, context, original reading, confidence and proposed
text. Translated files show two editable areas side by side: **Source text** on the
left and **Translation** on the right, each labeled with its language. **Accept / save edits** saves both
areas together; one undo restores both. OCR-only files show the source editor.
**Save & apply to similar**, below **Accept / save edits**, saves the current edits
and opens **Review similar texts** with that saved item as the reference. It starts
with original source OCR comparison, so a correction can be reviewed against items
with the same original reading.
**Save & apply to selected**, to its left, saves the current edits and enters text
copy mode. Select destination text elements and click **Copy to selected**.
The yellow copy notice identifies the source. The shown text list stays fixed
through saves and background updates, even if the saved source no longer matches
the filter. Changing a filter or search rebuilds the list; copying successfully
or cancelling restores normal refreshes. Cancelling with an unsaved editor draft
keeps it intact and defers the refresh until navigation or saving.
The opening dictionary check runs in the background before displaying review rows.
**Source dict.** and **Translation dict.** show separate percentages; the latter
column appears when translations exist. `—` means unassessed/skipped, whereas `0%`
means assessed with no recognized words. Low values carry `!`. Items needing
review use black text; okay items use black text on a light green background.
Text elements with **Included** off use the same pale red background as excluded
frames, taking precedence over the Done color. Explicitly accepted items can
be okay even when their dictionary score remains low.
Click the column headings to sort. Filters **Low source coverage**, **Low translation
coverage** and **Low coverage in either** also let you inspect previously reviewed
items without changing their decisions. Details below the text references show
counts and unknown words; click a coverage detail to inspect the complete evidence.

Dictionary assessment and SQLite writes run in one ordered background
save queue. The header shows **Saving…** / **Saved**. You can navigate and continue
editing while a save runs. Closing or opening another JSON waits for pending saves.
Startup shows an animated activity indicator while opening the JSON and performing
the initial checks. During translation, it explains backend setup, model loading
and translation progress. Ordinary saving keeps its text status without an indicator.
A failed save keeps pending edits in memory and committed edits in SQLite.
**Retry save** retries the pending edits. **Save copy…** selects a separate
compressed export path. External file changes are preserved. An edited
source keeps the previous translation visible with an outdated notice. If you keep
that translation, previews and video export continue to render it; the notice
remains available until retranslation or target acceptance.
In an already translated visual JSON, saving a source-only correction automatically
queues a fresh translation with its recorded backend/settings. Bulk source acceptance
also queues translation. Editing the translation saves your wording, including when
you edit the source at the same time. Already-target-language source
text passes through directly. Automatic and manual translation run in the same background
save queue as dictionary assessment and file writing; navigation remains available.
If translation fails, the corrected source is saved, the old translation remains
outdated, and the GUI displays the error. **Translate again** retries it.

The **Hide similar/children** filter is on by default in both the text table and
the complete-frame browser. This leaves one parent sample per group visible while
keeping ungrouped frames available. Review a parent's text, translation, inclusion
or layout and the same changes are saved to its matched child regions in one
undoable operation. In the complete-frame browser, right-click a child and choose
**Set as parent within family** or **Release from parent** without a confirmation. Right-click a
parent and choose **Release all children**; this asks before removing the group.
Released frames remember their former parent. Select released frames and choose
**Unlink parent text** to remove their time windows from the former parent's text,
preserving its display elsewhere. The action is available only when every selected
frame has no current parent and at least one has a recorded former parent. Adjacent
windows join without a millisecond text flash. Both release and unlink support undo.
Turning off **Hide similar/children** shows every sample.
Bold horizontal dividers in **Review frames** separate rows belonging to different
parent families; independent frames are treated as separate families.
In **Review frames**, **Hide all in this frame** appears directly below Reject in
the right-click menu. With multiple rows selected it becomes **Hide all in selected
frames**. It hides text only during those frames' time windows, keeps its review
decision and visibility elsewhere, and supports undo.
When all included text in the selected frame windows is locally hidden, this menu
entry becomes **Unhide all elements in this frame** (or **selected frames**).
Unhide restores visibility only in those windows and leaves rejected elements excluded.
Right-click inside a text area in either review window's image to **Reject element**
or **Hide element** when it is included, or **Include element** when excluded.
Rejection uses the normal warning when other frames are affected; hiding is local
to the displayed frame. These actions also work in the enlarged context image.
In **Review frames**, **Extend to other frames** starts target selection for that
element. The colored footer identifies the source element. Select target rows,
then choose **Extend to frame(s)** from the row menu or bottom-left button;
**Cancel extension** or Escape cancels. Extension adds those time windows to the
same element, preserves its inclusion decision, and supports undo.
Left-click a text area in the image to select its row in the element list. If a
filter hides that row, a message explains this without changing the filter.
**Prev. frame** and **Next frame**, beside the element navigation buttons in
Video text review, filter the list to the neighboring sample, including child frames.
**Show frames containing element**, beside **Show frames displaying element** in
the element menu, also finds associated frames where the text is rejected or hidden.

**Rerun OCR** is available in the **Review frames** row menu (including multiple
selected rows), and in both review windows' image menus. It reads clean source
video frames using the recorded local OCR model, replaces frame-specific text,
and removes shared text only from the selected time windows. A child-frame warning
explains that it leaves its family. If a selected frame is a parent, an unselected
member takes its role; selecting the whole family removes the old group. Fresh
text tracking, merging, harmonization and family detection run among the selected
frames using the movie pipeline. New text is translated through the usual save
queue. A progress dialog supports cancellation, and **Undo** restores
the entire rerun. Model/dependency failures leave existing frame content intact.
To increase sampling density, select two or more rows in Review frames and choose
**Add frames between selected frames**. It adds one unused native video frame near
the midpoint of each consecutive selected pair, runs OCR on the new frames, and
regroups the selected and inserted frames. Existing text edits and translations
are retained; old shared text is excluded only from the inserted frame windows.
Unavailable gaps are skipped. Insertion supports cancellation and one-step undo.

The **⚙** button opens thresholds for the current JSON: low OCR score, low source
coverage, low translation coverage, and the digit percentage for skipping dictionary
checks. Values are percentages from 0 to 100, including decimals. Applying saves
them in the JSON and reassesses pending items in the background while keeping
accepted/rejected decisions. The same thresholds return when you reopen that file.
**OCR include regex** and **OCR include stage** in this section show the settings
recorded on the first OCR run (`processing.ocr_include` and
`processing.ocr_include_stage`). Edit them for this JSON; blank or `false` disables
the pattern. Existing blocks are reassessed without overriding explicit decisions.
Use Rerun OCR to rebuild merges with a different inclusion stage.
Dictionary controls are disabled when `--dictionary-check false` is selected.
Frame character counts refresh after source/translation saves, rejection, frame
transfer and undo. They count enabled source regions and current translations,
including the newline separators between regions. Outdated/pending translations
are excluded. The selected-item details and frame browser show these counts.
Raw OCR strings and their lengths remain fixed for **Frame → similar frame(s)**
matching, so manual corrections do not change which original frames are similar.
The table's **Proposed text**, its text sort and **Chars** always use the source
language, including when an English translated JSON is open. A separate
**Translated** reference below Original OCR shows saved target-language text.
**Incl.** shows whether a region is included in output, and **Short** shows Yes/No
against the saved OCR minimum length. That minimum counts Unicode letters and
digits together (default three); spaces and punctuation do not count. A short
region can have high OCR confidence while remaining automatically excluded.
The selected item's details explain its count, minimum and original discard reason.
Toggle the **Included** checkbox to include/exclude it manually; a short item you
include stays marked Short: Yes. This saves the inclusion decision without applying
or discarding unsaved text edits. Missing/outdated translations are queued when a
region is enabled in a translated JSON; valid existing translations are retained.
The **Included** checkbox sits beside **Accept / save edits**; uncheck it to
exclude a region and check it again to restore inclusion. Accepting saves
immediately and advances to the next item. `Ctrl+Enter` accepts/saves; `Ctrl+Delete` rejects. The
language selector applies to source text. **Discard edits** restores both editors
and the source language without undoing saved decisions.
**Hidden in this frame**, immediately to the right of **Included**, hides only
the selected text in the displayed sample's interval (up to the next sample,
capped by the sampling interval). Other frames and the global Included setting
are preserved. The change saves immediately without discarding editor drafts;
uncheck it to restore the text, or use **Undo**. Hidden text remains
available in the frame's review list. Preview and video export use this setting.
The translation editor is available throughout translated files, including entries
with no saved translation yet. The **ⓘ** button at the top right provides hover
help and a clickable guide with a command you can copy to start translation.

Original OCR and source text appear only when they differ from the editable text.
Translated remains visible whenever a translation exists, including while editing it.
Their bold, underlined labels open the full text. References longer than 200
characters or containing more than two newline characters show only their first
100 characters followed by `...`.

For a source label whose language differs from the JSON's target language, use
the small **Translate again** button beside Translated. It runs fresh inference
on the current source text using the original recorded backend, local model path,
options, device and language-pair prefix. It bypasses translation caches and runs
in the background save queue. Source edits currently in the source editor are kept
even if translation fails. The result is saved atomically with
history and can be undone; it does not enable rejected tracks or approve unresolved
OCR. The result replaces the displayed translation. If you manually edited the
translation while this entry was open, the button asks before overwriting it;
this edit tracking resets when you open another entry. Changes made while inference
runs are protected from stale results. Identical
source text with deterministic settings may produce the same translation again.
Already-target-language labels do not show this button. Existing JSON can recover
the settings from translation identity metadata; new exports record explicit
retranslation settings. The model must already be available locally; package
installation follows the review command's explicit auto-install setting.

The initial **Needs review** filter shows unresolved OCR flags. **Low OCR score**
shows entries below the JSON's OCR threshold from **⚙**, including previously
reviewed entries. **All** includes confident false
positives and unflagged text. Search Track defaults to case-insensitive partial
matches in Track IDs, source text, saved translations and every recorded sample
filename, including later observations of a track first detected in an earlier
frame. The checkboxes to its right add **Match case**, **Whole word**, and
**Regex**. Whole word matches literal words/phrases at Unicode word boundaries;
Regex accepts Python regular expressions. Selecting either unchecks the other.
Match case applies to all modes; regex ignores case when it is unchecked.
Invalid patterns show an error in the status line and preserve the current table.
Returning from a frame row resets these options to show its literal sample name.
**Chars** counts the full proposed string, including
spaces and line breaks, even when its table preview is shortened. Click **Track**,
**Proposed text**, **Chars** or **OCR** to sort;
click again to reverse the order. The OCR confidence percentage filter can show
entries **Below** or **At least** your threshold. It only filters the table; it
does not change OCR confidence, review flags or the processing configuration.

Use Shift-click for a range, Ctrl-click to toggle entries (Command-click on macOS),
or Ctrl+A (Command+A on macOS) while the table has focus to select all visible
entries. In both text and frame lists, **Shift+Up/Down** extends or contracts a
range from its starting row and scrolls the focused row into view. Plain arrow
navigation starts a new range. Right-click opens **Accept all selected** / **Reject all selected**.
Both act immediately without confirmation and save the stored text
and decision for every selected row as one operation. Unsaved editor changes
are not included in bulk actions; discard them or save them individually first.
Accepted/rejected filters show completed decisions. **Undo** reverses
the last decision or whole batch in this session.
Select multiple text rows and right-click **Merge selected** below **Copy -> selected**
to combine their rectangles and text. Source text and available translations are
joined in spatial order with single spaces, except at attached trailing hyphens.
When merged-area OCR is unavailable, the source text uses saved OCR line positions
to place fragments in rows. Each fragment must align with every other fragment in
its row. Rows read top to bottom and fragments within a row read left to right.
Multiline text with missing line positions stays together and is flagged for review.
Automatic merge eligibility still uses the configured overlap thresholds.
Manual merges keep the current filters and replace the selected rows at the first
selected row's position. The merged row stays visible, even if it no longer matches
the filters, until you explicitly accept/save it; filtering then applies normally.
In **Configuration → Merging**, **Remove hyphen** and **Dictionary check after removal**
both default to enabled. At a block boundary, a dash/tilde attached to the last word
is normalized to `-`, and the next block joins without a space. Removal checks the
last word without its hyphen plus the next block's first word against the appropriate
language dictionary. For example, `exam–` + `ple` becomes `example` if accepted,
otherwise `exam-ple`. Disabling removal retains the normal hyphen; disabling the
dictionary check permits removal without validation. Only locally available dictionaries
are used; unavailable dictionaries retain the hyphen. Source and translation text
use their respective languages. Recognized variants are `- ‐ ‑ ‒ – — − ﹘ ﹣ － ~ ∼ 〜 ～`.
Original regions stay in the JSON,
hidden from review and export. **Configuration → Merging → Auto translate after merge**
defaults to enabled. For a dual-language JSON it automatically queues fresh
translation after merging without asking. Turn it off to keep the combined saved
translations. Source-only JSONs do not trigger translation.
Right-click a merged region and choose **Split element** to restore its originals.
The merged record stays hidden in the JSON; merging exactly the same originals
again reactivates it, including saved edits. Merge and split support undo.
Splitting automatically queues missing translations for restored nonempty elements,
using the JSON's recorded translation backend. Existing translations are retained;
already-target-language text is copied directly without inference.
New merges use IDs `m-00001`, `m-00002`, and so on, continuing above the highest
existing numbered ID, including hidden merges. Reactivated merges keep their ID.
The **Merged** filter lists active merged regions. Both **Merge candidates (vertical)**
and **Merge candidates (horizontal)** require the horizontal and vertical conditions
to match together. Candidates must appear at overlapping times. In
**Configuration → Merging**, set **Horizontal overlap** and **Vertical overlap**
(each defaults to **-1.2%**), each with a decimal input and **%** / **px**
dropdown. Decimal points or commas are accepted. Percentages use the full frame width
or height respectively. Detection thresholds are rounded to whole pixels; saved values keep their decimals.
Positive values specify minimum overlap; negative values
specify maximum distance between elements, for example **-5 px** allows a gap of
up to 5 pixels. Zero requires positive overlap.
Both settings are saved with this JSON. Other table filters still apply.

For wider gaps, `--ocr-intelligent-phrase-merge` asks the configured Codex OCR
correction backend to group single-line, same-time text elements. It merges accepted
groups automatically and does not change explicitly reviewed elements. This sends
candidate OCR text to Codex and can make many calls; set the flag to `false` to disable it.
The gap and alignment options select candidates before the model is called.

Automatic merge OCR during initial processing reuses the clean image already in
memory. Later merges in review read the original video, so keep it available.
New review snapshots show rectangle outlines without element numbers.

**Auto merge**, left of the information icon in the header, guides you through
the currently visible list downwards from the selected element. With multiple
selections it starts at the uppermost selected row; with no selection, at the top.
Earlier rows are not considered. Its opening notice explains that
the current filter matters: only those visible rows and their original order are
used during that process. Candidates must share a frame and satisfy both overlap
conditions, regardless of the active filter. The proposed group is selected
and scrolled into view, with a purple combined rectangle on the context preview,
including when **Render text** is enabled. Adjusting the selection redraws the box;
all selected elements must belong to the same frame.

Use **Merge & edit** to merge and pause at the new element, then **Continue merge**
to save edits and move on. **Discard edits** restores that element's saved text.
**Merge & continue** merges and moves on immediately; dual-language JSONs queue
translation when **Auto translate after merge** is enabled. **Don't merge** skips the selected group. **Cancel merge**
asks for confirmation and keeps merges already saved. The process context menu
contains these actions only; during editing it offers **Continue merge** and
**Cancel merge**. Merge overlap settings can change in **Configuration** while the
process runs. The latest settings are used from the current selection downwards;
earlier rows are not revisited. The initial visible scope remains fixed until the
process finishes or is cancelled.
If you select away from every current candidate, **Return to elements** appears
below **Merge & continue**. It restores the candidate selection and scrolls to
its uppermost element.
When an action encounters unsaved editor changes, the prompt asks **Save edits
before continuing?** Choose **Yes** to save, **No** to discard and continue, or
**Cancel** to keep editing. Save failures keep the edits and stop the action.

Right-click a text row and choose **Text -> similar text(s)** to review similar
individual text tracks across the whole JSON, including tracks hidden by the main
filters. At the top, select **Text** and/or **Rectangle position**, combining them
with **And** or **Or**. Defaults are text only, 3% Levenshtein distance, 20% length
tolerance, and 3% position difference. Position compares the mean normalized
corner difference for each individual rectangle. Each item is one rectangle, so
rectangle-count tolerance does not apply. When the reference has a translation,
you can choose to compare original OCR using **Source text**, or translation.
Source text always uses the original OCR even after source corrections, so identical
OCR strings still match at 0% distance. Leading/trailing whitespace is ignored in
comparisons and trimmed from newly recognized OCR text before caching/export.
The last option, **Final text**,
compares corrected source text, falling back to OCR text when no correction is available,
including in translated files. Opening this screen saves current editor changes first.
Threshold preferences are
remembered for the current session.

The left list shows available items; the right list holds staged choices to
receive the reference's decision. A rejected or excluded reference selects
**Reject**; otherwise the action is **Accept**. The header and context-menu action
display that action; the right list is labeled **Copy targets**. All results initially appear on the left. **Include already accepted**
is on by default, and your checkbox choice is remembered when reopening the dialog
during the current app session. When enabled, previously accepted results also start on the left,
with their saved status shown. Turning it off removes their staged choices too.
Click a row once to move it between lists. Each list has a **Select all** button
below it; press Enter to move all selected rows. **Move all →** and **← Move all**
beside those buttons move the entire corresponding list in one click.
The left context menu offers **Accept** or **Reject** according to the reference;
the right offers **Remove**. Remove only cancels a staged choice; it never
changes a saved decision. Full source/translation text appears below the lists.

**Copy to selected and save** applies the displayed
action as one undoable batch, preserving each item's own text. A rejected/excluded
reference makes selected matches excluded and rejected, and remains rejected
itself. Rejection never triggers translation. Previously accepted items are only
eligible for this change when explicitly included and selected. With an accepting
reference, excluded items you explicitly select become included; already accepted
items retain their decisions unless reviewing an outdated translation. Source
acceptance in translated JSON uses the normal background retranslation path.
Choices remain visible when thresholds change; Cancel saves nothing. The text
field selector is locked while choices are staged. Edits arriving while the
dialog is open are checked before application, so stale choices cannot overwrite
newer text. Close and reopen the dialog if it reports such a conflict.

Use **Review frames…** for an additional whole-image review window. Its default
**All frames** view includes every referenced sampled image containing detected
text, even when none of its text needs review. Each row has a thumbnail, timestamp,
total text count and unresolved count. Select a row for the full-frame preview;
double-click the preview to enlarge it. Search by frame filename or detected text,
or filter to **No review needed** to inspect images whose detections are all clear.
This view is independent of the cropped-text table's search/confidence/review filters.
Select frames and click **Video preview…** at the bottom left, beside
**Regroup families…**, to open a popup with video and original audio above
editable **Start**/**End** fields and **Play**/**Stop** controls.
**With text** defaults on and renders saved text with the normal layout and
motion rules. Choose the displayed language when the JSON contains multiple
languages. By default, only detections whose recorded language differs from
the chosen language receive text overlays. Check **Force text** to also redraw
same-language detections using their saved text. Preview uses existing source
text/translations; it does not generate missing translations. These text settings
and the chosen language are saved in that JSON's review metadata.
Enter seconds or `hh:mm:ss`, optionally with fractional seconds. One selected frame
defaults to three seconds before and after its timestamp, clipped to the video.
The **Speed** selector and **− / +** buttons adjust playback from 0.5× to 2× while
preserving audio pitch and synchronization. A change during playback continues
from the current position. The selected speed is saved in this JSON's preview metadata.
Multiple selections start at the earliest selected timestamp and end after the
latest selected frame's interval, capped at the video duration. A continuous range includes any gaps between
nonadjacent selections; the popup points this out. Playback stops at the end time
or when the popup closes. The **▶** button starts playback, switches to **||**
to pause at the displayed frame, then returns to **▶** to resume from that
position with the original audio. **<<** / **>>** jump backward/forward
by the JSON's frame sampling interval (one second if unavailable), within the
entered start/end range. Seeking during playback continues playing; seeking while
paused or stopped shows a still frame with the selected text rendering settings.
**Play** starts again at the entered start time. Changing a text setting stops playback; press **Play**
to use the new setting. Preview audio packages use the normal installation
consent setting if missing.
Double-click a row in the main text table to open **Review frames…** for that text.
In every review table/list, **Home** selects and reveals the first row and **End**
selects and reveals the last row.
Opening **Review frames…** focuses the main selection's context sample (also when
reusing an already open frame window). Double-click a frame **row** to close this
window and return to the text table with an **Elements from selected frames**
filter for that frame. Previous frame/family filters and search are replaced,
the review filter becomes **All**, and confidence filtering is reset so
all associated texts are shown. The context preview follows that sample.

Enable **Show similar frames** with exactly one frame selected. It uses the same
enabled metrics, And/Or operator and thresholds last saved in the transfer dialog
(rectangles only by default). The result includes the source frame itself. The source stays fixed
while the switch is active, even if you then select multiple rows. Turn it off
and select another single frame to choose a different source. Its caption names
the fixed source and enabled metrics. Searching runs in the background; toggling this
view does not transfer text, approve items or save changes.
Thumbnails load in the background for visible rows and up to 15 displayed rows
above and below the viewport. Visible rows take priority, and nearby thumbnails
stay cached for scrolling. No extra OCR or text crops are generated.

Select one or more frame rows, then choose **Reject all text in selected frames**.
Alternatively, right-click one of the selected frame rows and choose
**Reject all text in selected frames**. Right-click preserves the selection when
the clicked frame is already selected; otherwise it selects just that frame and
offers **Reject all text in this frame**. Rejection covers all selected frames in
one undoable batch. Both tables offer frame rejection and
**Frame -> similar frame(s)** in their right-click menus. In the cropped-text table, these actions use the
clicked item's displayed context frame, including associated items hidden by
filters. The transfer action opens that source frame in the frame browser and
starts the transfer dialog.
If rejection would disable text in additional, unselected frames, a warning lists
those frames and timestamps, including affected children of a selected parent.
Choose **Hide instead** to hide the elements only during the selected frames'
display intervals, **Reject everywhere** to disable them throughout their saved
timelines, or **Cancel** to leave them unchanged. Local hiding is one undoable
save and does not propagate to children. Rejecting individual or selected text
elements in **Video text review** uses the same warning; its local scope is each
element's displayed context frame, or the active **Elements from selected frames**
filter. Hidden and already disabled occurrences do not add frames to the warning.
The main table also offers **Show all in this frame**, directly above the rejection
action. It applies **Elements from selected frames** for that frame, replaces
previous frame/family filters and search, sets Status to All and resets confidence
filtering to show every associated text.
Rejection immediately disables all associated tracks together, including confident
and already accepted detections. A shared track is changed once. Rejection applies
to its entire saved duration, including adjacent frames. **Undo** restores
the whole batch. In **Review frames**, **Undo** and **Redo** are beside
**Close**. The existing single-crop editing workflow remains available in
the main window; rerun translation/rendering with OCR skipped to apply saved decisions.

In **Review frames**, **Contains accepted text** shows frames containing at least
one **Included** text, regardless of Done or explicit review status. **Hide children**
and the other filters still apply.
Closing and reopening **Review frames** within the same video-text review session
restores its size, position, maximized state and full-screen mode. The normal
window geometry is retained while maximized or full-screen; minimizing does not
replace the remembered state.

In both review lists, filtering keeps the current selection when possible. If it
is hidden, selection moves to the nearest visible row above it in the current
list order and scrolls into view. When no earlier row is visible, the first
remaining row is selected.
Saving and either checking or unchecking **Hide children** also scroll the
selected row into view.

**Release from parent** detaches all selected child frames, including selections
across multiple families, as one undoable change. Selected parents retain their children.

To choose a frame's children manually in **Review frames**, right-click
the intended parent and choose **Select children for parent**. That frame stays
highlighted in yellow with a **[FAMILY PARENT]** marker while you select child
frames. Click **Declare children** at the bottom left to save, or **Cancel family
selection** beside it to abandon the selection. Selecting an existing parent also
moves all its children to the chosen parent. Existing children of the chosen
parent are retained. Declaring children prepares the family and matching text in
the background, with an activity indicator. You can continue editing; newer edits
are kept. Closing or switching documents waits for preparation and saving.
Once preparation completes, the action copies the parent's text,
translation, inclusion/review decisions, Done flag and rectangle positions
to matching text tracks in every child, using the separate child-track matching
settings in the main window's **Configuration** gear dialog. **General** lets you
choose the visual target font for this JSON. Select a configured family name from
the dropdown, type its name, or use **Browse** to select a `.ttf` or `.otf` file.
Available names live under `models.fonts` in `config.json`, each with a `path`
and optional HTTPS `url`. Names are case-insensitive. Times New Roman, Arial and
Courier New refer to existing Windows files; adjust their paths on other systems.
Tinos, Noto Sans, Noto Serif and Noto Sans Mono download on demand into
`models/fonts/`. Tinos is a separate serif choice, not an alias for Times New Roman.
The dialog asks before downloading missing fonts. CLI downloads follow
`--auto-install` (for example, `--font "Noto Sans" --auto-install true`);
noninteractive commands require explicit download authorization. File paths remain supported.
Leave it blank for the configured or automatic font. Previews and video export
use the saved font; an explicit `--font` overrides it for export. **Merging** groups
the overlap and hyphen settings. **Review thresholds for this JSON** contains the
review cutoffs and child matching rules. Existing child tracks retain their own
stored style as a baseline. Child propagation and **Transfer everything 1:1**
sample background and contrasting foreground colors separately from each destination
picture in both preview and video export, including newly created regions and shared tracks.
Unmatched tracks keep their attributes.
The family declaration and propagated edits can be undone together with **Undo**
in the main review window. The family-selection buttons appear only in this mode.

For JSON files with source and target languages, **Missing translation** shows
included regions needing a translation but lacking target text. **Outdated
translation** shows included regions whose translation is marked outdated.
Already-target-language regions are excluded from both. Existing search,
confidence and Hide children settings still apply; turn off Hide children to
inspect every affected region.

When you agree to **Save edits before continuing?**, the current element is
marked **Done** before its edits are saved. A failed immediate save restores
the checkbox; undo restores the previous text and Done state together.

Press **Esc** to cancel text-copy mode, frame-copy mode or child-frame selection.
In Review frames, Esc also exits a similar-frames or family-only view. It leaves
the review window open and preserves editor drafts; cancelling a pending mode
does not save or undo changes already applied.

Review details, paths, displayed reference text and status messages can be
selected with the mouse and copied with **Ctrl+C** or the right-click menu.
Right-click a button or clickable label to copy its caption while preserving
its normal action. Displayed information remains read-only.

In **Video text review**, review action buttons, navigation and the status footer
appear below the left-hand table.
**Previous** and **Next** sit together on the left. The right-aligned action row
orders **Reject & apply to similar**, **Save & apply to selected**, **Save & apply to similar**, then
**Accept / save edits**. In narrow panes, that group scrolls horizontally inside
its own container; all controls stay within the left panel.
Use **Hide details** at the top right to collapse track metadata and make more
space for the previews. **Show details** restores it. This choice is saved in
each JSON and stays in effect when navigating or reopening that file; editor
drafts are preserved when toggling it.
Image previews grow up to 100% of their native size, fitting the pane width.
Once that limit is reached, extra vertical space expands the source and
translation editors. Smaller windows shrink the images while retaining usable
editors; missing images also release their unused space.

For translated JSON, the language dropdown immediately left of **Render text**
chooses which saved language to preview. The target language is selected initially;
source-language previews use corrected source text. Both review windows share
the selection, saved per JSON, without changing text or video export settings.
For OCR-only JSON, **Render text** previews the saved source text. The language
dropdown appears when there is more than one language to choose from.

**Labelled**, to the left of the render controls in both review windows, adds a
small track ID at the lower-right of each rendered text box. Enable **Render text**
to see these labels. The preview adds a small footer and uses the enlarged boxes
when preventing overlap. The toggle is shared between the two windows and saved
per JSON under `processing.visual_review.labelled`, restoring it when reopened.

**Framed**, immediately left of **Labelled**, outlines the selected element in
purple using the merge preview's frame style. With rendered text, the outline
follows the element's final position and includes its label footer. It also works
on the original picture, including when the selected element is hidden or excluded.
The shared setting is saved per JSON under `processing.visual_review.framed`.

The **Overlapping elements** filter is available in both **Review frames** and
**Video text review**. A frame matches when at least two enabled, non-hidden
element rectangles overlap with positive area; touching edges do not count.
The check uses the sample's positions, including text motion, before automatic
overlap rearrangement. Accepted status is not required for an enabled element.
**Review frames** lists matching frames; **Video text review** lists all elements
on those frames, including separate elements that provide context. Existing search,
family and Hide children settings still apply. Hiding or excluding elements updates
the results; editor drafts are preserved while you work.

Right-click an element and choose **Show frames displaying element**, immediately
below **Show all in this frame**, to open **Review frames** with only that element's
enabled, non-hidden appearances. This includes child frames and samples where a
continuous element was not separately detected. A **Showing element: ID** badge
identifies the filter; **Clear** or Escape removes it. The results update when
the element's inclusion or frame visibility changes.

In **Review frames**, right-click a child and choose **Jump to parent**, below
**Release all children**, to select and scroll to its parent frame. If filters
conceal the parent, they are cleared to reveal it; existing visible-parent
navigation keeps the current filters.

Both **Video text review** and **Review frames** offer **Render text**
(initially off). **Render text** and **Hide children** share their current values
between both screens and are saved in the opened JSON. Reopening the JSON restores
its saved choices; older files without saved choices use the current in-memory
settings (initial defaults: final text off, children hidden).
Explicit navigation to a child can reveal that frame without changing the saved
Hide children setting. In the frame list, **[child]** marks children; the **Family**
column identifies their parent.

To add missing text, right-click the full-frame image and choose **Add text**.
New manual elements use sequential IDs `mn-00001`, `mn-00002`, and so on,
continuing above the highest existing `mn-` number. Existing element IDs are preserved.
This also works in the focused image popup opened by double-clicking the frame.
Choose **Load original frame** from the same menu to replace the saved picture
with a clean frame extracted from the video. If the video is missing, the app
shows its path. The loaded frame stays available during this review session;
subsequent **Add text** reads its clean pixels instead of the saved OCR annotations.
Click and hold, then drag in any direction to draw a green rectangle. Release
to choose **Text rotation** (0°, 90°, −90°) and **Apply to** (**Frame family** or
**Single frame**). **OK** creates and selects the element; **Cancel** discards it.
Escape cancels drawing. The rectangle uses original video coordinates even when
the preview is scaled. A single frame lasts until the next frame's timestamp
(or video end for the last frame); a family
element lasts from the first family sample through the last member's interval.
OCR reads the selected crop once from the loaded original frame, or the stored
review picture when no original has been loaded (falling back to the video if
there is no stored picture), with the recorded model
and options. It then selects the language using the same primary/secondary source
language comparison as automatic OCR, before queuing translation. Ambiguous text
keeps the primary source language; without a configured secondary source language,
only the primary is used. Text already in the target language passes through unchanged.
The interface stays responsive. Empty or failed OCR leaves an editable
element; errors appear in its details. Manually created elements have **Delete
element** directly below **Copy -> selected** in the text list's context menu.
Creation and deletion support **Undo** and the normal background save queue.
Later using **Copy 1:1 -> family** on that frame expands the manual element's
display intervals to all members of the family, even if it was created for a
single frame.

Text motion in previews and export matches elements between consecutive OCR
samples. Line breaks become spaces; case is preserved. Candidate pairs are ranked
by relative Levenshtein distance first, then top-left spatial proximity. Each
element is matched once. The relative distance is edit distance divided by the
mean character count, multiplied by 100. The independent setting
`video-translation.text_motion_distance_percent` defaults to `3`; override it with
`--text-motion-distance-percent` on `translate-video-text`, `mux --with-text`, or
`run`. At `0`, exact equality bypasses edit-distance calculation. Positions move
linearly in video pixels between actual sample timestamps. Box sizes stay fixed
within each interval; unmatched elements retain their sampled positions. Scene
cuts are not considered by motion matching.

To prevent matches between distant labels, motion pairs must also stay within
`video-translation.text_motion_max_position_percent` (default `15`) on both axes.
Horizontal displacement is measured against the video's width, and vertical
displacement against its height, using the original top-left coordinates. Exactly
15% is allowed; exceeding either axis rejects the pair before text scoring.
Override with `--text-motion-max-position-percent N` on `translate-video-text`,
`mux --with-text`, or `run`. The setting accepts 0–100; `0` permits only identical
positions. Rejected pairs do not create interpolated motion or extend visibility.

**Render text** overlays the current saved translations on the displayed
context frame using the video renderer's font, layout and inclusion rules.
Excluded text, missing/pending translations, and text blocked by
layout checks keep their original pixels. Review flags alone do not hide preview
overlays. Multiline text blocks are left-aligned; single-line labels stay centered.
Preview and video export resolve overlapping rendered textboxes using
fixed original ordering: downward and rightward passes repeat until the layout
settles, with at most eight passes per direction. Movement that creates another
collision is checked again.
Included text already in the target language keeps its original appearance unless
the completed layout would cover it fully or partially. Covered text joins the
rendered elements, then layout and coverage checks repeat until no additional
original text needs rendering. This also protects text when old regions are cleared.
The smaller overlap dimension selects the direction; ties move horizontally.
Groups crossing a frame edge shift back together. Groups too large to fit shrink
uniformly; if this would reduce text below the configured minimum font size,
the affected group retains its original positions. Remaining overlaps after the
bounded passes are reported without further movement or fallback.
Backgrounds are sampled at the original positions before any changes, retaining
grouped sampling. Original text regions are covered before moved text is drawn.
Saved text, geometry and timing remain unchanged; video reports include the
per-frame-layout positions, scales, fallback reasons and remaining overlaps.
Rendering runs in the background;
switching the checkbox does not save or discard editor changes. Double-click
the preview to enlarge it. The preview uses sampled images, so existing OCR
outlines may remain visible.

In **Review frames**, **Accept all text in this frame** accepts every saved text
element, includes it and marks it Done in one undoable save. With several frames
selected, the action applies to all of them. Existing source and translated
wording is retained; normal parent-to-child propagation still applies.

**View all text elements in frame**, below **View frame family**, returns to
**Video text review** with a highlighted **Elements from selected frames** filter.
It supports multiple selected frames and includes text active on their timelines,
even without a saved observation. Entry opens the All view, clears the search and
resets the confidence filter; Regex settings and Hide children preferences stay
unchanged. Selected-frame elements remain visible despite Hide children. Search,
review status and confidence filters then narrow that set. Its **Clear** button
removes only the selected-frame restriction, keeping those additional filters.
The frame selection uses internal membership, without a generated search or regex.

To copy a frame to destinations you choose, right-click the source in **Review
frames** and choose **Copy -> selected**. A bold black instruction
on a yellow background marks copy mode and names the source. Select destination
frames, choose the copy mode in the dropdown to the right of **Cancel copy**,
then click **Copy to selected frames** at the bottom left. The dropdown offers
the same matching/layout modes as **Copy -> similar**. Both actions share the
last chosen mode saved for that JSON; changing the selected-copy dropdown saves
the preference immediately. In the similar-frame search dialog, Apply/review saves
the choice and Cancel preserves the previous preference.
The source frame has a yellow background and a **[COPY SOURCE]** marker, which
remains visible when you select other frames. Frames whose text elements are all
accepted have a light green background outside this source highlight.
Frames with no text or with every text element excluded have a pale red background.
This copies source text, translations and review decisions according to the chosen
matching/layout mode as one undoable batch; the source itself is skipped
if selected. **Cancel copy** leaves frames unchanged.
Choosing **Transfer everything 1:1, including rectangle positions** also marks all
source elements **Done**, preserving their inclusion and exclusion choices.
This is a hard replacement: the same source element IDs are displayed throughout
the selected frames, with the source's text, translation, rectangles, orientation
and style. The source's display spans are extended; gaps between selected frames
remain gaps. Other destination elements are suppressed only in those spans.
Completely suppressed elements are disabled and hidden in the review interfaces,
but retained in JSON as backups. Elements that also appear outside the selection
remain available there. Original OCR evidence and original start/end metadata are
retained. No duplicate per-frame elements are created. Completion, display-span
changes and backup suppression share one undo entry. Explicit 1:1 copies reach
every chosen frame without applying similarity lookahead or chained matching.

The text table's **Hide children** setting uses actual sampled frame membership,
so text appearing in a parent remains visible even when its saved image comes
from a child.

For an immediate full-layout copy to the entire family, right-click its source
frame and choose **Copy 1:1 -> family**, directly below **Copy -> selected**.
The source can be a parent or child. Every other family member receives the
**Transfer everything 1:1, including rectangle positions** mode, including hidden
children and members outside the similarity lookahead. It uses the same shared,
gapped display spans and hidden destination backups as **Copy -> selected** in
full 1:1 mode. Automatic saving of a parent text remains a separate operation:
it updates only matching child elements. Your preferred copy mode is preserved, and **Undo**
reverses the batch. The action is disabled for frames without a family.

Ordinary frame search, selected-frame filtering, frame counts and rendering use
the same display-span membership. A text element may be listed under several
frames while remaining one shared element in the JSON.

To reuse corrections on repeated diagrams, right-click a source frame and choose
**Copy -> similar**.
The dialog defaults to **rectangles**, comparing all detected text rectangles,
including excluded regions. Coordinates are normalized by image width/height.
Frames qualify for comparison when their rectangle count differs by at most
**20% of the source count**. For each rectangle pair, average the eight absolute
corner differences (four x differences divided by frame width and four y
differences divided by frame height), then multiply by 100. This average must
be below **3%**; each destination rectangle can match once. At least **80% of source rectangles** must match. The position
threshold and count tolerance are configurable; changing count tolerance also
changes the required matching percentage to `100% - count tolerance`.

Check **Text** to enable Levenshtein comparison of concatenated original raw OCR.
Its separate inputs control **% Levenshtein distance** (default 3) and **% length
tolerance** (default 20). Character-count difference must be strictly below the
length tolerance relative to source count; equal lengths always qualify, including
with zero tolerance. Distance is
`distance / ((source length + candidate length) / 2) * 100`, with matches at or
below the distance threshold. Empty source text matches nothing.

Both metric checkboxes can be checked together. **And** requires both to pass;
**Or** accepts either. Unchecked metrics are ignored, and at least one must be
selected. The result table shows each passing metric's distance and identifies
which metrics matched; a dash means that metric was disabled or did not pass.
Selections, operator and all four similarity thresholds are remembered in the JSON after
clicking **Apply to similar frames (review in the next step)**. Cancel leaves settings unchanged.

Choose one of three transfer modes:

- **Match regions 1:1; keep rectangles and unmatched regions** (default).
- **Match regions 1:1; keep rectangles; disable unmatched regions**.
- **Transfer everything 1:1, including rectangle positions**.

The **Match individual rectangles for transfer** section controls which source
rectangle pairs with which destination rectangle, independently of the frame
similarity controls above it. Enable **Exact string match** (the default),
**Rectangle position**, or both. Exact matching compares original raw OCR strings
case-sensitively. Position matching averages the eight corner-axis differences,
normalized by image width/height, against the adjustable **% position tolerance**
(default 3); the average must be within that tolerance. Zero requires identical positions.
With both methods enabled, **And** requires both; **Or** accepts either. Every
rectangle can be paired only once, with closer eligible rectangles paired first.

Matching modes copy the source's corrected text, translation, inclusion and review
decisions while retaining destination rectangles, IDs, timing and raw evidence.
Unmatched regions are kept or disabled according to the selected mode. Layout replacement also copies rectangles, orientation and style; it
disables surplus destination regions and adds missing source regions. Newly added
regions cover the destination sample interval and are identified as transfers,
without inventing destination raw OCR. Hover over the visible **ⓘ** icon for
layout and shared-duration details; this information does not require another
confirmation dialog.

**Apply to similar frames (review in the next step)** remembers both sets of
matching settings in the JSON and opens a paged image grid, initially **4 rows
by 4 columns**. Change Rows and Columns at the top and click **Apply grid**.
Every checkbox starts unchecked. Click an image or its checkbox to select it;
double-click an image to open a separate resizable preview. Selections survive
page navigation. **Previous** and **Next** change pages without saving.
Above the bottom action buttons, the transfer-mode dropdown changes how rectangles
are copied. The **gear** beside it opens all frame similarity and rectangle matching
settings. Closing that settings dialog applies the current valid rules and remembers
the thresholds in the JSON. If the resulting frame list changes, selections for
frames no longer listed are removed and the grid returns to its first page.
If the list stays the same, the current page and selections remain. Changing only
the transfer-mode dropdown also keeps the current page and selections.
**Accept all shown**, to the left of **Next**, checks every pending frame on the
current grid page without saving. Selections on other pages are retained.
**Accept selected and close** applies all checked frames across pages and closes
the review after successful application; unchecked frames stay untouched. Failures
keep the review open for retry. **Exclude selected from batch** leaves those
frames unchanged. **Accept for all remaining** applies every pending
candidate, including unchecked ones, in one undoable batch. Acceptance prepares
changes and queues saves in the background; failures leave the grid open for
retry. The header and tile labels show accepted/excluded/pending status. The
window closes when every frame is accepted or excluded. Undo restores accepted
frames to pending while the review remains open. It opens maximized initially
and remembers its size and maximized/full-screen state during the review session.
Thumbnails load in the background. The former detailed single-frame review stays
available in the code as a fallback.
Closing the window leaves remaining candidates untouched. The direct-apply option
is currently hidden; applying transfers goes through candidate review. Ambiguous
duplicate matches can be inspected before acceptance. The source review decisions are copied, so unresolved source items remain
unresolved. Undo reverses one saved candidate or the whole immediate batch. Samples
without a saved image can be previewed by decoding the original video in memory;
this runs no OCR and creates no new image files. Older JSON files without saved
frame summaries use their retained raw observations instead.

Acceptance saves `enabled: true`, `reviewed: true`, `review_status: "accepted"`
and clears pending review reasons. Rejection saves `enabled: false`,
`reviewed: true`, `review_status: "rejected"` and clears pending flags. Previous
text, language and reasons remain in `review_history`; `raw_text`, timing, geometry
and unrelated metadata are retained. A `.review-backup.json` is created before
the first save and removed when the review GUI closes. JSON is replaced atomically; detected external changes prevent
overwriting and require reopening the file.

Review the **source/German JSON** first, then rerun `translate-video-text` with
the reviewed visual JSON as `--input`, plus your usual target and `--translated-audio`.
Translation uses reviewed text, skips rejected regions and reuses unaffected
cache entries. Neither cache file is needed to use the GUI. An OCR rerun regenerates
tracks and review decisions; use visual JSON input to retain the review.

A reviewed translated JSON can become your authoritative source for any supported
new target language. Supply it as `--input`, and choose a
distinct `--translation-output`. Translation uses corrected source text and its
language, never the old translation. Correcting source text or language marks
that entry's retained translation outdated. When translating again, old target text is
cleared from excluded regions so it cannot enter a new target's render. The input
JSON, original OCR, geometry, review decisions and history are preserved.

```powershell
python -m video_audio_translator translate-video-text --input "media/documentary_generated/documentary.en.visuals.json" --source-language de --target-language fr --translation-output "media/documentary_generated/documentary.fr.visuals.json" --overwrite
```

For translation wording, open the **translated/English JSON**, edit in Translation
mode, then render with that visual JSON as `--input` and `--skip translate --overwrite`. A source-text or
source-language edit invalidates that track's saved translation. Make source
corrections in the source JSON before regenerating translations.

### run

Transcription, text translation and speech synthesis each run in a fresh worker
process. The pipeline waits for each stage and continues automatically, while
progress and setup prompts remain in the same terminal. This releases native GPU
libraries between stages and avoids cuDNN version collisions. Completed artifacts
and resume caches remain available if a later stage fails.

Run [transcribe](#transcribe), optional [diarize](#diarize),
[translate](#translate), [synthesize](#synthesize), optional
[visual-text translation](#translate-video-text), and [mux](#mux) together.
See those sections for the stage settings and defaults. Outputs are saved between
steps so you can review or reuse them.

The following differences apply when combining the stages:

- **Input and languages:** `--input PATH` is the original media and is required.
  `--source-language CODE` (alias `--language`) selects its spoken language,
  defaulting to `auto` for language detection. As with standalone translation,
  `--target-language CODE` is required unless `defaults.translate.target-language` supplies
  a valid value. It also supplies the final audio language tag.
- **Time selection:** `--from TIME` (default `0`), `--to TIME` (default input end),
  and `--sequence-length TIME` use seconds or `HH:MM:SS`, with `.` or `,` milliseconds. Choose `--to` or
  `--sequence-length`, never both. `run` applies this range to transcription,
  enabled visual-text processing and final muxing. Translation and synthesis
  consume the preceding artifact without applying another range, including
  standalone range defaults. With transcription skipped, the reused transcript
  is translated/synthesized as supplied; mux selects the requested media range.
- **Visual text:** `--translate-visual-text no` is the default. `extract` saves
  OCR and translated visual JSON for review, using the pipeline target language.
  `extract-and-integrate` renders translated text and adds translated narration
  to the final `.visuals.mp4` video in one pass. The selected
  time range is applied once. Other visual settings/paths inherit
  `defaults.translate-video-text`; the source language follows transcription.
  OCR runs on CPU. The visual translation device follows an explicit pipeline
  device override. With mux skipped, the rendered video retains original audio.
  Review flags do not hide overlays by default. `--hide-text-for-review [true|false]`
  restores review filtering and inherits `defaults.translate-video-text.hide-text-for-review`.
- **Mixed-language input:** `--multilingual-source` enables transcription language
  tagging; `--language-confidence-threshold` defaults to `0.85`, with the same
  strict comparison and fallback rules as [transcribe](#transcribe). Translation
  follows the saved segment tags automatically. With `--skip transcribe`, an
  enabled `--multilingual-source` requires an already language-tagged transcript.
- **Output paths:** `--transcription-output PATH` selects the source JSON/SRT;
  `--output PATH` selects translated JSON/SRT; `--speech-output PATH` selects the
  narration M4A/base; `--video-output PATH` selects the final MP4. Defaults follow
  the individual commands. The MP4 defaults to
  `<narration-folder>/<original-video-stem>.<target>.video.mp4`. An explicit video output
  requires video input, enabled mux, and no synthesis preview.
- **Model paths:** use `--transcription-model-path DIR`,
  `--translation-model-path DIR`, and `--synthesis-model-path DIR` instead of
  `--model-path`. `--global-config PATH` applies across stages. Diarization retains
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
  transcription, translation, synthesis and speaker detection `cuda`.
- **Rendering:** `--render-threads 4` or `--render-threads 8` selects independent
  video-chunk processes. Defaults inherit `defaults.translate-video-text.render-threads`
  (`null` selects 75% of available logical CPUs, rounded down; minimum 1). Short
  previews use fewer workers when there are fewer chunks. `--render-threads 1`
  retains sequential rendering. Chunk rendering requires the default libx264 encoder;
  select one worker for other configured encoders. Temporary video-only chunks are
  stored beside the output and removed on completion or failure. Allow disk space
  for both the chunks and the staged final video. Audio is attached once after
  rendering. Plain muxing without visual text does not use rendering workers.
  Chunk encoding uses the configured quality/preset, including its normal B-frame
  compression. Joining chunks does not encode the video again.
  Before rendering, a console summary estimates how many frames contain rendered
  text, how many contain moving text, and the moving percentage. It uses the video
  frame rate without an extra decode; variable-frame-rate counts may differ.
  Moving text uses background colors sampled at the motion's source/target frames
  and interpolates RGB between them. This reduces repeated sampling, but approximates
  any abrupt background changes between those frames. Anchor colors are prepared
  before the rendering timer starts.
  Use `--render-text-motion false` to render saved static text positions without
  motion matching, motion-based timeline extensions or motion-color interpolation.
  Saved visibility spans and review decisions still apply. Motion is enabled by default.
- **Synthesis timing:** use `--synthesis-timing aligned|sequential` instead of
  `--timing`; the default is `aligned`. Other synthesis controls, including
  `--voice`, `--speaker-voice`, `--synth-model`, `--pronunciation-map`, `--speed`, `--audio-bitrate`,
  `--max-segments`, `--max-drift`, `--overlap-threshold`, `--auto-speedup`, `--retry-speedup`, and `--speedup-max`,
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
  `prepare-speech`, `synthesize`, `translate-video-text`, or `mux`; preparation is omitted without a map.
  Visual text runs only when enabled by `--translate-visual-text`.
  Other main stages run by default. Unknown names are
  errors. Enabled later stages need completed artifacts from skipped stages;
  use the output-path options above to select them. Diarization is enabled with
  `--diarize` and runs within transcription, not as an independently skippable stage.
- **Reusing transcription, translation and OCR:** when `--overwrite` is omitted or false,
  `run` reuses a complete matching transcript, translation or OCR JSON and reports the skipped
  step. Use `--overwrite true` to run those steps again. Other output conflicts
  retain their normal overwrite behavior. Select custom paths through the relevant
  output settings. A translation JSON can also point to a custom transcript;
  explicit transcript paths take precedence. Ambiguous matching transcripts
  require `--transcription-output`.
  `run` maintains `<input-stem>_generated/<input-stem>.pipeline.json` with SHA-256
  hashes of stage inputs, outputs and recorded settings. Matching records also
  allow synthesis, visual translation/rendering and mux to be skipped. Changed
  inputs, outputs or settings invalidate reuse; existing stale outputs retain
  normal overwrite protection. Successful visual stages are recorded individually
  so a later rendering failure preserves the completed OCR/translation records.
  At an interactive pipeline overwrite prompt, enter `s` to reuse the complete
  existing output for that step, `y` to replace it, or Enter to cancel. Skipping
  explicitly accepts the existing artifact even if its recorded hashes differ.
- **Shared controls:** `--resume` / `--no-resume` applies to transcription and
  translation checkpoints, synthesis clips, and visual-text caches (enabled by default).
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

Any command also accepts `--shutdown-on-success` to schedule a system shutdown
after it completes successfully. The bare flag or `--shutdown-on-success true`
waits 300 seconds; `--shutdown-on-success false` disables it. Specify a
nonnegative number of seconds to choose another delay, for example
`--shutdown-on-success 0` for an immediate shutdown. For `run`, shutdown is
scheduled after the entire pipeline succeeds. On Windows, cancel a pending
shutdown with `shutdown /a`.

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
| `--global-config PATH` | Application configuration JSON. | Packaged `config.json` |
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
| `--global-config PATH` | Application configuration JSON. | Packaged `config.json` |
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
  documentary.de.transcript.json        Source transcript
  documentary.de.transcript.srt         Source subtitles
  documentary.en.translation.json       Translation
  documentary.en.translation.srt        Translated subtitles
  documentary.en.voices.m4a             Narration
  documentary.en.voices.json            Timing/encoding report
  documentary.en.voices.clips/          Reusable FLAC clips
  documentary.de.visuals.json.gz        Source visual text (optional)
  documentary.en.visuals.json.gz        Translated visual text (optional)
  documentary.en.visuals.mp4            Video with translated visuals (optional)
  documentary.en.video.mp4              Final video with replacement audio
```

Default filenames use `<media-stem>.<language>.<purpose>` before the extension.
Selected ranges follow the purpose, such as `documentary.en.translation.100-120.json`.
Existing files are not renamed; explicit output names are preserved. Old transcript
names remain discoverable when skipping transcription. Narration replaces the
transcript/translation label with `voices` rather than stacking stage labels.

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

Each completed JSON result carries application warnings under
`processing.warnings`, grouped by originating stage. For example:

```json
{
  "processing": {
    "warnings": {
      "transcribe": [
        {"id": "stable-warning-id", "code": "TRANSCRIPT_REVIEW", "message": "Recognition needs review.", "source_segment_ids": ["s42"]}
      ],
      "synthesize": [
        {"id": "another-warning-id", "code": "UNSPOKEN_DIGITS", "message": "Digits remain after preparation.", "source_segment_ids": ["s87"]}
      ]
    }
  }
}
```

Translation, pronunciation/speech preparation, synthesis and visual processing
inherit upstream warnings. Rerunning a stage replaces its own warning group,
retaining upstream groups; resolved findings therefore disappear from that stage.
Merged audio/visual inputs deduplicate identical warning IDs while retaining
distinct source contexts. `processing.warnings` is the sole supported warning
format; entries are structured records rather than plain strings.

Standalone commands print the consolidated warnings after their normal output.
`run` prints one consolidated summary after its final stage. The same findings,
including context details, are appended to `<output-stem>.warnings.log`. Plain mux
does not create a new JSON just for warnings: it combines the narration/video
metadata and prints/logs the summary. Visual rendering's existing `.render.json`
also carries the combined metadata. Failures preserve the last successful JSON;
fatal preparation errors remain in the preparation log rather than being published
as a successful result.

## Interrupting and restarting

Press Ctrl+C to stop. Rerunning the same command resumes available work by default:

| Step | Saved work | Restart behavior |
| --- | --- | --- |
| Transcription | `<output-stem>.partial.jsonl`; automatic naming uses `<media-stem>.auto.transcript.partial.jsonl` | Keeps completed prefix and reprocesses about 30 seconds of overlap for context. Replaces the old tail to avoid duplicated text. |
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


Set `defaults.translate.text-correction-translation-threads` in your config to change the shared default of `1`. The CLI flag takes precedence. The setting limits concurrent requests for transcript translation, visual translation, OCR correction, and retranslation of changed subtitles. Review can also use it when a visual passage splits into multiple requests. Marian processes one batch at a time and uses `--batch-size` to control how many passages it groups in each batch.

Thread and worker settings accept an absolute count such as `8` or a percentage such as `75%`. In JSON, write a percentage as a string. Explicit percentages are rounded to the nearest whole thread, with a minimum of one and a maximum of the logical CPUs available to the process. For example, `75%` gives 15 on a machine with 20 available logical CPUs. This also applies to the Faster Whisper `cpu_threads` and `num_workers` backend options.

Parallel Codex translation processes contiguous blocks and combines results in source order. On resume, compatible speech translation journals are reused even if the thread count changes. OCR correction also resumes from the same correction cache when the thread count changes.

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator translate --input media/documentary_generated/documentary.de.json --target-language en --backend codex --text-correction-translation-threads 4
```

Visual translation collects duplicate normalized source text before queueing inference, sending each unique text only once per language pair and applying the result to all eligible matching elements. Rejected/disabled elements are excluded from that collection by default; `--translate-rejected true` opts them in without accepting or enabling them.

When you close **Video text review**, the JSON remembers its filters, selected
text elements, and whether **Review frames** is open, including that window's
filters and selected frames. Reopening the JSON restores this workspace and
scrolls both lists to the first selected row. Rows that no longer exist are
ignored. Close Review frames before leaving to keep it closed on the next startup.

After synthesis, the console reports mean and median speed factors for passages
that exceeded their available source windows, before and after any automatic
speed adjustment. For aligned timing, a `SYNTHESIS_SPEED_RECOMMENDATION` summary
also gives explicit mean/median `--speed` settings and percentage increases.
Each remaining overrun is corrected using the model’s settings before averaging.
This summary is saved in the warning log and timing JSON even below the overall
overlap warning threshold. These estimates do not guarantee that most passages
will fit; the median describes half of the overrunning passages. The timing JSON records each window, synthesized duration and
overrun under `window_overrun_diagnostics`. These factors are proportional
estimates; actual TTS durations may not scale exactly with requested speed.
