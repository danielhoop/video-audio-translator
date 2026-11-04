"""Remove released frames' windows from their former parents' text timelines."""

import copy
from datetime import datetime, timezone

from .visual_timeline import display_spans, frame_window, merge_spans, stored_spans, subtract_spans


def prepare_unlink_parent_text(document, frame_names):
    from .visual_frame_similarity import frame_parent_map
    from .visual_review import frame_index
    from .visual_frame_text import update_frame_text_lengths
    from .video_translation import validate_visual

    selected = set(frame_names)
    children, _ = frame_parent_map(document)
    if selected.intersection(children):
        raise ValueError("Release every selected frame from its parent first.")
    frames = sorted(frame_index(document), key=lambda frame: (frame["timestamp"], frame["name"]))
    by_name = {frame["name"]: frame for frame in frames}
    if selected - by_name.keys():
        raise ValueError("A selected frame no longer exists.")
    former = document.get("processing", {}).get("visual_review", {}).get("former_parents", {})
    removals = {}
    for index, frame in enumerate(frames):
        if frame["name"] not in selected or frame["name"] not in former:
            continue
        parent = by_name.get(former[frame["name"]])
        if parent is None:
            raise ValueError(f"Former parent frame is missing: {former[frame['name']]}")
        start, end = frame_window(document, frames, frame["name"])
        # Samples may have millisecond rounding differences. Join consecutive
        # windows at the actual sample boundary, never leaving a flash, including
        # when adjacent frames are unlinked in separate operations.
        if index + 1 < len(frames):
            following = frames[index + 1]["timestamp"]
            if 0 <= following - end <= .0011:
                end = following
        for identifier in parent["track_ids"]:
            removals.setdefault(identifier, []).append((start, end))
    working = dict(document, tracks=list(document["tracks"]))
    previous = {}
    for index, before in enumerate(document["tracks"]):
        windows = merge_spans(removals.get(before["id"], []))
        if not windows:
            continue
        spans = display_spans(before, include_hidden=True)
        remaining = subtract_spans(spans, windows)
        if remaining == spans:
            continue
        track = copy.deepcopy(before)
        previous[track["id"]] = copy.deepcopy(before)
        track["display_spans"] = stored_spans(remaining)
        track.setdefault("review_history", []).append({
            "action": "unlink-parent-text", "frames": sorted(selected),
            "windows": stored_spans(windows), "time": datetime.now(timezone.utc).isoformat()})
        working["tracks"][index] = track
    if previous:
        working.pop("frame_text_lengths", None)
        validate_visual(working)
        working = update_frame_text_lengths(working)
    return working, previous
