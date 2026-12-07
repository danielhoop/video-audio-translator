"""Coordinate selected operations, reusing existing inputs for skipped stages."""

import sys
import math
import time
from pathlib import Path

from .dependencies import ensure_dependencies
from .models import model_config, normalize_language
from .output import check_outputs, default_transcription_output, output_paths
from .progress import format_progress
from .stage_worker import run_stage_in_worker


STAGES = ("validate-config", "transcribe", "translate", "dictionary", "prepare-speech", "synthesize", "translate-video-text", "mux")


def confirm_missing_recorded_outputs(state, enabled, source, target):
    """Ask before regenerating outputs that a relevant completed stage recorded."""
    approved = set()
    stage_names = {"transcribe": "transcribe", "translate": "translate", "synthesize": "synthesize",
                   "ocr": "translate-video-text", "visual-translate": "translate-video-text",
                   "visual-render": "translate-video-text", "mux": "mux"}
    for key, record in state.data["artifacts"].items():
        kind, _, language = key.partition(":")
        stage = stage_names.get(kind)
        if stage not in enabled or not isinstance(record, dict):
            continue
        if kind == "transcribe" and source != "auto" and language != source:
            continue
        if kind in {"translate", "synthesize", "visual-translate", "visual-render", "mux"} and language != target:
            continue
        outputs = record.get("outputs")
        if not isinstance(outputs, dict):
            continue
        missing = [entry["path"] for entry in outputs.values()
                   if isinstance(entry, dict) and isinstance(entry.get("path"), str)
                   and not Path(entry["path"]).is_file()]
        if not missing:
            continue
        message = (f"\nPipeline state records completed step {key}, but expected files are missing:\n\n"
                   + "\n".join(missing) + f"\n\nIf you renamed or moved files, manually update {state.path} "
                   "and restart the pipeline.")
        print(message, file=sys.stderr, flush=True)
        if not sys.stdin.isatty():
            print(f"Noninteractive run: step {stage} will be run again if needed.", file=sys.stderr, flush=True)
            continue
        try:
            answer = input(f"\nRun {stage} again? [y/N] ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            raise ValueError("Pipeline cancelled because recorded output files are missing.")
        state.remove(key, pending_rerun=True)
        approved.add(kind)
    return approved


def require_artifact(path: Path, skipped: str, consumer: str, option: str) -> None:
    if not path.is_file():
        raise ValueError(f"Cannot run {consumer}: --skip {skipped} requires an existing file at:\n"
                         f"{path}\nUse {option} to select the existing artifact, "
                         f"or omit --skip {skipped} to create it.")


def matching_source_range(args, metadata: dict) -> bool:
    from .time_range import requested_range, selected_range
    start, end = requested_range(args)
    saved = metadata.get("time_range")
    if not saved:
        return start == 0 and end is None
    if not isinstance(saved, dict):
        return False
    full = metadata.get("media_duration_seconds")
    if type(full) in (int, float) and math.isfinite(full) and full > start:
        start, end = selected_range(args, full)
    elif end is None:
        return False
    return (type(saved.get("start")) in (int, float) and type(saved.get("end")) in (int, float)
            and abs(saved["start"] - start) <= 0.001 and abs(saved["end"] - end) <= 0.001)


def reusable_transcript(path: Path, media: Path, args, source: str) -> bool:
    from .translation import load_transcript
    try:
        if not path.is_file() or not path.with_suffix(".srt").is_file():
            return False
        document = load_transcript(path)
        metadata = document.get("source") or {}
        return ("original_transcription" not in document
                and (document.get("processing") or {}).get("task") != "translate"
                and bool(metadata.get("path"))
                and Path(metadata["path"]).expanduser().resolve() == media
                and metadata.get("audio_stream", 0) == args.audio_stream
                and (source == "auto" or normalize_language(document["language"]) == source)
                and matching_source_range(args, metadata))
    except (OSError, ValueError, TypeError, KeyError):
        return False


def reusable_ocr(path: Path, media: Path, args, visual) -> bool:
    from .video_translation import load_visual, matches_visual_range_request
    if visual.source_language == "auto" or not path.is_file():
        return False
    try:
        document = load_visual(path, media, visual.source_language)
        return (document.get("stage") == "ocr"
                and (matches_visual_range_request(args, document["source"])
                     or matching_source_range(args, document["source"]))
                and (visual.secondary_source_language is None or
                     visual.secondary_source_language == document.get("secondary_source_language")))
    except (OSError, ValueError, TypeError, KeyError):
        return False


def reusable_translation(path: Path, transcript: Path, target: str) -> bool:
    from .translation import load_transcript
    try:
        if not path.is_file() or not path.with_suffix(".srt").is_file():
            return False
        translated = load_transcript(path)
        source = load_transcript(transcript)
        original = translated.get("original_transcription")
        return (isinstance(original, dict)
                and normalize_language(translated["language"]) == target
                and normalize_language(translated.get("source_language")) == normalize_language(source["language"])
                and original.get("segments") == source.get("segments")
                and original.get("source") == source.get("source"))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


def run_pipeline(args, parser) -> int:
    from .stage_warnings import input_warnings, merge_warnings, finish_warnings
    accumulated_warnings = {}
    from .time_range import requested_range, has_range
    from .artifact_naming import requested_source, range_stem

    requested_range(args)
    from .cli import run
    from .media import inspect_media
    from .muxing import check_video_output, video_output_path
    from .synthesis import resolve_synthesis, synthesis_options, synthesis_paths, validate_synthesis_parameters
    from .translation import default_output, load_transcript
    from .cli_defaults import command_parsers
    from .language_support import check_transcription_language, language_list
    from .pipeline_preflight import check_translation_plan
    from .pronunciation import load_pronunciation_map

    children = command_parsers(parser)
    run_actions = {action.option_strings[0].lstrip("-"): action
                   for action in children["run"]._actions if action.option_strings}
    supplied_flags = {value.split("=", 1)[0] for value in getattr(args, "invocation", []) if value.startswith("--")}

    def run_override(key):
        action = run_actions.get(key)
        return action is not None and (bool(supplied_flags.intersection(action.option_strings))
                                       or getattr(action, "config_override", False))

    def stage_default(command, key):
        return next(action.default for action in children[command]._actions
                    if action.option_strings and action.option_strings[0] == "--" + key)

    # Explicit stage choices win over the global device. In its absence, keep
    # the validated per-stage defaults (including defaults from configuration).
    for key in ("transcription-device", "translation-device", "synthesis-device", "diarization-device"):
        if args.device is not None and "--" + key not in supplied_flags:
            setattr(args, key.replace("-", "_"), args.device)

    skipped = set(args.skip)
    enabled = set(STAGES) - skipped
    target = normalize_language(args.target_language)
    from .backend_registry import read_config
    sync_languages = read_config(args.config_path).get("synthesize", {}).get(
        "prevent_sync_problems_languages", [])
    sync_languages = {normalize_language(language) for language in sync_languages}
    from .pronunciation import pronunciation_map_disabled
    disable_map = pronunciation_map_disabled(args.pronunciation_map)
    if disable_map:
        args.pronunciation_map = None
    auto_sync = target in sync_languages and "dictionary" not in skipped and not disable_map
    if not auto_sync:
        enabled.discard("dictionary")
    visual_mode = getattr(args, "translate_visual_text", "no")
    if visual_mode == "no":
        enabled.discard("translate-video-text")
    if (visual_mode == "extract-and-integrate" and "translate-video-text" in enabled
            and ("mux" not in enabled or args.max_segments is not None)):
        print("Mux is disabled: the video will receive translated visual text and retain original audio. "
              "Translated narration will not be attached.", file=sys.stderr, flush=True)
    if auto_sync and args.input is not None:
        from .language_config import default_language_config_path
        args.pronunciation_map = args.pronunciation_map or default_language_config_path(args.input)
        if "prepare-speech" not in skipped:
            enabled.add("prepare-speech")
    if not disable_map and args.pronunciation_map is None and "prepare-speech" in enabled and args.input is not None:
        from .language_config import default_language_config_path, load_language_config
        candidate = default_language_config_path(args.input)
        if candidate.is_file() and load_language_config(candidate).get("languages"):
            args.pronunciation_map = candidate
    if args.pronunciation_map is None:
        enabled.discard("prepare-speech")
    if "validate-config" in enabled:
        from .config_validation import run_config_validation

        run_config_validation(args.config_path)
        enabled.remove("validate-config")
    if not enabled:
        if "validate-config" not in skipped:
            return 0
        print("All pipeline stages are skipped; nothing to do.")
        return 0
    if not math.isfinite(args.language_confidence_threshold) or not 0 <= args.language_confidence_threshold <= 1:
        raise ValueError("--language-confidence-threshold must be a finite fraction between 0 and 1.")
    source = args.source_language.lower()
    explicit_audio_stream = any(value == "--audio-stream" or value.startswith("--audio-stream=")
                                for value in getattr(args, "invocation", []))
    if source != "auto":
        source = normalize_language(source)
    input_path = args.input.expanduser().resolve()
    from .pipeline_state import PipelineState, state_path
    state = PipelineState(state_path(input_path))
    if state.path.is_file():
        print(f"Reading pipeline state from {state.path}.", file=sys.stderr, flush=True)
    missing_approved = confirm_missing_recorded_outputs(state, enabled, source, target)

    def state_settings(stage):
        import json
        import hashlib
        names = {
            "transcribe": ("source_language", "transcription_backend", "transcription_model_path", "audio_stream", "vad", "initial_prompt", "compute_type", "transcription_backend_option", "diarize", "multilingual_source", "range_from", "range_to", "sequence_length"),
            "translate": ("target_language", "translation_backend", "translation_model_path", "translation_backend_option", "batch_size"),
            "synthesize": ("target_language", "synth_model", "synthesis_model_path", "voice", "speaker_voice", "speed", "auto_speedup", "retry_speedup", "speedup_max", "synthesis_timing", "synthesis_backend_option", "pronunciation_map", "max_segments"),
            "ocr": ("source_language", "range_from", "range_to", "sequence_length"),
            "visual-translate": ("target_language", "translation_backend", "translation_backend_option"),
            "visual-render": ("target_language", "render_text_motion", "text_motion_distance_percent", "text_motion_max_position_percent", "hide_text_for_review"),
            "mux": ("target_language", "audio_stream", "white_noise", "range_from", "range_to", "sequence_length"),
        }[stage]
        values = {name: getattr(args, name, None) for name in names}
        configuration = read_config(args.config_path)
        from .cli_defaults import TEXT_THREADS
        defaults = configuration.get("defaults", {})
        for command, command_defaults in defaults.items():
            if isinstance(command_defaults, dict):
                command_defaults.pop(TEXT_THREADS, None)
                if command in ("translate", "translate-video-text"):
                    # Keep the pre-rename default in artifact hashes for existing runs.
                    command_defaults["translation-threads"] = 1
                else:
                    command_defaults.pop("translation-threads", None)
        visual_defaults = configuration.get("defaults", {}).get("translate-video-text", {})
        if isinstance(visual_defaults, dict):
            visual_defaults.pop("ocr-merge-workers", None)  # Scheduling does not change artifacts.
        values["configuration_sha256"] = hashlib.sha256(json.dumps(
            configuration, sort_keys=True, default=str, allow_nan=False).encode("utf-8")).hexdigest()
        if stage.startswith("visual-") or stage == "ocr":
            prefixes = {"ocr": ("ocr_", "merge_", "harmonize_", "text_harmonization", "text_gap_fill", "family_", "similar_frame", "lookahead", "minimum_frames", "position_threshold", "count_threshold", "glossary"),
                        "visual-translate": ("translation_", "target_language", "secondary_source_language", "translate_rejected"),
                        "visual-render": ("render_", "text_motion", "text_background", "hide_text", "font", "target_language")}[stage]
            values["visual_options"] = {key: value for key, value in vars(visual).items()
                if key.startswith(prefixes) and key != "ocr_merge_workers"
                and isinstance(value, (str, int, float, bool, type(None), Path, list, dict))}
            if stage == "visual-translate" and "translation_threads" in values["visual_options"]:
                values["visual_options"]["translation_threads"] = 1
        return json.loads(json.dumps(values, default=str, allow_nan=False))

    def reusable_record(key, inputs, outputs, settings):
        return state.matches_or_adopt(key, inputs, outputs, settings)

    transcription = parser.parse_args(["transcribe"])
    translation = parser.parse_args(["translate"])
    prevention = parser.parse_args(["dictionary"])
    synthesis = parser.parse_args(["synthesize"])
    preparation = parser.parse_args(["prepare-speech"])
    stages = {"transcribe": transcription, "translate": translation, "dictionary": prevention,
              "prepare-speech": preparation,
              "synthesize": synthesis}
    legacy_visual_reuse = False
    if visual_mode != "no":
        visual = parser.parse_args(["translate-video-text", "--input", str(input_path)])
        visual.target_language = target
        visual.source_language = source
        visual.stop_after = "translate" if visual_mode == "extract" or "mux" in enabled else "render"
        visual.skip = []
        visual.translated_audio = None  # Narration is added by the final mux stage.
        visual.audio_stream = None
        visual.hide_text_for_review = args.hide_text_for_review
        visual.render_threads = getattr(args, "render_threads", None)
        visual.translation_threads = args.translation_threads
        if visual.translation_backend is None:
            visual.translation_backend = args.translation_backend
            if not visual.translation_backend_option:
                visual.translation_backend_option = list(args.translation_backend_option)
        visual.translate_rejected = args.translate_rejected
        for key in ('ocr_scan_workers', 'ocr_threads', 'ocr_auto_reject', 'ocr_auto_correct',
                    'ocr_correction_backend', 'ocr_correction_backend_option'):
            if run_override(key.replace('_', '-')):
                setattr(visual, key, getattr(args, key))
        if getattr(args, "ocr_threads_explicit", False):
            visual.ocr_threads_explicit = True
        if run_override("render-text-motion"):
            visual.render_text_motion = args.render_text_motion
        if run_override("resume"):
            visual.resume = args.resume
        if getattr(args, "text_motion_distance_percent", None) is not None:
            visual.text_motion_distance_percent = args.text_motion_distance_percent
        if getattr(args, "text_motion_max_position_percent", None) is not None:
            visual.text_motion_max_position_percent = args.text_motion_max_position_percent
        if args.device is not None or run_override("translation-device"):
            visual.translation_device = args.translation_device
        for key in ("range_from", "range_to", "sequence_length"):
            setattr(visual, key, getattr(args, key))
        stages["translate-video-text"] = visual
    common = ("config_path", "auto_install", "pause_on_error", "overwrite", "verbose", "invocation")
    for stage in stages.values():
        for key in common:
            if key in ("config_path", "invocation") or run_override(key.replace("_", "-")):
                setattr(stage, key, getattr(args, key))
        stage.list_backends = stage.list_backend_options = False
        stage.pipeline_requested_overwrite = getattr(stage, "overwrite", None)

    transcript_path = output_paths((args.transcription_output or
                                   default_transcription_output(input_path, source, requested_source(args, input_path))
                                   ).expanduser().resolve())[0]
    needs_source_transcript = (bool(enabled & {"translate", "dictionary"}) or args.diarize
                               or (args.output is None and (bool(enabled & {"synthesize", "prepare-speech"})
                                   or ("mux" in enabled and args.speech_output is None))))
    reused_transcript = False
    if "transcribe" in enabled:
        record = state.data["artifacts"].get(f"transcribe:{source}")
        if record is None and source == "auto":
            keys = [key for key in state.data["artifacts"] if key.startswith("transcribe:")]
            if keys:
                print(f"No transcription state is recorded for auto; recorded transcription stages: {', '.join(keys)}.",
                      file=sys.stderr, flush=True)
        if isinstance(record, dict):
            try:
                recorded_path = Path(record["outputs"]["json"]["path"])
                if recorded_path.is_file() and recorded_path.with_suffix('.srt').is_file():
                    reasons = state.differences(f"transcribe:{source}", {"media": input_path},
                        {"json": recorded_path, "srt": recorded_path.with_suffix('.srt')}, state_settings("transcribe"))
                    if transcription.overwrite is True:
                        reasons.append("overwrite is enabled for transcription.")
                    if args.transcription_output is not None and transcript_path != recorded_path.resolve():
                        reasons.append(f"the requested transcription output is {transcript_path}, not {recorded_path}.")
                    if not reusable_transcript(recorded_path, input_path, args, source):
                        reasons.append("the transcript metadata does not match the requested media, language, audio stream or time range.")
                    if reasons:
                        print("Transcription files exist, but\n" + "\n".join(f"* {reason}" for reason in reasons),
                              file=sys.stderr, flush=True)
            except (KeyError, TypeError, ValueError):
                pass
    if ("translate" in missing_approved or f"translate:{target}" in state.data.get("pending_reruns", [])) and "transcribe" in enabled:
        from .pipeline_state import file_record
        candidates = []
        for key, record in state.data["artifacts"].items():
            kind, _, language = key.partition(":")
            if kind != "transcribe" or (source != "auto" and language != source) or not isinstance(record, dict):
                continue
            try:
                recorded = record["outputs"]
                candidate = Path(recorded["json"]["path"])
                if (args.transcription_output is not None and candidate.resolve() != transcript_path):
                    continue
                if (record["inputs"]["media"] == file_record(input_path)
                        and recorded == {"json": file_record(candidate), "srt": file_record(candidate.with_suffix('.srt'))}
                        and reusable_transcript(candidate, input_path, args, source)):
                    candidates.append(candidate)
            except (KeyError, TypeError, OSError, ValueError):
                continue
        if len(candidates) == 1:
            transcript_path = candidates[0]
            enabled.remove("transcribe")
            reused_transcript = True
            print(f"Skipping transcription: using verified recorded transcript {transcript_path}.",
                  file=sys.stderr, flush=True)
    if "transcribe" in enabled and transcription.overwrite is not True:
        if args.transcription_output is not None:
            reusable = [transcript_path] if reusable_transcript(transcript_path, input_path, args, source) else []
        else:
            reusable = []
            for candidate in transcript_path.parent.glob("*.json"):
                if not reusable_transcript(candidate, input_path, args, source):
                    continue
                document = load_transcript(candidate)
                metadata = document.get("source") or {}
                expected = default_transcription_output(input_path, document["language"], requested_source(
                    args, input_path, metadata.get("media_duration_seconds")))
                legacy = f"{range_stem(input_path.stem, requested_source(args, input_path, metadata.get('media_duration_seconds')))}.{document['language']}.json"
                if candidate.name in {expected.name, legacy}:
                    reusable.append(candidate)
            # A translated artifact records the transcript path, including a
            # custom location. Resolve only references from matching media and
            # target language, and validate the referenced transcript itself.
            import json
            search_dirs = {transcript_path.parent}
            translated_candidates = []
            if args.output is not None:
                selected = args.output.expanduser().resolve()
                if selected.is_dir():
                    search_dirs.add(selected)
                else:
                    translated_candidates.append(output_paths(selected)[0])
            for directory in search_dirs:
                translated_candidates.extend(directory.glob("*.json"))
            for candidate in translated_candidates:
                try:
                    saved = json.loads(candidate.read_text(encoding="utf-8-sig"))
                    metadata = saved.get("source") or {}
                    reference = (saved.get("processing") or {}).get("input_transcript")
                    if (saved.get("schema_version") != "1.0" or "original_transcription" not in saved
                            or normalize_language(saved.get("language")) != target
                            or not isinstance(reference, str) or not reference
                            or not metadata.get("path")
                            or Path(metadata["path"]).expanduser().resolve() != input_path):
                        continue
                    recorded = Path(reference).expanduser().resolve()
                    if recorded not in reusable and reusable_transcript(recorded, input_path, args, source):
                        reusable.append(recorded)
                except (OSError, ValueError, TypeError, AttributeError):
                    continue
        possible_reuse = list(reusable)
        reusable = [candidate for candidate in reusable if state.matches_or_adopt(
            f"transcribe:{source}", {"media": input_path},
            {"json": candidate, "srt": candidate.with_suffix(".srt")}, state_settings("transcribe"), adopt=False)]
        if not reusable and len(possible_reuse) == 1 and transcription.overwrite is None:
            selected = possible_reuse[0]
            decision = check_outputs(output_paths(selected), input_path, None, None, allow_skip=True)
            if decision == "skip":
                reusable = [selected]
            else:
                transcription.overwrite = decision
        if len(reusable) > 1:
            raise ValueError("Multiple completed transcripts match this media. Select one with "
                             "--transcription-output:\n" + "\n".join(str(path) for path in sorted(reusable)))
        if reusable:
            transcript_path = reusable[0]
            reusable_record(f"transcribe:{source}", {"media": input_path},
                            {"json": transcript_path, "srt": transcript_path.with_suffix(".srt")}, state_settings("transcribe"))
            enabled.remove("transcribe")
            reused_transcript = True
            print(f"Skipping transcription: using completed transcript {transcript_path}. "
                  "Use --overwrite true to transcribe again.", file=sys.stderr, flush=True)
    if (not reused_transcript and args.transcription_output is None
            and "transcribe" not in enabled and needs_source_transcript):
        # Find completed source transcripts without guessing which language won.
        candidates = []
        for candidate in transcript_path.parent.glob("*.json"):
            prefix = input_path.stem + "."
            if not candidate.name.startswith(prefix):
                continue
            try:
                document = load_transcript(candidate)
                tag = document["language"]
                if ("original_transcription" in document
                        or (document.get("processing") or {}).get("task") == "translate"):
                    continue
                metadata = document.get("source") or {}
                expected = default_transcription_output(input_path, tag, requested_source(
                    args, input_path, metadata.get("media_duration_seconds")))
                legacy = f"{range_stem(input_path.stem, requested_source(args, input_path, metadata.get('media_duration_seconds')))}.{tag}.json"
                if candidate.name not in {expected.name, legacy} or (source != "auto" and document["language"] != source):
                    continue
                original = metadata.get("path")
                if (original and Path(original).expanduser().resolve() == input_path
                        and (not explicit_audio_stream or metadata.get("audio_stream", 0) == args.audio_stream)
                        and (tag == "auto" or tag == document["language"])):
                    candidates.append(candidate)
            except (OSError, ValueError, TypeError):
                continue
        if len(candidates) > 1:
            raise ValueError("Multiple source transcripts match this media. Select one with "
                             "--transcription-output:\n" + "\n".join(str(path) for path in sorted(candidates)))
        if candidates:
            transcript_path = candidates[0]
    if args.diarize and "transcribe" not in enabled:
        require_artifact(transcript_path, "transcribe", "speaker-aware pipeline", "--transcription-output")
        if not load_transcript(transcript_path).get("diarization"):
            raise ValueError("--diarize with --skip transcribe requires an already diarized transcript. "
                             "Run the diarize command on the completed JSON first, then select its result "
                             "with --transcription-output; or keep transcribe enabled.")
    if args.multilingual_source and "transcribe" not in enabled:
        require_artifact(transcript_path, "transcribe", "multilingual pipeline", "--transcription-output")
        existing = load_transcript(transcript_path)
        if not existing.get("language_detection") and not any("language" in segment for segment in existing["segments"]):
            raise ValueError("--multilingual-source with --skip transcribe requires an already language-tagged "
                             "transcript. Select one with --transcription-output or keep transcribe enabled.")
    transcription.input = input_path
    for key in ("range_from", "range_to", "sequence_length"):
        setattr(transcription, key, getattr(args, key))
    # These stages consume the selected, rebased transcript. Never select twice,
    # including when standalone defaults contain a range.
    for stage in (translation, synthesis):
        stage.range_from, stage.range_to, stage.sequence_length = 0.0, None, None
    transcription.backend = args.transcription_backend
    translation.backend = args.translation_backend
    # Preserve an omitted output so transcribe can use the detected language.
    transcription.output = args.transcription_output
    transcription.language = source
    transcription.multilingual_source = args.multilingual_source
    transcription.language_confidence_threshold = args.language_confidence_threshold
    transcription.device = args.transcription_device
    transcription.compute_type = args.compute_type
    transcription.audio_stream = args.audio_stream
    transcription.vad = args.vad
    transcription.initial_prompt = args.initial_prompt
    transcription.give_transcription_details = args.give_transcription_details
    if run_override("resume"):
        transcription.resume = args.resume
    for key in ("diarize", "diarization_model_path", "diarization_runtime_path", "diarization_device"):
        setattr(transcription, key, getattr(args, key))
    transcription.backend_option = args.transcription_backend_option
    if "transcribe" in enabled:
        transcription.resolved_model = model_config("transcribe", args.config_path, backend=transcription.backend)
        check_transcription_language(transcription.resolved_model, source)
        transcription.model_path = args.transcription_model_path or Path(transcription.resolved_model["directory"])
        print(f"Transcription: {transcription.resolved_model['backend']} — source {source} — "
              f"{transcription.resolved_model.get('repository', transcription.resolved_model['directory'])}",
              file=sys.stderr, flush=True)
        if args.diarize:
            diarization_model = model_config("diarize", args.config_path)
            if diarization_model.get("language_independent") is not True:
                languages = language_list(diarization_model.get("languages"), "Diarization model languages")
                if source != "auto" and source not in languages:
                    raise ValueError(f"Diarization model does not support source language {source!r}.")
            print(f"Diarization: {diarization_model['backend']} — source {source}", file=sys.stderr, flush=True)

    needs_translation_name = (bool(enabled & {"translate", "dictionary", "prepare-speech", "synthesize"}) or
                              ("mux" in enabled and args.speech_output is None))

    def translated_path(*, after_transcription=False):
        if args.output is not None and not args.output.expanduser().is_dir():
            return output_paths(args.output.expanduser().resolve())[0]
        language = source
        metadata = None
        # Do not use stale metadata from a transcript about to be regenerated.
        if (needs_translation_name and transcript_path.is_file()
                and ("transcribe" not in enabled or after_transcription)):
            document = load_transcript(transcript_path)
            language = document["language"]
            metadata = document.get("source")
        from .output import output_in_directory
        return output_in_directory(args.output, default_output(transcript_path, language, target, metadata))

    translation.input = transcript_path
    translation.output = translated_path()
    translation.model_path = args.translation_model_path
    translation.target_language = target
    translation.batch_size = args.batch_size
    translation.translation_threads = args.translation_threads
    translation.backend_option = args.translation_backend_option
    if run_override("resume"):
        translation.resume = args.resume
    translation.device = args.translation_device
    if ("translate" in enabled and "transcribe" not in enabled and translation.overwrite is not True
            and reusable_translation(translation.output, transcript_path, target)
            and reusable_record(f"translate:{target}", {"transcript": transcript_path},
                                {"json": translation.output, "srt": translation.output.with_suffix(".srt")},
                                state_settings("translate"))):
        enabled.remove("translate")
        print(f"Skipping translation: using completed translation {translation.output}. "
              "Use --overwrite true to translate again.", file=sys.stderr, flush=True)
    if "translate" in enabled:
        if args.batch_size <= 0:
            raise ValueError("--batch-size must be greater than zero.")
        existing = None
        if "transcribe" not in enabled:
            require_artifact(transcript_path, "transcribe", "translate", "--transcription-output")
            existing = load_transcript(transcript_path)
            if source != "auto" and normalize_language(existing["language"]) != source:
                raise ValueError("--source-language disagrees with the existing source transcript.")
        check_translation_plan(translation, source, target, existing, allow_passthrough=args.multilingual_source)
        if args.multilingual_source and "transcribe" in enabled and source != "auto":
            print("Additional multilingual source pairs will be checked after transcription.", file=sys.stderr)

    synthesis.input = translation.output
    synthesis.output = args.speech_output
    synthesis.default_output = args.speech_output is None
    synthesis.model_path = args.synthesis_model_path
    # A pipeline map is consumed exclusively by prepare-speech, never synthesis.
    # The pipeline owns preparation; do not rediscover/reapply maps at synthesis,
    # including when prepare-speech was explicitly skipped.
    synthesis.pronunciation_map = False
    synthesis.number_config_path = args.pronunciation_map
    preparation.input = translation.output
    prevention.input = translation.output
    prevention.pronunciation_map = args.pronunciation_map
    prevention.use_gui = False
    # Adding pronunciation fields to the pipeline artifact is always authorized;
    # overwrite flags still protect the outputs of all other stages.
    preparation.overwrite = True
    preparation.pronunciation_map = args.pronunciation_map
    preparation.synth_model = args.synth_model
    preparation.voice = args.voice
    preparation.speaker_voice = args.speaker_voice
    preparation.backend_option = args.synthesis_backend_option
    synthesis.synth_model = args.synth_model
    synthesis.voice = args.voice
    synthesis.speaker_voice = args.speaker_voice
    synthesis.speed = args.speed
    synthesis.stop_on_prep_error = args.stop_on_prep_error
    synthesis.auto_speedup = args.auto_speedup
    synthesis.retry_speedup = args.retry_speedup
    synthesis.speedup_max = args.speedup_max
    synthesis.audio_bitrate = args.audio_bitrate
    synthesis.timing = args.synthesis_timing
    synthesis.max_segments = args.max_segments
    synthesis.max_drift = args.max_drift
    synthesis.overlap_threshold = args.overlap_threshold
    if run_override("resume"):
        synthesis.resume = args.resume
    synthesis.backend_option = args.synthesis_backend_option
    synthesis.device = args.synthesis_device

    synthesis_config = None
    voice = None
    if enabled & {"prepare-speech", "synthesize"} or ("mux" in enabled and args.speech_output is None):
        try:
            synthesis_config, synthesis_class, voice, _ = resolve_synthesis(args, target)
        except ValueError as error:
            raise ValueError(f"{error} To stop after translation use --skip synthesize --skip mux; "
                             "to mux existing narration, select it with --speech-output.") from error
        if "prepare-speech" in enabled and "dictionary" not in enabled:
            load_pronunciation_map(preparation.pronunciation_map, target)
            synthesis_options(synthesis_class, preparation.backend_option)
        if "synthesize" in enabled:
            synthesis.resolved_model = synthesis_config
            synthesis.synth_model = synthesis_config["name"]
            validate_synthesis_parameters(args)
            synthesis_options(synthesis_class, args.synthesis_backend_option)
            print(f"Synthesis: {synthesis_config['name']} — backend {synthesis_config['backend']} — "
                  f"language {target}", file=sys.stderr, flush=True)

    def check_visual_plan(language):
        ocr_model = model_config("ocr", args.config_path, backend=visual.ocr_backend)
        if language != "auto" and language not in ocr_model.get("languages", []):
            raise ValueError(f"Selected OCR model does not declare support for {language}.")
        visual_translation = parser.parse_args(["translate"])
        visual_translation.backend = visual.translation_backend
        visual_translation.config_path = args.config_path
        visual_translation.model_path = visual.translation_model_path
        visual_translation.backend_option = visual.translation_backend_option
        visual_translation.translation_threads = visual.translation_threads
        check_translation_plan(visual_translation, language, target, None)

    if "translate-video-text" in enabled:
        visual_source = source
        if source == "auto" and "transcribe" not in enabled:
            require_artifact(transcript_path, "transcribe", "translate-video-text", "--transcription-output")
            visual_source = load_transcript(transcript_path)["language"]
        check_visual_plan(visual_source)
        visual.source_language = visual_source

    # All known language/model choices are checked before even media dependency
    # setup. Source auto-detection and new multilingual tags are checked again
    # immediately after transcription, before translation model setup/inference.
    media = None
    if enabled & {"transcribe", "mux", "translate-video-text"}:
        media_check = parser.parse_args(["list-audio-tracks", "--input", str(input_path)])
        media_check.auto_install = (args.auto_install if run_override("auto-install") else
                                    stage_default("transcribe" if "transcribe" in enabled else "mux", "auto-install"))
        ensure_dependencies(media_check)
        media = inspect_media(input_path)
        if "translate-video-text" in enabled and not media["has_video"]:
            raise ValueError("--translate-visual-text requires video input.")
        if "transcribe" in enabled and not 0 <= args.audio_stream < len(media["audio_tracks"]):
            raise ValueError(f"Input has {len(media['audio_tracks'])} audio tracks; choose a zero-based "
                             "--audio-stream using list-audio-tracks.")
        if "mux" in enabled and not media["has_video"]:
            enabled.remove("mux")
            print("Audio-only input: skipping mux.", file=sys.stderr)
        elif "mux" in enabled and args.max_segments is not None:
            enabled.remove("mux")
            print("Preview synthesis: skipping mux. Omit --max-segments for the full video.", file=sys.stderr)
    if args.video_output is not None and "mux" not in enabled and run_override("video-output"):
        raise ValueError("--video-output requires an enabled mux stage, a video input and no --max-segments.")
    if visual_mode != "no":
        from .video_translation import visual_output_paths

        if media is not None and media.get("video_duration_seconds") is not None:
            visual.range_naming_source = requested_source(args, input_path, media["video_duration_seconds"])
        visual_paths = visual_output_paths(visual, input_path)
        visual_requested_overwrite = visual.overwrite

        def checkpoint_settings():
            settings = state_settings("ocr")
            settings["secondary_source_language"] = visual.secondary_source_language
            settings["inherited_correction_context"] = [
                value for value in visual.translation_backend_option
                if value.partition("=")[0].strip() == "context"
            ]
            return settings

        def checkpoint_inputs():
            inputs = {"media": input_path}
            if visual.glossary:
                inputs["glossary"] = visual.glossary
            return inputs

        def visual_checkpoint(path):
            state.record(f"ocr-checkpoint:{visual.source_language}", checkpoint_inputs(),
                         {"json": path}, checkpoint_settings())

        def visual_complete(part, paths):
            if part == "ocr":
                state.record(f"ocr:{visual.source_language}", {"media": input_path}, {"json": paths[0]}, state_settings("ocr"))
                state.remove(f"ocr-checkpoint:{visual.source_language}")
            elif part == "translate":
                state.record(f"visual-translate:{target}", {"ocr": paths[0]}, {"json": paths[1]}, state_settings("visual-translate"))
            elif part == "render":
                state.record(f"visual-render:{target}", {"video": input_path, "translation": paths[1]},
                             {"video": paths[2], "report": paths[2].with_suffix(".render.json")}, state_settings("visual-render"))
        visual.pipeline_artifact_complete = visual_complete
        visual.pipeline_ocr_checkpoint = visual_checkpoint

        def find_ocr_checkpoint():
            from .checkpoints import file_identity
            from .video_translation import load_visual, matches_visual_range_request, visual_sidecar
            from .visual_ocr_quality import matches_legacy_correction_checkpoint

            path = visual_paths[0]
            visual._ocr_quality_resume = None
            if ("ocr" in visual.skip or visual.source_language == "auto"
                    or visual_requested_overwrite is True or not visual.resume or not path.is_file()):
                return
            completed_key = f"ocr:{visual.source_language}"
            checkpoint_key = f"ocr-checkpoint:{visual.source_language}"
            try:
                identity = file_identity(path)
                if state.has(checkpoint_key):
                    matches = state.matches(checkpoint_key, checkpoint_inputs(),
                                            {"json": path}, checkpoint_settings())
                elif state.has(completed_key) or completed_key in state.data.get("pending_reruns", []):
                    return
                elif (not visual.glossary and getattr(visual, "ocr_auto_correct", True)
                      and visual_sidecar(path, ".correction-cache.jsonl").is_file()):
                    document = load_visual(path, input_path, visual.source_language)
                    matches = (
                        document["stage"] == "ocr"
                        and document.get("secondary_source_language") == visual.secondary_source_language
                        and matches_visual_range_request(args, document["source"])
                        and matches_legacy_correction_checkpoint(document, visual, path, read_config(args.config_path))
                    )
                else:
                    return
                if matches and file_identity(path) == identity:
                    visual._ocr_quality_resume = identity
            except (OSError, ValueError, TypeError, KeyError):
                return

        def reuse_ocr():
            nonlocal visual_paths
            visual_paths = visual_output_paths(visual, input_path)
            if (visual_requested_overwrite is True or not reusable_ocr(visual_paths[0], input_path, args, visual)
                    or not reusable_record(f"ocr:{visual.source_language}", {"media": input_path},
                                           {"json": visual_paths[0]}, state_settings("ocr"))):
                return
            if "ocr" not in visual.skip:
                visual.skip.append("ocr")
                print(f"Skipping OCR: using completed OCR file {visual_paths[0]}. "
                      "Use --overwrite true to run OCR again.", file=sys.stderr, flush=True)

        def reuse_visual_stages():
            if visual_requested_overwrite is True or "ocr" not in visual.skip:
                return
            if reusable_record(f"visual-translate:{target}", {"ocr": visual_paths[0]},
                               {"json": visual_paths[1]}, state_settings("visual-translate")):
                if "translate" not in visual.skip:
                    visual.skip.append("translate")
                    print(f"Skipping visual translation: using {visual_paths[1]}. Use --overwrite true to translate again.", file=sys.stderr, flush=True)
                if visual.stop_after == "render" and reusable_record(
                        f"visual-render:{target}", {"video": input_path, "translation": visual_paths[1]},
                        {"video": visual_paths[2], "report": visual_paths[2].with_suffix(".render.json")},
                        state_settings("visual-render")):
                    if "render" not in visual.skip:
                        visual.skip.append("render")
                        visual.result_video = visual_paths[2]
                        print(f"Skipping visual rendering: using {visual_paths[2]}. Use --overwrite true to render again.", file=sys.stderr, flush=True)

        def pending_visual_outputs():
            result = []
            if "ocr" not in visual.skip and visual.source_language != "auto":
                result.append(visual_paths[0])
            if "translate" not in visual.skip:
                result.append(visual_paths[1])
            if visual.stop_after == "render" and "render" not in visual.skip:
                result.extend((visual_paths[2], visual_paths[2].with_suffix(".render.json")))
            return tuple(result)

        def confirm_visual_outputs():
            from .video_translation import load_visual
            find_ocr_checkpoint()
            groups = [("ocr", (visual_paths[0],)), ("translate", (visual_paths[1],))]
            if visual.stop_after == "render":
                groups.append(("render", (visual_paths[2], visual_paths[2].with_suffix(".render.json"))))
            for part, paths in groups:
                if part in visual.skip or (part == "ocr" and visual.source_language == "auto"):
                    continue
                if part == "ocr" and visual._ocr_quality_resume is not None:
                    check_outputs(paths, input_path, None, True)
                    continue
                decision = check_outputs(paths, input_path, None, visual.overwrite, allow_skip=True)
                if decision == "skip":
                    if part in ("ocr", "translate"):
                        document = load_visual(paths[0], input_path, visual.source_language,
                                               target if part == "translate" else None)
                        if part == "ocr" and document.get("stage") != "ocr":
                            raise ValueError("Cannot skip OCR: existing output is not an OCR document.")
                    else:
                        import json
                        report = json.loads(paths[1].read_text(encoding="utf-8-sig"))
                        from .checkpoints import file_identity
                        if (report.get("kind") != "visual-render" or report.get("target_language") != target
                                or any((report.get("source") or {}).get(k) != v for k, v in file_identity(input_path).items())):
                            raise ValueError("Cannot skip visual rendering: existing report does not match the input and target language.")
                        visual.result_video = paths[0]
                    visual.skip.append(part)
                    print(f"Skipping visual {part}: using {paths[0]}.", file=sys.stderr, flush=True)
                elif decision is True:
                    visual.overwrite = True

        def check_pending_visual_outputs(outputs):
            checkpoint = visual_paths[0] if visual._ocr_quality_resume is not None else None
            visual.overwrite = check_outputs(tuple(path for path in outputs if path != checkpoint),
                                             input_path, None, visual.overwrite)

        if "translate-video-text" in enabled:
            reuse_ocr()
            reuse_visual_stages()
            confirm_visual_outputs()
            outputs = pending_visual_outputs()
            check_pending_visual_outputs(outputs)
        elif visual_mode == "extract-and-integrate" and "mux" in enabled:
            if visual_paths[1].is_file():
                from .video_translation import load_visual
                load_visual(visual_paths[1], input_path, None, target)
            else:
                import json
                from .checkpoints import file_identity
                require_artifact(visual_paths[2], "translate-video-text", "mux", "defaults.translate-video-text.output")
                report_path = visual_paths[2].with_suffix('.render.json')
                require_artifact(report_path, "translate-video-text", "mux", "defaults.translate-video-text.output")
                report = json.loads(report_path.read_text(encoding='utf-8-sig'))
                saved_source = report.get('source') or {}
                if (report.get('kind') != 'visual-render' or report.get('target_language', target) != target
                        or any(saved_source.get(k) != v for k, v in file_identity(input_path).items())):
                    raise ValueError('Reused visual video does not match the original media/target language.')
                start, end = requested_range(args)
                saved = saved_source.get('time_range') or {'start': 0, 'end': saved_source['duration']}
                if saved_source.get('media_duration_seconds') is not None:
                    from .time_range import selected_range
                    start, end = selected_range(args, saved_source['media_duration_seconds'])
                if abs(start - saved['start']) > 1e-6 or (end is not None and abs(end - saved['end']) > 0.001 + 1e-9):
                    raise ValueError('Reused visual video range differs from the selected range.')
                legacy_visual_reuse = True

    if not enabled:
        print("No applicable pipeline stages remain.")
        return 0

    def speech_path():
        # Explicit existing M4A needs no synthesis model/voice configuration.
        return synthesis_paths(translation.output, args.speech_output,
                               synthesis_config["name"] if synthesis_config else "unused",
                               voice or "unused", args.max_segments is not None, speech_source(), target)[0]

    def speech_source():
        from .time_range import segment_preview

        if translation.output.is_file() and ("translate" not in enabled or hasattr(translation, "result_json")):
            return segment_preview(load_transcript(translation.output), args.max_segments).get("source")
        if transcript_path.is_file() and ("transcribe" not in enabled or hasattr(transcription, "result_json")):
            return segment_preview(load_transcript(transcript_path), args.max_segments).get("source")
        return requested_source(args, input_path)

    # Custom filenames plus pending language detection cannot always be resolved
    # before transcription. Defer checks for that case until its artifact exists.
    pending_range = "transcribe" in enabled and args.transcription_output is None and has_range(args)
    pending_name = ("transcribe" in enabled and source == "auto" and (args.output is None or args.output.expanduser().is_dir())) or pending_range

    def require_translation():
        consumer = "prepare-speech" if "prepare-speech" in enabled else "synthesize"
        require_artifact(translation.output, "translate", consumer, "--output")
        document = load_transcript(translation.output)
        if normalize_language(document["language"]) != target:
            raise ValueError(f"Existing translation language does not match --target-language {target}.")

    uses_prepared = args.pronunciation_map is not None

    def require_prepared():
        require_artifact(translation.output, "prepare-speech", "synthesize", "--output")
        prepared = load_transcript(translation.output)
        if normalize_language(prepared["language"]) != target:
            raise ValueError("Prepared speech language does not match --target-language.")
        if any(not isinstance(segment.get("synthesis_text"), str) or not segment["synthesis_text"].strip()
               for segment in prepared["segments"] if segment["text"].strip()):
            raise ValueError("Prepared speech JSON must contain nonempty synthesis_text for every nonempty segment.")

    if (enabled & {"prepare-speech", "synthesize"} and "translate" not in enabled and not pending_name
            and not (uses_prepared and "prepare-speech" not in enabled)):
        require_translation()
    if "synthesize" in enabled and uses_prepared and "prepare-speech" not in enabled and not pending_name:
        require_prepared()

    if "mux" in enabled:
        if args.audio_stream < 0 or (media["audio_tracks"] and args.audio_stream >= len(media["audio_tracks"])):
            raise ValueError("Invalid --audio-stream for mux. Use list-audio-tracks to choose a track.")
        mux = parser.parse_args(["mux", "--input", str(input_path), "--audio", str(speech_path())])
        for key in common:
            if key in ("config_path", "invocation") or run_override(key.replace("_", "-")):
                setattr(mux, key, getattr(args, key))
        mux.output = video_output_path(input_path, speech_path().parent, target, args.video_output,
                                      requested_source(args, input_path, media.get("video_duration_seconds") if media else None))
        if visual_mode == "extract-and-integrate" and args.video_output is None and not legacy_visual_reuse:
            mux.output = visual_paths[2]
        mux.white_noise = args.white_noise
        mux.default_output = args.video_output is None and visual_mode != "extract-and-integrate"
        mux.original_video_path = input_path
        mux.language = target
        if run_override("render-threads"):
            mux.render_threads = args.render_threads
        if run_override("hide-text-for-review"):
            mux.hide_text_for_review = args.hide_text_for_review
        if run_override("render-text-motion"):
            mux.render_text_motion = args.render_text_motion
        if getattr(args, "text_motion_distance_percent", None) is not None:
            mux.text_motion_distance_percent = args.text_motion_distance_percent
        if getattr(args, "text_motion_max_position_percent", None) is not None:
            mux.text_motion_max_position_percent = args.text_motion_max_position_percent
        for key in ("range_from", "range_to", "sequence_length"):
            setattr(mux, key, getattr(args, key))
        # With no override, mux recovers the track from the synthesis JSON,
        # including when reusing narration produced by an earlier invocation.
        mux.audio_stream = args.audio_stream if explicit_audio_stream else mux.audio_stream
        stages["mux"] = mux
        mux.pipeline_requested_overwrite = mux.overwrite
        if visual_mode == "extract-and-integrate" and getattr(mux, "with_text", None) is not None:
            raise ValueError("Visual integration is already enabled in run; remove defaults.mux.with-text "
                             "to avoid rendering the same text twice.")
        if legacy_visual_reuse and mux.output == visual_paths[2]:
            raise ValueError("Final mux output must differ from the intermediate visual video; change --video-output or defaults.translate-video-text.output.")
        if "synthesize" not in enabled and not (pending_name and args.speech_output is None):
            require_artifact(speech_path(), "synthesize", "mux", "--speech-output")

    # Confirm known output collisions before any pipeline inference. Automatic
    # language detection with custom transcript names can defer some checks;
    # the corresponding standalone stage checks the resolved paths before writing.
    if ("transcribe" in enabled and (source != "auto" or args.transcription_output is not None)
            and (not pending_range or args.transcription_output is not None)):
        decision = check_outputs(output_paths(transcript_path), input_path,
                                 transcription.model_path.expanduser().resolve(),
                                 transcription.overwrite, allow_skip=True)
        if decision == "skip":
            if not reusable_transcript(transcript_path, input_path, args, source):
                raise ValueError("Cannot skip transcription: the existing transcript does not match the input.")
            enabled.remove("transcribe")
            translation.input = transcript_path
            print(f"Skipping transcription: using {transcript_path}.", file=sys.stderr, flush=True)
        else:
            transcription.overwrite = decision
    names_known = (not pending_name or args.transcription_output is None) and not pending_range
    if args.output is not None and args.output.expanduser().is_dir() and pending_name:
        names_known = False
    if "translate" in enabled and (names_known or (args.output is not None and not args.output.expanduser().is_dir())):
        decision = check_outputs(output_paths(translation.output), transcript_path,
                                 translation.model_path.expanduser().resolve()
                                 if translation.model_path else None, translation.overwrite, allow_skip=True)
        if decision == "skip":
            existing = load_transcript(translation.output)
            if normalize_language(existing["language"]) != target:
                raise ValueError("Cannot skip translation: existing output has the wrong target language.")
            enabled.remove("translate")
            print(f"Skipping translation: using existing output {translation.output}.", file=sys.stderr, flush=True)
        else:
            translation.overwrite = decision
    if "prepare-speech" in enabled and names_known:
        if translation.output == preparation.pronunciation_map.expanduser().resolve():
            raise ValueError("Speech preparation must not replace the pronunciation map.")
    if "synthesize" in enabled and (names_known or args.speech_output is not None):
        narration_paths = synthesis_paths(translation.output, args.speech_output,
                                         synthesis_config["name"], voice, args.max_segments is not None, speech_source(), target)
        if (synthesis.overwrite is not True and not enabled.intersection({"translate", "dictionary", "prepare-speech"})
                and reusable_record(f"synthesize:{target}", {"translation": translation.output},
                                    {"audio": narration_paths[0], "report": narration_paths[1]},
                                    state_settings("synthesize"))):
            enabled.remove("synthesize")
            print(f"Skipping synthesis: using completed narration {narration_paths[0]}. Use --overwrite true to synthesize again.", file=sys.stderr, flush=True)
        elif not enabled.intersection({"translate", "dictionary", "prepare-speech"}):
            decision = check_outputs(narration_paths, translation.output,
                                     (args.synthesis_model_path or Path(synthesis_config["directory"])).expanduser().resolve(),
                                     synthesis.overwrite, allow_skip=True)
            if decision == "skip":
                enabled.remove("synthesize")
                synthesis.result_audio = narration_paths[0]
                print(f"Skipping synthesis: using {narration_paths[0]}.", file=sys.stderr, flush=True)
            else:
                synthesis.overwrite = decision
    if "mux" in enabled and (args.video_output is not None or not has_range(args)
                              or (media and media.get("video_duration_seconds") is not None)):
        if (mux.overwrite is not True and not enabled.intersection({"synthesize", "translate-video-text"})
                and visual_mode != "extract-and-integrate"
                and reusable_record(f"mux:{target}", {"video": input_path, "audio": speech_path()},
                                    {"video": mux.output}, state_settings("mux"))):
            enabled.remove("mux")
            args.result_video = mux.output
            print(f"Skipping mux: using completed video {mux.output}. Use --overwrite true to mux again.", file=sys.stderr, flush=True)
        elif not enabled.intersection({"transcribe", "translate", "synthesize", "translate-video-text"}):
            if mux.output in (input_path, speech_path()):
                raise ValueError("Video output must not replace an input.")
            decision = check_outputs((mux.output,), input_path, None, mux.overwrite, allow_skip=True)
            if decision == "skip":
                enabled.remove("mux")
                args.result_video = mux.output
                print(f"Skipping mux: using {mux.output}.", file=sys.stderr, flush=True)
            else:
                mux.overwrite = decision

    def protect_visual_outputs():
        if "translate-video-text" not in enabled:
            return
        protected = {input_path, transcript_path, *output_paths(translation.output)}
        if "synthesize" in enabled or "mux" in enabled:
            narration = speech_path()
            protected.update((narration, narration.with_suffix(".json")))
        if "mux" in enabled:
            protected.add(mux.output)
        locations = outputs
        if "ocr" not in visual.skip:
            from .video_translation import visual_sidecar
            locations = (*locations, visual_sidecar(visual_paths[0], '.ocr-scan.json.gz').resolve(),
                         visual_sidecar(visual_paths[0], '.ocr-scan.json').resolve())
        conflicts = protected.intersection(locations)
        if conflicts:
            raise ValueError("Visual outputs must differ from other pipeline artifacts: " +
                             ", ".join(str(path) for path in sorted(conflicts)))

    protect_visual_outputs()

    # Prepare only enabled runtimes before writing any artifacts, so a setup
    # restart cannot make completed inference repeat or collide with its outputs.
    for name in STAGES:
        if name in enabled:
            args.active_command = name
            args.active_device = getattr(stages[name], "device", "cpu")
            if name not in ("prepare-speech", "dictionary"):
                ensure_dependencies(stages[name])
        elif name in skipped:
            print(f"Skipping {name}.", file=sys.stderr)

    pipeline_started = time.monotonic()
    for number, name in enumerate((name for name in STAGES if name in enabled), 1):
        stage = stages[name]
        if name == "translate":
            translation.output = translated_path(after_transcription=True)
            if "transcribe" not in enabled:
                require_artifact(transcript_path, "transcribe", name, "--transcription-output")
        elif name == "dictionary":
            translation.output = translated_path(after_transcription=True)
            prevention.input = translation.output
            if "translate" not in enabled:
                require_translation()
        elif name == "prepare-speech":
            translation.output = translated_path(after_transcription=True)
            preparation.input = translation.output
            if "translate" not in enabled:
                require_translation()
        elif name == "synthesize":
            translation.output = translated_path(after_transcription=True)
            synthesis.input = translation.output
            synthesis.output = synthesis_paths(translation.output, args.speech_output,
                                               synthesis_config["name"], voice,
                                               args.max_segments is not None, speech_source(), target)[0]
            if uses_prepared:
                require_prepared()
            elif "translate" not in enabled:
                require_translation()
            if (synthesis.pipeline_requested_overwrite is not True and reusable_record(
                    f"synthesize:{target}", {"translation": synthesis.input},
                    {"audio": synthesis.output, "report": synthesis.output.with_suffix(".json")},
                    state_settings("synthesize"))):
                synthesis.result_audio = synthesis.output
                args.result_audio = synthesis.output
                print(f"Skipping synthesis: using {synthesis.output}. Use --overwrite true to synthesize again.", file=sys.stderr, flush=True)
                continue
            decision = check_outputs((synthesis.output, synthesis.output.with_suffix('.json')),
                                     synthesis.input, (args.synthesis_model_path or Path(synthesis_config['directory'])).expanduser().resolve(),
                                     synthesis.overwrite, allow_skip=True)
            if decision == 'skip':
                synthesis.result_audio = synthesis.output
                args.result_audio = synthesis.output
                print(f"Skipping synthesis: using {synthesis.output}.", file=sys.stderr, flush=True)
                continue
            synthesis.overwrite = decision
        elif name == "mux":
            translation.output = translated_path(after_transcription=True)
            mux.audio = synthesis.result_audio if hasattr(synthesis, "result_audio") else speech_path()
            if "synthesize" not in enabled:
                require_artifact(mux.audio, "synthesize", name, "--speech-output")
            if visual_mode == "extract-and-integrate":
                if legacy_visual_reuse:
                    from .muxing import replacement_track
                    mux.audio_stream = replacement_track(mux, input_path, mux.audio)
                    mux.input = visual_paths[2]
                    mux.preselected_video = True
                else:
                    mux.with_text = visual_paths[1]
            if (getattr(mux, "pipeline_requested_overwrite", mux.overwrite) is not True and reusable_record(
                    f"mux:{target}", {"video": mux.input, "audio": mux.audio, **({"visual": mux.with_text} if getattr(mux, "with_text", None) else {})},
                    {"video": mux.output}, state_settings("mux"))):
                mux.result_video = mux.output
                args.result_video = mux.output
                print(f"Skipping mux: using {mux.output}. Use --overwrite true to mux again.", file=sys.stderr, flush=True)
                continue
            if mux.output in (mux.input, mux.audio):
                raise ValueError("Video output must not replace an input.")
            decision = check_outputs((mux.output,), mux.input, None, mux.overwrite, allow_skip=True)
            if decision == 'skip':
                args.result_video = mux.output
                print(f"Skipping mux: using {mux.output}.", file=sys.stderr, flush=True)
                continue
            mux.overwrite = decision
        elif name == "translate-video-text":
            if source == "auto":
                require_artifact(transcript_path, "transcribe", name, "--transcription-output")
                stage.source_language = load_transcript(transcript_path)["language"]
            reuse_ocr()
            reuse_visual_stages()
            confirm_visual_outputs()
            outputs = pending_visual_outputs()
            check_pending_visual_outputs(outputs)
            protect_visual_outputs()
        args.active_command = name
        args.active_device = getattr(stage, "device", "cpu")
        stage.inherited_warnings = accumulated_warnings
        stage._defer_warning_summary = True
        print(format_progress((number-1)*100/len(enabled), time.monotonic()-pipeline_started,
                              "Pipeline", f"Step {number}/{len(enabled)}: {name}"), file=sys.stderr, flush=True)
        status = (run_stage_in_worker(stage, parser) if name in ('transcribe', 'translate', 'synthesize')
                  else run(stage, parser))
        if status:
            return status
        if name in ("dictionary", "prepare-speech"):
            previous = state.data["artifacts"].get(f"translate:{target}")
            from .pipeline_state import file_record
            if previous and previous.get("inputs") == {"transcript": file_record(transcript_path)}:
                state.record(f"translate:{target}", {"transcript": transcript_path},
                             {"json": translation.output, "srt": translation.output.with_suffix(".srt")},
                             previous["settings"])
        if name == "transcribe":
            saved = stage.result_json
            state.record(f"transcribe:{source}", {"media": input_path},
                         {"json": saved, "srt": saved.with_suffix(".srt")}, state_settings("transcribe"))
        elif name == "translate":
            saved = stage.result_json
            state.record(f"translate:{target}", {"transcript": transcript_path},
                         {"json": saved, "srt": saved.with_suffix(".srt")}, state_settings("translate"))
        elif name == "synthesize":
            state.record(f"synthesize:{target}", {"translation": synthesis.input},
                         {"audio": stage.result_audio, "report": stage.result_audio.with_suffix(".json")},
                         state_settings("synthesize"))
        elif name == "translate-video-text":
            if "ocr" not in stage.skip and visual_paths[0].is_file():
                state.record(f"ocr:{stage.source_language}", {"media": input_path},
                             {"json": visual_paths[0]}, state_settings("ocr"))
            if visual_paths[1].is_file():
                state.record(f"visual-translate:{target}", {"ocr": visual_paths[0]},
                             {"json": visual_paths[1]}, state_settings("visual-translate"))
            if visual.stop_after == "render" and visual_paths[2].is_file():
                state.record(f"visual-render:{target}", {"video": input_path, "translation": visual_paths[1]},
                             {"video": visual_paths[2], "report": visual_paths[2].with_suffix(".render.json")},
                             state_settings("visual-render"))
        elif name == "mux":
            state.record(f"mux:{target}", {"video": mux.input, "audio": mux.audio, **({"visual": mux.with_text} if getattr(mux, "with_text", None) else {})},
                         {"video": stage.result_video}, state_settings("mux"))
        accumulated_warnings = merge_warnings(accumulated_warnings, input_warnings(stage),
                                             getattr(stage, 'result_warnings', {}))
        # The completed stage's bucket replaces its previous findings, even if
        # it is now empty; merging alone would resurrect resolved warnings.
        if name in getattr(stage, 'result_warnings', {}):
            accumulated_warnings[name] = stage.result_warnings[name]
        if name == "transcribe":
            transcript_path = transcription.result_json
            translation.input = transcript_path
            if "translate" in enabled and (source == "auto" or args.multilingual_source):
                check_translation_plan(translation, source, target, load_transcript(transcript_path))
            if "translate-video-text" in enabled and source == "auto":
                check_visual_plan(load_transcript(transcript_path)["language"])
        if hasattr(stage, "result_json"):
            args.result_json = stage.result_json
        if name == "synthesize":
            args.result_audio = synthesis.result_audio
        elif name == "mux":
            args.result_video = mux.result_video
        elif name == "translate-video-text" and hasattr(stage, "result_video"):
            args.result_video = stage.result_video
            if "mux" not in enabled:
                print("Mux skipped: the rendered video retains original audio; "
                      "translated narration has not been attached.", file=sys.stderr, flush=True)

    print(format_progress(100, time.monotonic()-pipeline_started, "Pipeline", "Complete"), file=sys.stderr, flush=True)
    for label, attribute in (("Translated video", "result_video"), ("Narration", "result_audio"),
                             ("JSON", "result_json")):
        if hasattr(args, attribute):
            print(f"{label}: {getattr(args, attribute)}")
    destination = getattr(args, 'result_video', None) or getattr(args, 'result_audio', None) or getattr(args, 'result_json', None)
    finish_warnings(args, accumulated_warnings, destination)
    return 0
