"""Per-user launcher preferences, stored beside command history."""

import json
import os
import tempfile
from pathlib import Path

from .gui_history import history_directory


def working_directory(explicit=None, *, base=None, directory=None):
    base = Path(base) if base is not None else Path.cwd()
    if explicit is not None:
        selected = Path(explicit).expanduser()
        return (selected if selected.is_absolute() else base / selected).resolve()
    directory = Path(directory) if directory is not None else history_directory()
    try:
        saved = json.loads((directory / "gui-settings.json").read_text(encoding="utf-8"))
        value = saved.get("working_directory") if isinstance(saved, dict) else None
        if isinstance(value, str) and value.strip():
            path = Path(value).expanduser()
            if path.is_absolute() and path.is_dir():
                return path.resolve()
    except (OSError, ValueError):
        pass
    return base.resolve()


def working_directory_warning(value):
    try:
        selected = Path(value).expanduser().resolve()
        if not str(value).strip() or not selected.is_dir():
            return "Choose an existing folder as the working directory."
        if not (selected / ".venv").is_dir():
            return ("This folder has no .venv subfolder, so it is probably the wrong working directory. "
                    "The project folder usually contains .venv, models and src. "
                    "The configuration is normally at src/video_audio_translator/config.json.")
    except (OSError, ValueError):
        return "Choose an existing folder as the working directory."
    return ""


def save_working_directory(value, *, directory=None):
    if not str(value).strip():
        return
    selected = Path(value).expanduser().resolve()
    if not selected.is_dir():
        return
    directory = Path(directory) if directory is not None else history_directory()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = directory / "gui-settings.json"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=directory,
                                         prefix=".gui-settings-", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump({"version": 1, "working_directory": str(selected)}, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
