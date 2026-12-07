"""Deterministic, auditable temporal consolidation of stationary OCR elements."""

import copy
import math
import re
import unicodedata
from bisect import bisect_left, bisect_right
from statistics import median

DEFAULTS = {"position_percent": 3.0, "text_percent": 10.0,
            "harmonization_lookahead_frames": 999999, "harmonization_lookahead_seconds": 10.0,
            "gap_fill_lookahead_frames": 999999, "gap_fill_lookahead_seconds": 3.0}


def validate_settings(settings):
    if not isinstance(settings, dict) or set(settings) - DEFAULTS.keys():
        raise ValueError("text-harmonization needs an object with supported threshold names.")
    result = dict(DEFAULTS, **settings)
    for key, value in result.items():
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"text-harmonization.{key} must be finite.")
        if key.endswith("percent") and not 0 <= value <= 100:
            raise ValueError(f"text-harmonization.{key} must be between 0 and 100.")
        if key.startswith("lookahead") and value <= 0:
            raise ValueError(f"text-harmonization.{key} must be positive.")
    for key in ("harmonization_lookahead_frames", "gap_fill_lookahead_frames"):
        if type(result[key]) is not int:
            raise ValueError(f"text-harmonization.{key} must be an integer.")
    return result


def settings_for(args=None, config=None, document=None):
    settings = dict((config or {}).get("text-harmonization", {}))
    settings.update((document or {}).get("processing", {}).get("visual_review", {}).get(
        "text_harmonization", {}).get("settings", {}))
    for key in DEFAULTS:
        value = getattr(args, "text_" + key, None)
        if value is not None:
            settings[key] = value
    return validate_settings(settings)


def add_arguments(parser):
    parser.add_argument("--text-position-percent", type=float,
                        help="Maximum average corner-coordinate difference as percent of frame dimensions (default 3).")
    parser.add_argument("--text-difference-percent", dest="text_text_percent", type=float, metavar="PERCENT",
                        help="Maximum normalized Levenshtein text difference percent (default 10).")
    for mode in ("harmonization", "gap-fill"):
        parser.add_argument(f"--text-{mode}-lookahead-frames", type=int,
                            help=f"Maximum sampled-frame distance for {mode} (default 999999).")
        parser.add_argument(f"--text-{mode}-lookahead-seconds", type=float,
                            help=f"Maximum elapsed seconds for {mode} (default {10 if mode == 'harmonization' else 3}; 0.01 seconds added for rounding).")


def normalized(text):
    """Comparison-only letters/numbers and single, trimmed word spaces."""
    text = unicodedata.normalize("NFC", text)
    text = "".join(character if character.isalnum() else " " if character.isspace() else ""
                   for character in text)
    return " ".join(text.split())


def digit_sequences(text):
    # Keep decimal/separator boundaries before punctuation is removed.
    return re.findall(r"\d+", unicodedata.normalize("NFC", text))


def text_difference(left, right):
    from .visual_transfer import bounded_levenshtein
    # A single changed digit can carry more meaning than many changed letters.
    if digit_sequences(left) != digit_sequences(right):
        return 101.0
    left, right = normalized(left), normalized(right)
    if not left or not right:
        return 101.0
    size = max(len(left), len(right))
    return bounded_levenshtein(left, right, size) / size * 100


def eligible(track):
    automatic = track.get("automatic_merge") and all(entry.get("action") == "merge-elements"
        for entry in track.get("review_history", []))
    automatic_partition = (isinstance(track.get("merge_timing_source"), str)
                           and not track.get("merged_from") and not track.get("review_history"))
    return (track.get("enabled", True) and not any(track.get(key) for key in (
        "reviewed", "done", "review_status", "manual_created",
        "merge_hidden", "copy_backup", "hidden_spans", "harmonization", "harmonized_into", "geometry_stabilization"))
        and (automatic or automatic_partition or not (track.get("merged_from") or track.get("review_history") or "display_spans" in track))
        and ("display_spans" not in track or track["display_spans"] == [{"start": track["start"], "end": track["end"]}])
        and not track.get("_translation_request"))


def harmonize_document(document, *, recalculate=False, **parameters):
    """Return a new visual JSON with stable roots and explicit suppression lists.

    Raw observations and suppressed elements remain available for inspection.
    Matching is anchored to the first element, never to a drifting chain.
    Only bounded gaps bracketed by actual detections are filled.
    """
    from .visual_timeline import display_spans, stored_spans, subtract_spans
    settings = validate_settings(parameters)
    working = copy.deepcopy(document)
    from .visual_harmonization_groups import state, groups as stored_groups, members, restore_group, STATE_FIELDS
    if recalculate:
        tracks_by_id = {track["id"]: track for track in working["tracks"]}
        retained, retained_stabilizations, released = [], [], []
        previous_report = working.get("processing", {}).get("visual_review", {}).get("text_harmonization", {})
        for group in [*stored_groups(working), *previous_report.get("stabilizations", [])]:
            protected = bool(group.get("manual"))
            for identifier in members(group):
                track = tracks_by_id.get(identifier)
                if track is None:
                    protected = True
                    continue
                history = track.get("review_history", [])
                protected |= bool(track.get("reviewed") or track.get("done") or track.get("review_status") or
                                  track.get("manual_created") or track.get("_translation_request") or
                                  any(entry.get("action") != "merge-elements" for entry in history))
                applied = group.get("applied_states", {}).get(identifier)
                if applied is not None:
                    protected |= any((key in track) != (key in applied) or track.get(key) != applied.get(key)
                                     for key in STATE_FIELDS if not (key in ("reviewed", "done", "review_status")
                                         and key not in applied and not track.get(key)))
                if identifier == group["root_id"] and track["text"] != group.get("text", track["text"]):
                    protected = True
            if protected:
                if len(members(group)) >= 2:
                    retained.append(group)
                else:
                    stabilization = {key: value for key, value in group.items() if key != "group_id"}
                    retained_stabilizations.append(stabilization)
                    track = tracks_by_id.get(group["root_id"])
                    if track is not None:
                        track.pop("harmonization", None)
                        track["geometry_stabilization"] = {key: copy.deepcopy(value) for key, value in stabilization.items()
                            if key not in ("original_states", "applied_states")}
            else:
                restore_group(working, group)
                released.append(group["root_id"])
        report = working.setdefault("processing", {}).setdefault("visual_review", {}).setdefault("text_harmonization", {})
        report["groups"] = retained
        report["stabilizations"] = retained_stabilizations
        report["recalculated_roots"] = released
    existing_groups = stored_groups(working)
    next_group = max([int(group.get("group_id", f"H{i}")[1:]) for i, group in enumerate(existing_groups, 1)
                      if re.fullmatch(r"H\d+", group.get("group_id", f"H{i}"))] or [0]) + 1
    tracks = working["tracks"]
    width, height = working["source"]["width"], working["source"]["height"]
    candidates = sorted((track for track in tracks if eligible(track)), key=lambda t: (t["start"], t["id"]))
    samples = sorted({frame["timestamp"] for frame in working.get("frame_ocr", {}).get("frames", [])} |
                     {o["timestamp"] for t in tracks for o in t.get("observations", [])})
    cuts = working.get("processing", {}).get("scene_cuts", [])
    used, groups, stabilizations = set(), [], []

    def observations(track):
        return track.get("observations") or [{"timestamp": track["start"], "bbox": track["bbox"], "raw_text": track["text"]}]

    def position(a, b):
        # Each bbox edge appears at two corners: mean over the four edge-axis
        # deltas equals mean over all eight normalized corner-axis deltas.
        return sum(abs(x-y) / (width if i % 2 == 0 else height) * 100
                   for i, (x, y) in enumerate(zip(a, b))) / 4

    by_first = sorted(candidates, key=lambda t: (min(o["timestamp"] for o in observations(t)), t["id"]))
    first_times = [min(o["timestamp"] for o in observations(t)) for t in by_first]
    by_start = sorted(tracks, key=lambda t: t["start"])
    start_times = [t["start"] for t in by_start]
    prefix_ends, high = [], -math.inf
    for track in by_start:
        high = max(high, track["end"])
        prefix_ends.append(high)

    def overlapping(start, end):
        """Query the original timeline, including long tracks beginning earlier."""
        index = bisect_left(start_times, end) - 1
        while index >= 0 and prefix_ends[index] > start:
            track = by_start[index]
            if track["end"] > start:
                yield track
            index -= 1

    def compatible(root, other):
        return (root.get("language", working.get("source_language")) == other.get("language", working.get("source_language"))
                and root.get("rotation", 0) == other.get("rotation", 0)
                and all(position(root["bbox"], o.get("bbox", other["bbox"])) <= settings["position_percent"] + 1e-9
                        and text_difference(root["text"], o.get("raw_text", other["text"])) <= settings["text_percent"] + 1e-9
                        for o in observations(other))
                and text_difference(root["text"], other["text"]) <= settings["text_percent"] + 1e-9
                and (not root.get("translated_text") or not other.get("translated_text")
                     or root["translated_text"] == other["translated_text"]))

    for root in candidates:
        if root["id"] in used or not compatible(root, root):
            continue
        members = [root]
        member_ids = {root["id"]}
        last = max(o["timestamp"] for o in observations(root))
        end = root["end"]
        while True:
            possible = []
            for other in by_first[bisect_right(first_times, last):bisect_right(
                    first_times, last + settings["harmonization_lookahead_seconds"] + 0.01)]:
                if other["id"] in used or other["id"] in member_ids:
                    continue
                first = min(o["timestamp"] for o in observations(other))
                delta = first - last
                if delta <= 0 or delta > settings["harmonization_lookahead_seconds"] + 0.01:
                    continue
                if samples and bisect_left(samples, first) - bisect_right(samples, last) + 1 > settings["harmonization_lookahead_frames"]:
                    continue
                # Concurrent labels are separate elements, even with similar spelling.
                if other["start"] < end - 0.001 or any(last < cut <= first for cut in cuts):
                    continue
                if not compatible(root, other):
                    continue
                # A reviewed decision or changed numeric value in the gap is a
                # genuine boundary, not a transient OCR error to suppress.
                if any(t["id"] not in member_ids and t is not other and not t.get("merge_hidden") and not t.get("copy_backup")
                       and position(root["bbox"], t["bbox"]) <= settings["position_percent"]
                       and (not eligible(t) or root.get("language", working.get("source_language")) !=
                            t.get("language", working.get("source_language")) or root.get("rotation", 0) != t.get("rotation", 0)
                            or digit_sequences(root["text"]) != digit_sequences(t["text"]))
                       for t in overlapping(end, other["start"])):
                    continue
                possible.append((first, text_difference(root["text"], other["text"]),
                                 position(root["bbox"], other["bbox"]), other["id"], other))
            if not possible:
                break
            chosen = min(possible, key=lambda item: item[:4])[-1]
            members.append(chosen)
            member_ids.add(chosen["id"])
            used.add(chosen["id"])
            last = max(o["timestamp"] for o in observations(chosen))
            end = chosen["end"]
        evidence = [o for member in members for o in observations(member)]
        if len(evidence) < 2:
            continue
        box = [median(o.get("bbox", root["bbox"])[i] for o in evidence) for i in range(4)]
        if len(members) == 1:
            # Repeated observations of one track are not multiple text elements.
            # Only genuine sampled box jitter warrants a separate geometry fix.
            if all(o.get("bbox", root["bbox"]) == root["bbox"] for o in evidence):
                continue
            original = state(root)
            root.update(bbox=box, polygon=[[box[0], box[1]], [box[2], box[1]],
                                          [box[2], box[3]], [box[0], box[3]]], sample_background=True)
            stabilization = {"root_id": root["id"], "text": root["text"], "bbox": box,
                             "member_ids": [root["id"]], "observation_count": len(evidence),
                             "original_states": {root["id"]: original}, "applied_states": {root["id"]: state(root)}}
            root["geometry_stabilization"] = copy.deepcopy({key: value for key, value in stabilization.items()
                                                           if key not in ("original_states", "applied_states")})
            stabilizations.append(stabilization)
            used.add(root["id"])
            continue
        suppressed = [member["id"] for member in members[1:]]
        span = (root["start"], end)
        # Suppress only short intervening detections in the same footprint. Other
        # parts of a conflicting element's timeline survive through display_spans.
        gaps = [(a["end"], b["start"]) for a, b in zip(members, members[1:]) if a["end"] < b["start"]]
        conflicts = []
        original_states = {member["id"]: state(member) for member in members}
        gap_tracks = {track["id"]: track for track in overlapping(*span)}
        for other in gap_tracks.values():
            if other["id"] in member_ids or other["id"] in used or not eligible(other):
                continue
            if (root.get("language", working.get("source_language")) != other.get("language", working.get("source_language"))
                    or root.get("rotation", 0) != other.get("rotation", 0)):
                continue
            other_box = other["bbox"]
            area = max(0, other_box[2] - other_box[0]) * max(0, other_box[3] - other_box[1])
            # Check the enclosing detection near this fragment, before median
            # stabilization slightly shrinks the root's final rectangle.
            enclosing = min(evidence, key=lambda item: abs(item["timestamp"] - other["start"])).get("bbox", box)
            root_area = max(0, enclosing[2] - enclosing[0]) * max(0, enclosing[3] - enclosing[1])
            intersection = (max(0, min(enclosing[2], other_box[2]) - max(enclosing[0], other_box[0])) *
                            max(0, min(enclosing[3], other_box[3]) - max(enclosing[1], other_box[1])))
            contained = 0 < area < root_area and intersection / area > 0.95
            if not contained and position(root["bbox"], other_box) > settings["position_percent"]:
                continue
            windows = [span] if contained else gaps
            removed = [(max(left, other["start"]), min(right, other["end"])) for left, right in windows
                       if left < other["end"] and other["start"] < right]
            if not removed or digit_sequences(root["text"]) != digit_sequences(other["text"]):
                continue
            remaining = subtract_spans(display_spans(other), removed)
            original_states[other["id"]] = state(other)
            other["display_spans"] = stored_spans(remaining)
            other["enabled"] = bool(remaining)
            other["harmonized_into"] = root["id"]
            conflicts.append({"id": other["id"], "disabled_spans": stored_spans(removed),
                              "reason": "contained-ocr-region" if contained else "intervening-conflict"})
            suppressed.append(other["id"])
            used.add(other["id"])
        for member in members[1:]:
            member.update(enabled=False, harmonized_into=root["id"])
        root.update(end=end, bbox=box, polygon=[[box[0], box[1]], [box[2], box[1]],
                                              [box[2], box[3]], [box[0], box[3]]], sample_background=True)
        if "display_spans" in root:
            root["display_spans"] = stored_spans([span])
        changed_tracks = {member["id"]: member for member in members}
        changed_tracks.update((track["id"], track) for track in gap_tracks.values() if track["id"] in original_states)
        group = {"group_id": f"H{next_group + len(groups)}", "root_id": root["id"], "text": root["text"], "start": span[0], "end": end, "bbox": box,
                 "member_ids": [m["id"] for m in members], "disabled_element_ids": suppressed,
                 "conflicts": conflicts, "bridged_spans": stored_spans(gaps), "observation_count": len(evidence),
                 "original_states": original_states,
                 "applied_states": {identifier: state(track) for identifier, track in changed_tracks.items()}}
        inserted = []
        frame_timestamps = sorted({frame["timestamp"] for frame in working.get("frame_ocr", {}).get("frames", [])})
        for left, right in zip(members, members[1:]):
            left_time = max(o["timestamp"] for o in observations(left))
            right_time = min(o["timestamp"] for o in observations(right))
            if right_time <= left_time:
                continue
            between = [timestamp for timestamp in frame_timestamps if left_time < timestamp < right_time]
            frame_gap = bisect_left(frame_timestamps, right_time) - bisect_right(frame_timestamps, left_time) + 1
            if (frame_gap > settings["gap_fill_lookahead_frames"] or
                    right_time - left_time > settings["gap_fill_lookahead_seconds"] + 0.01):
                continue
            existing_times = {o["timestamp"] for member in (left, right) for o in observations(member)}
            for timestamp in between:
                if timestamp in existing_times:
                    continue
                inserted.append({"timestamp": timestamp, "bbox": box, "raw_text": root["text"], "inserted": True})
        if inserted:
            root["inserted_observations"] = sorted(
                [*root.get("inserted_observations", []), *inserted], key=lambda item: item["timestamp"])
            group["inserted_observation_timestamps"] = [item["timestamp"] for item in inserted]
            group["applied_states"][root["id"]] = state(root)
        root["harmonization"] = copy.deepcopy({key: value for key, value in group.items()
                                               if key not in ("original_states", "applied_states")})
        groups.append(group)
        used.add(root["id"])
    review = working.setdefault("processing", {}).setdefault("visual_review", {})
    previous_groups = review.get("text_harmonization", {}).get("groups", [])
    previous_stabilizations = review.get("text_harmonization", {}).get("stabilizations", [])
    review["text_harmonization"] = {**review.get("text_harmonization", {}),
                                   "version": 1, "settings": settings, "groups": previous_groups + groups,
                                   "stabilizations": previous_stabilizations + stabilizations}
    working.pop("frame_text_lengths", None)
    return working


def family_frames(document, frames):
    """Adapt frames_for_transfer snapshots, retaining raw OCR separately.

    Its frame_index timeline sweep already includes spanning roots in gap frames.
    """
    from .visual_timeline import active_at
    tracks = {t["id"]: t for t in document["tracks"]}
    result = []
    for frame in frames:
        identifiers, boxes = [], []
        for identifier, box in zip(frame["track_ids"], frame["rectangles"]):
            track = tracks[identifier]
            if not track.get("enabled", True) or not active_at(track, frame["timestamp"]):
                continue
            if track.get("harmonized_into") or track.get("harmonization") or track.get("geometry_stabilization"):
                box = track["bbox"]
            identifiers.append(identifier)
            boxes.append(box)
        result.append(dict(frame, track_ids=identifiers, rectangles=boxes))
    return result


def prepare_harmonization(document, settings, config):
    """Harmonize first, then rebuild families from the resulting geometry."""
    from .visual_containment import hide_regions_inside_merges
    return hide_regions_inside_merges(rebuild_families(
        harmonize_document(document, recalculate=True, **settings), config))


def rebuild_families(document, config):
    from .visual_frame_similarity import group_similar_frames
    from .visual_regroup_ui import regroup_defaults
    from .visual_text import settings_from_config
    from .video_translation import validate_visual
    defaults = settings_from_config(config)
    updated = group_similar_frames(document, family_builder=defaults["family_builder"],
        lookahead_seconds=defaults["similar_frame_lookahead_seconds"],
        minimum_frames=defaults["similar_frame_minimum_frames"],
        parent_position=defaults["similar_frame_parent_position"],
        position_percent=defaults["similar_frame_position_percent"],
        count_percent=defaults["similar_frame_count_percent"],
        text_percent=regroup_defaults(document, config)["text_percent"])
    return validate_visual(updated)


def run_harmonize(args):
    from .backend_registry import read_config
    from .video_translation import is_visual_json_path, load_json, validate_visual, save_json
    from .output import check_outputs
    source = args.input.expanduser().resolve()
    output = (args.output or source.with_name(source.stem + ".harmonized.json")).expanduser().resolve()
    if not is_visual_json_path(output) or output == source:
        raise ValueError("Choose a separate --output JSON; the input is preserved.")
    document = validate_visual(load_json(source))
    config = read_config(args.config_path)
    settings = settings_for(args, config, document)
    overwrite = check_outputs((output,), source, None, args.overwrite)
    updated = prepare_harmonization(document, settings, config)
    validate_visual(updated)
    save_json(output, updated, overwrite, review_source=source)
    groups = updated["processing"]["visual_review"]["text_harmonization"]["groups"]
    print(f"Saved {len(groups)} harmonized text spans: {output}")
    return 0
