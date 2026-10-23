"""Per-user launcher history: readable CLI lines and structured reload context."""

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from .gui_commands import display_command


_LOCK = threading.Lock()


def history_directory(*, windows=None, environment=None, home=None):
    windows = os.name == "nt" if windows is None else windows
    environment = os.environ if environment is None else environment
    home = Path.home() if home is None else Path(home)
    if windows:
        base = environment.get("LOCALAPPDATA") or environment.get("APPDATA")
        return (Path(base) if base else home / "AppData" / "Local") / "VideoAudioTranslator"
    base = environment.get("XDG_STATE_HOME")
    return (Path(base) if base and Path(base).is_absolute() else home / ".local" / "state") / "video-audio-translator"


def record_call(argv, cwd, directory=None):
    directory = Path(directory) if directory is not None else history_directory()
    record = {"version": 1, "started_at": datetime.now(timezone.utc).isoformat(),
              "argv": list(argv), "cwd": str(cwd), "command": display_command(argv)}
    with _LOCK:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        # The JSONL retains exact Unicode/newlines/argv and working directory for reload.
        for name, line in (
            ("command-history.jsonl", json.dumps(record, ensure_ascii=False)),
            ("command-history.txt", record["command"].replace("\r", "\\r").replace("\n", "\\n")),
        ):
            fd = os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as handle:
                handle.write(line + "\n")


def read_history(directory=None, *, limit=1000):
    directory = Path(directory) if directory is not None else history_directory()
    from collections import deque
    try:
        with (directory / "command-history.jsonl").open(encoding="utf-8") as handle:
            lines = deque(handle, maxlen=limit)
    except FileNotFoundError:
        return []
    records = []
    for line in lines:
        try:
            entry = json.loads(line)
            argv = entry.get("argv") if isinstance(entry, dict) else None
            if (entry.get("version") != 1 or not isinstance(argv, list) or len(argv) < 5
                    or not all(isinstance(item, str) for item in argv)
                    or argv[1:4] != ["-u", "-m", "video_audio_translator"]
                    or not isinstance(entry.get("cwd"), str) or not isinstance(entry.get("command"), str)):
                continue
            records.append(entry)
        except (ValueError, AttributeError):
            continue  # Tolerate an interrupted trailing append or unknown records.
    return list(reversed(records))
