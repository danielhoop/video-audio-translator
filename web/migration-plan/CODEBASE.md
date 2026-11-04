# Codebase analysis and migration coverage

Snapshot: working tree inspected 2026-11-04, including pre-existing staged additions/modifications. The application is Python with an argparse CLI and Tk desktop interfaces. `web/` contains this migration plan, not an implemented server/client. Inventory below is derived from parsed source files; this is an architectural review of the full module/command surface, not a claim that every model or existing test has been executed.

## What can stay server-side

| Area | Current implementation | Migration assessment |
| --- | --- | --- |
| Command contract/defaults | `cli.py`, `cli_defaults.py`, `gui_commands.py` | Strong reuse: parser-driven desktop forms already separate command metadata from widgets. Add a restricted web DTO layer; never expose the full CLI as an arbitrary command endpoint. |
| Orchestration | `pipeline.py`, `pipeline_preflight.py` | Keep internal `run`, result_json handoff, capability checks, stages and skipped-stage discovery. Bind explicit managed artifacts to eliminate cross-user filesystem discovery. |
| Adapter registry/config | `backend_registry.py`, `config_validation.py`, `config.json` | Reuse registration/options/capability validation. Current config uses ContextVar and layered global/project/metadata precedence. Split operator code/runtime settings from user data settings. ContextVar does not replace explicit worker config propagation. |
| Recognition/languages/speakers | `cli.py`, `backends/faster_whisper.py`, `diarization*.py`, `language_detection.py`, `transcript_review.py` | Keep local recognition, optional native diarization and conservative cleanup/export. Avoid rewriting compact transcript, speaker/language, timing and warning rules. |
| Translation | `translation.py`, `multilingual_translation.py`, `parallel_translation.py`, Marian/Codex adapters | Keep grouping, generation completeness, original lineage, pair routing, journals and ordering. External Codex execution needs a separate service-credential policy. |
| Speech preparation/synthesis | `pronunciation.py`, `piper_text.py`, `number_harmonization.py`, `synthesis*.py`, Kokoro/Silero/Piper adapters | Keep text preparation and audio generation wholly in Python. Preserve saved synthesis_text, voice ranking/speaker routing, cache identities, overlap diagnostics and speed correction/retry semantics. |
| Media/output | `media*.py`, `audio_encoding.py`, `output.py`, `muxing.py`, `text_mux.py`, `white_noise.py` | Keep PyAV and current output semantics. Add HTTP range/proxy/WebVTT delivery, complete artifact manifests and portable references around the existing file publishers. |
| Visual extraction/translation | `video_translation.py`, RapidOCR adapter, `visual_text.py`, containment/orientation/include/merge helpers | Keep resumable OCR pipeline, sampled evidence, deterministic IDs and domain filters. Browser only requests/edits results. |
| Visual rendering | `visual_render.py`, `motion_colors.py`, `visual_overlap.py`, render threads/process/chunk modules | Keep native authoritative compositing/export and sampled backgrounds. Add resource limits, job ownership and preview endpoints. |
| Review domain | `translation_review.py`, `visual_transfer.py`, `visual_merge.py`, `visual_harmonization*.py`, `visual_timeline.py` | Substantial headless reuse. Web commands should call these rules rather than copy algorithms. Some helpers share modules with UI and must be extracted carefully. |
| Quality/terminology/dictionaries | `translation_assessment.py`, `language_config.py`, `translation_cleanup.py`, `visual_dictionary.py` | Retain provenance, exact directional term rules and advisory status. Treat provider execution and dictionary provisioning as approved server capabilities. |
| Persistence/recovery | `output.py`, `checkpoints.py`, visual caches, synthesis clips, review queues | Reuse byte formats/signatures. Add durable job metadata, revision manifests, fencing and CAS; existing atomically replaced files are not distributed transactions. |

## Where desktop coupling matters

- `gui.py` is the launcher, not the processing engine. Its `CommandProcess` already supervises CLI processes and merged output; use it as behavioral reference, not as the durable queue. It holds in-memory events and process state, which do not survive coordinator restarts.
- `visual_review.py` contains both `ReviewSession` and large Tk windows. Its module imports widget helpers at top level. A class called Session is therefore not proof that importing it is headless. T036 separates pure/domain functionality and preserves desktop imports.
- `ReviewSaveQueue` serializes snapshots using a one-thread executor and checks file fingerprints. This protects the current desktop workflow but does not coordinate different sessions/processes/servers. Keep its stale translation/request-ID semantics while implementing revisioned coordinator publication.
- `translation_review.py` is already mostly headless. Its save path publishes movie config, JSON and SRT individually, with backups and fingerprints. Wrap/extract preparation so the web can publish a complete revision set; do not advertise the existing save method as a cross-file transaction.
- `pronunciation_review.py` mixes candidate state, number decisions, sentence updates, autosave and playback with Tk. `terminology_ui.py` also contains data-store behavior. Extract the smallest reusable command services, leaving desktop navigation/dialogs intact.
- Manual regions, auto-merge, rejection confirmations, extension, transfer dialogs, harmonization and family operations have differing amounts of UI coupling. Task files name these boundaries individually; replacing the entire editor in one task is unsafe.
- `speech_review_preview.py` and `visual_video_preview.py` use local audio playback (`sounddevice`) and Tk controls. Reuse decoding/preparation/compositing portions but deliver audio/video to the browser. A server process must not play the user's preview through the host speakers.
- `gui_history.py` and `gui_settings.py` use workstation/user profile locations. They do not supply server-side multi-user ownership. Browser preferences/history belong to internal users and private project metadata.
- `gui_discovery.py`, sibling translation discovery, language-config defaults and recorded review directories are convenient on a workstation. In web jobs they must operate on an explicit authorized workspace/manifest, never an unrestricted shared root.
- Backend adapters, native diarization, setup restarts and assessment scripts can launch child processes. Cancellation must terminate trees, not just the Python parent. Model/dependency/font/dictionary setup and code-bearing adapter settings are operator-only in web mode.

## Current command coverage

The CLI currently registers twenty canonical commands, plus compatibility aliases. The standalone `correct_srt.py` also needs a deliberate web disposition.

| Current command / script | Web disposition | Task references |
| --- | --- | --- |
| `transcribe` | worker job; output JSON/SRT and review evidence | T026, T041, T066 |
| `review-transcript` | read-only server-generated report | T026, T035, T066 |
| `sync-srt-to-json` | imported correction preview and revisioned apply | T042, T066 |
| `diarize` | opt-in standalone/nested worker operation | T028 |
| `translate` | explicit target, provenance-preserving worker job | T027 |
| `assess-translation` | optional approved adapter job; default disabled externally | T034, T040 |
| `review-translation` | headless commands + browser phrase/term screens | T040, T043, T067, T068 |
| `dictionary` / `prevent-sync-problems` | candidate/map/number review domain + browser UI, never Tk launched from worker | T037, T043, T044, T068, T069 |
| `prepare-speech` | new managed revision with saved synthesis_text | T029 |
| `synthesize` | private TTS-only audio/report/clips worker job | T030, T058 |
| `mux` | authorized media job and complete artifact group | T031 |
| `translate-video-text` / `translate-visual-text` | OCR/translation/render worker modes | T032, T033 |
| `review-video-text` | browser text/frame review + headless actions | T036, T045–T057, T070–T075 |
| `group-similar-frames` | frozen regroup proposal/apply or standalone job | T050, T072 |
| `harmonize-video-text` | proposal/apply and reversible groups | T054, T074 |
| `mirror-config` | safe project/review settings only; global edits operator-only | T012, T035, T056 |
| `validate-config` | operator provisioning/readiness; sanitized capability errors to users | T012, T013, T035, T081 |
| `run` | one internal CLI pipeline job; earlier stages retained on failure | T025 |
| `list-audio-tracks` | bounded media inspection returning typed track DTOs | T010, T013, T064 |
| `check-gpu` | operator readiness diagnostic, not arbitrary tenant command | T013, T035, T081 |
| `correct_srt.py` | owner-bound utility preserving original input | T035, T042 |

## Visual workflow coverage beyond a simple OCR page

| Existing workflow | Domain tasks | Browser tasks |
| --- | --- | --- |
| Search/filters/coverage/short/inclusion/outdated source-target | T045–T047, T056 | T070–T071 |
| Multilingual visual pivot and explicit mirror-back | T096 | T070, T073 |
| Current/model/original edits and async retranslation | T039, T046 | T071 |
| Manual region draw/rotate/scope/delete | T048 | T071 |
| Merge/split/guided merge/timing partitions | T049 | T074 |
| Static/dynamic families/parent promotion/release/unlink/propagation | T050 | T072 |
| Rectangle/text similarity, separate region matching, copy/full replacement | T051 | T073 |
| Similar-text accept/reject propagation with staged choices | T052 | T073 |
| Selected-frame fresh OCR and inserted samples | T053 | T070–T071; add controls to these screens |
| Harmonization and master/subordinate restore | T054 | T074 |
| Hide/unhide/display spans/extension/manual motion | T055 | T075 |
| Original/final preview, sampled child background, playback/captions | T058–T060 | T071, T075 |
| Persistent thresholds/settings, session workspace, one-batch undo | T056–T057 | all relevant review screens |

T093 and T087 must check these workflows individually against existing tests and the desktop, not declare parity because a route exists.

## Existing test strategy and gaps

The test suite uses `unittest`. Several tests import/create Tk roots and need a graphical environment; others patch models and operate on synthetic JSON. Preserve these domain regressions and add HTTP/worker/browser layers. Existing tests do not establish authentication, cross-user storage isolation, durable queue claims, network-mount consistency, HTTP media ranges, or OAuth correctness.

Relevant families include artifact naming/output/ranges/progress, language config/multilingual pair routing, pronunciation/number/synthesis speed and warnings, mux/text-mux/rendering, translation assessment/review, visual decision/save/races/translation queue, frame transfer/families/geometry/merge/harmonization/timeline and launcher process/input behavior. The generated inventory below lists actual test files present in this checkout.

Known validation limits documented by the repository include unverified combinations of real speech engines/hardware, native runtime compatibility and natural pronunciation/stress quality. A simulated adapter test does not remove those limits. The migration's opt-in inference gate must record exactly which models/languages/devices were actually executed.

## Risks ranked for migration

1. Ownership/path leakage through nested JSON paths, shared caches, thumbnails, logs and native workers.
2. Stale review saves/translations and half-published file groups, especially across multiple processes or a delayed shared mount.
3. Resource contention: 4 GB GPU, nested render/OCR threads, long decode RAM use and many small cache files across the share.
4. Desktop domain/UI entanglement causing behavior loss during extraction.
5. Operator-only config/setup/provider execution accidentally exposed as user input.
6. Media playback/time/codec differences and advanced workflow parity being underestimated.
7. Backups/deletion/mount portability and future identity linking that preserves existing internal IDs.

The architecture and task dependencies place these safeguards ahead of the screens that consume them.

## Complete source and test inventory

The following section is generated from the inspected checkout. Line counts are a sizing snapshot, not a complexity score or a promise that modules remain unchanged during implementation.

Inventory totals: **135 Python modules, 35,007 source lines, 21 modules with direct Tk imports, 119 test modules**. Direct-import detection is not transitive headless safety.

| Source module | Lines | UI coupling marker | Purpose |
| --- | --- | --- | --- |
| [__init__.py](../../src/video_audio_translator/__init__.py) | 3 | No direct Tk import | Local transcription and reusable, timed transcripts. |
| [__main__.py](../../src/video_audio_translator/__main__.py) | 4 | No direct Tk import | Package/entry point or adapter; inspect implementation. |
| [artifact_naming.py](../../src/video_audio_translator/artifact_naming.py) | 98 | No direct Tk import | Range-aware default names, using original-media seconds from artifact metadata. |
| [assessment_adapters/__init__.py](../../src/video_audio_translator/assessment_adapters/__init__.py) | 1 | No direct Tk import | Bundled executable adapters for advisory translation assessment. |
| [assessment_adapters/codex.py](../../src/video_audio_translator/assessment_adapters/codex.py) | 66 | No direct Tk import | Codex CLI adapter. Stdout is exclusively the versioned response envelope. |
| [audio_encoding.py](../../src/video_audio_translator/audio_encoding.py) | 62 | No direct Tk import | Stream PCM to compressed audio using PyAV's bundled FFmpeg libraries. |
| [backend_registry.py](../../src/video_audio_translator/backend_registry.py) | 261 | No direct Tk import | Configuration-driven adapter registration and native parameter mappings. |
| [backends/__init__.py](../../src/video_audio_translator/backends/__init__.py) | 1 | No direct Tk import | Backend adapters keep recognition APIs separate from the CLI and output formats. |
| [backends/codex.py](../../src/video_audio_translator/backends/codex.py) | 162 | No direct Tk import | Codex CLI translation with a strict numbered plain-text response protocol. |
| [backends/faster_whisper.py](../../src/video_audio_translator/backends/faster_whisper.py) | 149 | No direct Tk import | Package/entry point or adapter; inspect implementation. |
| [backends/kokoro.py](../../src/video_audio_translator/backends/kokoro.py) | 71 | No direct Tk import | Kokoro voice generation via a local ONNX model and bundled phonemizer. |
| [backends/marian.py](../../src/video_audio_translator/backends/marian.py) | 135 | No direct Tk import | Local Marian model adapter; no network model loading. |
| [backends/piper.py](../../src/video_audio_translator/backends/piper.py) | 136 | No direct Tk import | Local Piper ONNX speech with native text or bundled espeak-ng processing. |
| [backends/rapid_ocr.py](../../src/video_audio_translator/backends/rapid_ocr.py) | 68 | No direct Tk import | Local PP-OCR ONNX adapter. Every model path is explicit; no engine downloads. |
| [backends/silero.py](../../src/video_audio_translator/backends/silero.py) | 122 | No direct Tk import | Local Russian Silero Torch package, with internal stress/homograph handling. |
| [checkpoints.py](../../src/video_audio_translator/checkpoints.py) | 283 | No direct Tk import | Durable transcription and translation journals. |
| [cli.py](../../src/video_audio_translator/cli.py) | 991 | No direct Tk import | Command-line entry point; heavy dependencies load only when needed. |
| [cli_defaults.py](../../src/video_audio_translator/cli_defaults.py) | 305 | No direct Tk import | Apply validated JSON defaults without changing explicit CLI arguments. |
| [config_mirror.py](../../src/video_audio_translator/config_mirror.py) | 294 | No direct Tk import | Mirror recognized configuration areas without copying movie content or IDs. |
| [config_validation.py](../../src/video_audio_translator/config_validation.py) | 276 | No direct Tk import | Validate configuration contracts without inference, downloads or optional engines. |
| [dependencies.py](../../src/video_audio_translator/dependencies.py) | 239 | No direct Tk import | Operation-specific dependency setup using the current Python interpreter. |
| [diarization.py](../../src/video_audio_translator/diarization.py) | 253 | No direct Tk import | Opt-in local speaker detection and timestamp-based transcript attribution. |
| [diarization_runtime.py](../../src/video_audio_translator/diarization_runtime.py) | 165 | No direct Tk import | Install a pinned native Nemotron runtime without changing Python ML packages. |
| [fonts.py](../../src/video_audio_translator/fonts.py) | 56 | No direct Tk import | Named visual fonts backed by local files and consent-based downloads. |
| [gpu.py](../../src/video_audio_translator/gpu.py) | 106 | No direct Tk import | CUDA runtime discovery and diagnostics, without loading model weights. |
| [gpu_errors.py](../../src/video_audio_translator/gpu_errors.py) | 66 | No direct Tk import | Keep GPU failure guidance specific to the operation and CLI entry point. |
| [gui.py](../../src/video_audio_translator/gui.py) | 1019 | Tk present | Separate Tk desktop application. Launch with python -m video_audio_translator.gui. |
| [gui_commands.py](../../src/video_audio_translator/gui_commands.py) | 263 | No direct Tk import | CLI-backed form/command model for the separate desktop launcher (no Tk). |
| [gui_discovery.py](../../src/video_audio_translator/gui_discovery.py) | 117 | No direct Tk import | Bounded, read-only filesystem suggestions for the desktop launcher. |
| [gui_help.py](../../src/video_audio_translator/gui_help.py) | 167 | No direct Tk import | Use-case explanations for the launcher's command information buttons. |
| [gui_history.py](../../src/video_audio_translator/gui_history.py) | 72 | No direct Tk import | Per-user launcher history: readable CLI lines and structured reload context. |
| [gui_process.py](../../src/video_audio_translator/gui_process.py) | 121 | No direct Tk import | Threaded CLI execution, merged output, optional exclusive log and cancellation. |
| [gui_settings.py](../../src/video_audio_translator/gui_settings.py) | 62 | No direct Tk import | Per-user launcher preferences, stored beside command history. |
| [gui_widgets.py](../../src/video_audio_translator/gui_widgets.py) | 243 | Tk present | Selectable, read-only text with label appearance for the desktop launcher. |
| [interaction.py](../../src/video_audio_translator/interaction.py) | 27 | No direct Tk import | Shared terminal/launcher input transport, including setup restart children. |
| [language_config.py](../../src/video_audio_translator/language_config.py) | 416 | No direct Tk import | Shared per-movie pronunciations, accepted vocabulary and remembered translations. |
| [language_detection.py](../../src/video_audio_translator/language_detection.py) | 51 | No direct Tk import | Conservative text language tags, independent of audio decoding windows. |
| [language_support.py](../../src/video_audio_translator/language_support.py) | 69 | No direct Tk import | Model language capabilities, checked without importing inference libraries. |
| [media.py](../../src/video_audio_translator/media.py) | 85 | No direct Tk import | Decode a selected audio stream without requiring an FFmpeg executable. |
| [media_cut.py](../../src/video_audio_translator/media_cut.py) | 93 | No direct Tk import | Accurate, zero-based media cuts through the bundled PyAV codecs. |
| [models.py](../../src/video_audio_translator/models.py) | 227 | No direct Tk import | Configured model downloads using Python's standard library. |
| [motion_colors.py](../../src/video_audio_translator/motion_colors.py) | 140 | No direct Tk import | Sample source pictures at motion endpoints; interpolate RGB during export. |
| [multilingual_translation.py](../../src/video_audio_translator/multilingual_translation.py) | 223 | No direct Tk import | Translate tagged source languages one model at a time, retaining source order. |
| [muxing.py](../../src/video_audio_translator/muxing.py) | 323 | No direct Tk import | Assemble translated MP4s, with optional prepared visual text rendering. |
| [number_harmonization.py](../../src/video_audio_translator/number_harmonization.py) | 196 | No direct Tk import | Interpret localized numeric text once, preserving decimal precision for TTS. |
| [options.py](../../src/video_audio_translator/options.py) | 95 | No direct Tk import | Typed KEY=VALUE options, validated against the selected backend's API. |
| [output.py](../../src/video_audio_translator/output.py) | 280 | No direct Tk import | Serialize the canonical transcript and VLC-compatible subtitles. |
| [parallel_translation.py](../../src/video_audio_translator/parallel_translation.py) | 122 | No direct Tk import | Independent contiguous Codex blocks with per-block recovery journals. |
| [pipeline.py](../../src/video_audio_translator/pipeline.py) | 638 | No direct Tk import | Coordinate selected operations, reusing existing inputs for skipped stages. |
| [pipeline_preflight.py](../../src/video_audio_translator/pipeline_preflight.py) | 33 | No direct Tk import | Validate pipeline language/model choices before dependency setup or inference. |
| [piper_text.py](../../src/video_audio_translator/piper_text.py) | 119 | No direct Tk import | Prepare text for character-based Piper voices without losing spoken content. |
| [progress.py](../../src/video_audio_translator/progress.py) | 21 | No direct Tk import | Shared fixed-column console progress formatting, without optional dependencies. |
| [pronunciation.py](../../src/video_audio_translator/pronunciation.py) | 445 | No direct Tk import | Reviewable documentary pronunciations, applied only to synthesis input. |
| [pronunciation_review.py](../../src/video_audio_translator/pronunciation_review.py) | 1210 | Tk present | Desktop review for Latin words found in translated Russian/Ukrainian text. |
| [render_chunks.py](../../src/video_audio_translator/render_chunks.py) | 244 | No direct Tk import | Independent video encoding; audio is muxed once by the caller. |
| [render_processes.py](../../src/video_audio_translator/render_processes.py) | 101 | No direct Tk import | Ordered process compositing through bounded shared RGB frame buffers. |
| [render_statistics.py](../../src/video_audio_translator/render_statistics.py) | 67 | No direct Tk import | Cheap pre-render estimates on the video's nominal presentation-frame clock. |
| [render_threads.py](../../src/video_audio_translator/render_threads.py) | 53 | No direct Tk import | Bounded, ordered frame rendering with independent worker caches. |
| [runtime_setup.py](../../src/video_audio_translator/runtime_setup.py) | 118 | No direct Tk import | Explicit CUDA setup for the PyTorch and ONNX Runtime adapters. |
| [sentence_edits.py](../../src/video_audio_translator/sentence_edits.py) | 280 | No direct Tk import | Confirmed sentence corrections across sibling transcripts and subtitle pairs. |
| [speech_review_preview.py](../../src/video_audio_translator/speech_review_preview.py) | 272 | No direct Tk import | Streaming original audio and reusable in-memory TTS for speech review. |
| [speech_review_translation.py](../../src/video_audio_translator/speech_review_translation.py) | 98 | No direct Tk import | Translate a reviewed source sentence using the registered local translation adapter. |
| [srt_retranslate.py](../../src/video_audio_translator/srt_retranslate.py) | 159 | No direct Tk import | Refresh dependent translations after subtitle corrections, before publication. |
| [srt_sync.py](../../src/video_audio_translator/srt_sync.py) | 227 | No direct Tk import | Import subtitle corrections using unchanged timed cues as alignment anchors. |
| [stage_warnings.py](../../src/video_audio_translator/stage_warnings.py) | 224 | No direct Tk import | Structured warning provenance shared by standalone commands and the pipeline. |
| [synthesis.py](../../src/video_audio_translator/synthesis.py) | 791 | No direct Tk import | Synthesize timed JSON transcripts into FLAC clips and AAC/M4A narration. |
| [synthesis_audio.py](../../src/video_audio_translator/synthesis_audio.py) | 61 | No direct Tk import | Audio operations shared by synthesis adapters; no engine dependencies. |
| [synthesis_speed.py](../../src/video_audio_translator/synthesis_speed.py) | 79 | No direct Tk import | Model-specific corrections to proportional, total synthesis speed targets. |
| [synthesis_warnings.py](../../src/video_audio_translator/synthesis_warnings.py) | 72 | No direct Tk import | Persistent, searchable diagnostics for the exact prepared TTS input. |
| [terminology_ui.py](../../src/video_audio_translator/terminology_ui.py) | 348 | Tk present | Translation vocabulary and ordered cleanup editor, embedded in speech review. |
| [text_boundaries.py](../../src/video_audio_translator/text_boundaries.py) | 12 | No direct Tk import | Conservative detection of a hyphenated word spanning text boundaries. |
| [text_mux.py](../../src/video_audio_translator/text_mux.py) | 90 | No direct Tk import | Render prepared visual translations and attach prepared narration in one pass. |
| [time_range.py](../../src/video_audio_translator/time_range.py) | 136 | No direct Tk import | Shared CLI time selection and zero-based artifact timelines. |
| [transcript_review.py](../../src/video_audio_translator/transcript_review.py) | 285 | No direct Tk import | Conservative recognition checks and a human-readable subtitle review report. |
| [translation.py](../../src/video_audio_translator/translation.py) | 331 | No direct Tk import | Translate canonical transcripts, retaining their source and approximate timeline. |
| [translation_assessment.py](../../src/video_audio_translator/translation_assessment.py) | 908 | No direct Tk import | Advisory LLM assessment, independent of translation and review GUIs. |
| [translation_cleanup.py](../../src/video_audio_translator/translation_cleanup.py) | 74 | No direct Tk import | Ordered, configurable cleanup of model output, retaining the unmodified text. |
| [translation_diagnostics.py](../../src/video_audio_translator/translation_diagnostics.py) | 18 | No direct Tk import | Shared context for completed adaptive translation retries. |
| [translation_review.py](../../src/video_audio_translator/translation_review.py) | 412 | No direct Tk import | Headless editing model for the speech translation review window. |
| [translation_review_ui.py](../../src/video_audio_translator/translation_review_ui.py) | 938 | Tk present | Tk review of translated speech; parsing and persistence stay off Tk's thread. |
| [video_translation.py](../../src/video_audio_translator/video_translation.py) | 1298 | No direct Tk import | Resumable visual-text pipeline, independent of narration transcripts. |
| [visual_auto_merge.py](../../src/video_audio_translator/visual_auto_merge.py) | 324 | Tk present | Guided merging of a frozen visible list, in forward-only review order. |
| [visual_containment.py](../../src/video_audio_translator/visual_containment.py) | 83 | No direct Tk import | Exclude OCR regions contained in a larger active region during each sample. |
| [visual_dictionary.py](../../src/video_audio_translator/visual_dictionary.py) | 216 | No direct Tk import | Language-neutral coverage assessment with replaceable local dictionary engines. |
| [visual_extension.py](../../src/video_audio_translator/visual_extension.py) | 96 | Tk present | Extend one shared text element into explicitly selected frame windows. |
| [visual_family_dividers.py](../../src/video_audio_translator/visual_family_dividers.py) | 68 | Tk present | Viewport-aligned family dividers without synthetic selectable table rows. |
| [visual_frame_similarity.py](../../src/video_audio_translator/visual_frame_similarity.py) | 186 | No direct Tk import | Group sampled frames by one-to-one rectangle and text matches. |
| [visual_frame_text.py](../../src/video_audio_translator/visual_frame_text.py) | 38 | No direct Tk import | Stable raw OCR summaries for subsequent frame-similarity review. |
| [visual_harmonization.py](../../src/video_audio_translator/visual_harmonization.py) | 403 | No direct Tk import | Deterministic, auditable temporal consolidation of stationary OCR elements. |
| [visual_harmonization_groups.py](../../src/video_audio_translator/visual_harmonization_groups.py) | 180 | No direct Tk import | Reviewable temporal groups and reversible master/subordinate relationships. |
| [visual_harmonization_ui.py](../../src/video_audio_translator/visual_harmonization_ui.py) | 303 | Tk present | Background temporal harmonization with an inspectable proposal and batch undo. |
| [visual_ids.py](../../src/video_audio_translator/visual_ids.py) | 9 | No direct Tk import | Numbered visual element IDs, preserving all existing identities. |
| [visual_insert_frames.py](../../src/video_audio_translator/visual_insert_frames.py) | 81 | No direct Tk import | Insert actual video samples between consecutive selected review frames. |
| [visual_language_config_ui.py](../../src/video_audio_translator/visual_language_config_ui.py) | 95 | Tk present | Editor actions for a movie's shared vocabulary and remembered translations. |
| [visual_manual.py](../../src/video_audio_translator/visual_manual.py) | 214 | No direct Tk import | Manual visual regions and OCR jobs processed by the ordered save worker. |
| [visual_manual_ui.py](../../src/video_audio_translator/visual_manual_ui.py) | 291 | Tk present | Draw manual text boxes on full-frame review canvases. |
| [visual_merge.py](../../src/video_audio_translator/visual_merge.py) | 205 | No direct Tk import | Reversible visual region merges, retaining every constituent in the JSON. |
| [visual_merge_cli.py](../../src/video_audio_translator/visual_merge_cli.py) | 96 | No direct Tk import | Noninteractive, reversible merging shared by CLI processing and JSON reuse. |
| [visual_merge_text.py](../../src/video_audio_translator/visual_merge_text.py) | 93 | No direct Tk import | Hyphen-aware joining at visual block boundaries, with local dictionary lookup. |
| [visual_merge_timing.py](../../src/video_audio_translator/visual_merge_timing.py) | 106 | No direct Tk import | Partition automatic merge inputs when their visible constituents change. |
| [visual_motion.py](../../src/video_audio_translator/visual_motion.py) | 238 | No direct Tk import | Text-first, exclusive sample matching and linear motion in video pixels. |
| [visual_ocr_include.py](../../src/video_audio_translator/visual_ocr_include.py) | 46 | No direct Tk import | Reassess inclusion patterns without overriding explicit review decisions. |
| [visual_orientation.py](../../src/video_audio_translator/visual_orientation.py) | 83 | No direct Tk import | Selective quarter-turn OCR and coordinate transforms; no inference imports. |
| [visual_overlap.py](../../src/video_audio_translator/visual_overlap.py) | 220 | No direct Tk import | Bounded, deterministic per-frame textbox rearrangement. |
| [visual_parent_unlink.py](../../src/video_audio_translator/visual_parent_unlink.py) | 62 | No direct Tk import | Remove released frames' windows from their former parents' text timelines. |
| [visual_pivot.py](../../src/video_audio_translator/visual_pivot.py) | 264 | No direct Tk import | Language-aware visual translation pivots and explicit reverse synchronization. |
| [visual_profiling.py](../../src/video_audio_translator/visual_profiling.py) | 93 | No direct Tk import | Temporary opt-in OCR diagnostics: set VAT_OCR_PROFILE to a new JSON path. |
| [visual_progress.py](../../src/video_audio_translator/visual_progress.py) | 51 | No direct Tk import | Bounded, timestamp-based progress for visual analysis and encoding. |
| [visual_regroup_ui.py](../../src/video_audio_translator/visual_regroup_ui.py) | 180 | Tk present | Frame-family regrouping dialog using the same algorithm as the CLI. |
| [visual_rejection.py](../../src/video_audio_translator/visual_rejection.py) | 136 | Tk present | Preview global rejection effects and prepare local, undoable hiding. |
| [visual_render.py](../../src/video_audio_translator/visual_render.py) | 885 | No direct Tk import | Composite cached text patches on original frames and optionally replace narration. |
| [visual_rerun.py](../../src/video_audio_translator/visual_rerun.py) | 259 | No direct Tk import | Fresh selected-frame OCR through the movie pipeline, with isolated replacement. |
| [visual_rerun_ui.py](../../src/video_audio_translator/visual_rerun_ui.py) | 135 | Tk present | Review-window entry point for cancellable selected-frame OCR replacement. |
| [visual_retranslation.py](../../src/video_audio_translator/visual_retranslation.py) | 130 | No direct Tk import | Re-run one visual source label with its recorded translation backend. |
| [visual_review.py](../../src/video_audio_translator/visual_review.py) | 5290 | Tk present | Local visual-text review with ordered background translation and persistence. |
| [visual_review_frames.py](../../src/video_audio_translator/visual_review_frames.py) | 105 | No direct Tk import | Save selected review pictures after OCR family membership is known. |
| [visual_review_overlap.py](../../src/video_audio_translator/visual_review_overlap.py) | 34 | No direct Tk import | Find review samples with intersecting visible element rectangles. |
| [visual_review_preview.py](../../src/video_audio_translator/visual_review_preview.py) | 102 | Tk present | Frame previews that fit their allocated space without driving layout size. |
| [visual_review_render.py](../../src/video_audio_translator/visual_review_render.py) | 276 | No direct Tk import | Optional, asynchronous final-text previews for the review windows. |
| [visual_review_save.py](../../src/video_audio_translator/visual_review_save.py) | 114 | No direct Tk import | Ordered background assessment and atomic persistence of immutable review snapshots. |
| [visual_review_search.py](../../src/video_audio_translator/visual_review_search.py) | 21 | No direct Tk import | Compile one matcher per track-table search, without optional dependencies. |
| [visual_review_serialization.py](../../src/video_audio_translator/visual_review_serialization.py) | 37 | No direct Tk import | Reuse timestamp formatting across immutable, ordered review snapshots. |
| [visual_review_settings.py](../../src/video_audio_translator/visual_review_settings.py) | 177 | No direct Tk import | Validated review thresholds stored with one visual JSON. |
| [visual_review_settings_ui.py](../../src/video_audio_translator/visual_review_settings_ui.py) | 206 | Tk present | Configuration dialog for the currently reviewed visual JSON. |
| [visual_review_translation.py](../../src/video_audio_translator/visual_review_translation.py) | 65 | No direct Tk import | Fresh translations executed only by the ordered review save worker. |
| [visual_review_widgets.py](../../src/video_audio_translator/visual_review_widgets.py) | 135 | Tk present | Shared keyboard behavior for review tables. |
| [visual_review_workspace.py](../../src/video_audio_translator/visual_review_workspace.py) | 278 | No direct Tk import | Per-document review workspace, separate from text decisions and undo. |
| [visual_text.py](../../src/video_audio_translator/visual_text.py) | 336 | No direct Tk import | Pure geometry, review and style rules for stationary visual text. |
| [visual_text_similarity.py](../../src/video_audio_translator/visual_text_similarity.py) | 50 | No direct Tk import | Similarity between individual stored text tracks, independent of table filters. |
| [visual_text_similarity_ui.py](../../src/video_audio_translator/visual_text_similarity_ui.py) | 395 | Tk present | Stage similar texts to receive their reference's accept/reject decision. |
| [visual_timeline.py](../../src/video_audio_translator/visual_timeline.py) | 180 | No direct Tk import | Effective visual display intervals, including gaps and hard frame replacement. |
| [visual_transfer.py](../../src/video_audio_translator/visual_transfer.py) | 570 | No direct Tk import | Raw-frame similarity and explicit, auditable OCR transfer plans. |
| [visual_transfer_ui.py](../../src/video_audio_translator/visual_transfer_ui.py) | 1021 | Tk present | Dialogs for finding, previewing and explicitly applying frame OCR transfers. |
| [visual_video_preview.py](../../src/video_audio_translator/visual_video_preview.py) | 713 | Tk present | Bounded, cancellable original-video playback inside the frame review window. |
| [white_noise.py](../../src/video_audio_translator/white_noise.py) | 87 | No direct Tk import | Optional bounded white noise for digital silence in replacement narration. |

### Existing test files

- [test_artifact_naming.py](../../tests/test_artifact_naming.py)
- [test_background_sampling.py](../../tests/test_background_sampling.py)
- [test_candidate_recheck.py](../../tests/test_candidate_recheck.py)
- [test_codex_translation.py](../../tests/test_codex_translation.py)
- [test_compact_json.py](../../tests/test_compact_json.py)
- [test_config_mirror.py](../../tests/test_config_mirror.py)
- [test_dynamic_frame_families.py](../../tests/test_dynamic_frame_families.py)
- [test_family_text_matching.py](../../tests/test_family_text_matching.py)
- [test_fonts.py](../../tests/test_fonts.py)
- [test_group_callback.py](../../tests/test_group_callback.py)
- [test_gui.py](../../tests/test_gui.py)
- [test_gui_input.py](../../tests/test_gui_input.py)
- [test_gui_output_restart.py](../../tests/test_gui_output_restart.py)
- [test_language_config.py](../../tests/test_language_config.py)
- [test_manual_region_rejection.py](../../tests/test_manual_region_rejection.py)
- [test_marian_output_limit.py](../../tests/test_marian_output_limit.py)
- [test_mux_language.py](../../tests/test_mux_language.py)
- [test_number_harmonization.py](../../tests/test_number_harmonization.py)
- [test_ocr_concatenation.py](../../tests/test_ocr_concatenation.py)
- [test_ocr_include.py](../../tests/test_ocr_include.py)
- [test_output_directory.py](../../tests/test_output_directory.py)
- [test_paragraph_experiment.py](../../tests/test_paragraph_experiment.py)
- [test_parallel_translation.py](../../tests/test_parallel_translation.py)
- [test_progress.py](../../tests/test_progress.py)
- [test_project_config_default.py](../../tests/test_project_config_default.py)
- [test_pronunciation.py](../../tests/test_pronunciation.py)
- [test_pronunciation_review.py](../../tests/test_pronunciation_review.py)
- [test_rectangle_similarity.py](../../tests/test_rectangle_similarity.py)
- [test_render_chunks.py](../../tests/test_render_chunks.py)
- [test_render_optimizations.py](../../tests/test_render_optimizations.py)
- [test_render_processes.py](../../tests/test_render_processes.py)
- [test_render_statistics.py](../../tests/test_render_statistics.py)
- [test_render_text_motion.py](../../tests/test_render_text_motion.py)
- [test_render_threads.py](../../tests/test_render_threads.py)
- [test_sentence_edits.py](../../tests/test_sentence_edits.py)
- [test_separator_experiment.py](../../tests/test_separator_experiment.py)
- [test_speech_grouped_numbers.py](../../tests/test_speech_grouped_numbers.py)
- [test_speech_review_preview.py](../../tests/test_speech_review_preview.py)
- [test_speech_review_translation.py](../../tests/test_speech_review_translation.py)
- [test_srt_retranslate.py](../../tests/test_srt_retranslate.py)
- [test_stage_warnings.py](../../tests/test_stage_warnings.py)
- [test_start_gui.py](../../tests/test_start_gui.py)
- [test_static_frame_reuse.py](../../tests/test_static_frame_reuse.py)
- [test_synthesis_speed.py](../../tests/test_synthesis_speed.py)
- [test_synthesis_warnings.py](../../tests/test_synthesis_warnings.py)
- [test_synthesis_window_overruns.py](../../tests/test_synthesis_window_overruns.py)
- [test_terminology_ui.py](../../tests/test_terminology_ui.py)
- [test_text_mux.py](../../tests/test_text_mux.py)
- [test_time_range.py](../../tests/test_time_range.py)
- [test_translation_assessment.py](../../tests/test_translation_assessment.py)
- [test_translation_cleanup.py](../../tests/test_translation_cleanup.py)
- [test_translation_review.py](../../tests/test_translation_review.py)
- [test_video_translation.py](../../tests/test_video_translation.py)
- [test_visual_auto_merge.py](../../tests/test_visual_auto_merge.py)
- [test_visual_containment.py](../../tests/test_visual_containment.py)
- [test_visual_dictionary.py](../../tests/test_visual_dictionary.py)
- [test_visual_display_spans.py](../../tests/test_visual_display_spans.py)
- [test_visual_element_frame_navigation.py](../../tests/test_visual_element_frame_navigation.py)
- [test_visual_element_frames.py](../../tests/test_visual_element_frames.py)
- [test_visual_empty_filter_edits.py](../../tests/test_visual_empty_filter_edits.py)
- [test_visual_family_async.py](../../tests/test_visual_family_async.py)
- [test_visual_family_dividers.py](../../tests/test_visual_family_dividers.py)
- [test_visual_family_performance.py](../../tests/test_visual_family_performance.py)
- [test_visual_family_selection.py](../../tests/test_visual_family_selection.py)
- [test_visual_filter_selection.py](../../tests/test_visual_filter_selection.py)
- [test_visual_frame_actions.py](../../tests/test_visual_frame_actions.py)
- [test_visual_frame_copy.py](../../tests/test_visual_frame_copy.py)
- [test_visual_frame_copy_modes.py](../../tests/test_visual_frame_copy_modes.py)
- [test_visual_frame_navigation.py](../../tests/test_visual_frame_navigation.py)
- [test_visual_frame_text.py](../../tests/test_visual_frame_text.py)
- [test_visual_frame_thumbnails.py](../../tests/test_visual_frame_thumbnails.py)
- [test_visual_frame_visibility.py](../../tests/test_visual_frame_visibility.py)
- [test_visual_glyph_clipping.py](../../tests/test_visual_glyph_clipping.py)
- [test_visual_harmonization.py](../../tests/test_visual_harmonization.py)
- [test_visual_harmonization_groups.py](../../tests/test_visual_harmonization_groups.py)
- [test_visual_image_actions.py](../../tests/test_visual_image_actions.py)
- [test_visual_insert_frames.py](../../tests/test_visual_insert_frames.py)
- [test_visual_manual_merge_list.py](../../tests/test_visual_manual_merge_list.py)
- [test_visual_manual_motion.py](../../tests/test_visual_manual_motion.py)
- [test_visual_merge.py](../../tests/test_visual_merge.py)
- [test_visual_merge_cli.py](../../tests/test_visual_merge_cli.py)
- [test_visual_merge_text.py](../../tests/test_visual_merge_text.py)
- [test_visual_merge_timing.py](../../tests/test_visual_merge_timing.py)
- [test_visual_orientation.py](../../tests/test_visual_orientation.py)
- [test_visual_overlap.py](../../tests/test_visual_overlap.py)
- [test_visual_parent_unlink.py](../../tests/test_visual_parent_unlink.py)
- [test_visual_pivot.py](../../tests/test_visual_pivot.py)
- [test_visual_profiling.py](../../tests/test_visual_profiling.py)
- [test_visual_range_selection.py](../../tests/test_visual_range_selection.py)
- [test_visual_region_matching.py](../../tests/test_visual_region_matching.py)
- [test_visual_regroup.py](../../tests/test_visual_regroup.py)
- [test_visual_rejection.py](../../tests/test_visual_rejection.py)
- [test_visual_render_language.py](../../tests/test_visual_render_language.py)
- [test_visual_rerun.py](../../tests/test_visual_rerun.py)
- [test_visual_retranslation.py](../../tests/test_visual_retranslation.py)
- [test_visual_review.py](../../tests/test_visual_review.py)
- [test_visual_review_actions.py](../../tests/test_visual_review_actions.py)
- [test_visual_review_activity.py](../../tests/test_visual_review_activity.py)
- [test_visual_review_escape.py](../../tests/test_visual_review_escape.py)
- [test_visual_review_overlap.py](../../tests/test_visual_review_overlap.py)
- [test_visual_review_performance.py](../../tests/test_visual_review_performance.py)
- [test_visual_review_preferences.py](../../tests/test_visual_review_preferences.py)
- [test_visual_review_preview.py](../../tests/test_visual_review_preview.py)
- [test_visual_review_races.py](../../tests/test_visual_review_races.py)
- [test_visual_review_render.py](../../tests/test_visual_review_render.py)
- [test_visual_review_save.py](../../tests/test_visual_review_save.py)
- [test_visual_review_serialization.py](../../tests/test_visual_review_serialization.py)
- [test_visual_review_widgets.py](../../tests/test_visual_review_widgets.py)
- [test_visual_search_options.py](../../tests/test_visual_search_options.py)
- [test_visual_text_similarity.py](../../tests/test_visual_text_similarity.py)
- [test_visual_transfer.py](../../tests/test_visual_transfer.py)
- [test_visual_transfer_async.py](../../tests/test_visual_transfer_async.py)
- [test_visual_transfer_grid.py](../../tests/test_visual_transfer_grid.py)
- [test_visual_translation_filters.py](../../tests/test_visual_translation_filters.py)
- [test_visual_translation_queue.py](../../tests/test_visual_translation_queue.py)
- [test_visual_unsaved_prompt.py](../../tests/test_visual_unsaved_prompt.py)
- [test_visual_video_preview.py](../../tests/test_visual_video_preview.py)
- [test_visual_video_text.py](../../tests/test_visual_video_text.py)
- [test_white_noise.py](../../tests/test_white_noise.py)
