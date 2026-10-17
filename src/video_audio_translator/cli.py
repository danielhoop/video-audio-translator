"""Command-line entry point; heavy dependencies load only when needed."""

import argparse
import logging
import re
import sys
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from . import __version__
from .options import describe_type, parse_options
from .output import check_outputs, output_paths, write_outputs


def boolean_argument(value: str) -> bool:
    if value.lower() not in ("true", "false"):
        raise argparse.ArgumentTypeError("Use true or false.")
    return value.lower() == "true"


def audio_bitrate_argument(value: str) -> int:
    match = re.fullmatch(r"([0-9]+)([kK]?)", value.strip())
    if not match:
        raise argparse.ArgumentTypeError("Use a positive whole number, optionally followed by k or K (e.g. 125k).")
    number = int(match.group(1))
    if number <= 0:
        raise argparse.ArgumentTypeError("Audio bitrate must be greater than zero.")
    return number * 1000 if match.group(2) or number <= 1000 else number


def add_audio_bitrate_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--audio-bitrate", type=audio_bitrate_argument, metavar="RATE",
                        help="AAC target bitrate: 125, 125k or 125000. Bare values <=1000 mean kb/s; "
                             "larger values mean bits/s; k/K always means kb/s. "
                             "Default: source JSON bitrate, otherwise 125 kb/s.")


def add_dependency_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--auto-install", nargs="?", const=True, default=None,
                        type=boolean_argument, metavar="true|false",
                        help="Install missing operation dependencies and download missing models; default: ask in interactive terminals.")
    parser.add_argument("--pause-on-error", choices=["auto", "never"], default="auto",
                        help="Pause errors in interactive terminals (default: auto); never disables pauses.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Transcribe, translate, synthesize narration and assemble translated videos locally.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    tracks = commands.add_parser("list-audio-tracks", help="List audio track numbers, languages and codecs.")
    tracks.add_argument("--input", type=Path, required=True)
    tracks.add_argument("--verbose", action="store_true")
    add_dependency_arguments(tracks)
    mux = commands.add_parser("mux", help="Copy original video and replace all audio with AAC narration.")
    mux.add_argument("--input", type=Path, required=True, help="Original video file.")
    mux.add_argument("--audio", type=Path, required=True, help="Synthesized AAC/M4A narration.")
    mux.add_argument("--output", type=Path, help="MP4 path; default: <audio-folder>/<video-stem>.<language>.mp4")
    mux.add_argument("--language", default="en", help="Narration language (default: en).")
    mux.add_argument("--audio-stream", type=int, default=0,
                     help="Original zero-based audio track used for timing alignment (default: 0).")
    mux.add_argument("--overwrite", action="store_true")
    mux.add_argument("--verbose", action="store_true")
    add_dependency_arguments(mux)
    gpu = commands.add_parser("check-gpu", help="Check CUDA devices and runtime libraries without loading a model.")
    gpu.add_argument("--device-index", type=int, default=0, help="Zero-based CUDA device index (default: 0).")
    gpu.add_argument("--verbose", action="store_true")
    add_dependency_arguments(gpu)
    transcribe = commands.add_parser("transcribe", help="Transcribe audio/video locally; write JSON and SRT.")
    transcribe.add_argument("--backend", choices=["faster-whisper"], default="faster-whisper")
    transcribe.add_argument("--model-path", type=Path,
                            help="Local CTranslate2 model directory (default from model config).")
    transcribe.add_argument("--models-config", type=Path, help="Override the packaged default_models.json.")
    transcribe.add_argument("--input", type=Path, help="Input video or audio file.")
    transcribe.add_argument("--output", type=Path,
                            help="JSON or SRT path; writes both siblings. Default: <input-folder>/generated/<input-stem>.<language>.json")
    transcribe.add_argument("--language", default="de", help="Source language code or auto (default: de).")
    transcribe.add_argument("--device", choices=["cpu", "cuda"], default="cuda",
                            help="Transcription device (default: cuda).")
    transcribe.add_argument("--compute-type", default="auto",
                            choices=["auto", "int8", "int8_float16", "int8_float32", "int8_bfloat16",
                                     "int16", "float16", "float32", "bfloat16"],
                            help="auto selects int8 on CPU, int8_float16 on CUDA.")
    transcribe.add_argument("--audio-stream", type=int, default=0,
                            help="Zero-based audio track (default: 0); discover tracks with list-audio-tracks.")
    transcribe.add_argument("--vad", action=argparse.BooleanOptionalAction, default=True,
                            help="Detect speech and skip nonspeech regions (enabled by default).")
    transcribe.add_argument("--initial-prompt", help="Optional source-language names or vocabulary hints.")
    transcribe.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True,
                            help="Resume a matching partial transcription with 30s overlap (default: enabled).")
    transcribe.add_argument("--backend-option", action="append", default=[], metavar="KEY=VALUE",
                            help="Repeatable typed backend option; JSON values or plain strings.")
    transcribe.add_argument("--list-backend-options", action="store_true",
                            help="List supported backend options and exit without loading a model.")
    transcribe.add_argument("--overwrite", action="store_true", help="Replace both existing output files.")
    transcribe.add_argument("--verbose", action="store_true", help="Enable debug logs and error tracebacks.")
    add_dependency_arguments(transcribe)
    translate = commands.add_parser("translate", help="Translate a JSON transcript locally.")
    translate.add_argument("--backend", choices=["marian"], default="marian")
    translate.add_argument("--input", type=Path, help="JSON transcript produced by transcribe.")
    translate.add_argument("--output", type=Path,
                           help="Output base, JSON or SRT path. Default: <input-folder>/<stem>.<target-language>.json")
    translate.add_argument("--model-path", type=Path,
                           help="Local Marian model directory (default from model config).")
    translate.add_argument("--models-config", type=Path, help="Override the packaged default_models.json.")
    translate.add_argument("--source-language", help="Optional assertion; otherwise read from the transcript.")
    translate.add_argument("--target-language", default="en", help="Target language code (default: en).")
    translate.add_argument("--device", type=str.lower, default="cpu",
                           help="Translation device: cpu (default) or cuda.")
    translate.add_argument("--batch-size", type=int, default=4)
    translate.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True,
                           help="Reuse completed batches from a matching translation checkpoint (default: enabled).")
    translate.add_argument("--backend-option", action="append", default=[], metavar="KEY=VALUE")
    translate.add_argument("--list-backend-options", action="store_true")
    translate.add_argument("--overwrite", action="store_true")
    translate.add_argument("--verbose", action="store_true")
    add_dependency_arguments(translate)
    synthesize = commands.add_parser("synthesize", help="Generate local voice-only narration from a timed JSON transcript.")
    synthesize.add_argument("--input", type=Path)
    synthesize.add_argument("--output", type=Path, help="M4A or base path; saves AAC/M4A plus a JSON timing report beside the input by default.")
    synthesize.add_argument("--synth-model", help="Configured synthesis model (default: kokoro).")
    synthesize.add_argument("--voice", help="Voice ID or alias; English default: am_liam (liam).")
    synthesize.add_argument("--model-path", type=Path)
    synthesize.add_argument("--models-config", type=Path)
    synthesize.add_argument("--device", type=str.lower, default="cuda", help="cuda (default) or cpu.")
    synthesize.add_argument("--speed", type=float, default=1.0)
    add_audio_bitrate_argument(synthesize)
    synthesize.add_argument("--timing", choices=["aligned", "sequential"], default="aligned")
    synthesize.add_argument("--max-segments", type=int, help="Preview the first N input segments.")
    synthesize.add_argument("--max-drift", type=float, default=3.0, help="Warn beyond this many seconds of timing drift.")
    synthesize.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True,
                            help="Reuse matching cached clips (default: enabled).")
    synthesize.add_argument("--backend-option", action="append", default=[], metavar="KEY=VALUE")
    synthesize.add_argument("--list-backend-options", action="store_true")
    synthesize.add_argument("--overwrite", action="store_true")
    synthesize.add_argument("--verbose", action="store_true")
    add_dependency_arguments(synthesize)
    pipeline = commands.add_parser("run", help="Transcribe, translate, synthesize narration and assemble a translated MP4.")
    pipeline.add_argument("--input", type=Path, required=True)
    pipeline.add_argument("--source-language", "--language", default="de",
                          help="Spoken language or auto (default: de).")
    pipeline.add_argument("--target-language", required=True)
    pipeline.add_argument("--output", type=Path, help="Translated output base/JSON/SRT path.")
    pipeline.add_argument("--transcription-output", type=Path, help="Optional intermediate transcript output.")
    pipeline.add_argument("--transcription-model-path", type=Path)
    pipeline.add_argument("--translation-model-path", type=Path)
    pipeline.add_argument("--synthesis-model-path", type=Path)
    pipeline.add_argument("--speech-output", type=Path, help="Optional narration M4A/base path.")
    pipeline.add_argument("--video-output", type=Path, help="Translated MP4 path; default: beside narration.")
    pipeline.add_argument("--skip", action="append", default=[],
                          choices=["transcribe", "translate", "synthesize", "mux"], metavar="STAGE",
                          help="Skip a pipeline stage; repeat for multiple stages. "
                               "Choices: transcribe, translate, synthesize, mux. "
                               "Later stages use existing artifacts at configured/default paths.")
    pipeline.add_argument("--synth-model", help="Configured synthesis model (default: kokoro).")
    pipeline.add_argument("--voice", help="Synthesis voice (English default: am_liam).")
    pipeline.add_argument("--speed", type=float, default=1.0)
    add_audio_bitrate_argument(pipeline)
    pipeline.add_argument("--synthesis-timing", choices=["aligned", "sequential"], default="aligned")
    pipeline.add_argument("--max-segments", type=int, help="Limit synthesis to a preview of N translated segments.")
    pipeline.add_argument("--max-drift", type=float, default=3.0)
    pipeline.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True,
                          help="Resume transcription/translation checkpoints and reuse synthesis clips (default: enabled).")
    pipeline.add_argument("--models-config", type=Path)
    pipeline.add_argument("--device", choices=["cpu", "cuda"], default="cuda",
                          help="Transcription device (default: cuda).")
    pipeline.add_argument("--translation-device", choices=["cpu", "cuda"], default="cpu")
    pipeline.add_argument("--synthesis-device", choices=["cpu", "cuda"], default="cuda",
                          help="Synthesis device (default: cuda).")
    pipeline.add_argument("--compute-type", default="auto")
    pipeline.add_argument("--audio-stream", type=int, default=0,
                          help="Zero-based input audio track (default: 0); discover tracks with list-audio-tracks.")
    pipeline.add_argument("--vad", action=argparse.BooleanOptionalAction, default=True)
    pipeline.add_argument("--initial-prompt")
    pipeline.add_argument("--batch-size", type=int, default=4, help="Translation batch size.")
    pipeline.add_argument("--transcription-backend-option", action="append", default=[], metavar="KEY=VALUE")
    pipeline.add_argument("--translation-backend-option", action="append", default=[], metavar="KEY=VALUE")
    pipeline.add_argument("--synthesis-backend-option", action="append", default=[], metavar="KEY=VALUE")
    pipeline.add_argument("--overwrite", action="store_true")
    pipeline.add_argument("--verbose", action="store_true")
    add_dependency_arguments(pipeline)
    return parser


def run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.command == "list-audio-tracks":
        from .media import list_audio_tracks

        list_audio_tracks(args.input.expanduser().resolve())
        return 0
    if args.command == "mux":
        from .muxing import run_mux

        return run_mux(args)
    if args.command == "synthesize":
        from .synthesis import run_synthesis

        return run_synthesis(args)
    if args.command == "run":
        from .pipeline import run_pipeline

        return run_pipeline(args, parser)
    if args.command == "translate":
        from .translation import run_translation

        return run_translation(args)
    if args.command == "check-gpu":
        from .gpu import prepare_gpu

        info = prepare_gpu(args.device_index)
        print(f"CUDA ready: {info['device_count']} device(s), selected {info['device_indices']}.")
        print(f"Compute types: {', '.join(info['compute_types'])}")
        print(f"cuDNN version: {info['cudnn_version']}")
        for directory in info["library_directories"]:
            print(f"Library directory: {directory}")
        print("Runtime checks passed. Model memory use and full inference have not been checked.")
        return 0
    from .backends.faster_whisper import FasterWhisperBackend

    backend = FasterWhisperBackend()
    if args.list_backend_options:
        for name, spec in sorted(backend.options.items()):
            print(f"{name} ({spec.target}): {describe_type(spec.annotation)}; default={spec.default!r}")
        print("vad_parameters accepts a JSON object with these fields:")
        for name, spec in sorted(backend.vad_options.items()):
            print(f"  {name}: {describe_type(spec.annotation)}; default={spec.default!r}")
        return 0
    if args.input is None:
        parser.error("--input is required unless --list-backend-options is used")
    if args.audio_stream < 0:
        raise ValueError("--audio-stream must be nonnegative.")
    input_path = args.input.expanduser().resolve()
    model_path = args.model_path.expanduser().resolve()
    if not input_path.is_file():
        raise ValueError(f"Input file not found: {input_path}")
    # Do not permit an arbitrary language string to become a path component.
    if not args.language.isalpha():
        raise ValueError("--language must be a language code such as de, en, or auto.")
    args.language = args.language.lower()
    output = args.output or input_path.parent / "generated" / f"{input_path.stem}.{args.language}.json"
    paths = output_paths(output.expanduser().resolve())
    check_outputs(paths, input_path, model_path, args.overwrite)
    options = parse_options(args.backend_option, backend.options)
    backend.configure(args.device, args.compute_type)
    from .models import ensure_model

    ensure_model(args)
    backend.validate(model_path, args.language, options)
    if args.device == "cuda":
        print(f"CUDA ready on device(s) {backend.gpu_info['device_indices']}; "
              f"cuDNN {backend.gpu_info['cudnn_version']}.", file=sys.stderr, flush=True)

    from .media import decode_audio
    from .checkpoints import TranscriptionCheckpoint, file_identity

    checkpoint_path = paths[0].with_suffix(".partial.jsonl")
    if checkpoint_path == input_path or checkpoint_path.is_relative_to(model_path):
        raise ValueError(f"Checkpoint must not replace the input or a model file: {checkpoint_path}")
    signature = {
        "application_version": __version__, "backend": backend.name,
        "input": file_identity(input_path), "audio_stream": args.audio_stream,
        "model": [file_identity(model_path / name) for name in (
            "model.bin", "config.json", "preprocessor_config.json", "tokenizer.json", "vocabulary.json")],
        "language": args.language, "vad": args.vad, "initial_prompt": args.initial_prompt,
        "device": backend.device, "compute_type": backend.compute_type, "backend_options": options,
        "runtime": {name: version(name) for name in ("faster-whisper", "ctranslate2", "av", "tokenizers")},
    }
    checkpoint = TranscriptionCheckpoint(checkpoint_path, signature, resume=args.resume)
    print(f"Transcription checkpoint: {checkpoint_path}", file=sys.stderr, flush=True)
    if checkpoint.segments:
        print(f"Resuming at {checkpoint.start_seconds:.1f}s; retaining {checkpoint.keep} segments "
              "and retranscribing the saved tail for context.", file=sys.stderr, flush=True)

    started = time.monotonic()
    print(f"Decoding audio stream {args.audio_stream}: {input_path}", file=sys.stderr, flush=True)
    audio_metadata = {}
    audio = decode_audio(input_path, args.audio_stream, metadata=audio_metadata)
    print(f"Transcribing {len(audio) / 16000:.1f}s with {backend.name} "
          f"on {backend.device} ({backend.compute_type}).", file=sys.stderr, flush=True)
    last_report = 0.0

    def progress(end: float, duration: float) -> None:
        nonlocal last_report
        now = time.monotonic()
        if now - last_report >= 5:
            percent = min(100, end / duration * 100) if duration else 100
            print(f"  {percent:5.1f}% | audio {end:.1f}/{duration:.1f}s | "
                  f"elapsed {now - started:.0f}s", file=sys.stderr, flush=True)
            last_report = now

    try:
        segments, info = backend.transcribe(
            audio, model_path, args.language, args.vad, args.initial_prompt, options, progress,
            start_seconds=checkpoint.start_seconds, initial_segments=checkpoint.retained_segments,
            context_text=checkpoint.context_text,
            detected_language=checkpoint.info.get("language"),
            on_info=checkpoint.set_info, on_segment=checkpoint.add_segment,
        )
        checkpoint.finish()
    except BaseException:
        checkpoint.preserve_pending()
        print(f"\nSaved transcription remains at:\n{checkpoint_path}\n"
              "Rerun the same command to resume.", file=sys.stderr, flush=True)
        raise
    document = {
        "schema_version": "1.0",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "timestamp_unit": "seconds",
        "timestamp_origin": "start_of_decoded_audio_stream",
        "source": {"path": str(input_path), "audio_stream": args.audio_stream,
                   "sample_rate_hz": 16000, "duration_seconds": len(audio) / 16000,
                   **audio_metadata},
        "language": info["language"],
        "speakers": [{"id": "narrator", "label": "Narrator", "assignment": "single_speaker_assumption"}],
        "processing": {
            "application_version": __version__, "backend": backend.name,
            "backend_version": version("faster-whisper"), "model_path": str(model_path),
            "device": backend.device, "compute_type": backend.compute_type,
            "gpu": getattr(backend, "gpu_info", None),
            "requested_language": args.language, "vad": args.vad,
            "initial_prompt": args.initial_prompt, "backend_options": options,
            "task": "transcribe", "elapsed_seconds": round(time.monotonic() - started, 3),
            **info,
        },
        "segments": segments,
        "text": " ".join(segment["text"] for segment in segments),
    }
    try:
        write_outputs(document, paths, args.overwrite)
    except BaseException:
        print(f"Transcription checkpoint retained at {checkpoint_path}.", file=sys.stderr, flush=True)
        raise
    try:
        checkpoint_path.unlink()
    except OSError as error:
        print(f"Warning: outputs were saved, but checkpoint cleanup failed: {error}", file=sys.stderr)
    if not segments:
        print("No speech was recognized; wrote an empty transcript and subtitle file.", file=sys.stderr)
    print(f"Wrote {len(segments)} segments:\n{paths[0]}\n{paths[1]}")
    args.result_json = paths[0]
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.invocation = list(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)
    try:
        from .dependencies import ensure_dependencies

        if args.command == "transcribe" and args.model_path is None:
            from .models import model_config

            args.model_path = Path(model_config(args.command, args.models_config)["directory"])
        if args.command in ("transcribe", "translate", "synthesize") and not args.list_backend_options and args.input is None:
            raise ValueError("--input is required unless --list-backend-options is used")
        if args.command not in ("translate", "run", "synthesize"):
            ensure_dependencies(args)
        return run(args, parser)
    except KeyboardInterrupt:
        print("\nOperation interrupted.", file=sys.stderr)
        return 130
    except ImportError as error:
        from .dependencies import operation_packages, format_command, pause_on_error

        command = format_command([sys.executable, "-m", "pip", "install",
                                  *(item[1] for item in operation_packages(getattr(args, "active_command", args.command)).values())])
        print(f"Dependency could not be loaded: {error}.\nRepair dependencies with:\n{command}", file=sys.stderr)
        if args.verbose:
            logging.exception("Dependency loading failed")
        pause_on_error(args.pause_on_error)
        return 1
    except Exception as error:
        print(f"Error: {error}", file=sys.stderr)
        if getattr(args, "active_device", getattr(args, "device", None)) == "cuda" and (
            "out of memory" in str(error).lower() or "cuda_error_out_of_memory" in str(error).lower()
        ):
            print("GPU memory is exhausted. Close other GPU applications, reduce the translation "
                  "--batch-size, or select CPU for the affected operation. Transcription can also "
                  "use --compute-type int8_float16.",
                  file=sys.stderr)
        if args.verbose:
            logging.exception("Operation failed")
        from .dependencies import pause_on_error

        pause_on_error(args.pause_on_error)
        return 1
