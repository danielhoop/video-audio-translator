"""Per-user launcher history: readable CLI lines and structured reload context."""

import json
import os
import threading
import tempfile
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
        records = [entry for entry in reversed(read_history(directory, limit=None))
                   if entry['argv'] != record['argv'] or entry['cwd'] != record['cwd']]
        records.append(record)
        # Rebuild both views so repeated commands move to the newest position.
        for name, lines in (
            ("command-history.jsonl", [json.dumps(entry, ensure_ascii=False) for entry in records]),
            ("command-history.txt", [entry["command"].replace("\r", "\\r").replace("\n", "\\n") for entry in records]),
        ):
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', dir=directory,
                                             prefix='.' + name, delete=False) as handle:
                temporary = Path(handle.name)
                handle.write('\n'.join(lines) + '\n')
            try:
                os.replace(temporary, directory / name)
            finally:
                temporary.unlink(missing_ok=True)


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
