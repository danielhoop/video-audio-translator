"""Bounded, read-only filesystem suggestions for the desktop launcher."""

import json
import os
from dataclasses import dataclass
from pathlib import Path


VIDEO = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".mts", ".m2ts", ".mpeg", ".mpg"}
AUDIO = {".wav", ".m4a", ".aac", ".mp3", ".flac", ".ogg", ".opus", ".wma", ".aiff"}
EXCLUDED = {".git", ".venv", "venv", "node_modules", "__pycache__", "models", ".tmp"}


@dataclass(frozen=True)
class Candidate:
    path: Path
    kind: str
    source: str = ""
    language: str = ""


@dataclass(frozen=True)
class Inventory:
    candidates: tuple[Candidate, ...]
    visited: int
    limited: bool
    errors: int


def classify(path):
    suffix = path.suffix.lower()
    if suffix in VIDEO | AUDIO:
        return Candidate(path, "narration" if ".voices" in path.stem and suffix in AUDIO else "media")
    if suffix == ".srt":
        return Candidate(path, "subtitle")
    if suffix != ".json" or path.name.endswith(".partial.json"):
        return None
    try:
        # Arbitrary config/checkpoint JSONs must never be suggested as transcripts.
        with path.open(encoding="utf-8-sig") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            return None
        source = data.get("source") or {}
        source = source.get("path", "") if isinstance(source, dict) else ""
        language = data.get("language") or data.get("target_language") or ""
        if data.get("kind") == "visual-text":
            kind = "visual-translated" if data.get("stage") == "translated" else "visual"
        elif data.get("task") == "synthesize":
            return None  # Timing reports also contain segments, but are not transcripts.
        elif data.get("schema_version") == "1.0" and isinstance(data.get("segments"), list):
            processing = data.get("processing") or {}
            kind = "translated" if ("original_transcription" in data or
                                    (isinstance(processing, dict) and processing.get("task") == "translate")) else "transcript"
        else:
            return None
        return Candidate(path, kind, str(source), str(language))
    except (OSError, ValueError, RecursionError):
        return None


def discover(selection: Path, *, limit=12000, cancelled=None):
    selection = selection.expanduser().resolve()
    root = selection if selection.is_dir() else selection.parent
    candidates, visited, errors = [], 0, 0

    def onerror(_):
        nonlocal errors
        errors += 1

    for folder, directories, files in os.walk(root, followlinks=False, onerror=onerror):
        directories[:] = sorted(name for name in directories if name not in EXCLUDED
                                 and not name.endswith((".clips", ".assessment")) and not Path(folder, name).is_symlink())
        for name in sorted(files):
            if cancelled is not None and cancelled.is_set():
                return Inventory(tuple(candidates), visited, True, errors)
            visited += 1
            if visited > limit:
                return Inventory(tuple(candidates), visited - 1, True, errors)
            path = Path(folder, name)
            if path.is_symlink():
                continue
            item = classify(path)
            if item:
                candidates.append(item)
    return Inventory(tuple(candidates), visited, False, errors)


def suggestions(inventory, role, selection, *, anchor=None, language=""):
    kinds = {"media": {"media"}, "narration": {"narration"}, "subtitle": {"subtitle"},
             "transcript": {"transcript"}, "translated": {"translated"},
             "speech-text": {"translated", "transcript"}, "any-transcript": {"transcript", "translated"},
             "visual": {"visual", "visual-translated"}, "visual-translated": {"visual-translated"},
             "visual-or-media": {"media", "visual", "visual-translated"}}
    kinds["translation-assessment"] = {"translated", "transcript", "visual", "visual-translated"}
    kinds["assessment-target"] = {"translated", "visual-translated"}
    selection = Path(selection)
    anchor = Path(anchor) if anchor else selection

    def score(item):
        value = 0
        if item.path == selection:
            value += 1000
        if item.source and Path(item.source).name.casefold() == anchor.name.casefold():
            value += 500
        if anchor.is_file() and (item.path.stem == anchor.stem or item.path.stem.startswith(anchor.stem + ".")):
            value += 200
        if item.path.parent.name == anchor.stem + "_generated":
            value += 100
        if language and item.language.casefold() == language.casefold():
            value += 80
        if role == "speech-text" and item.kind == "translated":
            value += 30
        return -value, str(item.path).casefold()

    return sorted((item for item in inventory.candidates if item.kind in kinds.get(role, set())
                   and (role != "visual-or-media" or item.kind != "media" or item.path.suffix.lower() in VIDEO)), key=score)
