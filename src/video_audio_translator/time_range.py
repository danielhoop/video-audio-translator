"""Shared CLI time selection and zero-based artifact timelines."""

import argparse
import copy
import math
import re


def time_argument(value):
    text = str(value).strip().replace(",", ".")
    if ":" in text:
        match = re.fullmatch(r"(\d+):([0-5]\d):([0-5]\d(?:\.\d+)?)", text)
        if not match:
            raise argparse.ArgumentTypeError("Use seconds or HH:MM:SS (fractional seconds allowed).")
        hours, minutes, seconds = match.groups()
        result = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    else:
        try:
            result = float(text)
        except ValueError as error:
            raise argparse.ArgumentTypeError("Use seconds or HH:MM:SS.") from error
    if not math.isfinite(result) or result < 0:
        raise argparse.ArgumentTypeError("Time must be finite and nonnegative.")
    return round(result, 3)


def add_range_arguments(parser):
    parser.add_argument("--from", dest="range_from", type=time_argument, default=0.0,
                        metavar="TIME", help="Start in seconds or HH:MM:SS, with . or , milliseconds (default: 0).")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--to", dest="range_to", type=time_argument, metavar="TIME",
                       help="Exclusive end in seconds or HH:MM:SS, with . or , milliseconds; capped at input end.")
    group.add_argument("--sequence-length", type=time_argument, metavar="TIME",
                       help="Duration in seconds or HH:MM:SS, with . or , milliseconds; mutually exclusive with --to.")


def requested_range(args):
    start = getattr(args, "range_from", 0.0)
    end = getattr(args, "range_to", None)
    length = getattr(args, "sequence_length", None)
    if end is not None and length is not None:
        raise ValueError("Specify either --to or --sequence-length, not both (including configured defaults).")
    if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0
           for v in (start, end, length) if v is not None):
        raise ValueError("Range times must be finite and nonnegative.")
    if length is not None:
        if length <= 0:
            raise ValueError("--sequence-length must be greater than zero.")
        end = start + length
        if not math.isfinite(end):
            raise ValueError("The selected end time must be finite.")
        end = round(end, 3)
    if end is not None and end <= start:
        raise ValueError("--to must be greater than --from.")
    return float(start), float(end) if end is not None else None


def selected_range(args, duration):
    start, end = requested_range(args)
    if start >= duration:
        raise ValueError(f"--from {start:g} is at or beyond the input end ({duration:g}s).")
    return start, min(end, duration) if end is not None else duration


def has_range(args):
    return requested_range(args) != (0.0, None)


def range_metadata(start, end, previous=None, *, full_duration=None):
    offset = (previous or {}).get("start", 0.0)
    result = {"start": offset + start, "end": offset + end, "duration": end - start}
    if full_duration is not None:
        result["is_partial"] = offset + start > 0 or round(offset + end, 3) < round(full_duration, 3)
    return result


def select_document(document, args):
    """Keep intersecting segments whole, clip timings and rebase without editing input."""
    if not has_range(args):
        return document
    source = document.get("source") or {}
    source_duration = source.get("duration_seconds")
    if type(source_duration) not in (int, float) or not math.isfinite(source_duration) or source_duration < 0:
        source_duration = 0
    duration = max([source_duration] + [s["end"] for s in document["segments"]])
    start, end = selected_range(args, duration)
    result = copy.deepcopy(document)
    segments = []
    for segment in result["segments"]:
        if segment["end"] <= start or segment["start"] >= end:
            continue
        clipped = segment["start"] < start or segment["end"] > end
        segment["start"] = max(start, segment["start"]) - start
        segment["end"] = min(end, segment["end"]) - start
        if "words" in segment:
            if clipped:
                # Complete boundary text has no reliable partial-word alignment.
                segment["words"] = []
            else:
                for word in segment["words"]:
                    word["start"] -= start
                    word["end"] -= start
        if clipped:
            segment["range_boundary_timing"] = "clipped_text_preserved"
        segments.append(segment)
    result["segments"] = segments
    result["text"] = " ".join(s["text"] for s in segments)
    result["source"] = copy.deepcopy(source)
    full_duration = source.get("media_duration_seconds")
    if full_duration is None and not source.get("time_range"):
        full_duration = duration
    if full_duration is not None:
        result["source"]["media_duration_seconds"] = full_duration
    result["source"]["time_range"] = range_metadata(start, end, source.get("time_range"), full_duration=full_duration)
    result["source"]["duration_seconds"] = end - start
    return result


def segment_preview(document, count):
    if count is None:
        return document
    if count <= 0:
        raise ValueError("--max-segments must be greater than zero.")
    segments = document["segments"][:count]
    if not segments:
        return document
    source = copy.deepcopy(document.get("source") or {})
    full = source.get("media_duration_seconds")
    if full is None and not source.get("time_range"):
        full = max([source.get("duration_seconds") or 0] + [s["end"] for s in document["segments"]])
    end = max(s["end"] for s in segments)
    source["time_range"] = range_metadata(0, end, source.get("time_range"), full_duration=full)
    source["duration_seconds"] = end
    if full is not None:
        source["media_duration_seconds"] = full
    return {**document, "source": source}
