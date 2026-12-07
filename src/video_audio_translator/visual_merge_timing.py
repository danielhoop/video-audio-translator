"""Partition automatic merge inputs when their visible constituents change."""

import copy
from bisect import bisect_left, bisect_right

from .visual_merge import rectangle_overlap_matches
from .visual_review_settings import merge_detection_overlap
from .visual_timeline import display_spans, stored_spans


def explicitly_reviewed(track):
    return track.get('reviewed') or track.get('manual_created') or any(
        item.get('action') in ('accepted', 'show-in-frame') for item in track.get('review_history', []))


def has_sample(times, start, end):
    index = bisect_left(times, start)
    return index < len(times) and times[index] < end


def suppress_unsampled_fragments(document):
    """Never publish boundary-only pieces as independent OCR detections."""
    if not any(track.get('merge_timing_source') for track in document['tracks']):
        return document
    from .visual_review import frame_index
    times = sorted({frame['timestamp'] for frame in frame_index(document)})
    if not times:
        return document
    updated = []
    changed = False
    for track in document['tracks']:
        spans = display_spans(track)
        if (track.get('merge_timing_source') and track.get('enabled', True) and spans
                and not explicitly_reviewed(track) and not track.get('merged_from')
                and not any(has_sample(times, start, end) for start, end in spans)):
            track = dict(track, enabled=False, reviewed=True, done=True, review_status='rejected',
                         auto_rejection_review=False, review_reasons=[],
                         automatic_discard={'reason': 'unsampled-timing-fragment',
                                            'source_id': track['merge_timing_source']})
            track.pop('_translation_request', None)
            changed = True
        updated.append(track)
    if not changed:
        return document
    result = dict(document, tracks=updated)
    result.pop('frame_text_lengths', None)
    return result


def overlap_components(spans, boxes, setting):
    """Connect tracks that can overlap in both time and position."""
    parent = list(range(len(spans)))

    def root(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    events = sorted((time, kind, index) for index, windows in enumerate(spans)
                    for start, end in windows for time, kind in ((start, 1), (end, 0)))
    active = set()
    for _, kind, index in events:
        if not kind:
            active.discard(index)
            continue
        for other in active:
            if root(index) == root(other):
                continue
            if any(rectangle_overlap_matches(left, right, setting) for left in boxes[index] for right in boxes[other]):
                parent[root(index)] = root(other)
        active.add(index)
    components = {}
    for index in range(len(spans)):
        components.setdefault(root(index), []).append(index)
    return components.values()


def partition_merge_timing(document):
    """Keep original tracks as history and merge only co-visible fragments.

    Co-visible merge candidates share temporal boundaries. A long-lived word
    is therefore available independently in each shorter neighboring label,
    rather than extending the whole first merge into the next label's window.
    """
    from .visual_merge import contained_merge_candidates
    from .visual_review import frame_index
    contained = contained_merge_candidates(document)
    tracks = [track for track in document["tracks"] if (track.get("enabled", True) or track['id'] in contained)
              and not track.get("merge_hidden") and not track.get("copy_backup")]
    spans = [tuple(display_spans(track)) for track in tracks]
    boxes = [list(dict.fromkeys([tuple(track["bbox"]), *[
        tuple(item["bbox"]) for item in track.get("observations", []) if item.get("bbox")
        and not track.get("reviewed") and not track.get("manual_created")]])) for track in tracks]
    components = overlap_components(spans, boxes, merge_detection_overlap(document))
    boundaries = {}
    for members in components:
        if len({spans[index] for index in members}) <= 1:
            continue
        times = sorted({time for index in members for span in spans[index] for time in span})
        boundaries.update((tracks[index]["id"], times) for index in members)
    if not boundaries:
        return suppress_unsampled_fragments(document)
    frames = sorted({frame['timestamp'] for frame in frame_index(document)})

    # Allocate in constant time per fragment while respecting legacy IDs.
    from .visual_ids import next_numbered_id
    number = int(next_numbered_id(document["tracks"], "t").split("-")[1])
    updated = []
    for original in document["tracks"]:
        times = boundaries.get(original["id"])
        if times is None:
            updated.append(original)
            continue
        pieces = []
        for start, end in display_spans(original):
            cuts = [start, *times[bisect_right(times, start):bisect_left(times, end)], end]
            pieces.extend(zip(cuts, cuts[1:]))
        if len(pieces) <= 1:
            updated.append(original)
            continue
        if frames and original.get('enabled', True) and not explicitly_reviewed(original):
            pieces = [(start, end) for start, end in pieces if has_sample(frames, start, end)]
        # Route each recorded sample to its half-open piece once. Long-lived
        # tracks can have many observations as well as many short-lived neighbors.
        starts = [start for start, _ in pieces]
        observations = [[] for _ in pieces]
        for observation in original.get("observations", []):
            stamp = observation["timestamp"]
            index = bisect_right(starts, stamp) - 1
            if index >= 0 and stamp < pieces[index][1]:
                observations[index].append(observation)
        template = {key: value for key, value in original.items() if key != "observations"}
        fragments = []
        for (start, end), samples in zip(pieces, observations):
            track = copy.deepcopy(dict(template, observations=samples))
            track.update(id=f"t-{number:06d}", start=start, end=end,
                         display_spans=stored_spans([(start, end)]), merge_timing_source=original["id"])
            number += 1
            track.pop("merged_into", None)
            track.pop('merge_timing_partitions', None)
            track.pop('harmonization', None)
            if original.get('merged_from'):
                # The historical parent keeps ownership of its original children.
                # Each time slice is a normal candidate whose source remains
                # recoverable through merge_timing_source.
                track.pop('merged_from', None)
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
    return suppress_unsampled_fragments(result)
