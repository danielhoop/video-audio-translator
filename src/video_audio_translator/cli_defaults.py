"""Apply validated JSON defaults without changing explicit CLI arguments."""

import argparse
import json
import math
import re
from pathlib import Path

from .backend_registry import read_config, read_global_config


TEXT_THREADS = "text-correction-translation-threads"


RUN_DEFAULT_SOURCES = {
    **{key: ('translate-video-text', key) for key in (
        'ocr-scan-workers', 'ocr-threads', 'ocr-auto-reject', 'ocr-auto-correct', 'ocr-correction-backend',
        'ocr-correction-backend-option')},
    **{key: ("transcribe", key) for key in (
        "input", "source-language", "compute-type", "audio-stream", "vad", "initial-prompt",
        "diarize", "diarization-model-path", "diarization-runtime-path", "diarization-device",
        "multilingual-source", "language-confidence-threshold", "resume", "overwrite", "verbose",
        "auto-install", "pause-on-error", "give-transcription-details")},
    **{key: ("synthesize", key) for key in (
        "synth-model", "voice", "speaker-voice", "speed", "auto-speedup", "retry-speedup", "speedup-max", "audio-bitrate",
        "max-segments", "max-drift", "overlap-threshold", "pronunciation-map", "stop-on-prep-error")},
    "target-language": ("translate", "target-language"), "output": ("translate", "output"),
    "batch-size": ("translate", "batch-size"),
    TEXT_THREADS: ("translate", TEXT_THREADS),
    "transcription-output": ("transcribe", "output"), "speech-output": ("synthesize", "output"),
    "video-output": ("mux", "output"),
    "white-noise": ("mux", "white-noise"),
    "render-threads": ("translate-video-text", "render-threads"),
    "hide-text-for-review": ("translate-video-text", "hide-text-for-review"),
    "translate-rejected": ("translate-video-text", "translate-rejected"),
    "render-text-motion": ("translate-video-text", "render-text-motion"),
    "text-motion-distance-percent": ("translate-video-text", "text-motion-distance-percent"),
    "text-motion-max-position-percent": ("translate-video-text", "text-motion-max-position-percent"),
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
    if key == "shutdown-on-success":
        from .shutdown import shutdown_delay
        if raw is None or raw is False:
            return None
        if raw is True:
            return 300
        if type(raw) in (int, str):
            return shutdown_delay(raw)
        raise ValueError("Expected true, false, or a nonnegative number of seconds.")
    if key == "white-noise":
        from .white_noise import noise_volume
        return noise_volume(raw)
    if key == 'pronunciation-map' and command in ('synthesize', 'run') and raw is False:
        return Path('false')
    if key in ("ocr-auto-merge-horizontal-overlap", "ocr-auto-merge-vertical-overlap"):
        from .visual_review_settings import overlap_argument
        return overlap_argument(raw)
    if key in ('ocr-phrase-merge-horizontal-distance', 'ocr-phrase-merge-vertical-tolerance'):
        from .visual_phrase_merge import distance_argument
        if type(raw) not in (int, float, str):
            raise ValueError('Expected a distance in pixels or percent.')
        return distance_argument(raw)
    if key == "render-threads" and raw is None:
        from .render_threads import default_render_threads
        return default_render_threads()
    if key in (TEXT_THREADS, "ocr-threads", "ocr-scan-workers", "ocr-merge-workers", "render-threads"):
        from .thread_settings import thread_setting
        if type(raw) is float and raw.is_integer():
            raw = int(raw)
        return thread_setting(raw)
    if key in ("text-motion-distance-percent", "text-motion-max-position-percent"):
        from .visual_motion import distance_percent
        if type(raw) not in (int, float, str):
            raise ValueError("Expected a percentage in [0, 100].")
        return distance_percent(raw)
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
    if key in ('ocr-auto-reject', 'ocr-auto-correct') and (raw is None or raw == ''):
        return True
    if action.nargs == "?" and isinstance(action.const, bool):
        if raw is not None and type(raw) is not bool:
            raise ValueError("Expected a boolean or null.")
        # Null preserves the ask mode of auto-install and overwrite.
        if raw is None and action.default is not None:
            raise ValueError("Expected a boolean.")
        return raw
    if key == "ocr-include" and (raw is False or raw is None):
        return None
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
    if key in ("speed", "speedup-max") and not 0.5 <= value <= 2:
        raise ValueError("Speed must be in [0.5, 2].")
    if key in ("audio-stream", "device-index", "max-drift", "ocr-min-length", "context-units") and value < 0:
        raise ValueError("Expected a nonnegative number.")
    if key in ("max-segments", "batch-size", "video-translation-interval",
               "lookahead-seconds", "minimum-frames", "parent-position", "similar-frame-parent-position",
               "max-batch-characters", "timeout") and value <= 0:
        raise ValueError("Expected a positive integer.")
    if key in ("position-threshold", "count-threshold", "family-text-threshold", "text-position-percent", "text-difference-percent") and not 0 <= value <= 100:
        raise ValueError("Expected a percentage in [0, 100].")
    if key in ("text-harmonization-lookahead-frames", "text-harmonization-lookahead-seconds",
               "text-gap-fill-lookahead-frames", "text-gap-fill-lookahead-seconds") and value <= 0:
        raise ValueError("Lookahead must be positive.")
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


DEFAULT_PRECEDENCE = "arguments-metadata-project-global"
PRECEDENCE_SOURCES = ("arguments", "metadata", "project", "global")


def parse_config_precedence(value: str) -> tuple[str, ...]:
    if not isinstance(value, str):
        raise ValueError("--config-precedence must list arguments, metadata, project and global exactly once.")
    parts = [part.strip().lower() for part in re.split(r"[-,]", value)]
    if len(parts) != 4 or set(parts) != set(PRECEDENCE_SOURCES) or len(set(parts)) != 4:
        raise ValueError("--config-precedence must contain arguments, metadata, project and global exactly once, separated by '-' or ','.")
    return tuple(parts)


def _invocation_value(invocation: list[str] | None, option: str) -> str | None:
    if not invocation:
        return None
    for index, token in enumerate(invocation):
        if token == option and index + 1 < len(invocation):
            return invocation[index + 1]
        if token.startswith(option + "="):
            return token.split("=", 1)[1]
    return None


def _metadata_defaults(invocation: list[str] | None) -> dict:
    """Return only command defaults explicitly owned by input JSON metadata."""
    if not invocation:
        return {}
    command = next((token for token in invocation if token in command_parsers(build_parser_without_defaults())), None)
    if command is None or command in ("mirror-config", "validate-config", "check-gpu", "list-audio-tracks"):
        return {}
    input_path = None
    for index, token in enumerate(invocation):
        if token == "--input" and index + 1 < len(invocation):
            input_path = Path(invocation[index + 1])
            break
        if token.startswith("--input="):
            input_path = Path(token.split("=", 1)[1])
            break
    if input_path is None:
        return {}
    input_path = input_path.expanduser().resolve()
    try:
        if not input_path.name.lower().endswith((".json", ".json.gz")) or not input_path.is_file():
            return {}
        if input_path.name.lower().endswith(".json.gz"):
            from .video_translation import load_json
            document = load_json(input_path)
        else:
            document = json.loads(input_path.read_text(encoding="utf-8-sig"))
        if not isinstance(document, dict):
            return {}
        processing = document.get("processing", {})
        if not isinstance(processing, dict):
            return {}
        defaults = processing.get("command_defaults", {})
        if not isinstance(defaults, dict):
            return {}
        resolved = {name: dict(values) for name, values in defaults.items()
                    if isinstance(name, str) and isinstance(values, dict)}
        if document.get("kind") == "visual-text" and command == "translate-video-text":
            from .config_mirror import _areas
            visual_values = _areas(document).get("defaults", {}).get(command, {})
            resolved[command] = {**visual_values, **resolved.get(command, {})}
        return resolved
    except (OSError, UnicodeError, ValueError, TypeError):
        return {}


def build_parser_without_defaults():
    from .cli import build_parser
    return build_parser(use_config_defaults=False)


def apply_config_defaults(parser, config_path: Path | None, invocation: list[str] | None = None) -> None:
    config = read_config(config_path)
    global_config = read_global_config(config_path)
    defaults = global_config.get("defaults", {}) if isinstance(global_config.get("defaults", {}), dict) else {}
    project_raw = _invocation_value(invocation, "--project-config")
    project = {}
    if project_raw:
        try:
            project_data = json.loads(Path(project_raw).expanduser().read_text(encoding="utf-8-sig"))
            project = project_data.get("defaults", {}) if isinstance(project_data, dict) else {}
            if not isinstance(project, dict):
                project = {}
        except (OSError, UnicodeError, ValueError):
            project = {}
    metadata = _metadata_defaults(invocation)
    precedence = parse_config_precedence(_invocation_value(invocation, "--config-precedence") or DEFAULT_PRECEDENCE)
    children = command_parsers(parser)
    # Apply stage defaults first; run then inherits the validated results.
    for command in ["translate", *(key for key in children if key not in ("translate", "run")), "run"]:
        child = children[command]
        sources = {
            "metadata": metadata.get(command, {}) if isinstance(metadata.get(command, {}), dict) else {},
            "project": project.get(command, {}) if isinstance(project.get(command, {}), dict) else {},
            "global": defaults.get(command, {}) if isinstance(defaults.get(command, {}), dict) else {},
        }
        hard_defaults = {action.dest: action.default for action in child._actions}
        for action in child._actions:
            if not action.option_strings or action.dest in ("help", "config_path", "project_config_path", "config_precedence"):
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
            elif key == TEXT_THREADS and command != "translate":
                action.default = children["translate"].get_default("translation_threads")
            value = None
            found = False
            for source in precedence:
                if source == "arguments":
                    continue
                values = sources[source]
                if key == TEXT_THREADS and key not in values and "translation-threads" in values:
                    values = {**values, key: values["translation-threads"]}
                if key == "ocr-auto-merge" and "auto-merge" in values:
                    values = {"ocr-auto-merge": values["auto-merge"], **values}
                if key not in values:
                    continue
                try:
                    value = default_value(action, values[key], key, command, config)
                    found = True
                    break
                except (ValueError, TypeError, OverflowError, argparse.ArgumentTypeError):
                    continue  # Missing/invalid value falls through to the next source.
            if not found:
                continue
            action.default = value
            action.config_override = value is not None
            if action.required and value is not None:
                action.required = False
        actions = {action.dest: action for action in child._actions}
        if "white_noise" in actions:
            actions["white_noise"].const = actions["white_noise"].default
        if "auto_speedup" in actions:
            timing = actions.get("timing") or actions.get("synthesis_timing")
            if actions["auto_speedup"].default and timing.default != "aligned":
                actions["auto_speedup"].default = hard_defaults["auto_speedup"]
            if actions["retry_speedup"].default and not actions["auto_speedup"].default:
                actions["retry_speedup"].default = hard_defaults["retry_speedup"]
