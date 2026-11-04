"""Insert actual video samples between consecutive selected review frames."""

import copy
import re
from datetime import datetime, timezone
from pathlib import Path


def between_frame(document, left, right, existing):
    import av
    from fractions import Fraction
    origin = document["source"].get("time_origin", 0)
    midpoint = (left["timestamp"] + right["timestamp"]) / 2
    best = None
    with av.open(str(Path(document["source"]["path"]).expanduser().resolve())) as container:
        stream = container.streams.video[document["source"].get("video_stream", 0)]
        container.seek(max(0, int((origin + midpoint) / stream.time_base)), stream=stream, backward=True)
        for picture in container.decode(stream):
            if picture.pts is None:
                continue
            timestamp = round(float(picture.pts * picture.time_base) - origin, 3)
            if timestamp >= right["timestamp"]:
                break
            if timestamp <= left["timestamp"] or timestamp in existing:
                continue
            candidate = dict(timestamp=timestamp, pts=picture.pts, time_base=str(Fraction(picture.time_base)))
            if best is None or abs(timestamp - midpoint) < abs(best["timestamp"] - midpoint):
                best = candidate
            if timestamp >= midpoint:
                break
    return best


def add_midpoints(document, names, progress=lambda message: None, *, locate=between_frame):
    from .visual_rerun import selected_frames
    frames, selected = selected_frames(document, names)
    if len(selected) < 2:
        raise ValueError("Select at least two frames to add frames between them.")
    identifiers = [frame.get("id", "") for frame in frames] + [Path(frame["name"]).stem for frame in frames]
    number = max([int(match.group(1)) for value in identifiers if (match := re.fullmatch(r"f-(\d+)", value))] or [0])
    existing = {round(frame["timestamp"], 3) for frame in frames}
    additions = []
    for index, (left, right) in enumerate(zip(selected, selected[1:]), 1):
        progress(f"Finding intermediate frame {index}/{len(selected)-1}…")
        record = locate(document, left, right, existing)
        if record is None:
            continue
        number += 1
        identifier = f"f-{number:06d}"
        record.update(id=identifier, image=identifier + ".jpg", raw_texts=[], raw_text="", raw_text_length=0,
                      rerun_ocr=True, inserted_between=[left["name"], right["name"]])
        additions.append(record)
        existing.add(record["timestamp"])
    if not additions:
        raise ValueError("No unused video frames are available between the selected frames.")
    result = dict(document)
    records = copy.deepcopy(document.get("frame_ocr", {}).get("frames", []))
    # Legacy documents may have no independent frame inventory.
    recorded = {Path(frame.get("image") or frame["id"] + ".jpg").name for frame in records}
    for frame in frames:
        if frame["name"] not in recorded:
            records.append(dict(id=frame.get("id", Path(frame["name"]).stem), image=frame["name"],
                timestamp=frame["timestamp"], raw_texts=[], raw_text="", raw_text_length=0))
    result["frame_ocr"] = dict(document.get("frame_ocr", {"version": 1, "sort": "casefold_then_original", "separator": "\n"}),
                               frames=sorted([*records, *additions], key=lambda frame: frame["timestamp"]))
    return result, [frame["image"] for frame in additions]


def finish_insertion(original, expanded, selected, additions, fresh, config_path=None):
    from .visual_rerun import replace_frames
    from .visual_frame_similarity import group_similar_frames
    from .visual_regroup_ui import regroup_defaults
    from .backend_registry import read_config
    working, _ = replace_frames(expanded, additions, fresh)
    parameters = regroup_defaults(original, read_config(config_path))
    parameters.update(range_from=0, range_to=None)
    working = group_similar_frames(working, frame_names=set(selected) | set(additions), **parameters)
    review = working["processing"].setdefault("visual_review", {})
    review.setdefault("frame_insertions", []).append(dict(selected=list(selected), added=list(additions),
                                                        time=datetime.now(timezone.utc).isoformat()))
    return working, [("__visual_review_rerun__", copy.deepcopy(original))]
