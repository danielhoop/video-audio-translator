"""Coordinate selected operations, reusing existing inputs for skipped stages."""

import sys
from pathlib import Path

from .dependencies import ensure_dependencies
from .models import model_config, normalize_language
from .options import parse_options
from .output import output_paths


STAGES = ("transcribe", "translate", "synthesize", "mux")


def require_artifact(path: Path, skipped: str, consumer: str, option: str) -> None:
    if not path.is_file():
        raise ValueError(f"Cannot run {consumer}: --skip {skipped} requires an existing file at:\n"
                         f"{path}\nUse {option} to select the existing artifact, "
                         f"or omit --skip {skipped} to create it.")


def run_pipeline(args, parser) -> int:
    from .cli import run
    from .backends.marian import MarianBackend
    from .media import inspect_media
    from .muxing import check_video_output, video_output_path
    from .synthesis import resolve_synthesis, synthesis_options, synthesis_paths, validate_synthesis_parameters
    from .translation import default_output, load_transcript

    skipped = set(args.skip)
    enabled = set(STAGES) - skipped
    if not enabled:
        print("All pipeline stages are skipped; nothing to do.")
        return 0
    target = normalize_language(args.target_language)
    source = args.source_language.lower()
    if source != "auto":
        source = normalize_language(source)
    input_path = args.input.expanduser().resolve()

    # Inspect media only for stages that consume it. Text/audio stages can reuse
    # their artifacts even when the original video is no longer available.
    media = None
    if enabled & {"transcribe", "mux"}:
        media_check = parser.parse_args(["list-audio-tracks", "--input", str(input_path)])
        media_check.auto_install = args.auto_install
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
    if args.video_output is not None and "mux" not in enabled:
        raise ValueError("--video-output requires an enabled mux stage, a video input and no --max-segments.")
    if not enabled:
        print("No applicable pipeline stages remain.")
        return 0

    transcription = parser.parse_args(["transcribe"])
    translation = parser.parse_args(["translate"])
    synthesis = parser.parse_args(["synthesize"])
    stages = {"transcribe": transcription, "translate": translation, "synthesize": synthesis}
    common = ("models_config", "auto_install", "pause_on_error", "overwrite", "verbose", "invocation")
    for stage in stages.values():
        for key in common:
            setattr(stage, key, getattr(args, key))

    transcript_path = output_paths((args.transcription_output or
                                   input_path.parent / "generated" / f"{input_path.stem}.{source}.json"
                                   ).expanduser().resolve())[0]
    transcription.input = input_path
    transcription.output = transcript_path
    transcription.language = source
    transcription.device = args.device
    transcription.compute_type = args.compute_type
    transcription.audio_stream = args.audio_stream
    transcription.vad = args.vad
    transcription.initial_prompt = args.initial_prompt
    transcription.resume = args.resume
    transcription.backend_option = args.transcription_backend_option
    if "transcribe" in enabled:
        transcription.model_path = args.transcription_model_path or Path(
            model_config("transcribe", args.models_config)["directory"])

    needs_translation_name = (bool(enabled & {"translate", "synthesize"}) or
                              ("mux" in enabled and args.speech_output is None))

    def translated_path(*, after_transcription=False):
        if args.output is not None:
            return output_paths(args.output.expanduser().resolve())[0]
        language = source if source != "auto" else "unknown"
        # Do not use stale metadata from a transcript about to be regenerated.
        if (needs_translation_name and transcript_path.is_file()
                and ("transcribe" not in enabled or after_transcription)):
            language = load_transcript(transcript_path)["language"]
        return default_output(transcript_path, language, target)

    translation.input = transcript_path
    translation.output = translated_path()
    translation.model_path = args.translation_model_path
    translation.source_language = None
    translation.target_language = target
    translation.batch_size = args.batch_size
    translation.backend_option = args.translation_backend_option
    translation.resume = args.resume
    translation.device = args.translation_device
    if "translate" in enabled:
        if args.batch_size <= 0:
            raise ValueError("--batch-size must be greater than zero.")
        parse_options(args.translation_backend_option, MarianBackend.options)
        if "transcribe" not in enabled:
            require_artifact(transcript_path, "transcribe", "translate", "--transcription-output")
            language = load_transcript(transcript_path)["language"]
            model_config("translate", args.models_config, language, target)
        elif source != "auto":
            model_config("translate", args.models_config, source, target)

    synthesis.input = translation.output
    synthesis.output = args.speech_output
    synthesis.model_path = args.synthesis_model_path
    synthesis.synth_model = args.synth_model
    synthesis.voice = args.voice
    synthesis.speed = args.speed
    synthesis.audio_bitrate = args.audio_bitrate
    synthesis.timing = args.synthesis_timing
    synthesis.max_segments = args.max_segments
    synthesis.max_drift = args.max_drift
    synthesis.resume = args.resume
    synthesis.backend_option = args.synthesis_backend_option
    synthesis.device = args.synthesis_device

    synthesis_config = None
    voice = None
    if "synthesize" in enabled or ("mux" in enabled and args.speech_output is None):
        try:
            synthesis_config, synthesis_class, voice, _ = resolve_synthesis(args, target)
        except ValueError as error:
            raise ValueError(f"{error} To stop after translation use --skip synthesize --skip mux; "
                             "to mux existing narration, select it with --speech-output.") from error
        if "synthesize" in enabled:
            synthesis.resolved_model = synthesis_config
            validate_synthesis_parameters(args)
            synthesis_options(synthesis_class, args.synthesis_backend_option)

    def speech_path():
        # Explicit existing M4A needs no synthesis model/voice configuration.
        return synthesis_paths(translation.output, args.speech_output,
                               synthesis_config["name"] if synthesis_config else "unused",
                               voice or "unused", args.max_segments is not None)[0]

    # Custom filenames plus pending language detection cannot always be resolved
    # before transcription. Defer checks for that case until its artifact exists.
    pending_name = ("transcribe" in enabled and source == "auto" and
                    args.transcription_output is not None and args.output is None)

    def require_translation():
        require_artifact(translation.output, "translate", "synthesize", "--output")
        document = load_transcript(translation.output)
        if normalize_language(document["language"]) != target:
            raise ValueError(f"Existing translation language does not match --target-language {target}.")

    if "synthesize" in enabled and "translate" not in enabled and not pending_name:
        require_translation()

    if "mux" in enabled:
        if args.audio_stream < 0 or (media["audio_tracks"] and args.audio_stream >= len(media["audio_tracks"])):
            raise ValueError("Invalid --audio-stream for mux. Use list-audio-tracks to choose a track.")
        mux = parser.parse_args(["mux", "--input", str(input_path), "--audio", str(speech_path())])
        for key in common:
            setattr(mux, key, getattr(args, key))
        mux.output = video_output_path(input_path, speech_path().parent, target, args.video_output)
        mux.language = target
        mux.audio_stream = args.audio_stream
        stages["mux"] = mux
        check_video_output(mux.output, [input_path, speech_path()], args.overwrite)
        if "synthesize" not in enabled and not (pending_name and args.speech_output is None):
            require_artifact(speech_path(), "synthesize", "mux", "--speech-output")

    # Prepare only enabled runtimes before writing any artifacts, so a setup
    # restart cannot make completed inference repeat or collide with its outputs.
    for name in STAGES:
        if name in enabled:
            args.active_command = name
            args.active_device = getattr(stages[name], "device", "cpu")
            ensure_dependencies(stages[name])
        elif name in skipped:
            print(f"Skipping {name}.", file=sys.stderr)

    for number, name in enumerate((name for name in STAGES if name in enabled), 1):
        stage = stages[name]
        if name == "translate":
            translation.output = translated_path(after_transcription=True)
            if "transcribe" not in enabled:
                require_artifact(transcript_path, "transcribe", name, "--transcription-output")
        elif name == "synthesize":
            translation.output = translated_path(after_transcription=True)
            synthesis.input = translation.output
            if "translate" not in enabled:
                require_translation()
        elif name == "mux":
            translation.output = translated_path(after_transcription=True)
            mux.audio = synthesis.result_audio if hasattr(synthesis, "result_audio") else speech_path()
            if "synthesize" not in enabled:
                require_artifact(mux.audio, "synthesize", name, "--speech-output")
        args.active_command = name
        args.active_device = getattr(stage, "device", "cpu")
        print(f"\nStep {number}/{len(enabled)}: {name}\n", file=sys.stderr, flush=True)
        status = run(stage, parser)
        if status:
            return status
        if hasattr(stage, "result_json"):
            args.result_json = stage.result_json
        if name == "synthesize":
            args.result_audio = synthesis.result_audio
        elif name == "mux":
            args.result_video = mux.result_video

    print("\nPipeline complete.")
    for label, attribute in (("Translated video", "result_video"), ("Narration", "result_audio"),
                             ("JSON", "result_json")):
        if hasattr(args, attribute):
            print(f"{label}: {getattr(args, attribute)}")
    return 0
