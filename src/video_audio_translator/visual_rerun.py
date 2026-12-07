"""Fresh selected-frame OCR through the movie pipeline, with isolated replacement."""

import copy
import json
import tempfile
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace


def selected_frames(document, names):
    from .visual_review import frame_index
    names = set(names)
    frames = frame_index(document)
    selected = [frame for frame in frames if frame["name"] in names]
    if not names or len(selected) != len(names):
        raise ValueError("Select recorded frames to rerun OCR.")
    return frames, selected


def recognize_frames(document, names, config_path=None, progress=lambda message: None):
    """Reuse movie OCR, retries, rotation, tracking, merges and harmonization."""
    from .backend_registry import backend_class, read_config
    from .video_translation import analyze_video
    from .visual_transfer_ui import original_frame_image
    from .visual_timeline import frame_window
    from .visual_text import settings_from_config, DEFAULT_OCR_INCLUDE
    from .visual_merge_cli import auto_merge_document
    from .visual_harmonization import harmonize_document, settings_for
    from .visual_frame_similarity import group_similar_frames
    from .visual_regroup_ui import regroup_defaults

    frames, chosen = selected_frames(document, names)
    identity = document.get("processing", {}).get("ocr_identity", {})
    definition = identity.get("model")
    if not definition or not identity.get("files"):
        raise ValueError("This JSON has no recorded OCR model. Run movie OCR first.")
    model = definition["model"]
    model_path = Path(identity["files"][0]["path"]).parent
    adapter = backend_class("ocr", definition["name"], config_path, model=model)
    adapter = type("RecordedFrameOCR", (adapter,), {"configuration": definition})
    config = read_config(config_path)
    processing = document["processing"]
    settings = dict(settings_from_config(config), **processing.get("settings", {}))
    review = processing.get("visual_review", {})
    options = identity.get("options", {})
    args = SimpleNamespace(config_path=config_path, auto_install=False, resume=False,
        invocation="Review: Rerun OCR", source_language=document["source_language"],
        secondary_source_language=document.get("secondary_source_language"),
        video_stream=document["source"].get("video_stream", 0),
        video_translation_interval=processing.get("interval", 1),
        ocr_min_length=processing.get("ocr_min_length", 3),
        ocr_include=processing.get("ocr_include", DEFAULT_OCR_INCLUDE),
        ocr_include_stage=processing.get("ocr_include_stage", "single"),
        ocr_auto_concat=processing.get("ocr_auto_concat", True),
        ocr_rotation=",".join(map(str, processing.get("ocr_rotation", [90, 270]))) or "none",
        ocr_save_review_frames="none", ocr_threads=options.get("threads", 4),
        ocr_backend_option=[f"{key}={json.dumps(value)}" for key, value in options.items()],
        auto_merge=review.get("auto_merge", True), merge_auto_translate=False,
        ocr_auto_merge_horizontal_overlap=review.get("merge_overlap", {}).get("horizontal", "-1.2%"),
        ocr_auto_merge_vertical_overlap=review.get("merge_overlap", {}).get("vertical", "-1.2%"),
        merge_remove_hyphen=review.get("merge_text", {}).get("remove_hyphen", True),
        merge_dictionary_check=review.get("merge_text", {}).get("dictionary_check_after_removal", True))
    origin = document["source"].get("time_origin", 0)

    def samples():
        for number, frame in enumerate(chosen, 1):
            progress(f"Rerunning OCR {number}/{len(chosen)}: {frame['name']}")
            image = original_frame_image(document, frame)
            yield SimpleNamespace(pts=frame.get("pts", round((origin + frame["timestamp"]) * 1000000)),
                time_base=Fraction(frame["time_base"]) if frame.get("time_base") else Fraction(1, 1000000),
                to_image=lambda image=image: image,
                format=SimpleNamespace(components=[SimpleNamespace(bits=8)]),
                review_timestamp=frame["timestamp"], review_end=frame_window(document, frames, frame["name"])[1],
                review_name=frame["name"], review_id=frame.get("id", Path(frame["name"]).stem))

    # Temporary caches/crops never replace the user's saved images or cache.
    with tempfile.TemporaryDirectory(prefix="visual-rerun-") as temporary:
        merge_results = {}
        fresh = analyze_video(args, Path(document["source"]["path"]), Path(temporary) / "rerun.json",
            model, model_path, settings, processing.get("glossary", {}), review_samples=samples(),
            review_origin=origin, adapter_override=adapter, merge_results=merge_results)
        fresh["source"] = copy.deepcopy(document["source"])
        fresh["processing"]["visual_review"] = {key: copy.deepcopy(value) for key, value in review.items()
                                                 if key not in ("similar_frame_groups", "former_parents")}
        if "text_harmonization" in review:
            fresh["processing"]["visual_review"]["text_harmonization"] = {
                "settings": copy.deepcopy(review["text_harmonization"].get("settings", {}))}
        progress("Merging and tracking newly recognized text…")
        fresh = auto_merge_document(fresh, args, merge_results=merge_results)
        if review.get("text_harmonization", {}).get("enabled", True):
            fresh = harmonize_document(fresh, **settings_for(config=config, document=document))
        from .visual_containment import hide_regions_inside_merges
        fresh = hide_regions_inside_merges(fresh)
        for track in fresh["tracks"]:
            track.pop("review_crop", None)
        progress("Identifying families among selected frames…")
        parameters = regroup_defaults(document, config)
        parameters.update(range_from=0, range_to=None)
        return group_similar_frames(fresh, **parameters)


def replace_frames(document, names, fresh):
    """Replace selected windows only; return one complete undoable transaction."""
    from .visual_timeline import display_spans, frame_window, merge_spans, stored_spans, subtract_spans
    from .visual_frame_text import update_frame_text_lengths
    from .video_translation import validate_visual
    from .visual_ids import next_numbered_id

    frames, chosen = selected_frames(document, names)
    names = {frame["name"] for frame in chosen}
    windows = merge_spans(frame_window(document, frames, frame["name"]) for frame in chosen)
    result = dict(document, processing=copy.deepcopy(document["processing"]))
    review = result["processing"].setdefault("visual_review", {})
    groups = []
    order = {frame["name"]: frame["timestamp"] for frame in frames}
    for group in review.get("similar_frame_groups", []):
        members = list(dict.fromkeys([group["parent_frame"], *group.get("child_frames", [])]))
        remaining = [name for name in members if name not in names]
        if len(remaining) == len(members):
            groups.append(group)
        elif len(remaining) > 1:
            parent = group["parent_frame"] if group["parent_frame"] in remaining else min(remaining, key=order.get)
            groups.append(dict(group, parent_frame=parent, family_id=parent,
                child_frames=[name for name in remaining if name != parent], similar_frames=remaining))
    former = review.get("former_parents", {})
    if former:
        review["former_parents"] = {name: parent for name, parent in former.items() if name not in names}
    tracks = []
    removed = set()
    for before in document["tracks"]:
        # Dormant constituents/backups still belong to the selected frame and
        # must not reappear on a later split or undo of an unrelated edit.
        raw = {key: value for key, value in before.items() if key not in ("merge_hidden", "copy_backup")}
        spans = display_spans(raw, include_hidden=True)
        remaining = subtract_spans(spans, windows)
        if spans and remaining == spans:
            tracks.append(before)
            continue
        if not remaining and spans:
            removed.add(before["id"])
            continue
        if not spans:
            observations = before.get("observations", [])
            if observations and all(any(a <= item["timestamp"] < b for a, b in windows) for item in observations):
                removed.add(before["id"])
                continue
            tracks.append(before)
            continue
        track = copy.deepcopy(before)
        track["display_spans"] = stored_spans(remaining)
        # Motion must not reconstruct removed visibility from its OCR anchors.
        hidden = [(span["start"], span["end"]) for span in track.get("hidden_spans", [])]
        track["hidden_spans"] = stored_spans(merge_spans([*hidden, *windows]))
        tracks.append(track)
    # Retain any dormant source still needed for splitting a surviving merge.
    required = {identifier for track in tracks for identifier in track.get("merged_from", [])}
    while required.intersection(removed):
        restored = [track for track in document["tracks"] if track["id"] in required.intersection(removed)]
        for before in restored:
            track = copy.deepcopy(before)
            track["display_spans"] = []
            tracks.append(track)
            removed.remove(track["id"])
            required.update(track.get("merged_from", []))
    # Allocate against all historical IDs, including those removed in this action.
    allocated = list(document["tracks"])
    mapping = {}
    for track in fresh["tracks"]:
        prefix = "me" if track.get("merged_from") else "mn" if track.get("manual_created") else "t"
        identifier = next_numbered_id(allocated, prefix)
        allocated.append({"id": identifier})
        mapping[track["id"]] = identifier
    old_report = review.get("text_harmonization", {})
    fresh_report = fresh.get("processing", {}).get("visual_review", {}).get("text_harmonization", {})
    group_mapping = {}
    maximum = max([int(group["group_id"][1:]) for group in old_report.get("groups", [])
                   if str(group.get("group_id", "")).startswith("H") and group["group_id"][1:].isdigit()] or [0])
    for group in fresh_report.get("groups", []):
        if group.get("group_id"):
            maximum += 1
            group_mapping[group["group_id"]] = f"H{maximum}"

    def remap(value, key=""):
        if isinstance(value, dict):
            return {(mapping.get(name, name) if key in ("original_states", "applied_states") else name):
                    remap(item, name) for name, item in value.items()}
        if isinstance(value, list):
            return [remap(item, key) for item in value]
        if isinstance(value, str):
            if key == "group_id":
                return group_mapping.get(value, value)
            if key in ("id", "track_id", "source_track_id", "root_id", "source_ids", "member_ids",
                       "track_ids", "suppressed_ids", "disabled_element_ids"):
                return mapping.get(value, value)
        return value

    for before in fresh["tracks"]:
        track = copy.deepcopy(before)
        track["id"] = mapping[track["id"]]
        track["rerun_ocr"] = True
        for key in ("merged_into", "harmonized_into", "merge_timing_source"):
            if key in track:
                track[key] = mapping.get(track[key], track[key])
        if "merged_from" in track:
            track["merged_from"] = [mapping[value] for value in track["merged_from"]]
        if "merge_timing_partitions" in track:
            track["merge_timing_partitions"] = [mapping[value] for value in track["merge_timing_partitions"]]
        for key in ("review_history", "harmonization", "geometry_stabilization"):
            if key in track:
                track[key] = remap(track[key])
        raw = {key: value for key, value in track.items() if key not in ("merge_hidden", "copy_backup")}
        clipped = [(max(a, c), min(b, d)) for a, b in display_spans(raw, include_hidden=True)
                   for c, d in windows if max(a, c) < min(b, d)]
        track["display_spans"] = stored_spans(merge_spans(clipped))
        if track.get("enabled", True) and track.get("text") and document.get("target_language") and not track.get("merge_hidden"):
            import uuid
            track["_translation_request"] = uuid.uuid4().hex
            track["translation_status"] = "needs-translation"
        tracks.append(track)
    result["tracks"] = tracks
    if old_report or fresh_report:
        report = copy.deepcopy(old_report)
        for key in ("groups", "stabilizations"):
            kept = []
            for before in old_report.get(key, []):
                if before["root_id"] in removed:
                    continue
                group = copy.deepcopy(before)
                for field in ("member_ids", "disabled_element_ids"):
                    if field in group:
                        group[field] = [value for value in group[field] if value not in removed]
                for field in ("original_states", "applied_states"):
                    if field in group:
                        group[field] = {identifier: state for identifier, state in group[field].items() if identifier not in removed}
                kept.append(group)
            report[key] = [*kept, *[remap(group) for group in fresh_report.get(key, [])]]
        report.setdefault("version", fresh_report.get("version", 1))
        report.setdefault("settings", fresh_report.get("settings", {}))
        review["text_harmonization"] = report
    groups.extend(copy.deepcopy(fresh.get("processing", {}).get("visual_review", {}).get("similar_frame_groups", [])))
    review["similar_frame_groups"] = groups
    review.setdefault("ocr_reruns", []).append({"frames": sorted(names), "time": datetime.now(timezone.utc).isoformat()})
    records = {Path(frame.get("image") or frame["id"] + ".jpg").name: frame
               for frame in document.get("frame_ocr", {}).get("frames", [])}
    for frame in fresh.get("frame_ocr", {}).get("frames", []):
        name = Path(frame.get("image") or frame["id"] + ".jpg").name
        record = dict(records.get(name, {}))
        record.update(copy.deepcopy(frame))
        record["rerun_ocr"] = True
        records[name] = record
    # Preserve empty old samples as part of the stable frame inventory.
    for frame in frames:
        if frame["name"] not in records:
            records[frame["name"]] = dict(id=frame.get("id", Path(frame["name"]).stem),
                timestamp=frame["timestamp"], image=frame["name"], raw_texts=[], raw_text="", raw_text_length=0)
    result["frame_ocr"] = dict(document.get("frame_ocr", {"version": 1, "sort": "casefold_then_original", "separator": "\n"}),
                               frames=sorted(records.values(), key=lambda frame: frame["timestamp"]))
    validate_visual(result)
    result = update_frame_text_lengths(result)
    return result, [("__visual_review_rerun__", copy.deepcopy(document))]
