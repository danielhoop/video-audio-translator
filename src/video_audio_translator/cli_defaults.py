"""Apply validated JSON defaults without changing explicit CLI arguments."""

import argparse
import math
import re
from pathlib import Path

from .backend_registry import read_config


RUN_DEFAULT_SOURCES = {
    **{key: ("transcribe", key) for key in (
        "input", "source-language", "compute-type", "audio-stream", "vad", "initial-prompt",
        "diarize", "diarization-model-path", "diarization-runtime-path", "diarization-device",
        "multilingual-source", "language-confidence-threshold", "resume", "overwrite", "verbose",
        "auto-install", "pause-on-error", "give-transcription-details")},
    **{key: ("synthesize", key) for key in (
        "synth-model", "voice", "speaker-voice", "speed", "auto-speedup", "retry-speedup", "audio-bitrate",
        "max-segments", "max-drift", "overlap-threshold", "pronunciation-map")},
    "target-language": ("translate", "target-language"), "output": ("translate", "output"),
    "batch-size": ("translate", "batch-size"),
    "transcription-output": ("transcribe", "output"), "speech-output": ("synthesize", "output"),
    "video-output": ("mux", "output"),
    "hide-text-for-review": ("translate-video-text", "hide-text-for-review"),
    "transcription-model-path": ("transcribe", "model-path"),
    "translation-model-path": ("translate", "model-path"), "synthesis-model-path": ("synthesize", "model-path"),
    "transcription-backend": ("transcribe", "backend"), "translation-backend": ("translate", "backend"),
    "translation-device": ("translate", "device"), "synthesis-device": ("synthesize", "device"),
    "transcription-device": ("transcribe", "device"),
    "synthesis-timing": ("synthesize", "timing"),
    "transcription-backend-option": ("transcribe", "backend-option"),
    "translation-backend-option": ("translate", "backend-option"),
    "synthesis-backend-option": ("synthesize", "backend-option"),
}


def command_parsers(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices
    return {}


def default_value(action, raw, key: str, command: str, config: dict):
    if key in ("from", "to", "sequence-length", "video-translation-interval"):
        from .time_range import time_argument

        if raw is None and key in ("to", "sequence-length"):
            return None
        if type(raw) is bool or raw is None:
            raise ValueError("Expected seconds or HH:MM:SS.")
        value = time_argument(raw)
        if key in ("sequence-length", "video-translation-interval") and value <= 0:
            raise ValueError("Duration must be positive.")
        return value
    if isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction, argparse.BooleanOptionalAction)):
        if type(raw) is not bool:
            raise ValueError("Expected a boolean.")
        return raw
    if isinstance(action, argparse._AppendAction):
        if not isinstance(raw, list) or any(not isinstance(item, str) for item in raw):
            raise ValueError("Expected a list of strings.")
        if action.choices and any(item not in action.choices for item in raw):
            raise ValueError("Invalid choice in list.")
        if key.endswith("backend-option") and any("=" not in item for item in raw):
            raise ValueError("Backend options require KEY=VALUE.")
        if key == "speaker-voice":
            speakers = []
            for item in raw:
                if not re.fullmatch(r"\s*\d+\s*=\s*[a-zA-Z0-9_]+\s*", item):
                    raise ValueError("Speaker overrides require NUMBER=VOICE.")
                speakers.append(int(item.split("=", 1)[0]))
            if len(speakers) != len(set(speakers)):
                raise ValueError("Duplicate speaker override.")
        return list(raw)
    if action.nargs == "?" and isinstance(action.const, bool):
        if raw is not None and type(raw) is not bool:
            raise ValueError("Expected a boolean or null.")
        # Null preserves the ask mode of auto-install and overwrite.
        if raw is None and action.default is not None:
            raise ValueError("Expected a boolean.")
        return raw
    if raw is None:
        if action.default is not None:
            raise ValueError("A configured null cannot replace a non-null default.")
        return None
    if action.type is Path:
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("Expected a nonempty path string.")
        value = Path(raw)
    elif action.type in (int, float):
        if type(raw) is bool or not isinstance(raw, (str, int, float)):
            raise ValueError("Expected a number.")
        if action.type is int and ((isinstance(raw, float) and not raw.is_integer())
                                   or (isinstance(raw, str) and not re.fullmatch(r"[+-]?\d+", raw))):
            raise ValueError("Expected an integer.")
        value = action.type(raw)
        if not math.isfinite(value):
            raise ValueError("Expected a finite number.")
    else:
        if not isinstance(raw, str) and not (key == "audio-bitrate" and type(raw) is int):
            raise ValueError("Expected a string.")
        value = action.type(str(raw)) if action.type else raw
    if action.choices and value not in action.choices:
        raise ValueError("Invalid choice.")
    if key in ("device", "transcription-device", "translation-device", "synthesis-device", "diarization-device") and value not in ("cpu", "cuda"):
        raise ValueError("Invalid device.")
    if key in ("source-language", "secondary-source-language", "target-language", "language"):
        if not (value == "auto" and key == "source-language") and not re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*", value):
            raise ValueError("Invalid language code.")
    if key in ("overlap-threshold", "language-confidence-threshold", "ocr-review-confidence") and not 0 <= value <= 1:
        raise ValueError("Expected a fraction in [0, 1].")
    if key == "speed" and not 0.5 <= value <= 2:
        raise ValueError("Speed must be in [0.5, 2].")
    if key in ("audio-stream", "device-index", "max-drift", "ocr-min-length") and value < 0:
        raise ValueError("Expected a nonnegative number.")
    if key in ("max-segments", "batch-size", "video-translation-interval", "ocr-threads",
               "lookahead-seconds", "minimum-frames", "parent-position", "similar-frame-parent-position") and value <= 0:
        raise ValueError("Expected a positive integer.")
    if key in ("position-threshold", "count-threshold") and not 0 <= value <= 100:
        raise ValueError("Expected a percentage in [0, 100].")
    backend_tasks = {"backend": command, "ocr-backend": "ocr", "transcription-backend": "transcribe", "translation-backend": "translate"}
    if key in backend_tasks and value not in config.get("backends", {}).get(backend_tasks[key], {}):
        raise ValueError("Unregistered backend.")
    if key == "synth-model" and value not in config.get("synthesize", {}).get("models", {}):
        raise ValueError("Unknown synthesis model.")
    if key == "compute-type" and value not in ("auto", "int8", "int8_float16", "int8_float32", "int8_bfloat16",
                                               "int16", "float16", "float32", "bfloat16"):
        raise ValueError("Unknown compute type.")
    if key == "voice" and not re.fullmatch(r"[a-zA-Z0-9_]+(?:\s*,\s*[a-zA-Z0-9_]+)*", value):
        raise ValueError("Invalid voice name/pool.")
    return value


def apply_config_defaults(parser, config_path: Path | None, invocation: list[str] | None = None) -> None:
    config = read_config(config_path)
    defaults = config.get("defaults", {})
    if not isinstance(defaults, dict):
        return
    children = command_parsers(parser)
    # Apply stage defaults first; run then inherits the validated results.
    for command in [key for key in children if key != "run"] + (["run"] if "run" in children else []):
        child = children[command]
        values = defaults.get(command, {})
        if not isinstance(values, dict):
            values = {}
        hard_defaults = {action.dest: action.default for action in child._actions}
        for action in child._actions:
            if not action.option_strings or action.dest in ("help", "config_path"):
                continue
            key = action.option_strings[0].lstrip("-")
            if isinstance(action, argparse._AppendAction) and any(
                    token.split("=", 1)[0] in action.option_strings for token in (invocation or [])):
                continue  # Explicit repeated flags replace the configured list.
            if command == "run" and key in RUN_DEFAULT_SOURCES:
                owner, owner_key = RUN_DEFAULT_SOURCES[key]
                owner_action = next(item for item in children[owner]._actions
                                    if item.option_strings and item.option_strings[0] == "--" + owner_key)
                action.default = owner_action.default
                if action.required and action.default is not None:
                    action.required = False
            if key not in values:
                continue
            try:
                value = default_value(action, values[key], key, command, config)
            except (ValueError, TypeError, OverflowError, argparse.ArgumentTypeError):
                continue  # Keep exactly the original hard-coded default.
            action.default = value
            action.config_override = value is not None
            if action.required and value is not None:
                action.required = False
        actions = {action.dest: action for action in child._actions}
        if "auto_speedup" in actions:
            timing = actions.get("timing") or actions.get("synthesis_timing")
            if actions["auto_speedup"].default and timing.default != "aligned":
                actions["auto_speedup"].default = hard_defaults["auto_speedup"]
            if actions["retry_speedup"].default and not actions["auto_speedup"].default:
                actions["retry_speedup"].default = hard_defaults["retry_speedup"]
