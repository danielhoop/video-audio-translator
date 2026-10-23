"""CLI-backed form/command model for the separate desktop launcher (no Tk)."""

import argparse
import contextlib
import io
import os
import shlex
import sys
from pathlib import Path

from .cli import build_parser
from .cli_defaults import command_parsers


PIPELINE_STEPS = ("validate-config", "transcribe", "translate", "prepare-speech",
                  "synthesize", "translate-video-text", "mux")


def parsers(config: Path | None = None, invocation=None):
    return command_parsers(build_parser(config, invocation=invocation))


def actions(parser):
    return [action for action in parser._actions if action.option_strings and action.dest != "help"]


def flag(action):
    return action.option_strings[0]


def is_boolean(action):
    return (isinstance(action, (argparse.BooleanOptionalAction, argparse._StoreTrueAction,
                               argparse._StoreFalseAction)) or action.metavar == "true|false")


def choices(action):
    if isinstance(action, argparse._StoreTrueAction):
        return ("", "true")
    if isinstance(action, argparse._StoreFalseAction):
        return ("", "false")
    if is_boolean(action):
        return ("", "true", "false")
    if action.choices and not isinstance(action, argparse._AppendAction):
        return ("", *map(str, action.choices))
    return None


def default_label(action):
    value = action.default
    if value is None or value == argparse.SUPPRESS or value == []:
        return "CLI/config default"
    if isinstance(value, list):
        return "Default: " + "; ".join(map(str, value))
    return f"Default: {str(value).lower() if isinstance(value, bool) else value}"


def command_arguments(command, values, parser):
    """Blank means inherit; repeated arguments are one literal value per line."""
    result = [command]
    for action in actions(parser):
        value = values.get(action.dest, "").strip()
        if not value:
            continue
        option = flag(action)
        if isinstance(action, argparse.BooleanOptionalAction):
            result.append(option if value == "true" else "--no-" + option[2:])
        elif isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
            result.append(option)
        elif isinstance(action, argparse._AppendAction):
            result.extend(f"{option}={line.strip()}" for line in value.splitlines() if line.strip())
        else:
            # Equals syntax preserves literal values beginning with '-' as well as spaces.
            result.append(f"{option}={value}")
    return result


def python_executable():
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        executable = executable.with_name("python.exe")
    return str(executable)


def process_command(arguments):
    return [python_executable(), "-u", "-m", "video_audio_translator", *arguments]


def values_from_arguments(arguments, parser):
    """Restore only explicitly supplied flags, never materialize inherited defaults."""
    by_option = {option: action for action in actions(parser) for option in action.option_strings}
    result = {}
    index = 1  # The first argument is the subcommand.
    while index < len(arguments):
        option, separator, value = arguments[index].partition("=")
        action = by_option.get(option)
        if action is None:
            raise ValueError(f"This command history uses an unknown option: {option}")
        if isinstance(action, argparse.BooleanOptionalAction):
            value = "false" if option.startswith("--no-") else "true"
        elif isinstance(action, argparse._StoreTrueAction):
            value = "true"
        elif isinstance(action, argparse._StoreFalseAction):
            value = "false"
        elif not separator:
            if action.nargs == "?" and (index + 1 == len(arguments) or arguments[index + 1].startswith("--")):
                value = str(action.const).lower()
            else:
                index += 1
                if index >= len(arguments):
                    raise ValueError(f"Missing history value for {option}")
                value = arguments[index]
        if isinstance(action, argparse._AppendAction) and action.dest in result:
            result[action.dest] += "\n" + value
        else:
            result[action.dest] = value
        index += 1
    return result


def display_command(argv, windows=None):
    """Copyable PowerShell on Windows, POSIX shell elsewhere; never used to execute."""
    use_powershell = windows if windows is not None else os.name == "nt"
    if use_powershell:
        return "& " + " ".join("'" + str(item).replace("'", "''") + "'" for item in argv)
    return shlex.join(argv)


def validate_arguments(arguments, config=None):
    error = io.StringIO()
    with contextlib.redirect_stderr(error):
        try:
            namespace = build_parser(config, invocation=arguments).parse_args(arguments)
        except SystemExit as exc:
            raise ValueError(error.getvalue().strip() or f"CLI validation failed ({exc.code}).") from None
    listing = getattr(namespace, "list_backends", False) or getattr(namespace, "list_backend_options", False)
    if not listing:
        if namespace.command in {"run", "transcribe", "translate", "synthesize", "prepare-speech"}:
            if getattr(namespace, "input", None) is None:
                raise ValueError("Choose an input file.")
        if namespace.command in {"run", "translate"} and not getattr(namespace, "target_language", None):
            raise ValueError("Choose a target language; it is never inferred.")
        if namespace.command == "prepare-speech" and not getattr(namespace, "pronunciation_map", None):
            raise ValueError("Choose a pronunciation map.")
    # Do not inspect models, load inference packages, or perform CLI operations here.
    return namespace


def pipeline_page(action):
    name = flag(action)[2:]
    if name == "skip":
        return "general"
    if name.startswith("transcription-") or name.startswith("diarization-") or name in {
        "source-language", "compute-type", "audio-stream", "vad", "initial-prompt", "diarize",
        "multilingual-source", "language-confidence-threshold", "give-transcription-details"}:
        return "transcribe"
    if name.startswith("translation-") or name in {"target-language", "output", "batch-size"}:
        return "translate"
    if name == "pronunciation-map":
        return "prepare-speech"
    if name.startswith("synthesis-") or name in {
        "speech-output", "synth-model", "voice", "speaker-voice", "speed", "auto-speedup",
        "retry-speedup", "audio-bitrate", "max-segments", "max-drift", "overlap-threshold"}:
        return "synthesize"
    if name == "translate-visual-text":
        return "translate-video-text"
    if name == "video-output":
        return "mux"
    return "general"


def path_role(command, action):
    """Suggestion roles for input/reused-artifact fields; outputs remain user choices."""
    name = flag(action)[2:]
    if name in {"media"}:
        return "media"
    if name in {"audio", "translated-audio"} or (command == "run" and name == "speech-output"):
        return "narration"
    if name == "with-text":
        return "visual-translated"
    if name == "transcript" or (command == "run" and name == "transcription-output"):
        return "transcript"
    if command == "run" and name == "output":
        return "translated"
    if name != "input":
        return None
    if command == "sync-srt-to-json":
        return "subtitle"
    if command in {"review-video-text", "group-similar-frames"}:
        return "visual"
    if command in {"translate", "diarize"}:
        return "transcript"
    if command in {"synthesize", "prepare-speech"}:
        return "speech-text"
    if command == "review-transcript":
        return "any-transcript"
    return "media"
