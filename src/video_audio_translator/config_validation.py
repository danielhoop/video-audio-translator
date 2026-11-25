"""Validate configuration contracts without inference, downloads or optional engines."""

import argparse
import math
import re
from pathlib import Path

from .backend_registry import backend_class, backend_definition, read_config
from .language_support import check_transcription_language, language_list, translation_pairs
from .models import model_config, normalize_language
from .synthesis import synthesis_options, validate_synthesis_config
from .options import matches_type


def validate_defaults(config: dict) -> None:
    from .cli import build_parser
    from .cli_defaults import RUN_DEFAULT_SOURCES, TEXT_THREADS, command_parsers, default_value

    defaults = config.get("defaults", {})
    if not isinstance(defaults, dict):
        raise ValueError("defaults must be an object keyed by command.")
    children = command_parsers(build_parser(use_config_defaults=False))
    for command, values in defaults.items():
        if command not in children or not isinstance(values, dict):
            raise ValueError(f"defaults.{command} must name a known command and contain an object.")
        actions = {action.option_strings[0].lstrip("-"): action for action in children[command]._actions
                   if action.option_strings and action.dest != "help"}
        for key, raw in values.items():
            if key == "translation-threads":
                key = TEXT_THREADS
            if key not in actions:
                raise ValueError(f"Unknown CLI default defaults.{command}.{key}.")
            if key == "global-config":
                if raw is not None:
                    raise ValueError(f"defaults.{command}.global-config cannot recursively select configuration.")
                continue
            if command == "run" and key in RUN_DEFAULT_SOURCES and RUN_DEFAULT_SOURCES[key][1] == key:
                raise ValueError(f"defaults.run.{key} belongs in defaults.{RUN_DEFAULT_SOURCES[key][0]}.")
            if command == "run" and raw is None:
                continue  # Null namespaced overrides inherit their stage's defaults.
            try:
                default_value(actions[key], raw, key, command, config)
            except (ValueError, TypeError, OverflowError, argparse.ArgumentTypeError) as error:
                raise ValueError(f"defaults.{command}.{key}: {error}") from error

    def effective(command, key):
        raw = defaults.get(command, {}).get(key)
        if raw is not None:
            return raw
        if command == "run" and key in RUN_DEFAULT_SOURCES:
            owner, owner_key = RUN_DEFAULT_SOURCES[key]
            return effective(owner, owner_key)
        return next(action.default for action in children[command]._actions
                    if action.option_strings and action.option_strings[0] == "--" + key)

    for command, timing in (("synthesize", "timing"), ("run", "synthesis-timing")):
        if (effective(command, "auto-speedup") and
                float(effective(command, "speedup-max")) < float(effective(command, "speed"))):
            raise ValueError(f"defaults.{command}.speedup-max must be at least speed when auto-speedup is enabled.")
        if effective(command, "retry-speedup") and not effective(command, "auto-speedup"):
            raise ValueError(f"defaults.{command}.retry-speedup requires auto-speedup.")
        if effective(command, "auto-speedup") and effective(command, timing) != "aligned":
            raise ValueError(f"defaults.{command}.auto-speedup requires aligned timing.")
    secondary = effective("translate-video-text","secondary-source-language")
    from .time_range import requested_range, time_argument

    for command in ("run", "transcribe", "translate", "synthesize", "mux", "translate-video-text"):
        values = [effective(command, key) for key in ("from", "to", "sequence-length")]
        values = [time_argument(value) if value is not None else None for value in values]
        try:
            requested_range(argparse.Namespace(range_from=values[0], range_to=values[1], sequence_length=values[2]))
        except ValueError as error:
            raise ValueError(f"defaults.{command}: {error}") from error
    if secondary is not None and normalize_language(secondary) == normalize_language(effective("translate-video-text","source-language")):
        raise ValueError("defaults.translate-video-text.secondary-source-language must differ from source-language.")
    from .pronunciation import load_pronunciation_map, pronunciation_map_disabled

    for command in ("synthesize", "prepare-speech"):
        path = effective(command, "pronunciation-map")
        if path is not None and not (command == 'synthesize' and pronunciation_map_disabled(path)):
            load_pronunciation_map(Path(path))


def validate_routing(config: dict) -> None:
    stage = config.get("synthesize", {})
    models = stage.get("models", {})
    default = stage.get("default_model")
    if not isinstance(default, str) or default not in models:
        raise ValueError("synthesize.default_model must reference a configured synthesis model.")
    routing = stage.get("default_models_by_language", {})
    if not isinstance(routing, dict):
        raise ValueError("synthesize.default_models_by_language must be an object.")
    for language, name in routing.items():
        if normalize_language(language) != language:
            raise ValueError(f"Synthesis routing language {language!r} must be normalized lowercase.")
        if not isinstance(name, str) or name not in models:
            raise ValueError(f"Synthesis routing for {language!r} references unknown model {name!r}.")
        if language not in models[name].get("languages", {}):
            raise ValueError(f"Synthesis routing model {name!r} does not support language {language!r}.")


def validate_backend(task: str, name: str, config_path: Path | None) -> int:
    definition = backend_definition(task, name, config_path)
    runtime_versions = definition.get("runtime_distributions", [])
    if (not isinstance(runtime_versions, list) or any(not isinstance(value, str) or not value.strip()
                                                    for value in runtime_versions)
            or len(runtime_versions) != len(set(runtime_versions))):
        raise ValueError("runtime_distributions must be an array of unique nonempty distribution names.")
    distribution = definition.get("version_distribution")
    if distribution is not None and (not isinstance(distribution, str) or not distribution.strip()):
        raise ValueError("version_distribution must be a nonempty distribution name.")
    adapter = backend_class(task, name, config_path)
    for key, entry in definition.get("options", {}).items():
        if "default" in entry and entry["default"] is not None and not matches_type(entry["default"], adapter.options[key].annotation):
            raise ValueError(f"Invalid configured default for backend option {key!r}.")
        mapping = definition.get("parameter_mappings", {}).get(entry["target"], {})
        reserved = {native["name"] if isinstance(native, dict) else native for native in mapping.values()}
        if key in reserved:
            raise ValueError(f"Backend option {key!r} overrides a mapped application control.")
    for module, requirement in adapter.dependencies.values():
        if not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", module):
            raise ValueError(f"Invalid dependency module {module!r}.")
        from packaging.requirements import Requirement

        Requirement(requirement)
    for operation, mapping in definition.get("parameter_mappings", {}).items():
        if not isinstance(operation, str) or not operation.isidentifier():
            raise ValueError("Native operation names must be identifiers.")
        names = []
        for canonical, native in mapping.items():
            if not canonical.isidentifier():
                raise ValueError(f"Invalid canonical parameter {canonical!r}.")
            names.append(native["name"] if isinstance(native, dict) else native)
        if len(names) != len(set(names)):
            raise ValueError(f"Duplicate native parameter mapping in {operation!r}.")
    if task == "transcribe":
        model = model_config(task, config_path, backend=name)
        check_transcription_language(model, "auto")
        return 0
    if task == "translate":
        pairs = translation_pairs(definition.get("model", {}))
        for source, target in sorted(pairs):
            model_config(task, config_path, source, target, backend=name)
        return len(pairs)
    if task == "ocr":
        model = model_config(task, config_path, backend=name)
        language_list(model.get("languages"), "OCR model languages")
        names = [entry["name"] for entry in model["files"]]
        for key in ("detection_file", "recognition_file", "classification_file"):
            if model.get(key) not in names:
                raise ValueError(f"OCR {key} must reference its files manifest.")
        if not isinstance(model.get("parameters"), dict):
            raise ValueError("OCR model parameters must be an object.")
    return 0


def validate_synthesis_models(config: dict, config_path: Path | None) -> None:
    validate_synthesis_config(config)
    for name in config["synthesize"]["models"]:
        model = model_config("synthesize", config_path, synth_model=name)
        adapter = backend_class("synthesize", model["backend"], config_path, model=model)
        synthesis_options(adapter, [])
        for language in model["languages"]:
            if normalize_language(language) != language:
                raise ValueError(f"Model {name!r} language codes must be normalized lowercase.")
        if "speaker_ids" in model:
            ids = model["speaker_ids"]
            if (not isinstance(ids, dict) or set(ids) != set(model["voice_ids"])
                    or any(type(value) is not int or value < 0 for value in ids.values())
                    or len(ids) != len(set(ids.values()))):
                raise ValueError(f"Model {name!r} speaker_ids must map every voice to a unique nonnegative integer.")
        limit = model.get("max_text_characters")
        if limit is not None and (type(limit) is not int or limit <= 0):
            raise ValueError(f"Model {name!r} max_text_characters must be a positive integer.")


def validate_diarization(config: dict, config_path: Path | None) -> None:
    model = model_config("diarize", config_path)
    if model.get("backend") != "nemo-speech-cpp":
        raise ValueError("diarize.backend must reference the implemented nemo-speech-cpp adapter.")
    if model.get("language_independent") is not True:
        language_list(model.get("languages"), "Diarization model languages")
    if sum(entry["name"].lower().endswith(".gguf") for entry in model["files"]) != 1:
        raise ValueError("Diarization must declare exactly one GGUF model file.")
    if model.get("runtime_version", "0.2.0") != "0.2.0":
        raise ValueError("Automatic diarization runtime setup supports runtime_version 0.2.0.")
    directory = model.get("runtime_directory", "models/runtimes")
    if not isinstance(directory, str) or not directory.strip():
        raise ValueError("diarize.runtime_directory must be a nonempty path.")


def validate_review(config: dict) -> None:
    from .config_mirror import validate_review_defaults
    validate_review_defaults(config.get("visual-review", {}))
    from .transcript_review import DEFAULTS, valid_review_setting

    settings = config.get("transcript-review", {})
    if not isinstance(settings, dict):
        raise ValueError("transcript-review must be an object.")
    for name, value in settings.items():
        if name not in DEFAULTS or not valid_review_setting(name, value):
            raise ValueError(f"Invalid transcript-review setting {name!r}: {value!r}.")


def run_config_validation(config_path: Path | None = None) -> int:
    config = read_config(config_path, strict=True)
    errors = []

    def check(label, function, *arguments):
        try:
            return function(*arguments)
        except (ValueError, TypeError, KeyError, AttributeError, ImportError, OverflowError) as error:
            errors.append(f"{label}: {error}")

    def finite_values(value, location="config"):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{location} must not contain NaN or infinity.")
        if isinstance(value, dict):
            for key, item in value.items():
                finite_values(item, f"{location}.{key}")
        elif isinstance(value, list):
            for index, item in enumerate(value):
                finite_values(item, f"{location}[{index}]")

    check("JSON values", finite_values, config)
    def validate_project_default():
        from .backend_registry import resolve_project_config
        resolve_project_config(config_path)
    check("config.project_default", validate_project_default)
    from .translation_cleanup import TranslationCleanup
    check('translation-cleanup', TranslationCleanup, config.get('translation-cleanup', {}))
    registry = config.get("backends", {})
    if not isinstance(registry, dict):
        errors.append("backends must be an object.")
        registry = {}
    unknown = set(registry) - {"transcribe", "translate", "synthesize", "ocr", "ocr-correction"}
    if unknown:
        errors.append(f"Unknown backend stage(s): {', '.join(sorted(unknown))}.")
    count, pairs = 0, 0
    for task in ("transcribe", "translate", "synthesize", "ocr", "ocr-correction"):
        if task in ('ocr', 'ocr-correction') and task not in registry:
            continue  # Existing user configurations remain usable without visual translation.
        entries = registry.get(task)
        if not isinstance(entries, dict) or not entries:
            errors.append(f"backends.{task} must be a nonempty object.")
            continue
        if task != "synthesize":
            check(f"{task}.backend", backend_definition, task, None, config_path)
        for name in entries:
            value = check(f"backends.{task}.{name}", validate_backend, task, name, config_path)
            pairs += value or 0
            count += 1
    check("synthesis models", validate_synthesis_models, config, config_path)
    check("synthesis defaults", validate_routing, config)
    check("diarize", validate_diarization, config, config_path)
    check("defaults", validate_defaults, config)
    from .visual_ocr_quality import rejection_settings, correction_settings
    check('ocr-auto-reject', rejection_settings, config)
    check('ocr-correction', correction_settings, config)
    from .translation_assessment import validate_config as validate_assessment
    check("translation-assessment", validate_assessment, config)
    from .config_mirror import validate_transliteration_maps
    check("transliteration_maps", validate_transliteration_maps, config.get("transliteration_maps", []))
    from .number_harmonization import validate_settings as validate_number_settings
    check("number-harmonization", validate_number_settings, config.get("number-harmonization", {}))
    from .speech_review_preview import validate_review_settings as validate_speech_review
    check("speech-review", validate_speech_review, config.get("speech-review", {}))
    check("transcript-review", validate_review, config)
    from .visual_harmonization import validate_settings as validate_harmonization
    check("text-harmonization", validate_harmonization, config.get("text-harmonization", {}))
    from .visual_text import settings_from_config
    check("video-translation", settings_from_config, config)
    from .fonts import font_registry
    check("models.fonts", font_registry, config)
    from .visual_dictionary import dictionary_settings
    check("dictionary-review", dictionary_settings, config)
    if errors:
        raise ValueError("Configuration is invalid:\n" + "\n".join(f"  - {error}" for error in errors))
    print(f"Configuration is valid ({count} backends, {pairs} translation pairs, "
          f"{len(config['synthesize']['models'])} synthesis models checked).")
    return 0
