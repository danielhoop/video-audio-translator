"""Rectangle-only grouping of repeated sampled video frames."""

import math


def group_similar_frames(document, *, lookahead_seconds=60.0, minimum_frames=60,
                         parent_position=2, position_percent=3.0, count_percent=20.0,
                         family_builder="static"):
    """Greedily group following rectangle-matching samples into disjoint groups."""
    values = (lookahead_seconds, position_percent, count_percent)
    if any(type(value) not in (int, float) or not math.isfinite(value) for value in values):
        raise ValueError("Frame similarity values must be finite numbers.")
    if lookahead_seconds <= 0 or not 0 <= position_percent <= 100 or not 0 <= count_percent <= 100:
        raise ValueError("Lookahead must be positive and similarity thresholds must be in [0, 100].")
    if type(minimum_frames) is not int or minimum_frames < 1:
        raise ValueError("Minimum comparison frames must be a positive integer.")
    if type(parent_position) is not int or parent_position < 1:
        raise ValueError("Parent position must be a positive integer.")
    if family_builder not in ("static", "dynamic"):
        raise ValueError("Family builder must be static or dynamic.")

    from .visual_transfer import frames_for_transfer, similar_rectangle_frames

    frames = frames_for_transfer(document)
    assigned = set()
    groups = []
    for index, source in enumerate(frames):
        if source["name"] in assigned or not source["rectangles"]:
            continue
        following = [frame for frame in frames[index + 1:] if frame["name"] not in assigned]
        within_window = [frame for frame in following
                         if frame["timestamp"] - source["timestamp"] <= lookahead_seconds]
        candidates = within_window
        if family_builder == "static" and len(candidates) < minimum_frames:
            candidates = following[:minimum_frames]
        if family_builder == "dynamic":
            matches, reference = [], source
            for candidate in candidates:
                if not similar_rectangle_frames(reference, [candidate], position_percent, count_percent):
                    break
                matches.append(candidate)
                reference = candidate
        else:
            matches = similar_rectangle_frames(source, candidates, position_percent, count_percent)
        members = [source, *matches]
        if len(members) < 2:
            continue
        chosen = min(parent_position - 1, len(members) - 1)
        parent = members[chosen]["name"]
        children = [frame["name"] for member_index, frame in enumerate(members)
                    if member_index != chosen]
        groups.append({"parent_frame": parent, "family_id": parent,
                       "child_frames": children,
                       "similar_frames": [frame["name"] for frame in members],
                       "settings": {"lookahead_seconds": float(lookahead_seconds),
                                    "family_builder": family_builder,
                                    "minimum_frames": minimum_frames,
                                    "parent_position": parent_position,
                                    "position_percent": float(position_percent),
                                    "count_percent": float(count_percent)}})
        assigned.update(frame["name"] for frame in members)

    result = dict(document)
    processing = dict(document.get("processing", {}))
    review = dict(processing.get("visual_review", {}))
    review["similar_frame_groups"] = groups
    processing["visual_review"] = review
    result["processing"] = processing
    return result


def frame_parent_map(document):
    """Return child->parent and parent->children maps from saved groups."""
    children, parents = {}, {}
    groups = document.get("processing", {}).get("visual_review", {}).get("similar_frame_groups", [])
    for group in groups:
        parent = group.get("parent_frame")
        if not isinstance(parent, str):
            continue
        child_names = [name for name in group.get("child_frames", []) if isinstance(name, str)]
        parents[parent] = child_names
        for child in child_names:
            children[child] = parent
    return children, parents


def frame_family_map(document):
    """Map each grouped frame, including its parent, to the parent frame ID."""
    families = {}
    groups = document.get("processing", {}).get("visual_review", {}).get("similar_frame_groups", [])
    for group in groups:
        parent = group.get("parent_frame")
        if not isinstance(parent, str):
            continue
        family_id = group.get("family_id")
        if not isinstance(family_id, str) or not family_id:
            family_id = parent
        families[parent] = family_id
        for child in group.get("child_frames", []):
            if isinstance(child, str):
                families[child] = family_id
    return families


def parent_track_ids(document):
    """Tracks visible in a parent sample, for the text review's hide-children filter."""
    _, parents = frame_parent_map(document)
    if not parents:
        return set()
    from .visual_transfer import frames_for_transfer
    return {identifier for frame in frames_for_transfer(document) if frame["name"] in parents
            for identifier in frame["track_ids"]}


def hidden_child_track_ids(document):
    """Track IDs seen only in child samples, for the default review filter."""
    child_frames, parent_frames = frame_parent_map(document)
    if not child_frames:
        return set()
    from .visual_transfer import frames_for_transfer
    child_ids, visible_ids = set(), set()
    grouped = set(child_frames) | set(parent_frames)
    for frame in frames_for_transfer(document):
        if frame["name"] in child_frames:
            child_ids.update(frame["track_ids"])
        elif frame["name"] in parent_frames or frame["name"] not in grouped:
            visible_ids.update(frame["track_ids"])
    return child_ids - visible_ids
