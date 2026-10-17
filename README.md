# Video/audio translator

Local documentary dubbing pipeline: **German transcription** using
Whisper large-v3 through faster-whisper. Generates a reusable JSON transcript and
German SRT subtitles for reviewing recognition accuracy in VLC. The `translate`
subcommand adds local German-to-English translation with timed English JSON/SRT.
The `synthesize` subcommand generates voice-only narration. The `mux` subcommand
copies the original video into a new MP4 with the narration replacing its audio.
Background music reconstruction and voice cloning are not included.

## Install

Python **3.11 or newer** on Windows, Linux or macOS. Python 3.13 is installed on
the development machine. Use an isolated environment; activation is optional.

Windows PowerShell, from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

Linux/macOS:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

Examples below use `python` to mean the environment's interpreter. Either activate
the environment or replace `python` with its full path as above. Installation
needs internet access. Missing models can be downloaded before inference with consent;
inference itself uses local files.
PyAV bundles FFmpeg libraries, so no separate FFmpeg executable is required.

CPU transcription and progress reporting have been confirmed working by the user.
GPU execution additionally requires the optional runtime dependencies below.

## Local files

Default models are configured in
`src/video_audio_translator/default_models.json`. Each task specifies a Hugging Face
repository, revision, local directory, and file list. The downloader constructs the
`https://huggingface.co/<repository>/resolve/<revision>/<file>?download=true` URLs.
All six requested Whisper files, including README.md, are configured.

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator transcribe --input media/documentary.mp4 --auto-install true
.\.venv\Scripts\python.exe -m video_audio_translator translate --input media/generated/documentary.de.json --auto-install true
```

Both operations check for missing model files and prompt in interactive terminals:
`Download the missing model files now? [y/N]`. `--auto-install true` (or the
bare flag) authorizes downloading without a prompt. `--auto-install false`
disables downloads and prompts. Noninteractive runs never wait for input; without
authorization they print guidance and exit with an error. `--auto-install` controls
Python dependencies independently; it does not authorize model downloads.

Downloads use Python's standard library; no curl or Hugging Face CLI installation
is needed. After setup, the requested operation continues. Existing nonempty files
are skipped. Downloads stream to temporary files, report progress, check available
Content-Length and publish only complete files. A failed download removes its
temporary file; rerunning skips the files already completed but restarts the failed
file from the beginning. Empty model files are replaced after download approval.
Existing files are not checksum-verified. For a suspect model, use a fresh model
directory. `--overwrite` applies only to transcript outputs, not model weights.

`main` is the configured revision. These URLs usually remain usable, but files on
`main` can change. For reproducible downloads, replace `revision` with an exact
repository commit hash. After changing revisions, use a new model
directory so cached files are not mixed with files from another revision.

`--models-config path/to/models.json` selects an alternate config file for
`transcribe` or `translate`. Relative directories remain relative
to the current working directory, including with a custom config. `--model-path`
overrides the configured directory. Configuration does not change supported backend
architectures; translation language pairs resolve through templates and overrides
described below. The packaged JSON is included in installations.
Inference still reads local files only; approved downloads happen during setup.

```text
models/faster-whisper-large-v3/   # Local CTranslate2 model
media/documentary.mp4            # Input video (or any other audio/video path)
transcripts/                    # Generated JSON and SRT
src/video_audio_translator/      # Python package
```

Download the files from [Systran/faster-whisper-large-v3](https://huggingface.co/Systran/faster-whisper-large-v3/tree/main)
using a browser, preserving their names, and place them together in the model folder:
`model.bin`, `config.json`, `preprocessor_config.json`, `tokenizer.json`, `vocabulary.json`.
Do not substitute a PyTorch `.pt` or GGUF model; those use different runtimes.
Model, input and output paths are configurable and may be outside the repository.
Relative paths are resolved from the current working directory.
`media/`, `models/`, `transcripts/`, and `.venv/` are ignored by Git.

## Transcribe

The CLI checks dependencies for the requested operation before processing media.
CPU transcription checks the recognition/decoding packages; CUDA transcription
and `check-gpu` additionally check runtime library loading. Existing working manual
CUDA installations are accepted without requiring NVIDIA pip packages.

When a required package/library is missing, an interactive terminal shows the exact
installation command and asks `Install these dependencies now? [y/N]`. Choosing yes
runs pip with the same Python interpreter as the CLI and then continues the request.
GPU packages are large downloads. Drivers and system runtimes cannot be installed
through pip; errors explain the manual steps. Installing pip packages does not
guarantee that incompatible or corrupt native libraries can be repaired automatically.

For automatic installation without a question, add `--auto-install true` (or just
`--auto-install`). To prevent installation and prompts, use `--auto-install false`.
If installation is declined, unavailable or fails, the command prints next steps.
Errors pause with `Press Enter to close...` when attached to an interactive terminal.
Use `--pause-on-error never` to disable this behavior. Redirected/noninteractive runs
never wait for keyboard input and exit with a nonzero status on failure.

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator transcribe `
  --input media/documentary.mp4 `
  --output transcripts/documentary.de.gpu.json `
  --device cuda --auto-install true
```

After installing GPU libraries the CLI restarts the same operation in a fresh Python
process. On Linux it supplies the NVIDIA pip-package library directories through
LD_LIBRARY_PATH for that process. It does not modify system environment settings.
Bootstrap still requires Python and this CLI package to be installed initially;
the setup here concerns operation-specific dependencies.

```powershell
python -m video_audio_translator transcribe --input ".\media\documentary.mp4"
```

Defaults: local `models/faster-whisper-large-v3`, German (`de`), CUDA with INT8/FP16,
first audio stream, speech detection (VAD) enabled, word timestamps enabled.
Output defaults to `media/generated/documentary.de.json` and
`media/generated/documentary.de.srt`. The `generated/` directory is created
beside the input file, including when the input is outside this repository.
For arbitrary inputs the default stem is `<input-stem>.<requested-language>`;
automatic language detection uses the suffix `.auto`.

Explicit paths and options:

```powershell
python -m video_audio_translator transcribe `
  --backend faster-whisper `
  --model-path ".\models\faster-whisper-large-v3" `
  --input ".\media\documentary.mp4" `
  --output ".\transcripts\documentary.de.json" `
  --language de `
  --device cpu `
  --backend-option beam_size=5 `
  --backend-option condition_on_previous_text=false
```

An explicit `--output` can be a base filename or end in `.json` or `.srt`; both
sibling files are always written. If neither recognized suffix is present, `.json`
is appended, preserving dots in the base name (e.g. `documentary.de` produces
`documentary.de.json` and `documentary.de.srt`).
Existing files are protected unless `--overwrite` is supplied. Decoding
or recognition failure leaves no new final outputs. Both files are staged first;
each final file is replaced atomically, but replacing an existing pair is not a
transaction across both files. A process/machine failure between replacements can
leave a mismatched pair; rerun with `--overwrite` in that case.

Other common flags:

| Flag | Meaning |
| --- | --- |
| `--language de` | Original language; `auto` enables detection. |
| `--audio-stream 0` | Zero-based **audio** stream index, not absolute container stream index. |
| `--vad` / `--no-vad` | Enable/disable speech detection. |
| `--initial-prompt "..."` | Source-language terminology and proper-name hints. |
| `--resume` / `--no-resume` | Resume a matching transcription checkpoint (default), or start afresh. |
| `--device cpu` / `--device cuda` | CPU or NVIDIA CUDA execution (default: CUDA for transcription). |
| `--compute-type auto` | INT8 on CPU; INT8/FP16 on CUDA. Explicit precision is also accepted. |
| `--verbose` | Debug logs and error tracebacks. |
| `--list-backend-options` | Show backend-specific names, types, defaults; no input/model required. |

### Backend-specific parameters

```powershell
python -m video_audio_translator transcribe --list-backend-options
python -m video_audio_translator transcribe --help
```

Repeat `--backend-option KEY=VALUE`. Use JSON for numbers, lowercase booleans,
`null`, arrays, and objects; ordinary strings need no JSON quoting. For strings
that look like JSON values, include JSON double quotes to force a string.
PowerShell example of a list:

```powershell
python -m video_audio_translator transcribe --input media/documentary.mp4 `
  --backend-option 'temperature=[0.0,0.2,0.4]' `
  --backend-option cpu_threads=8
```

`cpu_threads`, `num_workers`, and `device_index` configure model loading. Other
listed options configure transcription. `vad_parameters` accepts a JSON object;
its supported field names are also shown by `--list-backend-options`.
Unknown keys, duplicate keys, incompatible types and selected invalid ranges
are rejected before loading model weights. The backend retains responsibility
for its remaining semantic constraints. Common parameters cannot be overridden
through backend options. Task, timestamp mode, multilingual detection and clipping
are reserved to preserve German transcription and the original audio timeline.
`word_timestamps=false` is available if segment timing is sufficient.

### Hardware

CPU works on Windows/Linux/macOS. Large-v3 may be slow on CPU. NVIDIA acceleration
requires compatible CUDA 12 cuBLAS and cuDNN 9 libraries in the library search path;
installing an NVIDIA driver alone may not supply them. See
[faster-whisper GPU requirements](https://github.com/SYSTRAN/faster-whisper#gpu).

Install the optional GPU dependencies into the same virtual environment (large
downloads: NVIDIA cuBLAS, CUDA runtime and cuDNN packages):

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[gpu]"
.\.venv\Scripts\python.exe -m video_audio_translator check-gpu
```

On Windows the application discovers the installed NVIDIA packages' DLL directories
and registers them for the current process. No system PATH changes or CUDA Toolkit
installation are needed with these packages; a compatible NVIDIA driver is required.
A manual CUDA 12/cuDNN 9 installation on PATH is also supported.

On Linux, make the pip packages' libraries discoverable **before** starting Python:

```sh
.venv/bin/python -m pip install -e '.[gpu]'
export LD_LIBRARY_PATH="$(.venv/bin/python -c 'from importlib.metadata import distribution; from pathlib import Path; packages=("nvidia-cuda-runtime-cu12", "nvidia-cublas-cu12", "nvidia-cudnn-cu12"); print(":".join(sorted({str(Path(distribution(p).locate_file(f)).parent) for p in packages for f in distribution(p).files or [] if ".so" in str(f) and "/lib/" in str(f)})))')${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
.venv/bin/python -m video_audio_translator check-gpu
```

`check-gpu --device-index 0` verifies device availability, supported precision,
and loading cuBLAS/cuDNN without loading the model or decoding media. It does not
guarantee sufficient VRAM or exercise every cuDNN inference kernel. Errors exit
with a nonzero status and report missing setup steps. The transcription command
performs the same checks before audio decoding. Multi-GPU selections through
`--backend-option 'device_index=[0,1]'` validate all selected devices.

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator transcribe `
  --input media/documentary.mp4 `
  --output transcripts/documentary.de.gpu.json `
  --device cuda --compute-type int8_float16
```

The development machine has an RTX 3050 laptop GPU with 4 GB VRAM. Quantization
reduces memory use but does not guarantee that this model fits with all settings.
There is no automatic switch to CPU if CUDA fails; use `--device cpu` explicitly.
Apple GPU execution is not supported by this backend.
An out-of-memory error reports possible next steps. Keep model workers at their
default of one on the 4 GB GPU; increasing workers can increase memory consumption.
The existing CPU transcript is preserved by the separate `.gpu` output name above.

## Review in VLC

Open the original documentary, then choose **Subtitle > Add Subtitle File** and
select `media/generated/documentary.de.srt` (or your explicit output path).
An SRT with the same stem as the video,
placed alongside the video, can also be discovered automatically by VLC.

SRT is UTF-8 with millisecond timestamps. Cues are split using word timing when
available, targeting 84 characters and six seconds, with 42-character line wrapping.
Without reliable word coverage the full segment text is preserved. These targets
are heuristics, not a guarantee of exactly two lines or grammatical sentence breaks.

Music is fed directly to recognition. VAD skips likely nonspeech regions but does
not separate music from speech. Recognition can miss words or invent text; model
metrics are diagnostic signals, not calibrated correctness probabilities.

## JSON format (schema version 1.0)

The JSON is the canonical pipeline artifact; SRT is the review/export format.
All timestamps are seconds relative to the **start of the decoded audio stream**.
The normal documentary case assumes that audio starts with the video; container
edit lists, discontinuities or unusual audio/video start offsets may need a subtitle
delay in VLC and are not corrected here.

Top-level fields include `schema_version`, `created_at`, `timestamp_unit`,
`timestamp_origin`, `source`, `language`, `speakers`, `processing`, `segments`, `text`.
Processing records model path, dependency version, device, effective decoding/VAD
settings and elapsed time. Segments have stable sequential IDs, `start`, `end`,
`text`, `speaker_id`, optional word timings (an empty list when disabled), and
recognition metrics. The single `narrator` label is an assumption, not diarization.
Nonfinite numeric metadata (`inf`, `-inf`, `NaN`) is exported as JSON `null`;
this includes unbounded backend settings such as VAD maximum speech duration.
Segment and word timestamps must remain finite and valid; invalid timing is rejected.
Word text retains leading spaces from the backend; segment text is trimmed.
No-speech input produces an empty segment list and SRT with a console notice.

Future stages will synthesize the translated English text as speech,
and place it approximately on the original timeline. A few seconds of sentence
drift is acceptable; exact word placement and lip synchronization are unnecessary.

## Translate a transcript locally

Use the same CLI with the **translate** subcommand. It reads the transcription's
**JSON** file, not the video or SRT, and writes translated JSON and SRT.
The first backend uses [Helsinki-NLP/opus-mt-de-en](https://huggingface.co/Helsinki-NLP/opus-mt-de-en),
a compact Marian German-to-English model suitable for trying on CPU. This is a
baseline, not a claim that this older model provides the best available translation.
Names, technical terminology and cross-sentence references still need review.

### Download the translation model

The translation model is separate from Whisper. Download these files from the
[model files page](https://huggingface.co/Helsinki-NLP/opus-mt-de-en/tree/main) into
`models/opus-mt-de-en/`:

- `config.json`
- `generation_config.json`
- `tokenizer_config.json`
- `source.spm`
- `target.spm`
- `vocab.json`
- `pytorch_model.bin` (or `model.safetensors`, if available)

Alternatively, with the Hugging Face CLI installed in the environment:

```powershell
.\.venv\Scripts\hf.exe download Helsinki-NLP/opus-mt-de-en --local-dir models/opus-mt-de-en --include config.json generation_config.json tokenizer_config.json source.spm target.spm vocab.json pytorch_model.bin
```

To download missing files through the translation command itself:

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator translate --input media/generated/documentary.de.json --auto-install true
```

Model loading is local-only. Missing model files prompt for download before any
translation dependency downloads. `--model-path` can point to a different local
copy of the Marian model for the selected language pair. Other model architectures
need their own adapters; swapping arbitrary model directories is not supported.

### Run

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator translate --input media/generated/documentary.de.json --auto-install true
```

Default outputs: `media/generated/documentary.en.json` and `.srt`.
Without `--auto-install true`, an interactive terminal asks before installing missing
translation packages. The optional manual installation is
`python -m pip install -e ".[translation]"`. CPU is the default; `--device cuda`
enables GPU translation with CUDA-enabled PyTorch. Installation may download a large PyTorch
wheel. Once packages and model files are present, inference works offline.

Common options: `--input`, `--output`, `--model-path`, `--backend marian`,
`--source-language de` (optional assertion), `--target-language en` (default: en), `--device cpu`, `--batch-size 4`,
`--resume`/`--no-resume`, `--overwrite`, `--verbose`, and the shared dependency/pause options.

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator translate --list-backend-options
.\.venv\Scripts\python.exe -m video_audio_translator translate --input media/generated/documentary.de.json --backend-option num_beams=5 --backend-option max_new_tokens=384
```

Translation keeps the complete German transcript under `original_transcription`.
Each English segment records `source_text`, `source_segment_ids` and its source
time window. Adjacent recognition fragments are joined until a sentence ending,
speaker change, pause over two seconds or token limit. Overlong source segments
are split at word boundaries; their internal times are distributed proportionally
and marked `timing_approximate`. There is no target word alignment: English word
timings are empty, and SRT uses the translated unit's complete source window.
Long translated units can have more than two subtitle lines. This stage does not
fit synthesized speech duration or guarantee sentence/document-level consistency.
Model input is never silently truncated; incomplete generation fails with guidance.

## Interrupt and resume translation

Translation buffers completed batches and appends them to a journal beside its final
output, for example `media/generated/documentary.en.partial.jsonl`. Ctrl+C or a
crash leaves completed batches available. Rerun the same `translate` command to
reuse them automatically and continue with the next batch; an unfinished batch
is generated again. No overlap or text matching is needed.

The input transcript (including its content hash), model files, language pair,
target prefix, generation settings, device, batch size, runtime versions and
grouped source units must match. Incompatible checkpoints produce an error with
guidance to use another output path or `--no-resume`. Completed records are
validated against their source units and IDs; a torn final journal record is
ignored. Completed batches are validated before progress is printed; pending
records are written and synced at a 60-second wall-clock interval, checked as
batches finish. Completion and graceful interruption/error force a final flush.
The model is still loaded and source units rebuilt to validate a resume, but
completed batches do not run translation inference again.

The checkpoint is retained after errors and removed only after both final JSON
and SRT are saved. `--no-resume` starts a new checkpoint; it does not authorize
overwriting final files (`--overwrite` remains required). Processing metadata
records how many units were reused. Partial journals are internal recovery files,
not input for synthesis.

To resume a pipeline that already completed transcription, retain that completed
JSON and add `--skip transcribe` to `run`; keep translation enabled so it can resume.
This also avoids regenerating the source transcript and invalidating its checkpoint.

## Interrupt and resume transcription

Transcription saves completed segments to a persistent journal alongside its final
output, for example `media/generated/documentary.de.partial.jsonl`. Completed
segments are buffered, then appended and synced at a 60-second wall-clock interval,
checked as segments arrive. Completion and graceful interruption/error force a
final flush of eligible records. Ctrl+C or a crash leaves that
checkpoint available; rerun the same command to resume automatically.

Resume retains the saved prefix and restarts at a segment boundary roughly 30
seconds before the last saved speech (or from the beginning for shorter progress).
It prefers a nearby earlier pause when possible. The last 223 Whisper tokens from
the retained text before that boundary are supplied as context. Text after the
boundary is replaced, rather than matched or appended twice; word and segment
timestamps remain relative to the original audio start. Previously detected
language is reused when `--language auto` was selected.

The previous saved tail stays intact until new segments catch up with it, or the
resumed pass successfully finishes. A second interruption during that overlap
therefore preserves the older checkpoint. An incomplete last journal record from
a crash is ignored on restart; malformed complete records are reported as errors.
The journal is removed only after both final JSON and SRT outputs are saved.

Input/model paths, sizes and modification times, audio track, language, runtime
versions and transcription settings must match. A mismatch stops with guidance;
`--no-resume` deliberately starts a new checkpoint. Final outputs still require
`--overwrite` to replace. The journal is internal recovery data, not an input for
`translate`; downstream stages receive only completed transcript JSON.

Resume works in `transcribe` and `run`. In `run`, `--resume`/`--no-resume` controls
transcription recovery, translation recovery and synthesis clip reuse. Keep transcription enabled
to resume a partial transcript; `--skip transcribe` requires a completed JSON.
The source audio is still decoded again on restart; only recognition work before
the restart boundary is avoided. Restarting does not restore Whisper's exact
internal state, so text in the replaced section can change.

Both journals use compact JSONL: one JSON record per line, without indentation
or separator spaces. Writes append only new records, not the whole transcript.
The save interval uses elapsed processing time (`monotonic` clock), never the
audio position. A forced termination can lose work since the last disk flush;
an individual long-running inference step can delay the next interval check.
Graceful Ctrl+C saves completed pending work. During transcription overlap, the
old durable tail is retained until its replacement catches up or finishes.

## Run the whole pipeline

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator run --input media/documentary.mp4 --source-language de --target-language en --auto-install true
```

`run` performs transcription, translation, synthesis and video assembly sequentially,
passing artifact paths internally. For video input, the fourth step creates
`media/generated/documentary.en.mp4` by copying video and AAC packets without
re-encoding. Original audio tracks are replaced with the single narration track.
There are no shell pipes or progress messages to parse. The German transcript is
saved first under `media/generated/`; English translations and narration are saved
in the same directory. Translation and synthesis always default to the directory
of their input file, including when it is outside `generated/`.
Use `--skip synthesize --skip mux` to stop after translation. If translation fails, the source transcript remains
available: retry with standalone `translate` rather than repeating transcription.
Existing output protection still applies; `--overwrite` explicitly replaces outputs.

Use `--skip mux` to stop after narration, or `--video-output path/to/translated.mp4`
to override the final video path. By default the MP4 is saved beside the narration.
Audio-only inputs and `--max-segments` synthesis previews skip video assembly.
Supplying `--video-output` requires a video input, an enabled mux stage and no
preview. Synthesis can be skipped when an existing narration file is available.

`--skip` is repeatable and accepts exactly `transcribe`, `translate`, `synthesize`
or `mux`. Unknown names are CLI errors. For example, to reuse the existing German
transcript, translate it, and synthesize narration without assembling video:

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator run --input media/documentary.mp4 --target-language en --skip transcribe --skip mux --auto-install
```

Skipping a stage skips only that operation. If a later enabled stage needs its
output, that artifact must already exist. Default paths stay the same; use
`--transcription-output`, `--output`, or `--speech-output` to select existing
transcription JSON, translated JSON, or narration M4A respectively. A missing
artifact produces an error with its expected path and the relevant option.
Skipped stages do not install dependencies, download models, or overwrite their
artifacts. Progress numbering counts only enabled stages. Skipping all stages
exits without doing work. The earlier stage-specific skip flags have been removed.

### Select an audio track

Audio tracks are numbered separately from container streams: `0` is the first
audio track, `1` the second. Discover languages, titles, codecs and bitrates with:

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator list-audio-tracks --input media/documentary.mp4
```

Then add `--audio-stream 1` to `transcribe` or `run` to select the second track.
The selected track supplies the transcription, source bitrate and timing origin.
The default remains `--audio-stream 0`.

### Assemble a video from existing narration

If assembly fails, keep the completed artifacts and retry just this step:

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator mux --input media/documentary.mp4 --audio media/generated/documentary.en.kokoro.am_liam.m4a --language en
```

Use the same `--audio-stream` chosen for transcription to preserve its timing
offset relative to the picture. The default is zero. `--output` selects a custom
MP4 path; `--overwrite` replaces an existing output. The original video and
replacement audio are always protected. Missing PyAV dependencies use the same
interactive setup and `--auto-install` behavior as other commands.

Assembly copies video streams and the one AAC narration stream; existing audio,
subtitles and data tracks are omitted. It keeps the original video timestamps and
aligns narration to the selected original audio track's start. Neither stream is
cut to match the other's duration. If narration extends past the picture, a warning
is printed; there is no generated freeze frame or stretched video. The source video
codec must fit MP4; incompatibility produces an error instead of re-encoding.
Packet copying uses [PyAV's remuxing API](https://pyav.basswood.io/docs/stable/cookbook/basics.html).

No subtitle track is embedded by assembly. VLC can automatically discover nearby
SRT files with matching names, which can make the translated video show subtitles
by default. This is player behavior, separate from the AAC audio track; see
[VLC subtitle autodetection](https://videolan.videolan.me/vlc-3.0/libvlc-module_8c.html).

The `run` command requires `--target-language`. Its source defaults to German;
`--source-language auto` requests Whisper detection. `--device cuda` applies only
to transcription; `--translation-device cuda` and `--synthesis-device cuda` select
GPU execution for those stages separately. The unified `--auto-install` flag
and `--models-config` are shared across stages. Use `--output` for the translated
output, `--transcription-output` for the intermediate output, and separate
`--transcription-model-path` / `--translation-model-path` for model overrides.
Backend options are also separate:
`--transcription-backend-option beam_size=5` and
`--translation-backend-option num_beams=5`. Synthesis has `--synth-model`, `--voice`,
`--speed`, `--synthesis-model-path`, `--speech-output`, `--synthesis-timing`,
`--max-segments`, `--max-drift`, `--resume`/`--no-resume` and repeatable
`--synthesis-backend-option`. `--output` continues to mean translated JSON/SRT output.

## Generate narration locally

Start with five segments from an existing English translation:

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator synthesize --input media/generated/documentary.en.json --synth-model kokoro --voice am_liam --max-segments 5 --auto-install true
```

Replace the input with your actual JSON path. Remove `--max-segments 5` for the full
track. Kokoro and Liam are the English defaults, so `--synth-model` and `--voice`
can be omitted. `--voice Liam`/`liam` is an alias for `am_liam`.

Default outputs for that example are:

- `media/generated/documentary.en.kokoro.am_liam.preview.m4a`
- The matching `.json` timing report.
- A matching `.clips/` directory containing generated passage FLAC files.

Full tracks omit `.preview`. `--output path/to/narration` or `narration.m4a` selects
a custom M4A path and matching JSON report. Existing outputs require `--overwrite`.
The final audio is mono AAC in M4A, containing narration and silence only.
FLAC clips preserve the model's 24 kHz PCM16 audio losslessly.
The selected source audio stream bitrate is stored as `source.audio_bit_rate_bps`
in transcription JSON and preserved through translation. Synthesis uses that value
as its AAC target bitrate, falling back to **125 kb/s** when absent or invalid
(including older transcripts). It does not use the video/container bitrate.
Override this with `--audio-bitrate` on `synthesize` or `run`: `125`, `125k`,
`125K` and `125000` all request 125 kb/s. Bare positive integers up to and including
1000 are multiplied by 1000; larger bare integers are bits/s. A `k` or `K` suffix
always multiplies by 1000. Zero, negative and malformed values are rejected.
The override takes precedence over the source JSON bitrate and the fallback.
The synthesis report records the target bitrate and whether it came from the
CLI override, source metadata or the default. Actual AAC average bitrate may differ.
Encoding uses PyAV; no separate FFmpeg executable or temporary WAV track is needed. A full aligned
track is padded to the original duration if shorter; it may extend past the video
if the narration cannot fit naturally. No words are cut to force it to fit.

Synthesis defaults to NVIDIA CUDA and uses [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx).
Use `--device cpu` for CPU execution through ONNX Runtime. There is no silent CPU fallback.
The same Kokoro voice model runs through ONNX with espeak-ng phonemization; exact
pronunciation/prosody may differ from the original PyTorch/Misaki demo. Optional
dependencies are installed using the existing prompt or --auto-install true.
Manual install: `python -m pip install -e ".[synthesis]"`. The pinned runtime
supports Python 3.10-3.13; this project requires Python >=3.11.
The packaged espeak-ng loader supplies the phonemizer libraries/data; if native
loading fails, consult its error, or configure PHONEMIZER_ESPEAK_LIBRARY for a
manual espeak-ng installation. Kokoro uses ONNX Runtime rather than PyTorch,
including when running on GPU.

### GPU translation and synthesis

Synthesis defaults to CUDA; translation defaults to CPU. Both accept `--device cuda`
or `--device cpu`. In `run`, synthesis also defaults to CUDA; use
`--synthesis-device cpu` to change it. For example:

```powershell
.\.venv\Scripts\python.exe -m video_audio_translator synthesize --input media/generated/documentary.en.json --device cuda --auto-install true
.\.venv\Scripts\python.exe -m video_audio_translator translate --input media/generated/documentary.de.json --target-language en --device cuda --auto-install true
```

The CLI checks each runtime and asks before installing missing dependencies in an
interactive terminal. `--auto-install true` authorizes installation without that
question. Translation installs CUDA-enabled PyTorch 2.8.0 from the official CUDA
12.8 wheel index if needed. Synthesis installs ONNX Runtime GPU 1.21–1.26 with
its CUDA/cuDNN dependencies, replacing conflicting CPU/GPU ONNX installations.
This range keeps synthesis on CUDA 12 with the transcription runtime. Installing
these packages can involve large downloads; NVIDIA drivers must already work.
GPU ONNX Runtime also supports explicit CPU execution.

Setup restarts the command after installation. The pipeline checks all selected
runtimes before writing stage outputs. GPU inference has not been verified on
this machine from the agent environment.

Synthesis keeps completed clips under `<output-stem>.clips/`. Stable hashes include
the text, model file metadata, voice, language, generation settings, runtime versions
and device. Default `--resume` validates and reuses matching FLAC files (or legacy WAV clips, copied to FLAC) after a
crash; incomplete clips are regenerated, and the final track is assembled again.
CPU and GPU clips use separate cache entries. If final outputs already exist, use
`--overwrite` to replace them while reusing matching clips.

Model files live in `models/kokoro-82m/`. The synthesis section of
`default_models.json` declares each model's backend, directory, downloadable files,
explicit file URLs, languages and voice defaults. `--auto-install` authorizes both
model downloads and package installation. Configured HTTPS file URLs can
point to non-Hugging-Face hosts; Kokoro uses its ONNX runtime project's model release.

Model selection is separate from voice selection. The current `kokoro` adapter
supports English (US/UK), Spanish, French, Italian, Brazilian Portuguese and Hindi.
Voice/language compatibility is checked before downloading or generating audio.
It rejects Russian. A future Russian-capable engine will require a registered
adapter plus another model entry; a config name alone cannot implement an engine.
Use `run ... --skip synthesize --skip mux` for languages without a synthesis backend yet.

Useful options:

- `--speed 1.0`: speaking rate, accepted range 0.5 to 2.0; no automatic speed changes.
- `--timing aligned`: place passages near their source starts, adding silence and
  shifting later passages when speech would overlap. Default drift warnings start
  at three seconds (`--max-drift`). Larger drift is reported rather than truncated.
- `--timing sequential`: continuous listening without original source pauses.
- `--max-segments 5`: preview only the first five input segments, grouped naturally.
- `--resume` / `--no-resume`: reuse matching clips or regenerate them.
- `--list-backend-options`: show trim, pause and continuity settings.
- `--backend-option sentence_pause=0.3`: an example of backend-specific control.

The timing report links each passage to source segment IDs, source windows, actual
audio times, drift and cache paths. Clip caches include model file identity, text,
voice, language, speed/options and runtime versions in their keys. Valid cached
clips can be reused without loading the synthesis engine. A failure preserves
completed clips, so retrying can resume generation. Final M4A and report publication
is atomic per file, not a transaction covering both files.

Implementation checks used simulated audio; actual Kokoro inference could not be
verified in the agent environment because its package index did not provide the
runtime. CLI setup will attempt installation/download in your local terminal.

## Translation language pairs

Standalone `translate` reads the source language from the JSON. An explicitly
provided `--source-language` must agree with it. `--target-language` selects the
output language (English by default), is stored in JSON, and appears in output
filenames. Identical source/target languages are rejected before inference.

The translation config uses templates plus a small exception mapping:

```json
{
  "repository_template": "Helsinki-NLP/opus-mt-{source}-{target}",
  "directory_template": "models/opus-mt-{source}-{target}",
  "language_pairs": {
    "en-rm": {
      "repository": "Helsinki-NLP/opus-mt-en-ROMANCE",
      "target_prefix": ">>rm<< "
    }
  }
}
```

These fields live inside `translate` in `default_models.json`, alongside the
revision and common file list. For German → English no mapping is necessary:
the templates select `Helsinki-NLP/opus-mt-de-en` and `models/opus-mt-de-en`.
For English → Romansh (`rm`), the mapping selects the multilingual family and
inserts its target-language token. Other overrides can specify `directory`,
`revision`, `files`, and `target_prefix`. The prefix is included when counting
tokens, but excluded from saved source text. See the
[multilingual model card](https://huggingface.co/Helsinki-NLP/opus-mt-en-ROMANCE)
for its supported language tokens.

Not every language pair exists, and codes/files differ across OPUS models. Before
downloading translation weights, the downloader checks repository/revision metadata
and the requested filenames. An unavailable/incompatible pair fails with config
guidance; no pivot language or unrelated model is selected automatically. An installed
complete local model does not require this online check. Automatic selection does
not establish model quality for a given pair. Non-Marian models still need another
backend. For a custom local model, ensure its language pair matches the request.
