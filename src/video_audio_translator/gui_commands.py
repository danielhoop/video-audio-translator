"""CLI-backed form/command model for the separate desktop launcher (no Tk)."""

import argparse
import contextlib
import io
import os
import re
import shlex
import sys
from pathlib import Path

from .cli import build_parser
from .cli_defaults import command_parsers


PIPELINE_STEPS = ("validate-config", "transcribe", "translate", "dictionary", "prepare-speech",
                  "synthesize", "translate-video-text", "mux")


def parsers(config: Path | None = None, invocation=None):
    return {name: parser for name, parser in command_parsers(build_parser(config, invocation=invocation)).items()
            if name not in {"translate-visual-text", "prevent-sync-problems"}}


def actions(parser):
    return [action for action in parser._actions if action.option_strings and action.dest != "help"]


def form_actions(parser):
    """Order GUI fields by everyday use, independently of CLI argument order."""
    common = (
        "input", "source_input", "output", "transcript", "media", "audio", "with_text", "translated_audio",
        "transcription_output", "translation_output", "ocr_output", "speech_output", "video_output",
        "range_from", "range_to", "sequence_length",
        "source_language", "language", "secondary_source_language", "target_language",
        "device", "transcription_device", "translation_device", "synthesis_device", "diarization_device",
        "synth_model", "voice", "speaker_voice", "speed", "timing", "synthesis_timing", "max_segments",
        "pronunciation_map", "context", "context_file", "language_config", "omit_good", "filter", "update_srt", "overwrite", "resume", "auto_install",
        "skip", "stop_after", "translate", "translate_visual_text", "use_gui", "field",
        "diarize", "multilingual_source", "audio_stream", "device_index",
        "video_translation_interval", "family_builder", "lookahead_seconds", "minimum_frames",
        "parent_position", "similar_frame_parent_position",
    )
    advanced = (
        "backend", "transcription_backend", "translation_backend", "ocr_backend",
        "model_path", "transcription_model_path", "translation_model_path", "synthesis_model_path",
        "diarization_model_path", "diarization_runtime_path", "ocr_model_path",
        "backend_option", "transcription_backend_option", "translation_backend_option",
        "synthesis_backend_option", "ocr_backend_option",
        "config_path", "project_config_path", "config_precedence",
        "verbose", "pause_on_error", "list_backends", "list_backend_options",
    )
    ranks = {name: (0, index) for index, name in enumerate(common)}
    ranks.update({name: (2, index) for index, name in enumerate(advanced)})
    # Stable sorting preserves the parser's order among other specialized fields.
    return sorted(actions(parser), key=lambda action: ranks.get(action.dest, (1, 0)))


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


def display_command(argv, windows=None, *, shell=None):
    """Copyable PowerShell on Windows, POSIX shell elsewhere; never used to execute."""
    use_powershell = windows if windows is not None else os.name == "nt"
    if shell == "cmd":
        def quote(value):
            # Quote every argument so spaces and cmd operators such as & stay
            # inside the argument. Windows argv parsing doubles backslashes
            # before embedded quotes and before the closing quote.
            value = re.sub(r'(\\*)"', lambda match: match[1] * 2 + '\\"', str(value))
            value = re.sub(r'\\+$', lambda match: match[0] * 2, value)
            return '"' + value + '"'
        return " ".join(quote(item) for item in argv)
    if shell is not None:
        use_powershell = shell == "powershell"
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
        if namespace.command == "translate-video-text":
            mirror = getattr(namespace, "mirror_back", False)
            attributes = getattr(namespace, "mirror_attributes", False)
            regions = getattr(namespace, "mirror_added_deleted_regions", False)
            if (attributes or regions) and not mirror:
                raise ValueError("Mirror attributes and mirror added/deleted regions only apply to mirror-back "
                                 "between existing visual JSON files. For normal video processing, clear "
                                 "--mirror-attributes and --mirror-added-deleted-regions. "
                                 "To copy review edits instead, enable --mirror-back and select the existing "
                                 "source/destination visual JSON files as Input and Output.")
            if regions and not attributes:
                raise ValueError("--mirror-added-deleted-regions also requires --mirror-attributes. "
                                 "Enable it when copying review edits, or clear the added/deleted regions option.")
        if namespace.command in {"run", "transcribe", "translate", "synthesize", "prepare-speech", "dictionary"}:
            if getattr(namespace, "input", None) is None:
                raise ValueError("Choose an input file.")
        if namespace.command in {"run", "translate"} and not getattr(namespace, "target_language", None):
            raise ValueError("Choose a target language; it is never inferred.")
        if namespace.command == "assess-translation":
            if not namespace.input or not namespace.source_language or not namespace.target_language:
                raise ValueError("Choose a target JSON and both comparison languages. Source JSON is optional.")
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
        "retry-speedup", "speedup-max", "audio-bitrate", "max-segments", "max-drift", "overlap-threshold", "stop-on-prep-error"}:
        return "synthesize"
    if name in {"translate-visual-text", "hide-text-for-review"}:
        return "translate-video-text"
    if name == "video-output":
        return "mux"
    return "general"


def path_role(command, action):
    """Discover existing inputs only; output names belong to CLI naming helpers."""
    name = flag(action)[2:]
    if name == "output" or name.endswith("-output"):
        return None
    if command == "translate-video-text" and name == "input":
        return "visual-or-media"
    if command == "mirror-config":
        return None
    if command == "assess-translation" and name in {"input", "source-input"}:
        return "assessment-target" if name == "input" else "translation-assessment"
    if name == "merge-existing":
        return "visual"
    if name in {"media"}:
        return "media"
    if name in {"audio", "translated-audio"}:
        return "narration"
    if name == "with-text":
        return "visual-translated"
    if name == "transcript":
        return "transcript"
    if name != "input":
        return None
    if command == "sync-srt-to-json":
        return "subtitle"
    if command == "review-video-text":
        return "visual-review"
    if command in {"group-similar-frames", "harmonize-video-text", "correct-visual-text"}:
        return "visual"
    if command in {"translate", "diarize"}:
        return "transcript"
    if command in {"dictionary", "review-translation"}:
        return "translated"
    if command in {"synthesize", "prepare-speech"}:
        return "speech-text"
    if command == "review-transcript":
        return "any-transcript"
    return "media"
