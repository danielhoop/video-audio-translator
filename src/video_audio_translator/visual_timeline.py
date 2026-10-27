"""Effective visual display intervals, including gaps and hard frame replacement."""

import copy
import math
from datetime import datetime, timezone


def merge_spans(spans):
    result = []
    for start, end in sorted(spans):
        if end <= start:
            continue
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], end))
        else:
            result.append((start, end))
    return result


def display_spans(track, *, include_hidden=False):
    if track.get("copy_backup", False) or track.get("merge_hidden", False):
        return []
    spans = ([(span["start"], span["end"]) for span in track["display_spans"]]
             if "display_spans" in track else [(track["start"], track["end"])])
    return spans if include_hidden or not track.get("hidden_spans") else subtract_spans(spans, [
        (span["start"], span["end"]) for span in track.get("hidden_spans", [])])


def hidden_at(track, timestamp):
    return any(span["start"] <= timestamp < span["end"] for span in track.get("hidden_spans", []))


def frame_window(document, frames, name):
    """A sample owns time up to the next sample, capped by its sampling interval."""
    frame = next(frame for frame in frames if frame["name"] == name)
    start = frame["timestamp"]
    duration = document["source"]["duration"]
    interval = document.get("processing", {}).get("interval", 1)
    if type(interval) not in (int, float) or not math.isfinite(interval) or interval <= 0:
        interval = 1
    following = min((other["timestamp"] for other in frames if other["timestamp"] > start), default=duration)
    return start, min(duration, start + interval, following)


def active_at(track, timestamp):
    return any(start <= timestamp < end for start, end in display_spans(track))


def subtract_spans(spans, removed):
    result = []
    for start, end in spans:
        cursor = start
        for left, right in merge_spans(removed):
            if right <= cursor or left >= end:
                continue
            if cursor < left:
                result.append((cursor, left))
            cursor = max(cursor, right)
        if cursor < end:
            result.append((cursor, end))
    return merge_spans(result)


def stored_spans(spans):
    return [{"start": start, "end": end} for start, end in spans]


def validate_display_spans(track, duration):
    if "hidden_spans" in track:
        try:
            validate_display_spans({"display_spans": track["hidden_spans"]}, duration)
        except ValueError as error:
            raise ValueError(str(error).replace("display_spans", "hidden_spans")) from error
    if "merge_hidden" in track and type(track["merge_hidden"]) is not bool:
        raise ValueError("Visual merge_hidden must be boolean.")
    if "merged_from" in track and (not isinstance(track["merged_from"], list)
                                   or len(track["merged_from"]) < 2
                                   or any(not isinstance(identifier, str) or identifier == track.get("id")
                                          for identifier in track["merged_from"])
                                   or len(set(track["merged_from"])) != len(track["merged_from"])):
        raise ValueError("Visual merged_from must contain at least two unique original element IDs.")
    if "copy_backup" in track and type(track["copy_backup"]) is not bool:
        raise ValueError("Visual copy_backup must be boolean.")
    if "display_spans" not in track:
        return
    supplied = track["display_spans"]
    if not isinstance(supplied, list):
        raise ValueError("Visual display_spans must be an array.")
    previous_end = -1
    for span in supplied:
        if (not isinstance(span, dict) or set(span) != {"start", "end"}
                or any(type(span[key]) not in (int, float) or not math.isfinite(span[key])
                       for key in ("start", "end"))
                or not 0 <= span["start"] < span["end"] <= duration + 0.001
                or span["start"] < previous_end):
            raise ValueError("Visual display_spans must contain ordered, nonoverlapping finite intervals within the video.")
        previous_end = span["end"]


def timeline_membership(frames, tracks, *, include_hidden=False):
    """Use the same half-open intervals for frame lists, search and rendering."""
    events = sorted((time, kind, index) for index, track in enumerate(tracks)
                    for start, end in display_spans(track, include_hidden=include_hidden)
                    for time, kind in ((start, 1), (end, 0)))
    active, position = set(), 0
    for frame in sorted(frames, key=lambda frame: (frame["timestamp"], frame["name"])):
        while position < len(events) and events[position][0] <= frame["timestamp"]:
            _, kind, index = events[position]
            if kind:
                active.add(index)
            else:
                active.discard(index)
            position += 1
        frame["track_ids"] = [tracks[index]["id"] for index in sorted(active)]


def prepare_hard_copy(original, sources, frames, *, complete_review=False):
    """Share the authoritative source set, suppressing all other destination text."""
    from .visual_transfer import TEXT_FIELDS, LAYOUT_FIELDS
    from .visual_review import frame_index
    from .video_translation import validate_visual

    all_frames = frame_index(original)
    timestamps = sorted({frame["timestamp"] for frame in all_frames})
    next_times = dict(zip(timestamps, timestamps[1:]))
    duration = original["source"]["duration"]
    interval = original.get("processing", {}).get("interval", 1)
    if type(interval) not in (int, float) or not math.isfinite(interval) or interval <= 0:
        interval = 1
    windows = merge_spans((frame["timestamp"], min(duration, frame["timestamp"] + interval,
                                                   next_times.get(frame["timestamp"], duration))) for frame in frames)
    manual_windows = merge_spans((frame["timestamp"], min(duration, next_times.get(frame["timestamp"], duration)))
                                for frame in frames)
    if not windows:
        return original, {}
    sources_by_id = {source["id"]: source for source in sources}
    # Queued snapshots are immutable. Detach only tracks actually changed by
    # these windows; cloning every track also invalidates the save cache.
    working = dict(original, tracks=list(original["tracks"]))
    working.pop("frame_text_lengths", None)
    previous = {}
    now = datetime.now(timezone.utc).isoformat()
    for index, before in enumerate(original["tracks"]):
        source = sources_by_id.get(before["id"])
        if source is not None:
            track = copy.deepcopy(before)
            for key in TEXT_FIELDS + LAYOUT_FIELDS:
                if key in source:
                    track[key] = copy.deepcopy(source[key])
                else:
                    track.pop(key, None)
            track.pop("copy_backup", None)
            added_windows = manual_windows if track.get("manual_created") else windows
            track["display_spans"] = stored_spans(merge_spans([*display_spans(before, include_hidden=True), *added_windows]))
            if complete_review:
                track["done"] = True
        elif not before.get("copy_backup", False):
            spans = display_spans(before, include_hidden=True)
            remaining = subtract_spans(spans, windows)
            if remaining == spans:
                continue
            track = copy.deepcopy(before)
            track.setdefault("copy_backup_state", {
                "enabled": before["enabled"], "display_spans": stored_spans(display_spans(before, include_hidden=True))})
            track["display_spans"] = stored_spans(remaining)
            if not remaining:
                track.update(enabled=False, copy_backup=True, done=True)
        else:
            continue
        if track != before:
            previous[track["id"]] = copy.deepcopy(before)
            working["tracks"][index] = track
            track.setdefault("review_history", []).append({
                "action": "hard-frame-copy-source" if source is not None else "hard-frame-copy-suppressed",
                "time": now, "destination_frames": [frame["name"] for frame in frames],
                "display_spans": stored_spans(manual_windows if source is not None and track.get("manual_created") else windows),
                "source_track_ids": list(sources_by_id)})
    if previous:
        validate_visual(working)
    return working, previous
