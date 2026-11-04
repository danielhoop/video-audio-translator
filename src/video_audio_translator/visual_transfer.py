"""Raw-frame similarity and explicit, auditable OCR transfer plans."""

import copy
import math
from collections import defaultdict
from datetime import datetime, timezone

from .visual_frame_text import summarize_frame_text

MODES = {
    "matched_keep": "Match regions 1:1; keep rectangles and unmatched regions",
    "matched_disable": "Match regions 1:1; keep rectangles; disable unmatched regions",
    "replace_layout": "Transfer everything 1:1, including rectangle positions",
}


def frame_transfer_mode(document):
    """Shared per-JSON default for similar-frame and selected-frame copying."""
    value = document.get("processing", {}).get("visual_review", {}).get("frame_transfer_mode")
    return value if isinstance(value, str) and value in MODES else next(iter(MODES))

TEXT_FIELDS = ("text", "translated_text", "translation_status", "translation_outdated", "language", "enabled", "reviewed", "done",
               "review_status", "review_reasons", "unclear", "_translation_request", "review_translation_error")
LAYOUT_FIELDS = ("bbox", "polygon", "rotation", "line_count", "style")


def transfer_changes(source, target, mode, *, preserve_style=False):
    if mode == "replace_layout" and not target.get("sample_background", False):
        return True
    keys = TEXT_FIELDS + (LAYOUT_FIELDS if mode == "replace_layout" else ())
    if preserve_style:
        keys = tuple(key for key in keys if key != "style")
    return any((key in source) != (key in target) or source.get(key) != target.get(key) for key in keys)


def basename(path):
    return str(path).replace("\\", "/").rsplit("/", 1)[-1]


def frame_with_active_tracks(document, frame):
    """Full-layout copies must cover what preview/export actually render.

    Observed sample membership may lag a track's start (or lack a JPEG).
    Keep observed regions, including rejected ones, and add timeline members.
    """
    from .visual_timeline import active_at
    timestamp = frame["timestamp"]
    tracks = {track["id"]: track for track in document["tracks"]}
    identifiers = [identifier for identifier in frame["track_ids"] if active_at(tracks[identifier], timestamp)]
    present = set(identifiers)
    for track in document["tracks"]:
        if track["id"] not in present and active_at(track, timestamp):
            identifiers.append(track["id"])
            present.add(track["id"])
    return dict(frame, track_ids=identifiers)


def frame_regions(document, frame, *, tracks_by_id=None, detached=True):
    """Detached editable regions, or shallow read-only views for matching only."""
    tracks = tracks_by_id if tracks_by_id is not None else {track["id"]: track for track in document["tracks"]}
    result = []
    for identifier in frame["track_ids"]:
        if identifier not in tracks:
            continue
        track = tracks[identifier]
        if track.get("merge_hidden"):
            continue
        observation = next((item for item in track.get("observations", [])
                            if item.get("timestamp") == frame["timestamp"]), None)
        region = copy.deepcopy(track) if detached else dict(track)
        region["match_frame_name"] = frame["name"]
        region["match_raw_text"] = (observation.get("raw_text", track.get("raw_text", track["text"]))
                                    if observation else track.get("raw_text", track["text"]))
        result.append(region)
    return result


def frames_for_transfer(document, *, names=None, inventory=None):
    """Prepare matching data, optionally reusing a current frame-membership index.

    An inventory must describe the same snapshot's membership; entries are copied
    before adding matching metadata so the cached index remains untouched.
    """
    from .visual_review import frame_index
    names = set(names) if names is not None else None
    if names is not None and not names:
        return []
    indexed = frame_index(document) if inventory is None else inventory
    frames = {frame["name"]: dict(frame) for frame in indexed
              if names is None or frame["name"] in names}
    selected_times = {frame["timestamp"] for frame in frames.values()} if names is not None else None
    by_time = defaultdict(list)
    raw_by_time = defaultdict(dict)
    tracks = {track["id"]:track for track in document["tracks"]}
    for track in document["tracks"]:
        if track.get("merged_from"):
            continue  # Synthetic merges must not duplicate the raw OCR evidence.
        for observation in track.get("observations", []):
            timestamp = observation.get("timestamp")
            if selected_times is not None and timestamp not in selected_times:
                continue
            if track["id"] not in by_time[timestamp]:
                by_time[timestamp].append(track["id"])
            raw_by_time[timestamp][track["id"]] = observation.get("raw_text",track.get("raw_text",track["text"]))
    for stored in document.get("frame_ocr", {}).get("frames", []):
        name = basename(stored["image"]) if stored.get("image") else stored["id"]+".jpg"
        if names is not None and name not in names:
            continue
        entry = frames.setdefault(name, {"name":name, "track_ids":[]})
        entry.update(stored)
        entry["name"] = name
    for frame in frames.values():
        # Use each sample's observed geometry, including disabled OCR regions.
        frame["rectangles"] = []
        frame["image_size"] = [document["source"]["width"], document["source"]["height"]]
        for identifier in frame["track_ids"]:
            track = tracks[identifier]
            observation = next((item for item in track.get("observations", [])
                                if item.get("timestamp") == frame["timestamp"]), {})
            frame["rectangles"].append(observation.get("bbox", track["bbox"]))
        if "raw_text" not in frame:
            observed_ids = by_time.get(frame["timestamp"], frame["track_ids"])
            readings = [raw_by_time[frame["timestamp"]].get(identifier,
                        tracks[identifier].get("raw_text",tracks[identifier]["text"])) for identifier in observed_ids]
            frame.update(summarize_frame_text(text for text in readings if text))
        frame["corrected_text"] = summarize_frame_text(
            tracks[identifier]["text"] for identifier in frame["track_ids"]).get("raw_text", "")
    return sorted(frames.values(), key=lambda item: (item["timestamp"], item["name"]))


def bounded_levenshtein(left, right, limit):
    """Exact distance within a cutoff; O(limit * text length) for near matches."""
    if left == right:
        return 0
    if abs(len(left)-len(right)) > limit:
        return limit+1
    # Remove common edges before dynamic programming.
    prefix = 0
    while prefix < min(len(left),len(right)) and left[prefix] == right[prefix]:
        prefix += 1
    left, right = left[prefix:], right[prefix:]
    suffix = 0
    while suffix < min(len(left),len(right)) and left[-suffix-1] == right[-suffix-1]:
        suffix += 1
    if suffix:
        left, right = left[:-suffix], right[:-suffix]
    if not left or not right:
        return max(len(left),len(right))
    infinity = limit+1
    previous = {j:j for j in range(min(len(right),limit)+1)}
    for i, char in enumerate(left, 1):
        current = {0:i} if i <= limit else {}
        for j in range(max(1,i-limit), min(len(right),i+limit)+1):
            current[j] = min(previous.get(j,infinity)+1, current.get(j-1,infinity)+1,
                             previous.get(j-1,infinity)+(char != right[j-1]))
        if not current or min(current.values()) > limit:
            return infinity
        previous = current
    return previous.get(len(right),infinity)


def similar_frames(source, frames, threshold, length_tolerance=20.0):
    for value in (threshold, length_tolerance):
        if not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError("Text thresholds must be from 0 to 100 percent.")
    raw = source["raw_text"]
    source_length = source.get("raw_text_length",len(raw))
    if not raw:
        return []
    matches = []
    for frame in frames:
        if frame["name"] == source["name"] or not frame["track_ids"]:
            continue
        other = frame["raw_text"]
        candidate_length = frame.get("raw_text_length",len(other))
        length_difference = abs(source_length-candidate_length)/source_length*100
        if length_difference and length_difference >= length_tolerance:
            continue
        average = (source_length+candidate_length)/2
        limit = math.floor(threshold*average/100 + 1e-10)
        distance = bounded_levenshtein(raw, other, limit)
        if distance <= limit:
            matches.append(dict(frame, distance=distance, distance_percent=distance/average*100))
    return sorted(matches, key=lambda item: (item["timestamp"], item["name"]))


def rectangle_position_difference(box, target):
    """Mean of eight corner-axis differences for frame-normalized bboxes.

    Each bbox edge coordinate occurs at two corners, so averaging its four
    coordinate differences is exactly the same as averaging all eight values.
    Inputs are percentages of their respective frame width/height.
    """
    return sum(abs(a-b) for a,b in zip(box, target))/4


def similar_rectangle_frames(source, frames, threshold=3.0, count_threshold=20.0, *, text_threshold=None):
    """Compare normalized corners, with one-to-one rectangle correspondence."""
    for value in (threshold, count_threshold):
        if not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError("Rectangle thresholds must be from 0 to 100 percent.")
    if text_threshold is not None and (not math.isfinite(text_threshold) or not 0 <= text_threshold <= 100):
        raise ValueError("Rectangle text threshold must be from 0 to 100 percent.")

    def text_matches(frame, i, j):
        if text_threshold is None or text_threshold == 100:
            return True
        left, right = source["rectangle_texts"][i], frame["rectangle_texts"][j]
        average = (len(left) + len(right)) / 2
        limit = math.floor(text_threshold * average / 100 + 1e-10)
        return bounded_levenshtein(left, right, limit) <= limit

    def normalized(frame):
        width, height = frame["image_size"]
        if width <= 0 or height <= 0:
            raise ValueError("Frame dimensions must be positive.")
        return [[value / (width if index % 2 == 0 else height) * 100
                 for index, value in enumerate(box)] for box in frame["rectangles"]]

    boxes = normalized(source)
    if not boxes:
        return []
    result = []
    for frame in frames:
        if frame["name"] == source["name"]:
            continue
        other = normalized(frame)
        if not other or abs(len(boxes)-len(other)) / len(boxes) * 100 > count_threshold + 1e-9:
            continue
        differences = [[rectangle_position_difference(box,target) for target in other] for box in boxes]
        if len(boxes) == len(other) == 1:
            distance = differences[0][0]
            matched = int(distance < threshold and text_matches(frame, 0, 0))
        else:
            edges = [[j for j,delta in enumerate(row) if delta < threshold and text_matches(frame, i, j)]
                     for i, row in enumerate(differences)]
            assigned = {}

            def match(i, visited):
                for j in edges[i]:
                    if j in visited:
                        continue
                    visited.add(j)
                    if j not in assigned or match(assigned[j], visited):
                        assigned[j] = i
                        return True
                return False

            matched = sum(match(i, set()) for i in range(len(boxes)))
            distance = (sum(differences[i][j] for j,i in assigned.items()) / matched
                        if matched else 100.0)
        coverage = matched / len(boxes) * 100
        # Family building requires strictly more than the tolerated unmatched
        # fraction. Zero tolerance still permits a perfect (100%) match.
        if text_threshold is None:
            enough = coverage + 1e-9 >= 100-count_threshold
        else:
            enough = matched == len(boxes) or coverage > 100-count_threshold + 1e-9
        if enough:
            result.append(dict(frame, distance_percent=distance, matched_rectangles=matched,
                               rectangle_match_percent=matched/len(boxes)*100, similarity_metric="rectangles"))
    return sorted(result, key=lambda item: (item["timestamp"], item["name"]))


SIMILARITY_DEFAULTS = {"rectangles": True, "text": False, "operator": "And",
                       "position_percent": 3.0, "count_percent": 20.0,
                       "text_percent": 3.0, "length_percent": 20.0,
                       "family_builder": "dynamic", "text_source": "original",
                       "lookahead_seconds": 60.0}


def validate_similarity_settings(settings):
    if not isinstance(settings, dict) or set(settings) - set(SIMILARITY_DEFAULTS):
        raise ValueError("Invalid frame similarity settings.")
    # Older documents predate the optional chain and text-source controls.
    required = set(SIMILARITY_DEFAULTS) - {"family_builder", "text_source", "lookahead_seconds"}
    if not required <= set(settings):
        raise ValueError("Invalid frame similarity settings.")
    settings = dict(SIMILARITY_DEFAULTS, **settings)
    if settings["family_builder"] not in ("static", "dynamic"):
        raise ValueError("Choose static or dynamic frame copying.")
    if settings["text_source"] not in ("original", "corrected"):
        raise ValueError("Choose original OCR or corrected text.")
    interval = settings["lookahead_seconds"]
    if type(interval) not in (int, float) or not math.isfinite(interval) or interval <= 0:
        raise ValueError("Lookahead seconds must be finite and positive.")
    for key in ("rectangles", "text"):
        if type(settings[key]) is not bool:
            raise ValueError("Metric selections must be true or false.")
    if not (settings["rectangles"] or settings["text"]):
        raise ValueError("Select at least one similarity metric.")
    if settings["operator"] not in ("And", "Or"):
        raise ValueError("Choose And or Or for frame similarity.")
    for key in ("position_percent", "count_percent", "text_percent", "length_percent"):
        value = settings[key]
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError("Similarity percentages must be finite numbers from 0 to 100.")
    return dict(settings)


def frame_similarity_settings(document):
    stored = document.get("processing", {}).get("visual_review", {})
    settings = dict(SIMILARITY_DEFAULTS)
    for key, legacy in (("position_percent", "frame_rectangle_threshold_percent"),
                        ("count_percent", "frame_rectangle_count_threshold_percent"),
                        ("text_percent", "frame_transfer_threshold_percent")):
        value = stored.get(legacy)
        if type(value) in (int,float) and math.isfinite(value) and 0 <= value <= 100:
            settings[key] = value
    try:
        return validate_similarity_settings(stored.get("frame_similarity", settings))
    except ValueError:
        return settings


def family_propagation_settings(document, parent_name):
    """Automatic edits follow the method saved when this family was built."""
    result = frame_similarity_settings(document)
    groups = document.get("processing", {}).get("visual_review", {}).get("similar_frame_groups", [])
    group = next((group for group in groups if group.get("parent_frame") == parent_name), {})
    saved = group.get("settings", {})
    if not isinstance(saved, dict):
        return result
    if saved.get("family_builder") in ("static", "dynamic"):
        result["family_builder"] = saved["family_builder"]
    interval = saved.get("lookahead_seconds")
    if type(interval) in (int, float) and math.isfinite(interval) and interval > 0:
        result["lookahead_seconds"] = interval
    return result


def combined_similar_frames(source, frames, settings):
    settings = validate_similarity_settings(settings)
    if settings["family_builder"] == "dynamic":
        static = dict(settings, family_builder="static")
        matches = []
        for branch in frame_chain_branches(source, frames):
            reference = source
            for candidate in branch:
                if abs(candidate["timestamp"] - source["timestamp"]) > settings["lookahead_seconds"]:
                    break
                found = combined_similar_frames(reference, [candidate], static)
                if not found:
                    break
                matches.extend(found)
                reference = candidate
        return sorted(matches, key=lambda frame: (frame["timestamp"], frame["name"]))
    if settings["text_source"] == "corrected":
        def corrected(frame):
            text = frame.get("corrected_text", frame["raw_text"])
            return dict(frame, raw_text=text, raw_text_length=len(text))
        source, frames = corrected(source), [corrected(frame) for frame in frames]
    rectangles = ({frame["name"]: frame for frame in similar_rectangle_frames(
        source, frames, settings["position_percent"], settings["count_percent"])} if settings["rectangles"] else {})
    text_candidates = (list(rectangles.values()) if settings["rectangles"] and settings["operator"] == "And" else frames)
    text = ({frame["name"]: frame for frame in similar_frames(
        source, text_candidates, settings["text_percent"], settings["length_percent"])} if settings["text"] else {})
    names = set(rectangles) | set(text)
    if settings["rectangles"] and settings["text"] and settings["operator"] == "And":
        names = set(rectangles) & set(text)
    matches = []
    for name in names:
        rectangle, reading = rectangles.get(name), text.get(name)
        frame = dict(rectangle if rectangle is not None else reading)
        frame.update(rectangle_distance_percent=rectangle["distance_percent"] if rectangle is not None else None,
                     text_distance_percent=reading["distance_percent"] if reading is not None else None,
                     matched_metrics=[key for key, result in (("rectangles",rectangle),("text",reading)) if result is not None])
        matches.append(frame)
    return sorted(matches, key=lambda frame: (frame["timestamp"],frame["name"]))


def frame_chain_branches(source, frames):
    """Walk outwards from a chosen parent, including earlier sampled children."""
    key = lambda frame: (frame["timestamp"], frame["name"])
    ordered = sorted((frame for frame in frames if frame["name"] != source["name"]), key=key)
    return ([frame for frame in reversed(ordered) if key(frame) < key(source)],
            [frame for frame in ordered if key(frame) > key(source)])


def sampled_region_geometry(regions, frame):
    """Use immutable sample positions when chaining through copied layouts."""
    boxes = dict(zip(frame["track_ids"], frame.get("rectangles", [])))
    return [dict(region, bbox=boxes.get(region["id"], region["bbox"])) for region in regions]


def center_distance(source, destination):
    a, b = source["bbox"], destination["bbox"]
    return ((a[0]+a[2]-b[0]-b[2])/2)**2 + ((a[1]+a[3]-b[1]-b[3])/2)**2


REGION_MATCHING_DEFAULTS = {"exact_text": True, "position": False, "operator": "And", "position_percent": 3.0}
CHILD_TRACK_MATCHING_DEFAULTS = {"exact_text": False, "position": True, "operator": "And", "position_percent": 3.0}


def validate_region_matching(settings):
    if not isinstance(settings, dict) or set(settings) != set(REGION_MATCHING_DEFAULTS):
        raise ValueError("Invalid rectangle matching settings.")
    if any(type(settings[key]) is not bool for key in ("exact_text", "position")):
        raise ValueError("Rectangle matching selections must be true or false.")
    if not (settings["exact_text"] or settings["position"]):
        raise ValueError("Select at least one rectangle matching method.")
    if settings["operator"] not in ("And", "Or"):
        raise ValueError("Choose And or Or for rectangle matching.")
    value = settings["position_percent"]
    if type(value) not in (int,float) or not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError("Rectangle matching tolerance must be from 0 to 100 percent.")
    return dict(settings)


def region_matching_settings(document):
    stored = document.get("processing", {}).get("visual_review", {}).get("frame_region_matching", REGION_MATCHING_DEFAULTS)
    try:
        return validate_region_matching(stored)
    except ValueError:
        return dict(REGION_MATCHING_DEFAULTS)


def child_track_matching_settings(document):
    stored = document.get("processing", {}).get("visual_review", {}).get(
        "child_track_matching", CHILD_TRACK_MATCHING_DEFAULTS)
    try:
        return validate_region_matching(stored)
    except ValueError:
        return dict(CHILD_TRACK_MATCHING_DEFAULTS)


def transfer_plan(sources, destinations, mode, matching=None, image_size=None):
    if mode not in MODES:
        raise ValueError("Unknown frame transfer mode.")
    matching = validate_region_matching(REGION_MATCHING_DEFAULTS if matching is None else matching)
    if matching["position"]:
        if (image_size is None or len(image_size) != 2
                or any(not math.isfinite(value) or value <= 0 for value in image_size)):
            raise ValueError("Position matching requires positive image width and height.")
        source_boxes, destination_boxes = [
            {id(region): [value / image_size[index % 2] * 100 for index, value in enumerate(region["bbox"])]
             for region in regions} for regions in (sources, destinations)]

    def eligible(source, destination):
        criteria = []
        if matching["exact_text"]:
            criteria.append(source["match_raw_text"] == destination["match_raw_text"])
        if matching["position"]:
            difference = rectangle_position_difference(source_boxes[id(source)], destination_boxes[id(destination)])
            criteria.append(difference <= matching["position_percent"] + 1e-9)
        return all(criteria) if matching["operator"] == "And" else any(criteria)

    pairs, used_source, used_destination, ambiguous = [], set(), set(), False
    candidates = sorted((-1 if source["id"] == destination["id"] else center_distance(source,destination), i, j)
                        for i,source in enumerate(sources) for j,destination in enumerate(destinations)
                        if eligible(source,destination))
    for cost, i, j in candidates:
        if i in used_source or j in used_destination:
            continue
        ties = [(x,y) for value,x,y in candidates if abs(value-cost) < 1e-8 and
                x not in used_source and y not in used_destination and (x == i or y == j)]
        if len(ties) > 1:
            ambiguous = True
        pairs.append((i,j))
        used_source.add(i)
        used_destination.add(j)
    if mode == "replace_layout":
        for _, i, j in sorted((center_distance(source,destination), i,j)
                             for i,source in enumerate(sources) for j,destination in enumerate(destinations)
                             if i not in used_source and j not in used_destination):
            if i not in used_source and j not in used_destination:
                pairs.append((i,j))
                used_source.add(i)
                used_destination.add(j)
    return {"pairs":pairs, "add":[i for i in range(len(sources)) if i not in used_source] if mode == "replace_layout" else [],
            "disable":[j for j in range(len(destinations)) if j not in used_destination] if mode != "matched_keep" else [],
            "ambiguous":ambiguous}


def apply_transfer(document, sources, frame, mode, allow_ambiguous=False, matching=None, *, reference_regions=None):
    """Mutate a transaction's working copy; raw evidence and target timing survive."""
    from .visual_frame_similarity import frame_parent_map
    preserve_style = frame["name"] in frame_parent_map(document)[0]
    destinations = frame_regions(document, frame)
    matching = validate_region_matching(REGION_MATCHING_DEFAULTS if matching is None else matching)
    # Chained layout copying retains sampled geometry for the next comparison;
    # copied text/review/layout still come from the updated preceding child.
    match_destinations = sampled_region_geometry(destinations, frame) if reference_regions is not None else destinations
    plan = transfer_plan(sources if reference_regions is None else reference_regions, match_destinations, mode, matching,
                         (document["source"]["width"],document["source"]["height"]))
    if plan["ambiguous"] and not allow_ambiguous:
        raise ValueError(f"{frame['name']}: ambiguous duplicate text regions require candidate review.")
    tracks = {track["id"]:track for track in document["tracks"]}
    history_time = datetime.now(timezone.utc).isoformat()
    changes = []
    source_ids = {source["id"] for source in sources}

    def copy_fields(source, target, layout):
        previous = copy.deepcopy(target)
        for key in TEXT_FIELDS:
            if key in source:
                target[key] = copy.deepcopy(source[key])
            else:
                target.pop(key, None)
        for key in ("dictionary_review", "translation_dictionary_review"):
            if key in source:
                target[key] = copy.deepcopy(source[key])
            else:
                target.pop(key, None)
        if layout:
            for key in LAYOUT_FIELDS:
                if key == "style" and preserve_style:
                    continue
                if key in source:
                    target[key] = copy.deepcopy(source[key])
                else:
                    target.pop(key,None)
            target["sample_background"] = True
        target.setdefault("review_history", []).append({"action":"frame-transfer", "time":history_time,
            "source_track_id":source["id"], "destination_frame":frame["name"], "mode":mode,
            "region_matching":dict(matching),
            "previous_text":previous.get("text"), "previous_enabled":previous.get("enabled"),
            "previous_bbox":previous.get("bbox")})

    for i,j in plan["pairs"]:
        source, destination = sources[i], destinations[j]
        if destination["id"] in source_ids:
            if mode == "replace_layout" and not tracks[destination["id"]].get("sample_background", False):
                target = tracks[destination["id"]]
                changes.append((target["id"], copy.deepcopy(target)))
                target["sample_background"] = True
                target.setdefault("review_history", []).append({
                    "action": "frame-transfer-background", "time": history_time,
                    "destination_frame": frame["name"], "mode": mode})
            continue  # The same continuous track already carries these edits.
        target = tracks[destination["id"]]
        if not transfer_changes(source,target,mode,preserve_style=preserve_style):
            continue
        changes.append((target["id"], copy.deepcopy(target)))
        copy_fields(source,target, mode == "replace_layout")
    for j in plan["disable"]:
        target = tracks[destinations[j]["id"]]
        if target["id"] in source_ids:
            continue
        if (not target["enabled"] and target["reviewed"] and target.get("review_status") == "rejected"
                and not target["review_reasons"]):
            continue
        changes.append((target["id"],copy.deepcopy(target)))
        target.update(enabled=False, reviewed=True, review_status="rejected", review_reasons=[])
        target.setdefault("review_history", []).append({"action":"frame-transfer-disable", "time":history_time,
                                                        "destination_frame":frame["name"], "mode":mode})
    for i in plan["add"]:
        source = sources[i]
        start = frame["timestamp"]
        interval = document.get("processing", {}).get("interval",1)
        end = min(document["source"]["duration"], start+interval)
        if end <= start:
            continue
        number = len(tracks)+1
        while f"tr-{number:06d}" in tracks:
            number += 1
        identifier = f"tr-{number:06d}"
        target = copy.deepcopy(source)
        for key in ("match_raw_text", "match_frame_name", "review_crop", "observations", "review_history", "automatic_discard",
                    "merged_from", "merged_into", "merge_hidden"):
            target.pop(key,None)
        target.update(id=identifier, start=start, end=end, raw_text="", review_image=frame.get("image"),
                      review_frame={"timestamp":start,"image":frame.get("image")},
                      observations=[{"timestamp":start,"sample_image":frame.get("image"),"raw_text":"", "bbox":source["bbox"]}])
        copy_fields(source,target,True)
        target["transfer_source_raw_text"] = source["match_raw_text"]
        document["tracks"].append(target)
        tracks[identifier] = target
        changes.append((identifier,None))
    return changes, plan
