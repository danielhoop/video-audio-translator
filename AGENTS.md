# Project context and decisions

- Goal: a CLI pipeline accepting a local video/audio path, transcribing locally,
  translating to another language, and creating a replacement voice track.
- Initial content: a German documentary with one narrator and background ambience/music.
  First target language is English. Transcription currently preserves German;
  `translate` provides local text translation; `synthesize` provides voice-only TTS.
- The final new track should contain TTS narration only. Do not reconstruct music.
  Feed the existing mixed audio directly into transcription for this first iteration.
- Sentence timing can drift by several seconds. Exact word alignment, lip sync
  and a separate forced-alignment model are unnecessary initially. Diarization is
  now authorized for interviews, opt-in and disabled for ordinary narration.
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
- Automatic source-language detection (`auto`), CUDA INT8/FP16, speech detection
  and word timestamps are defaults. Explicit --source-language de selects German.
  Transcribe and run use --source-language as the primary flag; --language remains
  a compatibility alias. Translate's --source-language asserts the JSON language.
  Transcription, translation and synthesis default to CUDA. Visual and speech
  review GUI translation uses CPU regardless of CLI defaults or recorded device.
  Explicit --device cpu enables CPU transcription with automatic INT8 precision.
  No silent CPU fallback.
- Media decoding uses PyAV's bundled FFmpeg libraries, selecting a zero-based audio
  stream and resampling to mono 16 kHz. No separate FFmpeg executable is required.
- Validate the local model directory before inference and require
  `model.bin`, `config.json`, `preprocessor_config.json`, `tokenizer.json`, `vocabulary.json`.
- Model setup is integrated into transcribe/translate; there is no download-model command.
  Prompt for missing model downloads in interactive terminals. `--auto-install true`
  (or bare flag) authorizes downloads; false declines without asking. Noninteractive
  runs fail with guidance unless authorized. The same flag controls package setup.
  Default repositories, revisions, directories and file lists live in the packaged
  `src/video_audio_translator/config.json`. Include this JSON in distributions.
- `--config PATH` selects application configuration for every subcommand;
  `--model-path` overrides its directory. Config-relative directories resolve against
  cwd. Backend compatibility is still checked by each adapter.
- Register installed backend adapters, dependencies, runtime families and native
  parameter mappings under backends.<stage>.<backend> in config.json. There is no
  legacy configuration filename or flag alias. Transcription/translation model
  repositories, directories, revisions and download file manifests live in each
  backend's model object. Validation reads that same resolved file manifest;
  Markdown documentation files are optional at inference time. Synthesis models
  retain separate manifests under synthesize.models.<model>.
- Each model files entry is {"name": "relative-filename", "url": "https://..."}.
  Download directly from that URL; no implicit Hugging Face URL construction or
  file_urls compatibility mapping. Resolve optional {repository}/{revision}/
  {source}/{target} URL placeholders after language-pair overrides. Literal URLs
  do not change when descriptive repository/revision metadata changes. Pin URLs
  themselves for reproducibility unless they use a revision placeholder.
- CLI defaults live under defaults.<command>, with exact hyphenated argument
  names and no leading --. Explicit CLI values win; missing/invalid values use
  compiled fallbacks. Valid configured defaults may satisfy otherwise required
  arguments, including input and target-language. --config itself is a bootstrap
  selector and cannot select another file recursively through defaults.
- run inherits validated defaults from the owning standalone commands through
  RUN_DEFAULT_SOURCES. Keep defaults.run limited to orchestration-only arguments;
  do not duplicate shared flags such as source-language, target-language or speed.
  Unset namespaced overrides inherit the matching stage's default. Preserve each
  stage's setup/resume/overwrite settings unless run explicitly overrides them.
- Download only after user consent or --auto-install true, before inference. Use
  standard-library HTTP streaming to configured HTTPS URLs. Skip existing
  nonempty files, replace empty files after approval, stage incomplete downloads, check Content-Length when available,
  and publish complete files. No checksum claim for existing model files.
- Defaults use revision `main`; allow exact commit hashes for reproducibility.
  Changing revisions requires a fresh directory. --overwrite affects transcript outputs only.
- Canonical transcript: versioned UTF-8 JSON with source/processing metadata,
  source-language segments, optional word timestamps and recognition metrics.
  SRT is always generated alongside it. Times are seconds from decoded audio start.
- SRT splitting uses word timings where possible; keep every recognized word.
  The default speaker_id and speakers[].id are integer 0 (single-speaker
  assumption), not the string narrator. Missing speaker IDs also default to 0
  throughout translation, synthesis and subtitle correction. --diarize adds actual
  within-recording speaker clustering, not personal identity recognition.
- Output paths ending in `.json` or `.srt` select the same pair. Default:
  `<input-folder>/<input-stem>_generated/<input-stem>.<language>.json` and matching `.srt`.
  With auto, use the model's detected language for final filenames but retain a
  stable <input-stem>.auto.partial.jsonl recovery journal. Validate final paths
  once language metadata arrives. Explicit --output names are preserved.
  The pipeline follows result_json after transcription. With --skip transcribe
  and auto naming, discover a unique source transcript matching media/track;
  reject ambiguity with --transcription-output guidance and exclude translations.
  Create the <input-stem>_generated subdirectory automatically beside the media.
  Use the same naming helper for standalone transcription, auto-language final
  naming, pipeline preflight and skipped-stage discovery.
- When explicit output has neither a `.json` nor `.srt` suffix, append `.json`;
  preserve the full base filename, including language suffixes such as `.de`.
- --overwrite is tri-state for every output-writing command: omitted/null prompts
  with [y,N] on existing outputs in interactive terminals; bare/true allows
  replacement; explicit false aborts on conflicts. Never prompt/read stdin when
  noninteractive: fail with guidance instead. Decline/Enter/EOF cancels the entire
  operation/pipeline. Store resolved approval on the stage namespace to avoid
  repeated prompts. Preflight known pipeline paths before inference; defer paths
  requiring language detection until resolved. Preserve earlier completed stages
  if cancellation happens later. Input/model protections always remain in force.
  Stage complete outputs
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
  --source-language defaults to auto; --target-language is required unless a valid
  defaults.translate.target-language is configured (also inherited by run).
  --device selects transcription hardware; --translation-device and --synthesis-device
  select hardware for the other stages, defaulting to CUDA for translation and CUDA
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
  must match. --target-language is required for translate and run unless explicitly
  configured as a default; never infer the output language. Option listing needs no target language. Output JSON,
  filenames and model selection use the resolved pair; reject identical languages.
- Model config now uses repository_template/directory_template with {source}/{target},
  plus language_pairs overrides keyed source-target. Prefer mapping entries over
  templates. Example en-rm uses opus-mt-en-ROMANCE and target_prefix ">>rm<< ".
  This prefix is applied to model input/token counting, not stored source text.
- Download translation files from their resolved configured URLs without a
  host-specific repository API check. Fail with guidance for unavailable models; never silently pivot or choose another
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
- Translation CLI defaults: CUDA, batch size 4, deterministic beam search. Options:
  num_beams, max_new_tokens, length_penalty, no_repeat_ngram_size, early_stopping,
  max_input_tokens. Never silently truncate source text or incomplete generation.
- Translation uses CUDA-enabled PyTorch by default; explicit --device cpu selects
  CPU. Move the model and input tensors to the selected device.
- Translation dependencies (torch, transformers 4.x, sentencepiece, sacremoses)
  are optional and checked only when translating. Use existing install prompts,
  auto-install and pause behavior. Offer missing model downloads during setup.
- TTS is now authorized. `synthesize` reads timed transcript/translation JSON and
  writes mono AAC in M4A plus a JSON timing report. FLAC clips retain 24 kHz PCM16
  samples losslessly. No background music. Video remuxing is a separate operation.
  Default outputs are `<input-folder>/<stem>.voices`;
  previews add .preview. --output accepts M4A/JSON suffix or a base filename;
  legacy WAV suffixes are normalized to M4A.
- Keep --synth-model independent from --voice. First model is kokoro, through the
  kokoro-onnx 0.6.1 adapter with CUDA default and explicit CPU support through
  ONNX Runtime. Default English voice am_liam; Liam/liam alias accepted.
  Synthesis model registry lives under synthesize.models in config.json.
  Each model declares backend, files/URLs, languages, per-language voice defaults
  and compatible voice prefixes. Unsupported languages fail before setup/inference.
- Russian is not supported by this Kokoro adapter. Add a compatible model entry and
  registered backend adapter with its own dependencies/runtime versions later;
  do not silently synthesize Russian using an English voice/model.
- Kokoro ONNX and voice archive use explicit HTTPS release URLs in files entries.
  Reuse download consent and dependency consent mechanisms. Bundled espeak-ng is
  provided by espeakng-loader; this avoids hidden phonemizer model downloads.
- First adapter supports en/en-us/en-gb/es/fr/it/pt-br/hi. Japanese/Chinese require
  more phonemizer work and are not enabled here. This is an adapter capability list,
  not a claim that Kokoro itself supports no other languages.
- --speed defaults to 1.0; --max-segments N previews the first N source segments.
  Group adjacent text into natural passages. --timing aligned adds source pauses
  and shifts speech later to avoid overlap; sequential ignores source positions.
  Never truncate speech; only change speed automatically with explicit --auto-speedup.
  Warn beyond --max-drift
  (default 3 seconds), and when audio extends beyond the original timeline.
- Synthesize/run --overlap-threshold is a finite fraction from 0 to 1, default
  0.05. Measure grouped passage overruns at source starts before shifting playback:
  min(clip duration, max(0, source start + clip duration - next source start)).
  Sum over boundaries and divide by total clip duration, excluding inserted
  silence/padding; include cached clips. Report seconds, fraction, boundary counts
  and suggested speed in overlap_diagnostics, plus per-passage overlap/duration.
  Warn after successful aligned synthesis only when fraction > threshold, with
  estimated --speed current_speed*(1+fraction), corrected once using the model
  dynamic_speed_increase on that total estimate. Preserve the uncapped estimate
  for maximum-speed guidance and record correction details. Only change speed automatically
  with explicit --auto-speedup;
  if the estimate exceeds 2.0, explain the limit rather than suggest an invalid
  command. Sequential mode records diagnostics without this warning. Threshold
  changes must not invalidate cached audio. Previews measure generated passages.
- Synthesize/run --auto-speedup accepts bare/true/false, default false, and requires
  aligned timing. For each passage with a following source start, generate/reuse
  the requested-speed clip, then adjust on its own source-start-based overlap at
  current_speed*current_clip_duration/available_source_window, corrected once
  using the model's dynamic_speed_increase and capped at --speedup-max (default
  2.0, finite range 0.5–2.0; at least --speed when auto-speedup is enabled).
  defaults.synthesize.speedup-max is inherited by run; caps first/retry adjustments. fixed_factor and
  lookup_table are mutually exclusive; both disabled/missing means no correction.
  Kokoro uses the configured interpolated table, Silero fixed 1.01. Lookup uses
  total candidate speed, never the incremental retry multiplier; outside the
  table or lookup values <=1 apply no correction. No hardcoded 1.05 margin.
  Correction settings must not invalidate clip caches. Report correction inputs,
  method and capped output on every attempt. First
  retry uses requested speed; subsequent retries use selected speed and remaining
  own overlap. Apply once by default. --retry-speedup bare/true enables at most
  three adjustments; false is default and this flag requires --auto-speedup.
  Exclude inherited delay from retry eligibility and formula. Record own overlap,
  inherited delay/overlap and actual-timeline overlap separately. Stop on no improvement or no available window,
  and retain the shorter candidate. Last passage is not adjusted. Preserve speech
  and warn/shift later passages on residual overlap. Threshold affects warnings
  only, not retry eligibility. One TTS session accepts per-call speed; cache keys
  use actual speed and preserve base clip compatibility. Reports retain selected
  passage speed, initial duration, retry history, stop reason and residual overlap.
- Cache complete passage FLACs under `<output-stem>.clips/`, keyed by text, model
  identity/files, voice, language, speed, options and runtime versions. --resume is
  enabled by default; --no-resume regenerates clips. --overwrite protects/replaces
  final outputs and does not invalidate matching cached clips. Preserve completed
  clips when later generation fails. Stage final output files before publication.

# Local layout and commands

- `models/faster-whisper-large-v3/`: supplied model files.
- `media/documentary.mp4`: supplied sample video.
- `media/documentary_generated/`: default output directory for the sample pipeline.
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
- README.md is the user guide: installation followed by argument tables
  (argument, description, default) and examples for individual commands. The run
  section links to stage tables and explains only pipeline-specific differences.
  Order sections transcribe, diarize, translate, synthesize, mux, run,
  list-audio-tracks, check-gpu, followed by output layout, recovery and
  troubleshooting. Keep documented arguments synchronized with cli.py.
- Name current default models in the README overview, then use general terms
  such as transcription model, translation model and TTS engine in user-facing
  explanations. Preserve exact CLI identifiers, paths and compatibility details
  where needed. README_dev.md retains engine-specific implementation details.
- README_dev.md is the developer guide: architecture, model configuration,
  runtime setup, JSON contracts, checkpoint/cache internals and validation limits.
  Keep implementation details there and link both guides to each other.

# Working conventions

- Visual dictionary coverage is a separate language-neutral adapter in
  visual_dictionary.py. Root dictionary-review config owns engines/dependencies,
  pinned per-language file manifests and thresholds (80% word coverage, skip when
  digits exceed 75% of full text length). Keep source dictionary_review and target
  translation_dictionary_review separate. Preserve explicit review decisions on
  reassessment. review-video-text --dictionary-check defaults true via config;
  assess before showing rows and after edits without rerunning OCR/translation.
  Normal GUI persistence uses an ordered background queue with immutable snapshots,
  atomic publication and external-file fingerprint protection. Retain failed edits
  and backups; wait for pending saves on close/switch. Source edits retain target
  text with translation_outdated until retranslation or target acceptance; render
  the retained target when the user keeps it, preserving the outdated notice.
  Active queued translation requests still suppress pending targets.
  See docs/dictionary_inventory.md for configured languages,
  available transcription dictionary candidates and Chinese segmentation limits.
  Accepting source text in a translated visual JSON queues fresh translation with
  its recorded backend; target edits keep the user's wording. Manual translation
  also runs in the ordered save queue. Per-edit request IDs prevent stale merges
  and duplicate inference across overlapping snapshots. Translation failures still
  save corrected source with an outdated target and a visible error. Frame transfer
  includes translations; pending shared requests reuse one result. The gear dialog
  stores per-JSON thresholds under processing.visual_review.thresholds. Low OCR
  score uses that file's cutoff; Dictionary warnings was removed.
  Review startup parses JSON off Tk's thread. Show an activity indicator and stage
  explanations during startup/translation; ordinary saves use text status only.
  Table rows needing attention are black and okay rows dark green. Recalculate
  separate frame_text_lengths for enabled source/current target regions after
  edits, translation, frame transfers, rejection and undo; include retained outdated
  targets and exclude pending target text. Preserve original frame_ocr raw strings/lengths for similarity.
  Show Incl. and Short columns and a selected-item Included checkbox. Short uses
  saved OCR minimum letter/digit count, independent of confidence/inclusion; keep
  automatic_discard history when users explicitly include a short region. Toggling
  inclusion saves stored text decisions and preserves any unsaved editor contents.

- Documentary pronunciations use --pronunciation-map PATH on synthesize/run,
  with the pipeline map default under defaults.synthesize inherited via RUN_DEFAULT_SOURCES.
  run inserts prepare-speech between translate and synthesize when a map is selected;
  update synthesis_text directly in the translated JSON and pass that same JSON
  to synthesis with pronunciation_map=None. Do not create a separate speech JSON
  or preparation output option. Pipeline preparation always uses overwrite=True,
  independent of run --overwrite; preserve overwrite behavior for other stages.
  --skip prepare-speech reuses saved fields without reading the external map.
  Without a map omit preparation. Keep narration filenames based on
  the translation's stem. Preparation can run with synthesis skipped for review.
  Standalone prepare-speech exposes input/map/config/model/backend options
  and tri-state overwrite confirmation for in-place JSON updates, with its own
  defaults.prepare-speech. Publish JSON atomically without inference, dependencies,
  downloads or character normalization. Preserve original text/timing/IDs/metadata
  and SRT. Record per-segment
  synthesis_text plus speech_preparation with selected map/profile/override contents.
  Synthesis consumes saved synthesis_text and skips further pronunciation replacements,
  retaining engine normalization. Only an explicit standalone synthesize map flag
  rebuilds from original text; a configured map alone must not apply there.
  UTF-8 schema 1.0 contains languages keyed by exact normalized synthesis language,
  each mapping words/phrases to manually accepted pronunciations. Validate all
  entries/files and fail for missing selected languages before inference; also
  validate known configured paths in validate-config. Resolve paths against cwd.
  Preparation or explicit standalone synthesis applies whole-word/phrase, longest-first, case-sensitive map
  matches once before engine normalization. CLI pronunciation_overrides (run:
  --synthesis-backend-option) > documentary > model profile for names including
  case variants; legacy backend/profile matches remain case-insensitive.
  Never recursively replace values. Piper normalization consumes already curated
  text and synthesize_prepared avoids a second replacement pass. Retain original
  text and synthesis_text in reports, preserving JSON/SRT, voices and timeline.
  Include the selected dictionary/preparation metadata and supplied synthesis_text
  in existing cache identity; retain cache version and plain no-map identities.
  No new cache/migration or automatic universal
  transliteration. Future model proposals require manual review before acceptance.

- Russian implementation now includes `silero-ru` (Silero v5_6_ru, CC BY-NC 4.0)
  with internal automatic stress/ё/homograph handling, and `piper-ru` (Dmitri).
  `piper-uk` contains Lada/Mykyta/Tetiana; its native frontend accepts text and
  supplies no automatic stress disambiguation. English→Russian/Ukrainian pairs
  use the existing Marian adapter. `synthesize.default_models_by_language` selects
  Russian/Ukrainian models automatically; Kokoro is the fallback default. Explicit
  --synth-model and valid command-default selections take precedence. Keep
  translated JSON/SRT free of engine markup.
  New backend options/types/defaults/bounds, mappings and dependencies belong in
  config.json. Model files, sample rates and Piper native speaker IDs also live
  there; do not hardcode those model identities in shared pipeline code.
  Silero loads the approved local Torch package directly without torch.hub.
  Numeric Silero speed uses pitch-preserving PyAV atempo; Piper uses reciprocal
  length_scale. New adapters contribute model identity via cache_configuration().
  Keep existing Kokoro clip cache identities compatible. Real speech inference
  and audio tempo processing remain unverified in the agent environment.

- Piper Ukrainian text input now uses a configured text_normalization profile:
  lowercase, punctuation/character replacements, num2words 0.5.14 numbers and
  percentages, and Ukrainian letter-name spelling for unknown Latin tokens.
  Pronunciation dictionaries live in the model profile or --backend-option
  pronunciation_overrides (pipeline --synthesis-backend-option). Validate profile
  structure without optional packages in validate-config. Check all prepared
  passages against the local character map before loading weights; reject
  unsupported residual symbols rather than let Piper discard them. Preserve
  original JSON/SRT and record synthesis_text separately in timing reports.
  num2words belongs to registered Piper dependencies and normal auto-install.
  Reuse the current cache mechanism; no new cache version/migration was requested.
  The full local Ukrainian transcript passed text preparation (301 passages), and
  short CPU synthesis produced audio without missing-character warnings. Natural
  name pronunciation, contextual number grammar and stress still need review.

- Model capability checks run before media/dependency setup in run. Transcription
  models declare `languages`; translation models declare grouped `language_support`
  source_languages/target_languages plus existing explicit language_pairs overrides.
  Templates alone do not declare support for arbitrary combinations. Diarization
  declares language_independent or languages. Unknown automatic/multilingual source
  pairs must be rechecked after transcription and before translation model setup;
  retain completed transcription on failure. Reused tagged transcripts must check
  every language, while target-language segments pass through. validate-config
  checks all declarations/routing, registries/dependencies/options/mappings, model
  manifests, CLI defaults, diarization metadata, review thresholds and duplicate
  JSON keys. It must not install/download models or load inference libraries.

- Synthesis languages declare default_voice_ids as ranked arrays, never
  scalars. In absence of --voice use that language's array, assigning speaker N
  to index N modulo array length. Explicit pools and speaker overrides take
  precedence. English/en-us defaults rank am_liam then am_michael; other languages
  retain their original first voice in singleton arrays until configured otherwise.
  Each language declares voice_ids listing its full available catalog.
  Missing/null/empty default_voice_ids falls back to that language's catalog. Normalize
  aliases and validate compatibility against the local catalog, never voice_prefixes.
  Prefix metadata is optional; models without prefixes must work. Preserve users'
  configured voice ranking when editing configuration.

- run --device cpu/cuda is an optional global inference-device override. Explicit
  --transcription-device/--translation-device/--synthesis-device/--diarization-device
  take precedence independently of argument order. With no global value preserve
  stage defaults. defaults.run.device is null and belongs to orchestration;
  transcription-device inherits defaults.transcribe.device. Standalone transcribe
  explicitly given --device also selects nested diarization unless its specific
  flag is supplied. Standalone diarize accepts --device with the same precedence.

- Translation progress prints only when the completed integer percentage increases,
  with percentage immediately before completed/total units. Apply per language pair
  for multilingual translation and initialize the threshold from resumed units.

- New transcription export runs transcript_review after speaker/language tagging,
  before compact export removes words/metrics. Discard whole zero-duration
  segments. Automatically remove only exact repeated spans of >=8 whole words,
  >=80% zero-duration words and >=50% probabilities <0.2, with valid confidence
  for every word. Compare same-speaker/language earlier segments, default 20 s
  gap from prior end to current start, maximum configurable lookback 30 s.
  Settings live in top-level transcript-review in config.json; invalid/missing
  values use compiled fallbacks. Analyze zero-time subruns within longer matches.
  Retain valid surrounding text and source IDs; audit every removed passage's
  text/time/evidence. Do not mutate inference checkpoints or source media.
- Flag substantial text repetition/approximate similarity or many zero-duration
  words without deleting on those grounds alone. Persist review reasons/evidence
  and transcript_review.removed_passages despite compact export. Partial removals
  leave a review flag. review-transcript --input JSON prints annotated SRT-style
  entries or writes --output PATH; never change input JSON. Reanalyze existing
  input without applying removals, labeling proposals as suggested removal and
  saved removals as removed. No inference or optional dependencies. File output
  follows tri-state overwrite behavior. Default CLI args go in
  defaults.review-transcript; run inherits transcription behavior automatically.

- Generated SRTs also repair hyphenated compound boundaries. Using shared
  text_boundaries.compound_continuation, move the prior cue's trailing fragment
  into the next cue without whitespace, with matching speaker/language and
  <=0.5 s gap (50 ms overlap allowed). Preserve the prior cue's remaining text
  and timings; when the prior cue is only the fragment, absorb it and extend the
  next start time. Track both owners for SRT synchronization. Original JSON
  segments stay unchanged. Sync considers current, single-word-only and raw cue
  layouts for existing subtitle files. Suspended compounds remain separate.

- Before translation token-limit splitting, join adjacent hyphenated word
  fragments (Pinch- / Effekt -> Pinch-Effekt) without adding whitespace. Apply
  to existing and new transcripts, in standalone and multilingual translation.
  Require the same speaker/language, a gap of at most 0.5 s (allow 50 ms overlap),
  a letter at the next fragment's start and a word character directly before
  ASCII/nonbreaking/Unicode hyphen. Preserve suspended compounds such as
  Ein- und Ausgang (und/oder/sowie/beziehungsweise/bzw/and/or). Keep original JSON,
  retain both source segment IDs, and treat the combined word as indivisible
  during token-limit splitting. Do not infer/rejoin words without a hyphen.

- GPU failures must print the exact CPU argument: standalone transcribe/translate/
  synthesize use --device cpu; run uses --device cpu, --translation-device cpu or
  --synthesis-device cpu respectively. Diarization always uses
  --diarization-device cpu, including when nested in transcription. Keep failed
  operation/device context on exceptions via gpu_errors.gpu_call for setup/model
  loading/inference, so parent pipeline errors point to the right option.
  check-gpu has no CPU mode: suggest transcribe --device cpu instead. Preserve
  explicit device choice; never silently fall back. Do not suggest CPU for
  unrelated input/output errors or when the failed operation already uses CPU.

- correct_srt.py is a separate repository script for existing UTF-8 SRT files:
  --input PATH, optional --output PATH (default <input-stem>.corrected.srt), and
  tri-state --overwrite. Reuse the tolerant parser and subtitle merge rules;
  preserve the input file. SRT-only input lacks speaker/language boundaries.
  Fractional SRT seconds accept 1-3 digits and are right-padded to milliseconds.

- SRT presentation merges a single-word cue into the previous cue across gaps
  up to 0.2 s (allow 1 ms timestamp overlap), with matching speaker/language and
  combined limits of 8 s / 126 characters. Extend the previous end time. Keep
  source JSON segment text/timing unchanged. output.subtitle_layout records cue
  owners for synchronization. sync-srt-to-json chooses the merged or original
  layout by exact anchor count and retains whole segments only when every related
  cue, including cues shared by merged segments, remains unchanged.

- Print one blank line immediately on CLI entry, before argument parsing or any
  processing, so all output (including help and errors) is separated from the
  shell command. Keep this in main, shared by module and installed entry points.

- sync-srt-to-json imports edited UTF-8 subtitles without inference/dependencies.
  --input is SRT; --transcript defaults to its JSON sibling; --output defaults to
  that same transcript JSON (update in place, no .corrected file). Use the shared
  tri-state overwrite confirmation before replacing JSON. Normalize the input SRT in place without an
  extra confirmation: consecutive indices from 1, comma timestamps with exactly
  three millisecond digits, blank block separators. Preserve cue text, line breaks
  and styling; no merging or rewrapping. --overwrite controls JSON only. Stage SRT
  after successful parsing/synchronization, publish JSON then atomically replace
  SRT; individual replacements are atomic, the pair is not. No separate corrected
  SRT. Cue numbering does not affect alignment.
  Tolerate missing/repeated/gapped cue numbers and missing blank separators/indices.
  Skip empty timed cues and orphan indices after deletion/merging, with a notice.
  Fail on malformed nonempty content with file, line numbers and the exact raw
  SRT block.
  Existing outputs require confirmation or --overwrite true, including in-place
  JSON edits. --overwrite false refuses them without asking.
  Match normalized cue text plus millisecond start/end using sequence anchors,
  accounting for multiple SRT cues per JSON segment. Retain complete unchanged
  segments; reconstruct changed ranges and partially retained fragments per cue.
  Changed cues inherit preceding segment speaker/language, falling back to the
  first affected original segment at the start. Discard stale words/metrics.
- --give-transcription-details defaults false in transcribe (run inherits it).
  Omit words and recognition metrics from final JSON by default; preserve full
  internal/checkpoint details for subtitle splitting and nested speaker detection.
  Compact segments retain subtitle_cues when needed to reproduce the original
  SRT cue layout. Translation/TTS accept segments without words. Standalone
  diarization without retained words cannot split segments at speaker changes.

- Opt-in --multilingual-source on transcribe/run enables multilingual ASR decoding
  and Lingua text tagging after optional speaker splitting. Install the optional
  lingua-language-detector==2.1.1 package using existing prompts/--auto-install;
  models are bundled. --language-confidence-threshold defaults to 0.85, finite
  [0,1]. Overall explicit/initially detected source language remains the fallback
  and default filename code. Only switch a segment to another language when its
  top text-detector confidence is strictly > threshold; equal/lower falls back.
  Store selected segment.language and language_detection proposal/confidence/
  selected_language/fallback_applied/review metadata, plus top-level languages
  and detector summary. Allow manual tag edits. Scores are not calibrated truth.
  Tag each text segment independently of Whisper window language; no automatic
  within-segment language splitting. Preserve raw ASR journals and include the
  multilingual decoding flag in their signature. Threshold is postprocessing.
- Translation automatically honors segment language tags (or overall fallback),
  groups all work per language without crossing source language/speaker boundaries,
  loads each pair model once, and releases it before loading the next. Target-
  language segments pass through. Restore original chronological order/IDs on
  output copies. Preserve source tags and original transcript. Multiple source
  pairs require config model directories, not one --model-path. Prepare all model
  files/dependencies before inference. Use language-specific .partial.<code>.jsonl
  journals with normal compact/buffered recovery; retain all until final JSON/SRT
  publication. If overall source==target, use .translated.<target> output suffix.
  --multilingual-source with --skip transcribe requires a tagged existing JSON;
  translation itself detects tags without needing the flag or language detector.
- Multilingual inference and language-specific recovery have not been executed
  in the agent environment. No tests were requested for this implementation.

- Opt-in --diarize on transcribe/run enables NVIDIA Nemotron-3-Diarization; default
  false. Do not download/install its dependencies unless enabled or the standalone
  diarize command is requested. Standalone diarize reads completed source JSON and
  its source media/track, with --media/--audio-stream overrides, and writes distinct
  <input-stem>.diarized.json/SRT by default. Original inputs are protected.
- Use the official Q8 GGUF through NeMo-Speech.cpp 0.2.0 in a child process, avoiding
  Transformers 5/NeMo package conflicts with Marian's existing Transformers 4.x.
  Model repo/revision/files and runtime parent/version are in config.json.
  --auto-install and existing prompts cover model and native archive installation.
  Runtime assets have pinned SHA256, validated paths and atomic directory publish.
  Install under ignored models/runtimes, with process-local library paths only.
  Do not install system drivers. Runtime/model paths are configurable through
  --diarization-runtime-path/--diarization-model-path. Device is independent via
  --diarization-device cpu/cuda (default cuda), with no silent CPU fallback.
- Detect on the same decoded mono 16 kHz stream as Whisper. Native CLI requires a
  temporary PCM WAV; remove it and RTTM on exit. v3-offline is a stateful chunked
  preset, not a full attention pass; retain global speaker identity across chunks.
  Remap final RTTM labels to integer IDs starting at 0 in first-arrival order,
  maximum eight. Assign by temporal overlap to complete words and split segments
  at speaker changes without dropping recognized text. Retain recognition_segment_id,
  speaker_assignment_approximate and overlapping_speech flags; preserve unsplittable
  text with approximate dominant/nearest assignment. Warn on ambiguity/overlap.
- Diarization modifies only final exported transcript data, not raw ASR checkpoints.
  Failure preserves the recognition journal for retry; speaker detection itself
  reruns and partial speaker assignments are never published. With --skip transcribe,
  --diarize requires already diarized JSON; use standalone diarize first and pass
  --transcription-output. It is part of transcribe in the pipeline, not a fifth
  independently skippable stage. Translation already preserves speaker IDs and
  never merges different speakers.
- The default synthesis model supports prefix-free voice names across supported
  languages through its configured voice_ids catalog. Resolve by
  language-compatible prefix (adam -> am_adam, French siwis -> ff_siwis,
  Spanish alex -> em_alex, Portuguese alex -> pm_alex). Pools and speaker
  overrides share normalization; keep full IDs valid and reject ambiguous names.
  Other models do not implicitly inherit this catalog.
- --voice accepts a comma-separated pool, cycling by integer speaker ID modulo
  voice count. --speaker-voice NUMBER=VOICE is repeatable and overrides the pool;
  reject duplicates, unknown IDs, malformed assignments and incompatible languages.
  Liam and Michael aliases map to am_liam and am_michael. One voice keeps legacy
  behavior. Multiple voices use a '+' filename label; explicit output paths still
  override. Reuse one Kokoro ONNX session while selecting a voice per passage.
  Cache signatures use each actual voice rather than the whole mapping; store
  speaker/voice per report passage and the resolved mapping at top level.
  Overlapping source speech is synthesized sequentially, not mixed or cloned.
- Native inference and installations have not been executed here. Windows binary
  loading, 4 GB GPU fit and real German interview diarization quality remain
  unverified. No tests were requested for this implementation turn.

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
  --language en creates a new MP4 with copied video streams and AAC narration
  replacing only the selected original audio track; no video/audio re-encoding.
  Preserve other audio tracks, stream order, metadata and dispositions. Subtitle
  and data tracks are omitted. --audio-stream identifies replacement and timing origin; preserve
  picture timestamps and offset replacement audio to that original track's start.
  Interleave copied packets by decoding time, and skip only empty flush packets.
- Persist source.audio_stream through transcription, translation and synthesis
  report JSON. Standalone/pipeline mux reads the adjacent synthesis report unless
  --audio-stream was explicitly supplied; fall back to 0 when metadata is absent.
  Validate report/media identity and track range; moved paths can use an explicit
  override. Never mistake default pipeline 0 for an explicit override when reusing
  narration from another track. Preserving separate music tracks does not mix
  music with speech; most players select one audio track at a time.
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


- Synthesis defaults now omit voice/model names from paths: `<stem>.voices.m4a`,
  matching `.json` report and `.voices.clips/`; previews use `.voices.preview`.
  Keep explicit output paths and existing files unchanged. Reports/status list
  voices actually assigned to the requested passages; preserve configured rankings
  and speaker routing.
- Frame transfer defaults to rectangle similarity, with text Levenshtein retained
  as an independently selectable metric. Normalize corners by frame width/height; compare
  counts within 20% of source count inclusively. One rectangle uses mean corner
  difference <3%; multiple rectangles require every corner difference <3%, unique
  destination matches and >=80% matching source rectangles. Both thresholds are
  configurable and saved per JSON independently of text similarity.
  GridCandidateReview defaults to 4x4 unchecked image tiles, page navigation,
  click selection and double-click resizable preview. Accept selected/remaining
  reuse background transfer/save transactions. Retain CandidateReview as the
  legacy code fallback. Remember window geometry/state on ReviewWindow in session;
  first opening is maximized. Load thumbnails off Tk and discard stale results.

- Frame similarity supports Rectangles/Text checkboxes and an And/Or operator,
  with separate position/count and text-distance/text-length percentage inputs.
  Save selections/operator/thresholds atomically under processing.visual_review.
  frame_similarity after the Apply/review action; Cancel does not save. Show similar
  frames uses these saved settings too. Search Track supports Match case, Whole
  word and Regex; Whole word and Regex uncheck one another. Use re.IGNORECASE
  unless Match case is enabled. Invalid regex preserves the visible table and
  shows status. Search flags are session-only; frame navigation resets them.

- Review similar frames: Accept all shown (left of Next) checks pending frames on
  the current grid page without saving, retaining selections on other pages.
  Accept selected and close transfers checked frames and closes only on success;
  unselected frames remain untouched and failures keep the grid open.

- Individual rectangle pairing during frame transfer is configurable separately
  from frame similarity: exact original OCR string and/or normalized bbox corner
  positions, And/Or, and position tolerance (default 3%, inclusive; zero exact).
  Default pairing remains exact OCR only. Save frame_region_matching alongside
  frame_similarity in one metadata transaction. Preview and sync/async acceptance
  use the same frozen settings. Full layout replacement retains proximity pairing
  of leftovers/additions/disabling extras; matching modes keep/disable unmatched
  regions as selected. Visible dialog action: Apply to similar frames (review in
  the next step). Keep the direct-apply button hidden for now.

- Review complete frames right-click preserves multi-selection when clicking a
  selected row. Show Reject all text in selected frames for multiple selected
  rows and reject their deduplicated track IDs as one undoable batch. Clicking
  an unselected row selects it alone; similar-frame transfer uses the focused row.

- Text -> similar text(s) in the main review context menu searches individual
  current text tracks with rectangle/text similarity, adjustable position,
  Levenshtein and length thresholds, And/Or, and optional translation comparison.
  Two lists stage choices; single-click/Enter and Accept/Remove context actions
  support multiple rows. Apply uses stored text, normal acceptance/translation,
  ordered saves and one-batch undo; Cancel saves nothing. Include already accepted
  defaults on and remembers the user's on/off choice for the app session. It puts them on the
  left initially, never the right; turning it off removes their staged choices.
  Removing a choice never revokes a saved acceptance. Keep staged choices visible
  across metric changes and guard against stale text/session snapshots on Apply.

- Text similarity review propagates the reference decision: rejected/excluded
  reference -> rejection; otherwise acceptance. Show that action in the header,
  right-list title, context menu and Apply button. Never re-enable a rejected
  reference during rejection propagation. Skip already rejected no-ops; preserve
  text/timing and hidden accepted items. Rejection never queues translation.
  Validate the frozen reference signature on Apply even if it was not selected.

- OCR automatically groups frames within the configured lookahead when normalized
  rectangle similarity matches, using rectangle geometry only. Compare at least
  the configured sample count, extending past the time window when needed. The
  1-based configured member position selects the parent (default second); all
  other group members, including the first sampled frame, are children. Persist
  groups in processing.visual_review.similar_frame_groups and retain them through
  translation. group-similar-frames rebuilds groups for an existing visual JSON
  with custom time/sample/position/count thresholds and parent position.
  Hide similar/children is on by default in both review tables. Parent text,
  translation, review and geometry edits propagate to matched child regions in the
  same undoable save. Retain existing children's own sampled background/foreground
  style as a baseline during propagation and full-layout copying into child frames.
  Set sample_background for propagated children and all full-layout destinations;
  preview/export resample each picture before overlays, including shared tracks.
  Future OCR generates f-###### frame IDs/JPEGs and t-###### text IDs/PNG crops;
  preserve support and overwrite protections for legacy sample-/text- files.
  Complete-frame right-click can promote a child or release it
  without confirmation; releasing all children from a parent requires confirmation.

- Family building supports --family-builder static|dynamic on translate-video-text
  and group-similar-frames. Static preserves minimum-sample lookahead extension;
  dynamic follows consecutive matching samples until the first mismatch or the
  hard --lookahead-seconds limit (config default 60). Parent position is unchanged.
  Copy-similar settings save independent per-JSON static/dynamic copying and a
  lookahead limit under frame_similarity, also used for automatic parent edits.
  Chain updated child content using sampled geometry; walk earlier/later children
  as separate branches from the parent. Keep child_track_matching independent.
  frame_similarity.text_source selects original OCR (default) or corrected source
  text for Levenshtein; exact-string rectangle pairing still uses original OCR.
