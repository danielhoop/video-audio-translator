"""Bounded, read-only filesystem suggestions for the desktop launcher."""

import os
import re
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


# Default artifacts have a language and purpose, optionally followed by a range.
# Legacy language-only names are ambiguous and are offered to both text roles.
_LANGUAGE = r"[a-z]{2,3}(?:-[a-z]{2,8})?"
_RANGE = r"(?:\.\d+(?:,\d+)?-\d+(?:,\d+)?)?"
_TEXT_NAME = re.compile(rf"^(.+)\.({_LANGUAGE})(?:\.(transcript|translation|translated))?{_RANGE}$", re.I)
_VISUAL_NAME = re.compile(rf"^(.+)\.({_LANGUAGE})\.visuals?{_RANGE}$|^(.+)\.visual\.({_LANGUAGE}){_RANGE}$", re.I)


def classify(path):
    name = path.name.lower()
    suffix = path.suffix.lower()
    if suffix in VIDEO | AUDIO:
        return Candidate(path, "narration" if ".voices" in path.stem and suffix in AUDIO else "media")
    if suffix == ".srt":
        return Candidate(path, "subtitle")
    workspace = name.endswith(".review.sqlite")
    if workspace:
        name = name[:-len(".review.sqlite")]
    if name.endswith(".json.gz"):
        stem = name[:-len(".json.gz")]
    elif name.endswith(".json"):
        stem = name[:-len(".json")]
    else:
        return None
    visual = _VISUAL_NAME.fullmatch(stem)
    if visual:
        source, language = (visual.group(1), visual.group(2)) if visual.group(1) else (visual.group(3), visual.group(4))
        return Candidate(path, "visual-review-workspace" if workspace else "visual", source, language)
    if workspace:
        return None
    match = _TEXT_NAME.fullmatch(stem)
    if not match:
        return None
    source, language, purpose = match.groups()
    kind = "transcript" if purpose == "transcript" else "translated" if purpose in {"translation", "translated"} else "text"
    return Candidate(path, kind, source, language)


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
             "transcript": {"transcript", "text"}, "translated": {"translated", "text"},
             "speech-text": {"translated", "transcript", "text"}, "any-transcript": {"transcript", "translated", "text"},
             "visual": {"visual", "visual-translated"}, "visual-translated": {"visual", "visual-translated"},
             "visual-review": {"visual", "visual-translated", "visual-review-workspace"},
             "visual-or-media": {"media", "visual", "visual-translated"}}
    kinds["translation-assessment"] = {"translated", "transcript", "text", "visual", "visual-translated"}
    kinds["assessment-target"] = {"translated", "text", "visual", "visual-translated"}
    selection = Path(selection)
    anchor = Path(anchor) if anchor else selection

    def score(item):
        value = 0
        if item.path == selection:
            value += 1000
        if item.source and item.source.casefold() == anchor.stem.casefold():
            value += 500
        if anchor.is_file() and (item.path.stem == anchor.stem or item.path.stem.startswith(anchor.stem + ".")):
            value += 200
        if item.path.parent.name == anchor.stem + "_generated":
            value += 100
        if language and item.language.casefold() == language.casefold():
            value += 80
        if role == "speech-text" and item.kind == "translated":
            value += 30
        if role == "visual-review" and item.kind == "visual-review-workspace":
            value += 30
        return -value, str(item.path).casefold()

    return sorted((item for item in inventory.candidates if item.kind in kinds.get(role, set())
                   and (role != "visual-or-media" or item.kind != "media" or item.path.suffix.lower() in VIDEO)), key=score)
