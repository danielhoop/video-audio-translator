"""Coordinate selected operations, reusing existing inputs for skipped stages."""

import sys
import math
import time
from pathlib import Path

from .dependencies import ensure_dependencies
from .models import model_config, normalize_language
from .output import check_outputs, default_transcription_output, output_paths
from .progress import format_progress


STAGES = ("validate-config", "transcribe", "translate", "prepare-speech", "synthesize", "mux")


def require_artifact(path: Path, skipped: str, consumer: str, option: str) -> None:
    if not path.is_file():
        raise ValueError(f"Cannot run {consumer}: --skip {skipped} requires an existing file at:\n"
                         f"{path}\nUse {option} to select the existing artifact, "
                         f"or omit --skip {skipped} to create it.")


def run_pipeline(args, parser) -> int:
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
    target = normalize_language(args.target_language)
    if not math.isfinite(args.language_confidence_threshold) or not 0 <= args.language_confidence_threshold <= 1:
        raise ValueError("--language-confidence-threshold must be a finite fraction between 0 and 1.")
    source = args.source_language.lower()
    explicit_audio_stream = any(value == "--audio-stream" or value.startswith("--audio-stream=")
                                for value in getattr(args, "invocation", []))
    if source != "auto":
        source = normalize_language(source)
    input_path = args.input.expanduser().resolve()

    transcription = parser.parse_args(["transcribe"])
    translation = parser.parse_args(["translate"])
    synthesis = parser.parse_args(["synthesize"])
    preparation = parser.parse_args(["prepare-speech"])
    stages = {"transcribe": transcription, "translate": translation, "prepare-speech": preparation,
              "synthesize": synthesis}
    common = ("config_path", "auto_install", "pause_on_error", "overwrite", "verbose", "invocation")
    for stage in stages.values():
        for key in common:
            if key in ("config_path", "invocation") or run_override(key.replace("_", "-")):
                setattr(stage, key, getattr(args, key))
        stage.list_backends = stage.list_backend_options = False

    transcript_path = output_paths((args.transcription_output or
                                   default_transcription_output(input_path, source)
                                   ).expanduser().resolve())[0]
    needs_source_transcript = ("translate" in enabled or args.diarize
                               or (args.output is None and (bool(enabled & {"synthesize", "prepare-speech"})
                                   or ("mux" in enabled and args.speech_output is None))))
    if (source == "auto" and args.transcription_output is None
            and "transcribe" not in enabled and needs_source_transcript):
        # Find completed source transcripts without guessing which language won.
        candidates = []
        for candidate in transcript_path.parent.glob("*.json"):
            prefix = input_path.stem + "."
            if not candidate.name.startswith(prefix):
                continue
            tag = candidate.name[len(prefix):-len(".json")]
            if tag != "auto" and not (tag.isalpha() and 2 <= len(tag) <= 3):
                continue
            try:
                document = load_transcript(candidate)
                if "original_transcription" in document:
                    continue
                metadata = document.get("source") or {}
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

    needs_translation_name = (bool(enabled & {"translate", "prepare-speech", "synthesize"}) or
                              ("mux" in enabled and args.speech_output is None))

    def translated_path(*, after_transcription=False):
        if args.output is not None:
            return output_paths(args.output.expanduser().resolve())[0]
        language = source
        # Do not use stale metadata from a transcript about to be regenerated.
        if (needs_translation_name and transcript_path.is_file()
                and ("transcribe" not in enabled or after_transcription)):
            language = load_transcript(transcript_path)["language"]
        return default_output(transcript_path, language, target)

    translation.input = transcript_path
    translation.output = translated_path()
    translation.model_path = args.translation_model_path
    translation.target_language = target
    translation.batch_size = args.batch_size
    translation.backend_option = args.translation_backend_option
    if run_override("resume"):
        translation.resume = args.resume
    translation.device = args.translation_device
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
    synthesis.model_path = args.synthesis_model_path
    # A pipeline map is consumed exclusively by prepare-speech, never synthesis.
    synthesis.pronunciation_map = None
    preparation.input = translation.output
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
    synthesis.auto_speedup = args.auto_speedup
    synthesis.retry_speedup = args.retry_speedup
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
        if "prepare-speech" in enabled:
            load_pronunciation_map(preparation.pronunciation_map, target)
            synthesis_options(synthesis_class, preparation.backend_option)
        if "synthesize" in enabled:
            synthesis.resolved_model = synthesis_config
            synthesis.synth_model = synthesis_config["name"]
            validate_synthesis_parameters(args)
            synthesis_options(synthesis_class, args.synthesis_backend_option)
            print(f"Synthesis: {synthesis_config['name']} — backend {synthesis_config['backend']} — "
                  f"language {target}", file=sys.stderr, flush=True)

    # All known language/model choices are checked before even media dependency
    # setup. Source auto-detection and new multilingual tags are checked again
    # immediately after transcription, before translation model setup/inference.
    media = None
    if enabled & {"transcribe", "mux"}:
        media_check = parser.parse_args(["list-audio-tracks", "--input", str(input_path)])
        media_check.auto_install = (args.auto_install if run_override("auto-install") else
                                    stage_default("transcribe" if "transcribe" in enabled else "mux", "auto-install"))
        ensure_dependencies(media_check)
        media = inspect_media(input_path)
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
    if not enabled:
        print("No applicable pipeline stages remain.")
        return 0

    def speech_path():
        # Explicit existing M4A needs no synthesis model/voice configuration.
        return synthesis_paths(translation.output, args.speech_output,
                               synthesis_config["name"] if synthesis_config else "unused",
                               voice or "unused", args.max_segments is not None)[0]

    # Custom filenames plus pending language detection cannot always be resolved
    # before transcription. Defer checks for that case until its artifact exists.
    pending_name = ("transcribe" in enabled and source == "auto" and args.output is None)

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
        mux.output = video_output_path(input_path, speech_path().parent, target, args.video_output)
        mux.language = target
        # With no override, mux recovers the track from the synthesis JSON,
        # including when reusing narration produced by an earlier invocation.
        mux.audio_stream = args.audio_stream if explicit_audio_stream else mux.audio_stream
        stages["mux"] = mux
        if "synthesize" not in enabled and not (pending_name and args.speech_output is None):
            require_artifact(speech_path(), "synthesize", "mux", "--speech-output")

    # Confirm known output collisions before any pipeline inference. Automatic
    # language detection with custom transcript names can defer some checks;
    # the corresponding standalone stage checks the resolved paths before writing.
    if "transcribe" in enabled and (source != "auto" or args.transcription_output is not None):
        transcription.overwrite = check_outputs(output_paths(transcript_path), input_path,
                                                transcription.model_path.expanduser().resolve(),
                                                transcription.overwrite)
    names_known = not pending_name or args.transcription_output is None
    if "translate" in enabled and names_known:
        translation.overwrite = check_outputs(output_paths(translation.output), transcript_path,
                                              translation.model_path.expanduser().resolve()
                                              if translation.model_path else None, translation.overwrite)
    if "prepare-speech" in enabled and names_known:
        if translation.output == preparation.pronunciation_map.expanduser().resolve():
            raise ValueError("Speech preparation must not replace the pronunciation map.")
    if "synthesize" in enabled and (names_known or args.speech_output is not None):
        narration_paths = synthesis_paths(translation.output, args.speech_output,
                                         synthesis_config["name"], voice, args.max_segments is not None)
        synthesis.overwrite = check_outputs(narration_paths, translation.output,
                                           (args.synthesis_model_path or Path(synthesis_config["directory"])).expanduser().resolve(),
                                           synthesis.overwrite)
    if "mux" in enabled:
        mux.overwrite = check_video_output(mux.output, [input_path, speech_path()], mux.overwrite)

    # Prepare only enabled runtimes before writing any artifacts, so a setup
    # restart cannot make completed inference repeat or collide with its outputs.
    for name in STAGES:
        if name in enabled:
            args.active_command = name
            args.active_device = getattr(stages[name], "device", "cpu")
            if name != "prepare-speech":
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
                                               args.max_segments is not None)[0]
            if uses_prepared:
                require_prepared()
            elif "translate" not in enabled:
                require_translation()
        elif name == "mux":
            translation.output = translated_path(after_transcription=True)
            mux.audio = synthesis.result_audio if hasattr(synthesis, "result_audio") else speech_path()
            if "synthesize" not in enabled:
                require_artifact(mux.audio, "synthesize", name, "--speech-output")
        args.active_command = name
        args.active_device = getattr(stage, "device", "cpu")
        print(format_progress((number-1)*100/len(enabled), time.monotonic()-pipeline_started,
                              "Pipeline", f"Step {number}/{len(enabled)}: {name}"), file=sys.stderr, flush=True)
        status = run(stage, parser)
        if status:
            return status
        if name == "transcribe":
            transcript_path = transcription.result_json
            translation.input = transcript_path
            if "translate" in enabled and (source == "auto" or args.multilingual_source):
                check_translation_plan(translation, source, target, load_transcript(transcript_path))
        if hasattr(stage, "result_json"):
            args.result_json = stage.result_json
        if name == "synthesize":
            args.result_audio = synthesis.result_audio
        elif name == "mux":
            args.result_video = mux.result_video

    print(format_progress(100, time.monotonic()-pipeline_started, "Pipeline", "Complete"), file=sys.stderr, flush=True)
    for label, attribute in (("Translated video", "result_video"), ("Narration", "result_audio"),
                             ("JSON", "result_json")):
        if hasattr(args, attribute):
            print(f"{label}: {getattr(args, attribute)}")
    return 0
