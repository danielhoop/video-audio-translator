"""Configured model downloads using Python's standard library."""

from .interaction import read_input

import os
import re
import sys
import tempfile
import time
from .progress import format_progress
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from .backend_registry import backend_definition, read_config


def normalize_language(value: str) -> str:
    value = value.lower().replace("_", "-")
    if not re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*", value):
        raise ValueError(f"Invalid language code {value!r}; use codes such as de, en, or fr.")
    return value


def model_config(task: str, config_path: Path | None = None,
                 source_language: str = "de", target_language: str | None = None,
                 synth_model: str | None = None, backend: str | None = None) -> dict:
    config = read_config(config_path)
    model = config.get(task) if isinstance(config, dict) else None
    if not isinstance(model, dict):
        raise ValueError(f"Model configuration is missing task {task!r}.")
    if task == "synthesize":
        routing = model.get("default_models_by_language", {})
        if not isinstance(routing, dict):
            raise ValueError("synthesize.default_models_by_language must be an object.")
        language = normalize_language(target_language) if target_language else None
        name = synth_model or routing.get(language) or model.get("default_model")
        available = model.get("models", {})
        if name not in available:
            raise ValueError(f"Unknown synthesis model {name!r}. Configured models: {', '.join(available)}.")
        model = dict(available[name], name=name)
    model = dict(model)
    if task in ("transcribe", "translate", "ocr"):
        definition = backend_definition(task, backend, config_path)
        if definition["name"] != model.get("backend") and not isinstance(definition.get("model"), dict):
            raise ValueError(f"Backend {definition['name']!r} needs its own model settings in "
                             f"backends.{task}.{definition['name']}.model.")
        model.update(definition.get("model", {}))
        model["backend"] = definition["name"]
    if task == "translate":
        if not target_language:
            raise ValueError("Translation requires an explicit target language (--target-language).")
        source = normalize_language(source_language)
        target = normalize_language(target_language)
        if source == target:
            raise ValueError("Source and target languages are identical; no translation is needed.")
        from .language_support import check_translation_language

        check_translation_language(model, source, target)
        if "repository_template" in model:
            model["repository"] = model["repository_template"].format(source=source, target=target)
        if "directory_template" in model:
            model["directory"] = model["directory_template"].format(source=source, target=target)
        pairs = model.get("language_pairs", {})
        if not isinstance(pairs, dict) or not isinstance(pairs.get(f"{source}-{target}", {}), dict):
            raise ValueError("language_pairs must map source-target pairs to model settings.")
        model.update(pairs.get(f"{source}-{target}", {}))
        model["source_language"], model["target_language"] = source, target
        if not isinstance(model.get("target_prefix", ""), str):
            raise ValueError("target_prefix must be a string.")
    if not isinstance(model.get("directory"), str) or not model["directory"].strip():
        raise ValueError(f"Model configuration requires a nonempty directory for {task}.")
    entries = model.get("files")
    if not isinstance(entries, list) or (not entries and not (task == "translate" and model.get("external") is True)):
        raise ValueError("Model files must be a nonempty list of objects with name and url.")
    resolved = []
    names = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Each model file must be an object with name and url.")
        name = entry.get("name")
        if not isinstance(name, str) or not name or "\\" in name:
            raise ValueError("Invalid filename in model configuration.")
        path = PurePosixPath(name)
        if path.is_absolute() or any(part in (".", "..") for part in name.split("/")) or ":" in name:
            raise ValueError(f"Model filenames must be relative paths without traversal: {name!r}")
        if name.casefold() in names:
            raise ValueError(f"Duplicate model filename: {name!r}")
        names.add(name.casefold())
        url = entry.get("url")
        if not isinstance(url, str) or not url.strip():
            raise ValueError(f"Model file {name!r} requires a download URL.")
        try:
            url = url.format(**{key: quote(str(model[field]), safe="/" if key == "repository" else "")
                                for key, field in (("repository", "repository"), ("revision", "revision"),
                                                   ("source", "source_language"), ("target", "target_language"))
                                if isinstance(model.get(field), str) and model[field]})
        except (KeyError, ValueError, IndexError, AttributeError) as error:
            raise ValueError(f"Invalid URL template for model file {name!r}: {error}") from error
        if urlsplit(url).scheme != "https" or not urlsplit(url).netloc:
            raise ValueError(f"Model file {name!r} requires an absolute HTTPS URL.")
        resolved.append(dict(entry, name=name, url=url))
    model["files"] = resolved
    return model


def model_filenames(model: dict) -> list[str]:
    return [entry["name"] for entry in model["files"]]


def model_url(model: dict, filename: str) -> str:
    for entry in model["files"]:
        if entry["name"] == filename:
            return entry["url"]
    raise ValueError(f"Requested download file is not in the model configuration: {filename!r}")


def ensure_model(args) -> None:
    from .dependencies import interactive

    model = getattr(args, "resolved_model", None) or model_config(args.command, args.config_path)
    if args.command == "translate" and model.get("external") is True:
        return
    directory = args.model_path.expanduser().resolve()
    required = [name for name in model_filenames(model) if not name.lower().endswith(".md")]
    if args.command == "translate" and (directory / "model.safetensors").is_file():
        required = [name for name in required if name != "pytorch_model.bin"]
    missing = [name for name in required
               if not (directory / name).is_file() or (directory / name).stat().st_size == 0]
    if not missing:
        return
    print(f"\nModel files are missing or empty.\n\n"
          f"Model: {model.get('repository', model['directory'])} (revision: {model.get('revision', 'unspecified')})\n"
          f"Destination: {directory}\n\n"
          "Required files:\n" + "\n".join(f"  - {name}" for name in missing) +
          "\n\nModel downloads can be large. Existing nonempty files will be reused.\n",
          file=sys.stderr, flush=True)
    allowed = args.auto_install is True
    if args.auto_install is None and interactive():
        try:
            allowed = read_input("\nDownload the missing model files now? [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            allowed = False
    if not allowed:
        manual_source = "\n" + "\n".join(f"  {name}: {model_url(model, name)}" for name in missing)
        raise ValueError("Model files were not downloaded. Rerun this command with "
                         "--auto-install true to download them automatically, "
                         "or download them manually from " + manual_source)
    documentation = [name for name in model_filenames(model) if name.lower().endswith(".md")
                     and not (directory / name).is_file()]
    download_model(args.command, directory, args.config_path, filenames=missing + documentation,
                   resolved_model=model)


def download_model(task: str, destination: Path | None = None,
                   config_path: Path | None = None, overwrite: bool = False,
                   filenames: list[str] | None = None, resolved_model: dict | None = None) -> Path:
    model = resolved_model or model_config(task, config_path)
    directory = (destination or Path(model["directory"])).expanduser().resolve()
    print(f"Model: {model.get('repository', model['directory'])} (revision: {model.get('revision', 'unspecified')})\n"
          f"Destination: {directory}\n", file=sys.stderr, flush=True)
    names = model_filenames(model)
    selected = names if filenames is None else filenames
    if any(name not in names for name in selected):
        raise ValueError("Requested download file is not in the model configuration.")
    for name in selected:
        target = directory.joinpath(*PurePosixPath(name).parts)
        if not target.resolve().is_relative_to(directory):
            raise ValueError(f"Download target escapes the model directory: {target}")
        replace_empty = target.is_file() and target.stat().st_size == 0
        if target.exists() and not overwrite and not replace_empty:
            if not target.is_file():
                raise ValueError(f"Model file path is not a regular file: {target}.")
            print(f"Already present: {name}", file=sys.stderr, flush=True)
            continue
        print(f"Downloading: {name}", file=sys.stderr, flush=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            request = Request(model_url(model, name), headers={"User-Agent": "video-audio-translator/0.1"})
            with urlopen(request, timeout=60) as response:
                total = int(response.headers.get("Content-Length", 0))
                if "text/html" in response.headers.get("Content-Type", "").lower():
                    raise ValueError(f"Server returned an HTML page instead of model file {name}.")
                received = 0
                download_started = time.monotonic()
                last_percent = 0
                reported_unknown = False
                with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f".{target.name}.",
                                                 suffix=".download", delete=False) as handle:
                    temporary = Path(handle.name)
                    while chunk := response.read(1024 * 1024):
                        handle.write(chunk)
                        received += len(chunk)
                        percent = min(99, received*100//total) if total else None
                        if (percent is not None and percent > last_percent) or (percent is None and not reported_unknown):
                            print(format_progress(percent, time.monotonic()-download_started, "Download",
                                  f"{name}: {received / 1024**2:.1f} MiB"),
                                  file=sys.stderr, flush=True)
                            if percent is None:
                                reported_unknown = True
                            else:
                                last_percent = percent
                if not received or (total and total != received):
                    raise ValueError(f"Incomplete download for {name}: received {received} of {total} bytes.")
            if overwrite or replace_empty:
                os.replace(temporary, target)
            else:
                # Hard linking publishes a completed file without replacing a file
                # another process may have created while this download was running.
                os.link(temporary, target)
                temporary.unlink()
            temporary = None
            print(format_progress(100, time.monotonic()-download_started, "Download",
                                  f"{name}: {received / 1024**2:.1f} MiB"), file=sys.stderr, flush=True)
            print(f"Saved: {name} ({received / 1024**2:.1f} MiB)", file=sys.stderr, flush=True)
        except HTTPError as error:
            raise ValueError(f"Cannot download {name} (HTTP {error.code}). Check its configured URL:\n"
                             f"{model_url(model, name)}") from error
        except URLError as error:
            raise ValueError(f"Cannot download {name}: {error.reason}") from error
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    print(f"Model files are available in: {directory}")
    return directory
