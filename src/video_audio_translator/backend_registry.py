"""Configuration-driven adapter registration and native parameter mappings."""

import importlib
import inspect
import json
import math
import re
from contextvars import ContextVar
from importlib.resources import files
from pathlib import Path
from typing import Any

from .options import BackendOption, matches_type, validate_option_range
from .thread_settings import ThreadCount


_CONFIG_SOURCES = ContextVar("video_audio_translator_config_sources", default=None)


def set_config_sources(global_path, project_path, precedence):
    return _CONFIG_SOURCES.set((global_path, project_path, tuple(precedence)))


def reset_config_sources(token):
    _CONFIG_SOURCES.reset(token)


def get_config_sources():
    return _CONFIG_SOURCES.get()


def config_precedence():
    sources = _CONFIG_SOURCES.get()
    return sources[2] if sources else ("arguments", "metadata", "project", "global")


def read_config_layers():
    sources = _CONFIG_SOURCES.get()
    if not sources:
        return {"global": read_global_config(), "project": {}}
    global_path, project_path, _ = sources
    project = _read_config_file(project_path) if project_path else {}
    return {"global": read_global_config(global_path), "project": project}


def _merge_config(global_config, project_config):
    merged = dict(global_config)
    for key, value in project_config.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge_config(merged[key], value)
        else:
            merged[key] = value
    return merged


def read_config(path: Path | None = None, *, strict: bool = False) -> dict:
    sources = _CONFIG_SOURCES.get()
    if sources:
        global_path, project_path, precedence = sources
        if path is None or (global_path is not None and Path(path).expanduser().resolve() == Path(global_path).expanduser().resolve()):
            config = read_global_config(global_path, strict=strict)
            if project_path:
                project = _read_config_file(project_path, strict=strict)
                if precedence.index("project") < precedence.index("global"):
                    return _merge_config(config, project)
                return _merge_config(project, config)
            return config
    return _read_config_file(path, strict=strict)


def read_global_config(path: Path | None = None, *, strict: bool = False) -> dict:
    """Read selected global config over packaged config so omitted entries inherit."""
    config = _read_config_file(None, strict=strict)
    if path is not None:
        config = _merge_config(config, _read_config_file(path, strict=strict))
    return config


def resolve_project_config(global_path: Path | None, explicit_path: Path | None = None) -> Path | None:
    """Select an explicit project file or an existing global-config default (cwd relative)."""
    if explicit_path is not None:
        return explicit_path
    settings = read_global_config(global_path).get("config", {})
    if not isinstance(settings, dict):
        raise ValueError("config must be an object.")
    value = settings.get("project_default")
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError("config.project_default must be a nonempty path string or null.")
    path = Path(value).expanduser()
    return path if path.is_file() else None


def _read_config_file(path: Path | None = None, *, strict: bool = False) -> dict:
    text = (path.expanduser().read_text(encoding="utf-8-sig") if path is not None else
            files("video_audio_translator").joinpath("config.json").read_text(encoding="utf-8"))
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate config.json key {key!r}.")
            result[key] = value
        return result

    config = json.loads(text, object_pairs_hook=unique_object) if strict else json.loads(text)
    if not isinstance(config, dict):
        raise ValueError("config.json must contain a JSON object.")
    defaults = config.get("defaults")
    if isinstance(defaults, dict):
        for block in defaults.values():
            if isinstance(block, dict) and "translation-threads" in block:
                block.setdefault("text-correction-translation-threads", block.pop("translation-threads"))
    return config


def backend_definition(task: str, name: str | None = None, config_path: Path | None = None) -> dict:
    config = read_config(config_path)
    entries = config.get("backends", {}).get(task, {})
    if not isinstance(entries, dict) or not entries:
        raise ValueError(f"Configure registered backends under backends.{task} in config.json.")
    if name is None:
        stage = config.get(task, {})
        if task == "synthesize":
            name = stage.get("models", {}).get(stage.get("default_model"), {}).get("backend")
        else:
            name = stage.get("backend")
    entry = entries.get(name)
    if not isinstance(entry, dict):
        raise ValueError(f"Unknown {task} backend {name!r}. Registered backends: {', '.join(sorted(entries))}.")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("Backend names must contain only letters, numbers, underscores or hyphens.")
    adapter = entry.get("adapter")
    if not isinstance(adapter, str) or not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*", adapter):
        raise ValueError(f"Backend {name!r} requires adapter 'installed.module:ClassName'.")
    if entry.get("runtime", "adapter") not in ("ctranslate2", "pytorch", "onnxruntime", "adapter", "none"):
        raise ValueError(f"Invalid runtime for backend {name!r}.")
    mappings = entry.get("parameter_mappings", {})
    if not isinstance(mappings, dict):
        raise ValueError("parameter_mappings must be an object keyed by native operation.")
    for operation, mapping in mappings.items():
        if not isinstance(mapping, dict):
            raise ValueError(f"Parameter mapping for {operation!r} must be an object.")
        for canonical, native in mapping.items():
            native_name = native.get("name") if isinstance(native, dict) else native
            if not isinstance(native_name, str) or not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", native_name):
                raise ValueError(f"Invalid native parameter for {canonical!r}.")
            if isinstance(native, dict) and native.get("transform", "identity") not in ("identity", "reciprocal"):
                raise ValueError("Parameter transforms support only identity and reciprocal.")
    return {**entry, "name": name, "task": task}


def backend_dependencies(definition: dict) -> dict:
    dependencies = definition.get("dependencies", {})
    if not isinstance(dependencies, dict):
        raise ValueError("Backend dependencies must map distribution names to module/requirement objects.")
    result = {}
    for name, entry in dependencies.items():
        if (not isinstance(entry, dict) or not isinstance(entry.get("module"), str)
                or not isinstance(entry.get("requirement"), str)):
            raise ValueError(f"Invalid dependency declaration for {name!r}.")
        result[name] = (entry["module"], entry["requirement"])
    return result


def option_type(name: str):
    types = {"int": int, "float": float, "bool": bool, "str": str, "dict": dict, "any": Any, "thread-count": ThreadCount}
    if name in types:
        return types[name]
    if isinstance(name, str) and name.startswith("list[") and name.endswith("]"):
        return list[option_type(name[5:-1])]
    raise ValueError(f"Unsupported backend option type {name!r}.")


def configured_options(definition: dict, fallback: dict | None = None) -> dict:
    options = definition.get("options", {})
    if not isinstance(options, dict):
        raise ValueError("Backend options must be a JSON object.")
    result = dict(fallback or {})
    for name, entry in options.items():
        if not isinstance(entry, dict) or not name.isidentifier():
            raise ValueError(f"Invalid backend option declaration {name!r}.")
        annotation = option_type(entry.get("type"))
        default = entry.get("default", result[name].default if name in result else None)
        if default is None and name in result and result[name].default is not None:
            default = result[name].default
        if default is not None and not matches_type(default, annotation):
            if name in result:
                default = result[name].default
            else:
                raise ValueError(f"Invalid default for backend option {name!r}.")
        target = entry.get("target")
        if not isinstance(target, str) or not target:
            raise ValueError(f"Backend option {name!r} requires a target operation.")
        bounds = [entry.get("minimum"), entry.get("maximum")]
        if any(bound is not None and (annotation not in (int, float, ThreadCount)
                                      or type(bound) not in (int, float) or not math.isfinite(bound))
               for bound in bounds):
            raise ValueError(f"Option {name!r} bounds require finite numeric values and a numeric type.")
        if all(bound is not None for bound in bounds) and bounds[0] > bounds[1]:
            raise ValueError(f"Option {name!r} minimum must not exceed maximum.")
        spec = BackendOption(target, annotation, default, *bounds)
        if default is not None:
            validate_option_range(name, default, spec)
        result[name] = spec
    return result


def backend_class(task: str, name: str | None = None, config_path: Path | None = None, *,
                  model: dict | None = None) -> type:
    definition = backend_definition(task, name, config_path)
    if model is not None and task != "synthesize":
        definition["model"] = dict(model)
    module, class_name = definition["adapter"].split(":")
    adapter = getattr(importlib.import_module(module), class_name, None)
    if not inspect.isclass(adapter):
        raise ValueError(f"Registered adapter is not a class: {definition['adapter']}")
    methods = {"transcribe": ("configure", "validate", "transcribe"),
               "ocr": ("validate_model", "recognize"),
               "ocr-correction": ("token_count", "correct_batch"),
               "translate": ("validate_model", "token_count", "translate_batch"),
               "synthesize": ("synthesize",)}
    for method in methods[task]:
        if not callable(getattr(adapter, method, None)):
            raise ValueError(f"Adapter {definition['adapter']} must implement {method}().")
    attributes = {"configuration": definition, "name": definition["name"],
                  "dependencies": backend_dependencies(definition),
                  "runtime_distributions": tuple(definition.get("runtime_distributions", ())) }
    if model is not None and task == "synthesize":
        attributes["model_configuration"] = dict(model)
        if "model_file" in model:
            names = [entry["name"] for entry in model.get("files", [])]
            if not isinstance(model["model_file"], str) or model["model_file"] not in names:
                raise ValueError("Synthesis model_file must name a file in its files manifest.")
        if "sample_rate" in model:
            rate = model["sample_rate"]
            if type(rate) is not int or rate <= 0:
                raise ValueError("Synthesis model sample_rate must be a positive integer.")
            attributes["sample_rate"] = rate
    if "options" in definition:
        attributes["options"] = configured_options(definition, getattr(adapter, "options", {}))
    configured = type(f"Configured{class_name}", (adapter,), attributes)
    validator = getattr(configured, "validate_configuration", None)
    if model is not None and validator is not None:
        validator()
    return configured


def mapped_parameters(definition: dict, operation: str, values: dict) -> dict:
    mapping = definition.get("parameter_mappings", {}).get(operation, {})
    result = {}
    for canonical, value in values.items():
        native = mapping.get(canonical, canonical)
        if isinstance(native, dict):
            if native.get("transform") == "reciprocal":
                if type(value) not in (int, float) or not math.isfinite(value) or value == 0:
                    raise ValueError(f"Cannot invert parameter {canonical!r}.")
                value = 1 / value
            native = native["name"]
        if native in result:
            raise ValueError(f"Parameter mapping produces duplicate native argument {native!r}.")
        result[native] = value
    return result


def native_call(definition: dict, operation: str, controls: dict, extras: dict) -> dict:
    """Keep application controls separate from native engine-specific options."""
    mapped = mapped_parameters(definition, operation, controls)
    duplicates = mapped.keys() & extras.keys()
    if duplicates:
        raise ValueError(f"Backend options cannot override application controls: {', '.join(sorted(duplicates))}.")
    return {**mapped, **extras}
