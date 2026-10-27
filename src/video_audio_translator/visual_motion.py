"""Text-first, exclusive sample matching and linear motion in video pixels."""

import math
import re
from bisect import bisect_right


def distance_percent(value):
    value = float(value)
    if not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError("Text motion distance must be between 0 and 100 percent.")
    return value


def normalize_breaks(text):
    # Preserve case and other characters; a wrapped line is a word separator.
    return re.sub(r"[ \t]*(?:\r\n|[\n\r\v\f\x85\u2028\u2029])+[ \t]*", " ", text)


def match_elements(left, right, threshold=3.0, *, dimensions, max_position_percent=15.0):
    from .visual_transfer import bounded_levenshtein

    threshold = distance_percent(threshold)
    max_position_percent = distance_percent(max_position_percent)
    if len(dimensions) != 2 or any(not math.isfinite(value) or value <= 0 for value in dimensions):
        raise ValueError("Motion matching requires positive video dimensions.")
    limits = [value * max_position_percent / 100 for value in dimensions]
    candidates = []
    for i, source in enumerate(left):
        a = normalize_breaks(source["text"])
        if not a.strip():
            continue
        for j, target in enumerate(right):
            delta = [abs(source["bbox"][axis] - target["bbox"][axis]) for axis in (0, 1)]
            if any(value > limit for value, limit in zip(delta, limits)):
                continue
            b = normalize_breaks(target["text"])
            if not b.strip():
                continue
            if threshold == 0:
                if a != b:
                    continue
                relative = 0.0
            else:
                average = (len(a) + len(b)) / 2
                limit = math.floor(threshold * average / 100 + 1e-10)
                edits = bounded_levenshtein(a, b, limit)
                if edits > limit:
                    continue
                relative = edits / average * 100
            spatial = sum(value ** 2 for value in delta)
            candidates.append((relative, spatial, i, j))
    used_left, used_right, pairs = set(), set(), []
    for relative, spatial, i, j in sorted(candidates):
        if i not in used_left and j not in used_right:
            pairs.append((i, j, relative))
            used_left.add(i)
            used_right.add(j)
    return pairs


class TextMotion:
    def __init__(self, document, threshold=3.0, *, max_position_percent=None, enabled=True):
        from .visual_review import frame_index

        self.threshold = distance_percent(threshold)
        if max_position_percent is None:
            max_position_percent = document.get("processing", {}).get("settings", {}).get(
                "text_motion_max_position_percent", 15.0)
        self.max_position_percent = distance_percent(max_position_percent)
        self.records = {}
        self.anchors = {}
        self.incoming = {}
        self.departures = {}
        tracks = {track["id"]: track for track in document["tracks"]}
        self.dimensions = document["source"]["width"], document["source"]["height"]
        self.starts, self.anchor_times, self.static_changes = {}, {}, {}
        if not enabled:
            return
        observations = {identifier: {item["timestamp"]: item for item in track.get("observations", [])}
                        for identifier, track in tracks.items()}
        initial_boxes = {identifier: next(iter(items.values())).get("bbox", tracks[identifier]["bbox"])
                         for identifier, items in observations.items() if items}

        def regions(frame):
            from .visual_timeline import hidden_at
            result = []
            for identifier in frame["track_ids"]:
                track = tracks[identifier]
                if track.get("harmonization") or track.get("geometry_stabilization"):
                    continue  # These elements deliberately retain one static box.
                if not track.get("enabled", True) or track.get("merge_hidden") or track.get("copy_backup"):
                    continue
                if hidden_at(track, frame["timestamp"]):
                    continue
                observation = observations[identifier].get(frame["timestamp"])
                # A backdated track start is not a detection in this sample.
                if observation is None and observations[identifier] and not track.get("sample_background"):
                    continue
                box = observation.get("bbox", track["bbox"]) if observation and not track.get("manual_created") else track["bbox"]
                if observation and not track.get("manual_created"):
                    reference = initial_boxes[identifier]
                    dx, dy = track["bbox"][0] - reference[0], track["bbox"][1] - reference[1]
                    box = [box[0]+dx, box[1]+dy, box[2]+dx, box[3]+dy]
                text = track["text"]
                if observation and text == track.get("raw_text"):
                    text = observation.get("raw_text", text)
                result.append(dict(id=identifier, text=text, bbox=box))
                self.anchors.setdefault(identifier, []).append((frame["timestamp"], *box[:2]))
            return result

        frames = frame_index(document)
        previous = regions(frames[0]) if frames else []
        for before, after in zip(frames, frames[1:]):
            following = regions(after)
            start, end = before["timestamp"], after["timestamp"]
            if end > start:
                for i, j, relative in match_elements(previous, following, self.threshold,
                        dimensions=self.dimensions, max_position_percent=self.max_position_percent):
                    source, target = previous[i], following[j]
                    self.records.setdefault(source["id"], []).append((
                        start, end, *source["bbox"][:2], *target["bbox"][:2], target["id"], relative))
                    if target["id"] not in {item["id"] for item in previous}:
                        self.incoming.setdefault(target["id"], []).append((start, end))
                    if source["id"] not in {item["id"] for item in following}:
                        self.departures.setdefault(source["id"], []).append(end)
            previous = following
        self.starts = {identifier: [record[0] for record in records] for identifier, records in self.records.items()}
        self.anchor_times = {identifier: [item[0] for item in items] for identifier, items in self.anchors.items()}
        self.static_changes = {}
        for identifier in self.anchors.keys() | self.records.keys():
            changes = set()
            previous = None
            for timestamp, x, y in self.anchors.get(identifier, []):
                if previous != (x, y):
                    changes.add(timestamp)
                previous = x, y
            for start, end, x0, y0, x1, y1, *_ in self.records.get(identifier, []):
                if (x0, y0) != (x1, y1):
                    changes.update((start, end))
            self.static_changes[identifier] = sorted(changes)

    def rebased(self, offset):
        """Keep all surrounding anchors when evaluating a selected video window."""
        from copy import copy
        result = copy(self)
        result.records = {identifier: [(r[0]-offset, r[1]-offset, *r[2:]) for r in records]
                          for identifier, records in self.records.items()}
        result.anchors = {identifier: [(r[0]-offset, *r[1:]) for r in records]
                          for identifier, records in self.anchors.items()}
        result.incoming = {identifier: [(a-offset, b-offset) for a, b in records]
                           for identifier, records in self.incoming.items()}
        for name in ("departures", "starts", "anchor_times", "static_changes"):
            setattr(result, name, {identifier: [stamp-offset for stamp in records]
                                  for identifier, records in getattr(self, name).items()})
        return result

    def static_until(self, track, timestamp):
        identifier = track["id"]
        records = self.records.get(identifier, [])
        index = bisect_right(self.starts.get(identifier, []), timestamp)-1
        if index >= 0:
            start, end, x0, y0, x1, y1, *_ = records[index]
            if start <= timestamp < end and (x0, y0) != (x1, y1):
                return timestamp
        changes = self.static_changes.get(identifier, [])
        following = bisect_right(changes, timestamp)
        return changes[following] if following < len(changes) else math.inf

    def timeline(self, track):
        from .visual_timeline import display_spans, merge_spans, subtract_spans, stored_spans
        records = self.records.get(track["id"], [])
        incoming = self.incoming.get(track["id"], [])
        if not records and not incoming:
            return track
        spans = merge_spans([*display_spans(track, include_hidden=True), *[(r[0], r[1]) for r in records]])
        spans = subtract_spans(spans, incoming)
        for end in self.departures.get(track["id"], []):
            next_observation = next((stamp for stamp in self.anchor_times.get(track["id"], []) if stamp > end), track["end"])
            spans = subtract_spans(spans, [(end, next_observation)])
        return dict(track, display_spans=stored_spans(spans))

    def position(self, track, timestamp):
        records = self.records.get(track["id"], [])
        index = bisect_right(self.starts.get(track["id"], []), timestamp) - 1
        if index >= 0:
            start, end, x0, y0, x1, y1, _, _ = records[index]
            if start <= timestamp < end:
                fraction = (timestamp - start) / (end - start)
                return x0 + fraction * (x1 - x0), y0 + fraction * (y1 - y0)
        anchor = bisect_right(self.anchor_times.get(track["id"], []), timestamp) - 1
        return self.anchors[track["id"]][anchor][1:] if anchor >= 0 else None

    def move(self, track, timestamp):
        position = self.position(track, timestamp)
        if position is None:
            return track
        box = track["bbox"]
        x = max(0, min(self.dimensions[0] - (box[2] - box[0]), position[0]))
        y = max(0, min(self.dimensions[1] - (box[3] - box[1]), position[1]))
        dx, dy = x - box[0], y - box[1]
        if not dx and not dy:
            return track
        return dict(track, bbox=[box[0]+dx, box[1]+dy, box[2]+dx, box[3]+dy],
                    polygon=[[px+dx, py+dy] for px, py in track["polygon"]], sample_background=True,
                    _motion_offset=(dx, dy))


def shifted_layout(layout, dx, dy):
    result = dict(layout)
    for key in ("bbox", "original_bbox", "erase_bbox", "fit_bbox"):
        if key in result:
            box = result[key]
            result[key] = [box[0]+dx, box[1]+dy, box[2]+dx, box[3]+dy]
    return result


def window_tracks(tracks, offset, duration):
    """Clip already prepared motion/visibility spans without rebuilding motion."""
    from .visual_timeline import display_spans, stored_spans

    def clipped(spans):
        return [(max(0, start-offset), min(duration, end-offset)) for start, end in spans
                if max(0, start-offset) < min(duration, end-offset)]

    result = []
    for track in tracks:
        spans = clipped(display_spans(track, include_hidden=True))
        if not spans:
            continue
        selected = dict(track, start=max(0, track["start"]-offset),
                        end=min(duration, track["end"]-offset), display_spans=stored_spans(spans))
        if selected["end"] <= selected["start"]:
            selected["start"], selected["end"] = spans[0][0], spans[-1][1]
        if "hidden_spans" in track:
            selected["hidden_spans"] = stored_spans(clipped((s["start"], s["end"]) for s in track["hidden_spans"]))
        result.append(selected)
    return result
