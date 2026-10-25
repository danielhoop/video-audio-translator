"""Named visual fonts backed by local files and consent-based downloads."""

from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit


def font_registry(config):
    models = config.get("models", {})
    if not isinstance(models, dict):
        raise ValueError("models must be an object.")
    entries = models.get("fonts", {})
    if not isinstance(entries, dict):
        raise ValueError("models.fonts must map font names to path/url objects.")
    seen = set()
    for name, entry in entries.items():
        if not isinstance(name, str) or not name.strip() or name != name.strip() or name.casefold() in seen:
            raise ValueError("Font names must be nonempty and unique ignoring case.")
        seen.add(name.casefold())
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or not entry["path"].strip():
            raise ValueError(f"models.fonts.{name} requires a font file path.")
        if Path(entry["path"]).suffix.lower() not in (".ttf", ".otf", ".ttc"):
            raise ValueError(f"models.fonts.{name}.path must identify a .ttf, .otf or .ttc file.")
        url = entry.get("url")
        if url is not None and (not isinstance(url, str) or urlsplit(url).scheme != "https" or not urlsplit(url).netloc):
            raise ValueError(f"models.fonts.{name}.url must be an absolute HTTPS URL or null.")
    return entries


def font_selection(value, config):
    """Return a canonical name, resolved path and optional download URL."""
    value = str(value).strip()
    entries = font_registry(config)
    name = next((name for name in entries if name.casefold() == value.casefold()), None)
    if name is not None:
        entry = entries[name]
        return name, Path(entry["path"]).expanduser().resolve(), entry.get("url")
    path = Path(value).expanduser().resolve()
    if path.suffix.lower() not in (".ttf", ".otf", ".ttc"):
        raise ValueError(f"Unknown font {value!r}. Choose a configured name ({', '.join(entries)}) or a font file path.")
    return None, path, None


def resolve_named_font(value, *, config=None, config_path=None, auto_install=False):
    from .backend_registry import read_config
    from .models import ensure_model

    name, path, url = font_selection(value, config if config is not None else read_config(config_path))
    if name is not None and (not path.is_file() or path.stat().st_size == 0):
        if not url:
            raise ValueError(f"Font {name!r} is unavailable at {path}. Install it or change models.fonts.{name}.path.")
        model = {"directory": str(path.parent), "repository": name,
                 "files": [{"name": path.name, "url": url}]}
        ensure_model(SimpleNamespace(command="font", config_path=config_path, model_path=path.parent,
                                     resolved_model=model, auto_install=auto_install))
    return str(path)
