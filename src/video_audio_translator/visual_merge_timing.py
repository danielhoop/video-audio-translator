"""Partition automatic merge inputs when their visible constituents change."""

import copy
from bisect import bisect_left, bisect_right

from .visual_merge import rectangle_overlap_matches
from .visual_review_settings import merge_detection_overlap
from .visual_timeline import display_spans, stored_spans


def partition_merge_timing(document):
    """Keep original tracks as history and merge only co-visible fragments.

    Spatially connected candidates share temporal boundaries. A long-lived word
    is therefore available independently in each shorter neighboring label,
    rather than extending the whole first merge into the next label's window.
    """
    from .visual_merge import contained_merge_candidates
    contained = contained_merge_candidates(document)
    tracks = [track for track in document["tracks"] if (track.get("enabled", True) or track['id'] in contained)
              and not track.get("merge_hidden") and not track.get("copy_backup")]
    spans = [tuple(display_spans(track)) for track in tracks]
    boxes = [list(dict.fromkeys([tuple(track["bbox"]), *[
        tuple(item["bbox"]) for item in track.get("observations", []) if item.get("bbox")
        and not track.get("reviewed") and not track.get("manual_created")]])) for track in tracks]
    parent = list(range(len(tracks)))

    def root(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    setting = merge_detection_overlap(document)
    events = sorted((time, kind, index) for index, windows in enumerate(spans)
                    for start, end in windows for time, kind in ((start, 1), (end, 0)))
    active = set()
    for _, kind, index in events:
        if not kind:
            active.discard(index)
            continue
        for other in active:
            if any(rectangle_overlap_matches(left, right, setting) for left in boxes[index] for right in boxes[other]):
                parent[root(index)] = root(other)
        active.add(index)
    components = {}
    for index in range(len(tracks)):
        components.setdefault(root(index), []).append(index)
    boundaries = {}
    for members in components.values():
        if len({spans[index] for index in members}) <= 1:
            continue
        times = sorted({time for index in members for span in spans[index] for time in span})
        boundaries.update((tracks[index]["id"], times) for index in members)
    if not boundaries:
        return document

    # Allocate in constant time per fragment while respecting legacy IDs.
    from .visual_ids import next_numbered_id
    number = int(next_numbered_id(document["tracks"], "t").split("-")[1])
    updated = []
    for original in document["tracks"]:
        times = boundaries.get(original["id"])
        if times is None or original.get("merged_from"):
            updated.append(original)
            continue
        pieces = []
        for start, end in display_spans(original):
            cuts = [start, *times[bisect_right(times, start):bisect_left(times, end)], end]
            pieces.extend(zip(cuts, cuts[1:]))
        if len(pieces) <= 1:
            updated.append(original)
            continue
        fragments = []
        for start, end in pieces:
            track = copy.deepcopy(original)
            track.update(id=f"t-{number:06d}", start=start, end=end,
                         display_spans=stored_spans([(start, end)]), merge_timing_source=original["id"])
            number += 1
            track.pop("merged_into", None)
            track["observations"] = [item for item in track.get("observations", []) if start <= item["timestamp"] < end]
            if track["observations"]:
                observation = track["observations"][0]
                box = observation.get("bbox", original["bbox"])
                previous = original["bbox"]
                if box != previous and not original.get("manual_created") and not original.get("reviewed"):
                    # A tracked word may move slightly between samples. Use
                    # this fragment's observed position for merge adjacency.
                    def move_polygon(polygon):
                        return [[box[0] + (x-previous[0]) * (box[2]-box[0]) / (previous[2]-previous[0]),
                                 box[1] + (y-previous[1]) * (box[3]-box[1]) / (previous[3]-previous[1])]
                                for x, y in polygon]
                    track["bbox"] = list(box)
                    track["polygon"] = move_polygon(track["polygon"])
                    for line in track.get("lines", []):
                        line["polygon"] = move_polygon(line["polygon"])
                    track["sample_background"] = True
                track["review_frame"] = {key: value for key, value in observation.items()
                                         if key in ("timestamp", "pts", "time_base")}
                track["review_frame"]["image"] = observation.get("sample_image")
                track["review_image"] = observation.get("sample_image")
            fragments.append(track)
        updated.append(dict(copy.deepcopy(original), merge_hidden=True,
                            merge_timing_partitions=[track["id"] for track in fragments]))
        updated.extend(fragments)
    result = dict(document, tracks=updated)
    result.pop("frame_text_lengths", None)
    return result
