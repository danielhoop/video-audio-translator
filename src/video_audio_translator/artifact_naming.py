"""Range-aware default names, using original-media seconds from artifact metadata."""

import re
from pathlib import Path

from .time_range import has_range, requested_range, selected_range, range_metadata


_RANGE = re.compile(r"\.\d+(?:,\d{1,3})?-\d+(?:,\d{1,3})?(?=\.|$)")


def artifact_stem(stem, language, kind, source=None):
    """Language first, artifact purpose second, optional selected range last."""
    return f"{stem}.{language}.{kind}{range_suffix(source)}"


def transcript_basename(stem, language=None, source=None):
    """Strip generated labels, accepting current and legacy transcript names.

    Only inspect the tail after the recorded media stem so dots and range-like
    text in original filenames remain intact. Preserve custom input basenames.
    """
    original = Path((source or {}).get("path") or "").stem
    prefix = original if original and (stem == original or stem.startswith(original + ".")) else ""
    tail = stem[len(prefix):]
    tail = _RANGE.sub("", tail)
    tail = re.sub(r"\.(transcript|translation|translated)$", "", tail)
    if language:
        tail = re.sub(r"\." + re.escape(language) + r"$", "", tail, flags=re.IGNORECASE)
    else:
        tail = re.sub(r"\.([a-zA-Z]{2,3}(?:-[a-zA-Z]{2,8})?)$", "", tail)
    return prefix + tail


def derived_stem(stem, kind, source=None, language=None):
    """Change a transcript purpose while retaining its language."""
    original = Path((source or {}).get("path") or "").stem
    prefix = original if original and stem.startswith(original + ".") else ""
    tail = stem[len(prefix):]
    previous_range = _RANGE.search(tail)
    suffix = range_suffix(source) if source is not None else (previous_range.group() if previous_range else "")
    if language:
        return f"{transcript_basename(stem, language, source)}.{language}.{kind}{suffix}"
    tail = _RANGE.sub("", tail)
    tail = re.sub(r"\.(transcript|translation|translated)$", "", tail)
    return prefix + tail + "." + kind + suffix


def seconds_label(seconds):
    value = round(float(seconds), 3)
    return str(int(value)) if value.is_integer() else f"{value:.3f}".replace(".", ",")


def range_suffix(source):
    source = source or {}
    selection = source.get("time_range")
    if not selection or selection.get("is_partial") is False:
        return ""
    start, end = selection["start"], selection["end"]
    full = source.get("media_duration_seconds")
    if full is not None and start == 0 and round(end, 3) >= round(full, 3):
        return ""
    return f".{seconds_label(start)}-{seconds_label(end)}"


def range_stem(stem, source):
    suffix = range_suffix(source)
    if not suffix:
        return stem
    original = Path((source or {}).get("path") or "").stem
    if original and (stem == original or stem.startswith(original + ".")):
        tail = stem[len(original):]
        match = _RANGE.match(tail)
        return original + suffix + (tail[match.end():] if match else tail)
    match = _RANGE.search(stem)
    if match:
        return stem[:match.start()] + suffix + stem[match.end():]
    # Keep custom input basenames, including their existing language suffix.
    tail = re.search(r"\.[a-zA-Z]{2,3}(?:-[a-zA-Z]{2,8})?$", stem)
    original = stem[:tail.start()] if tail else stem
    return original + suffix + stem[len(original):]


def requested_source(args, media, duration=None):
    """Provisional preflight names; execution supplies the actual capped duration."""
    if not has_range(args):
        return {"path": str(media)}
    start, end = requested_range(args)
    if duration is not None:
        start, end = selected_range(args, duration)
    elif end is None:
        # No media/library setup in naming helpers. Execution resolves this name
        # once the input duration is available, before publishing any artifact.
        return {"path": str(media)}
    source = {"path": str(media), "time_range": range_metadata(start, end, full_duration=duration)}
    if duration is not None:
        source["media_duration_seconds"] = duration
    return source
