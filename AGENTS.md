# Project context and decisions

- Goal: a CLI pipeline accepting a local video/audio path, transcribing locally,
  translating to another language, and creating a replacement voice track.
- Initial content: a German documentary with one narrator and background ambience/music.
  First target language is English. Transcription currently preserves German;
  `translate` provides local text translation; `synthesize` provides voice-only TTS.
- The final new track should contain TTS narration only. Do not reconstruct music.
  Feed the existing mixed audio directly into transcription for this first iteration.
- Sentence timing can drift by several seconds. Exact word alignment, lip sync,
  diarization and a separate forced-alignment model are unnecessary initially.
- Review transcription by loading German SRT subtitles in VLC with the original video.
- Local TTS is preferred if quality is good. Hosted TTS is acceptable up to USD 5
  per hour of audio; include retries when designing budget controls later.

# Implementation

- Python package in `src/video_audio_translator`, configured through `pyproject.toml`.
  Python >=3.11; development machine currently has Python 3.13.12.
- First backend: `faster-whisper==1.2.1`, using local Whisper large-v3 in CTranslate2
  format. Parakeet/Qwen may be evaluated later; keep backend APIs behind adapters.
- CLI: `python -m video_audio_translator transcribe` (after installing the package),
  or the installed `video-audio-translator` command.
- Common flags include backend, model/input/output paths, source language, device,
  compute type, audio stream, VAD, initial prompt, overwrite and verbose logging.
- Flexible settings use repeatable `--backend-option KEY=VALUE`, forwarded to the
  selected backend after checking names/types and basic ranges. JSON syntax for
  structured/scalar values; plain strings also accepted. No arbitrary Python eval.
- `--list-backend-options` lists supported names/types without model loading.
- Common flags and task/timeline controls cannot be overridden through backend options.
- German (`de`), CUDA INT8/FP16, speech detection and word timestamps are defaults.
  Transcription and synthesis default to CUDA; translation defaults to CPU.
  Explicit --device cpu enables CPU transcription with automatic INT8 precision.
  No silent CPU fallback.
- Media decoding uses PyAV's bundled FFmpeg libraries, selecting a zero-based audio
  stream and resampling to mono 16 kHz. No separate FFmpeg executable is required.
- Validate the local model directory before inference and require
  `model.bin`, `config.json`, `preprocessor_config.json`, `tokenizer.json`, `vocabulary.json`.
- Model setup is integrated into transcribe/translate; there is no download-model command.
  Prompt for missing model downloads in interactive terminals. `--auto-install true`
  (or bare flag) authorizes downloads; false declines without asking. Noninteractive
  runs fail with guidance unless authorized. Keep this separate from --auto-install.
  Default repositories, revisions, directories and file lists live in the packaged
  `src/video_audio_translator/default_models.json`. Include this JSON in distributions.
- `--models-config PATH` overrides the config for transcribe/translate;
  `--model-path` overrides its directory. Config-relative directories resolve against
  cwd. Backend compatibility is still checked by each adapter.
- Download only after user consent or --auto-install true, before inference. Use
  standard-library HTTP streaming to Hugging Face resolve URLs. Skip existing
  nonempty files, replace empty files after approval, stage incomplete downloads, check Content-Length when available,
  and publish complete files. No checksum claim for existing model files.
- Defaults use revision `main`; allow exact commit hashes for reproducibility.
  Changing revisions requires a fresh directory. --overwrite affects transcript outputs only.
- Canonical transcript: versioned UTF-8 JSON with source/processing metadata,
  source-language segments, optional word timestamps and recognition metrics.
  SRT is always generated alongside it. Times are seconds from decoded audio start.
- SRT splitting uses word timings where possible; keep every recognized word.
  The narrator speaker label is a single-speaker assumption, not detected identity.
- Output paths ending in `.json` or `.srt` select the same pair. Default:
  `<input-folder>/generated/<input-stem>.<requested-language>.json` and matching
  `.srt`. Create that subdirectory automatically. Explicit `--output` overrides this.
- When explicit output has neither a `.json` nor `.srt` suffix, append `.json`;
  preserve the full base filename, including language suffixes such as `.de`.
- Protect existing outputs unless `--overwrite` is supplied. Stage complete outputs
  before publishing; each replacement is atomic, the pair is not a single transaction.
- All filesystem locations are configurable. Resolve relative paths against cwd.
- JSON export converts nonfinite metadata/metrics to `null` while keeping strict
  JSON serialization. VAD defaults can legitimately include infinity (unbounded
  maximum speech duration); do not let this abort saving completed transcription.
  Segment and word timestamps are validated before normalization and must be finite.
- Check dependencies for the requested operation before inference. CPU transcription
  needs recognition/decoding packages; CUDA operations additionally check native
  runtime loading. Interactive terminals ask before installing missing packages.
- `--auto-install true` (or bare `--auto-install`) authorizes both model downloads
  and pip setup using the current interpreter; `--auto-install false` declines
  both without asking. This replaces the separate model download CLI flag. Print exact
  manual installation commands on failure. No automatic NVIDIA driver installation.
- Errors pause in interactive terminals unless `--pause-on-error never` is set.
  Never read stdin or pause when noninteractive. Defaults must work in scripts.
- GPU setup restarts the same command after pip, with Linux library search paths
  set for the child process. A restart marker prevents repeated installation loops.
- The user's CPU dependency request concerns transcription, not text translation.
- Translation has since been authorized: keep it in the same CLI as `translate`,
  with its own backend adapter and validated `--backend-option` settings.
- `run` orchestrates transcription, translation, synthesis and video assembly internally, with no pipes.
  --source-language defaults to de (auto allowed), --target-language is required.
  --device selects transcription hardware; --translation-device and --synthesis-device
  select hardware for the other stages, defaulting to CPU for translation and CUDA
  for synthesis. Separate model
  paths, intermediate/final output paths and backend options are exposed per stage.
  Saved transcription survives translation failure; retry via standalone translate.
  --skip synthesize --skip mux stops after translation. --output still selects the translated
  JSON; --speech-output selects the narration M4A/base path. --video-output selects
  the translated MP4, defaulting to <narration-folder>/<video-stem>.<target>.mp4.
  --skip mux stops after synthesis. Audio-only inputs and synthesis previews skip
  assembly automatically. Explicit --video-output requires an enabled mux stage,
  video input and no preview; synthesis may be skipped when reusing narration.
- Translation source is read from the transcript. --source-language, when supplied,
  must match. --target-language defaults to en on standalone translate. Output JSON,
  filenames and model selection use the resolved pair; reject identical languages.
- Model config now uses repository_template/directory_template with {source}/{target},
  plus language_pairs overrides keyed source-target. Prefer mapping entries over
  templates. Example en-rm uses opus-mt-en-ROMANCE and target_prefix ">>rm<< ".
  This prefix is applied to model input/token counting, not stored source text.
- Check translation repository/revision and requested filenames before downloads.
  Fail with guidance for unavailable models; never silently pivot or choose another
  language. Complete local model use requires no online availability check.
- First translation backend: Marian, default de-en resolves to Helsinki-NLP/opus-mt-de-en. This is a
  compact CPU baseline, not a claim of current state-of-the-art translation quality.
  Default model directory is `models/opus-mt-de-en/`, separate from Whisper.
- Input is the source-language schema 1.0 JSON transcript. Default output:
  `<transcript-folder>/<input-stem-without-trailing-source-language>.<target-language>.json`
  and matching SRT. Explicit output paths use the same suffix normalization.
- The translated JSON retains the original transcript and source segment IDs/text.
  Join adjacent fragments up to sentence/pause/speaker/token boundaries. Split
  oversized source segments at word boundaries and mark proportional timing
  approximate. English words must not inherit German word timestamps.
- Translation defaults: CPU, batch size 4, deterministic beam search. Options:
  num_beams, max_new_tokens, length_penalty, no_repeat_ngram_size, early_stopping,
  max_input_tokens. Never silently truncate source text or incomplete generation.
- Translation supports explicit --device cuda using CUDA-enabled PyTorch; CPU is
  the default. Move the model and input tensors to the selected device.
- Translation dependencies (torch, transformers 4.x, sentencepiece, sacremoses)
  are optional and checked only when translating. Use existing install prompts,
  auto-install and pause behavior. Offer missing model downloads during setup.
- TTS is now authorized. `synthesize` reads timed transcript/translation JSON and
  writes mono AAC in M4A plus a JSON timing report. FLAC clips retain 24 kHz PCM16
  samples losslessly. No background music. Video remuxing is a separate operation.
  Default outputs are `<input-folder>/<stem>.<model>.<voice>`;
  previews add .preview. --output accepts M4A/JSON suffix or a base filename;
  legacy WAV suffixes are normalized to M4A.
- Keep --synth-model independent from --voice. First model is kokoro, through the
  kokoro-onnx 0.6.1 adapter with CUDA default and explicit CPU support through
  ONNX Runtime. Default English voice am_liam; Liam/liam alias accepted.
  Synthesis model registry lives under synthesize.models in default_models.json.
  Each model declares backend, files/URLs, languages, per-language voice defaults
  and compatible voice prefixes. Unsupported languages fail before setup/inference.
- Russian is not supported by this Kokoro adapter. Add a compatible model entry and
  registered backend adapter with its own dependencies/runtime versions later;
  do not silently synthesize Russian using an English voice/model.
- Kokoro ONNX and voice archive use explicit HTTPS release URLs in file_urls.
  Reuse download consent and dependency consent mechanisms. Bundled espeak-ng is
  provided by espeakng-loader; this avoids hidden phonemizer model downloads.
- First adapter supports en/en-us/en-gb/es/fr/it/pt-br/hi. Japanese/Chinese require
  more phonemizer work and are not enabled here. This is an adapter capability list,
  not a claim that Kokoro itself supports no other languages.
- --speed defaults to 1.0; --max-segments N previews the first N source segments.
  Group adjacent text into natural passages. --timing aligned adds source pauses
  and shifts speech later to avoid overlap; sequential ignores source positions.
  Never truncate speech or automatically change speed. Warn beyond --max-drift
  (default 3 seconds), and when audio extends beyond the original timeline.
- Cache complete passage FLACs under `<output-stem>.clips/`, keyed by text, model
  identity/files, voice, language, speed, options and runtime versions. --resume is
  enabled by default; --no-resume regenerates clips. --overwrite protects/replaces
  final outputs and does not invalidate matching cached clips. Preserve completed
  clips when later generation fails. Stage final output files before publication.

# Local layout and commands

- `models/faster-whisper-large-v3/`: supplied model files.
- `media/documentary.mp4`: supplied sample video.
- `media/generated/`: shared default output directory for the sample pipeline.
  Transcription creates this directory; translation and synthesis write beside
  their respective inputs, without adding stage directories. Explicit output
  paths override defaults. Existing files are not moved or renamed.
- `transcripts/`: optional output directory retained for explicit output paths.
- All three directories and `.venv/` are ignored by Git. Preserve these exclusions.
- Git was initialized at the user's request. Do not commit unless requested.
- Windows install: `python -m venv .venv`, then
  `.\.venv\Scripts\python.exe -m pip install -e .`.
- Run from repo root:
  `.\.venv\Scripts\python.exe -m video_audio_translator transcribe --input media/documentary.mp4`.
- NVIDIA RTX 3050 laptop GPU, 4 GB VRAM. CUDA additionally needs compatible cuBLAS/
  cuDNN libraries; CUDA is the transcription default. On machines without NVIDIA
  CUDA (including macOS), select CPU explicitly with --device cpu.
- Optional GPU setup: `.\.venv\Scripts\python.exe -m pip install -e ".[gpu]"`.
  This installs NVIDIA CUDA 12 runtime/cuBLAS and cuDNN 9 packages. Windows DLL
  discovery is automatic and scoped to the running process; Linux must configure
  LD_LIBRARY_PATH before starting Python (see README).
- `python -m video_audio_translator check-gpu` checks GPU index, compute types and
  runtime library loading without loading model weights. Transcription performs
  these checks before decoding. Use `--device cuda --compute-type int8_float16`.
- GPU example output: `--output transcripts/documentary.de.gpu.json`, preserving
  the existing CPU transcript. GPU diagnostics are recorded in JSON processing metadata.
- See README.md for examples, output schema and limitations.

# Working conventions

- Pipeline --skip is repeatable, using the command names transcribe, translate,
  synthesize and mux; argparse rejects unknown names. This replaces both old
  stage-specific skip flags. Skip only the named stage, not downstream stages.
  Enabled consumers require existing artifacts from skipped producers; use
  --transcription-output, --output and --speech-output to override their paths.
  Report missing artifact paths with the relevant option; validate existing
  translated language before synthesis. Do not initialize/install runtimes or
  download models for skipped stages. Count enabled stages in progress and exit
  cleanly when all stages are skipped. Media inspection is unnecessary when both
  transcribe and mux are skipped. Runtime preflight still precedes inference.

- Keep dependency setup messages readable: separate explanation, technical details,
  installation commands and confirmation prompts with blank lines; list packages
  one per line. Always include a blank line before interactive questions.
- Keep the CLI cross-platform and backend-specific code out of output formatting.
- Transcription, translation, TTS and video remuxing are in scope. Background music
  reconstruction remains outside this implementation.
- Preserve user files, downloaded models and source media. Do not put generated
  media or model weights into version control.

# Implementation validation and environment limitations

- Translation now journals complete independent batches to
  <translated-output-stem>.partial.jsonl. --resume defaults on; --no-resume resets
  the journal, independently of --overwrite protection for final outputs. Pipeline
  --resume propagates to transcription, translation and synthesis.
- Validate translation checkpoints against input path/stat/content SHA256, model
  files/stat, language pair, target prefix, effective generation settings, device,
  batch size, runtime versions and grouped source unit SHA256/count. Validate each
  saved batch's offset, sequential IDs, source fields/timings, nonempty translated
  text and empty words list. Reject incompatible or corrupt completed records;
  ignore only an incomplete final record from a crash. Reuse the durable journal
  storage primitives shared with transcription (atomic header, buffered append/flush/fsync).
- Commit a translation batch only after all its results validate. Resume starts
  at the next batch, with no overlap; an interrupted batch repeats. Model loading
  and source grouping still occur before checkpoint validation. Keep checkpoints
  on errors and remove only after both JSON/SRT publish. Record reused unit count
  in processing.resumed_units. Do not pass partial journals to synthesis.
- When resuming run after translation interruption, use --skip transcribe to retain
  its completed input unchanged; keep translation enabled. --skip translate expects
  completed JSON and does not resume a partial journal. Translation checkpoint
  changes have not been executed or tested in this turn.

- Transcription now journals completed segments to <output-stem>.partial.jsonl;
  buffer records and leave checkpoints after Ctrl+C, inference errors or
  crashes. Ignore only an incomplete final JSONL record; reject corrupt completed
  records. Create the header atomically and normalize nonfinite metrics/options
  without allowing nonfinite segment/word timestamps.
- Both journals buffer records and append/fsync at a 60-second time.monotonic
  interval, checked when completed results arrive; never use audio timestamps to
  schedule disk writes. Force-flush eligible pending records on graceful errors,
  Ctrl+C and successful completion. During transcription overlap, retain the old
  saved tail until replacements catch up or successful EOF. A force kill can lose
  work since the last disk flush; a long inference step can delay interval checks.
  JSONL records use compact separators (comma/colon, no added spaces) and no
  indentation; preserve record newlines for crash recovery. Append only new data.
  Buffered checkpoint changes have not been executed or tested in this turn.
- Resume defaults on for transcribe and run. --no-resume explicitly resets the
  journal; --overwrite remains independent final output protection. Match input
  and model absolute paths, sizes/mtime_ns, audio stream, language, prompt, options,
  device/compute type and runtime versions before reuse. Do not silently reuse
  incompatible checkpoints. Full media decoding repeats on restart.
- Restart at a non-overlapping segment boundary at/before last saved speech minus
  30 seconds (or audio start), preferring a nearby earlier pause. Retain only the
  prefix, feed its last 223 tokens as initial context, and replace the rest. Restore
  all resumed word/segment times to the original audio timeline and reuse detected
  language for auto. No fuzzy text matching or duplicate overlap appending.
- Keep the previous journal tail until replacements catch up to its high-water
  timestamp, or EOF completes successfully. Commit replacement batches as one
  journal record so interrupted overlap does not roll saved progress backward.
  Delete the journal only after both JSON/SRT publish successfully. Downstream
  stages must never consume a partial journal. run propagates --resume to
  transcription, translation and synthesis; --skip transcribe still requires completed JSON.
- Resume processing metadata records start offset and context token count. Full
  audio duration stays intact; resumed passes cannot reconstruct total historical
  VAD duration, so record that as null and report the resumed range's VAD duration
  separately. Checkpoint changes have not been executed or tested in this turn.

- Audio track selection is zero-based among audio streams, not absolute container
  streams. --audio-stream works on transcribe/run; list-audio-tracks --input FILE
  lists indices, language/title, channels, codec and bitrate without loading models.
  Pipeline validates the selected track before inference.
- Video assembly is now authorized. mux --input VIDEO --audio NARRATION.m4a
  --language en creates a new MP4 with copied video streams and exactly one AAC
  narration track; no video/audio re-encoding. Original audio, subtitle and data
  tracks are omitted. --audio-stream identifies the source timing origin; preserve
  picture timestamps and offset replacement audio to that original track's start.
  Interleave copied packets by decoding time, and skip only empty flush packets.
- Mux output is staged and published atomically with existing overwrite protection;
  inputs are protected. Pipeline checks the final MP4 destination before inference.
  MP4 codec incompatibility fails clearly; completed intermediate artifacts survive
  and standalone mux can retry. Never truncate narration or extend/re-encode video
  to fit it. Warn when audio exceeds picture duration.
- New audio-track discovery and video assembly have not been executed/verified in
  this implementation turn. No inference or media encoding tests were requested.

- GPU translation uses CUDA-enabled PyTorch; GPU Kokoro uses ONNX Runtime, not
  PyTorch. Translation defaults to CPU; synthesis defaults to CUDA. Both accept
  explicit --device cpu/cuda. No silent CPU fallback when CUDA is unavailable.
  Pipeline flags are --translation-device and --synthesis-device; --device still
  selects transcription hardware. Never silently switch an entire GPU job to CPU.
- Missing GPU runtimes use existing install consent/auto-install behavior and a
  fresh-process restart. PyTorch setup uses 2.8.0 from the official cu128 index;
  ONNX setup uses onnxruntime-gpu[cuda,cudnn]>=1.21,<1.27 for CUDA 12, replacing
  conflicting CPU/GPU ONNX distributions. CPU operation accepts the GPU distribution.
  Probe native runtimes in a child process before replacing Windows DLL packages.
- Preflight all pipeline runtimes before creating outputs; independent restart
  markers prevent installation loops while allowing both GPU runtimes to be set up.
- Synthesis retains deterministic cached FLAC clips and validates them on resume.
  Older WAV clips can be read and copied to FLAC without regeneration or deletion.
  PyAV handles FLAC and AAC without a separate FFmpeg executable or temporary WAV.
- Transcription stores the selected original audio stream bitrate in
  source.audio_bit_rate_bps (bits per second), or null if unavailable; never use
  the combined container/video bitrate. Translation preserves source metadata.
  Synthesis uses a positive integer source bitrate as the AAC encoding target,
  falling back to 125000 bps for older JSON, missing or invalid metadata. The
  report retains source and records encoding codec/container/target bitrate and
  its origin. Actual AAC average bitrate may differ from the requested target.
- --audio-bitrate on synthesize and run overrides source/default AAC bitrate.
  Accept positive integers with an optional k/K suffix. Bare values <=1000 are
  multiplied by 1000; bare values >1000 are bits/s; k/K always multiplies by 1000.
  Reject malformed/zero/negative values during CLI parsing before inference.
  Record --audio-bitrate as the report's bit_rate_source for explicit overrides.
  Bitrate affects final encoding only, so existing FLAC clips remain reusable.
  Cache signatures include device and runtime versions. Final assembly restarts;
  completed matching clips survive crashes. Translation releases cached CUDA
  allocations before synthesis to limit VRAM pressure on the 4 GB laptop GPU.
- User confirmed CPU translation and Kokoro narration work. GPU translation and
  synthesis inference remain unverified in the agent environment.

- Synthesis CLI help/options and Python compilation passed. Simulated audio checks
  covered PCM WAV/report writing, preview alignment/padding, Liam alias, cache reuse
  without model loading, sequential timing, unsupported Russian and text grouping.
  kokoro-onnx installation from the agent environment failed with no matching
  distributions; PyPI lists version 0.6.1 with Python 3.10-3.13 support. Actual
  voice inference is not verified here; install/download via the CLI locally.
- Orchestration and language-pair checks passed with simulated stages/model calls:
  template resolution, en-rm override/prefix, source/target metadata and naming,
  internal artifact handoff, per-stage options/devices and unavailable-model errors.
  These checks did not run full transcription/translation or download model weights.
- Translation CLI help, option listing and Python compilation passed. Simulated
  backend checks covered grouping, bounded long-input splitting, source preservation,
  JSON/SRT output paths and dependency selection. Real translation inference remains
  unverified: `models/opus-mt-de-en/` is not present yet.
- User confirmed CPU transcription and progress reporting work. The existing
  `.venv` now contains faster-whisper 1.2.1 and CTranslate2 4.8.3.
- GPU device detection works, including INT8/FP16 support, but the required
  cuBLAS/cuDNN runtimes were absent at the start of GPU implementation.
- Installing NVIDIA packages from the agent environment returned no matching
  distributions; Windows wheels exist on PyPI. Install the GPU extra from a normal
  local terminal. Full GPU inference has not been verified in this environment.
- A `.tmp/` directory remains from trying a workspace-local temporary directory.
  Cleanup was rejected by the execution approval policy; it is ignored by Git.
