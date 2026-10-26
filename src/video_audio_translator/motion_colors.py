"""Sample source pictures at motion endpoints; interpolate RGB during export."""

from bisect import bisect_right
from collections import defaultdict
from fractions import Fraction

from .visual_text import readable_colors


def color_style(color, settings):
    palette = [tuple(bytes.fromhex(value[1:])) for value in settings["foreground_palette"]]
    background, foreground, ratio, fallback = readable_colors(color, palette, settings["minimum_contrast"])
    return {"background": background, "foreground": foreground, "contrast": ratio,
            "color_fallback": fallback, "method": "motion-anchor-rgb-interpolation"}


def combined_style(styles, settings):
    if len(styles) == 1:
        return styles[0]
    import numpy as np
    return color_style(np.median([style["background"] for style in styles], axis=0).astype(int).tolist(), settings)


class MotionColors:
    def __init__(self, records=None):
        self.records = records or {}
        self.starts = {identifier: [record[0] for record in records] for identifier, records in self.records.items()}

    def styles_at(self, timestamp, identifiers, settings):
        result = {}
        for identifier in identifiers:
            index = bisect_right(self.starts.get(identifier, []), timestamp)-1
            if index < 0:
                continue
            start, end, left, right = self.records[identifier][index]
            if start <= timestamp < end:
                fraction = (timestamp-start)/(end-start)
                color = [round(a+(b-a)*fraction) for a, b in zip(left, right)]
                result[identifier] = color_style(color, settings)
        return result


def positioned_track(track, position, dimensions):
    """Use exactly the same bounds and translation as TextMotion.move."""
    box = track["bbox"]
    x = max(0, min(dimensions[0]-(box[2]-box[0]), position[0]))
    y = max(0, min(dimensions[1]-(box[3]-box[1]), position[1]))
    dx, dy = x-box[0], y-box[1]
    return dict(track, bbox=[box[0]+dx, box[1]+dy, box[2]+dx, box[3]+dy],
                polygon=[[px+dx, py+dy] for px, py in track["polygon"]], sample_background=True)


def anchor_pictures(media, origin, timestamps):
    """Decode forward between nearby anchors; seek across gaps. Keep one picture.

    Sampling takes place before rendering. Only the requested pictures become RGB;
    intervening pictures are decoded as needed by the source codec, never retained.
    An endpoint at media end uses the final source picture.
    """
    import av
    from .visual_text import validate_picture

    with av.open(str(media)) as video:
        stream = video.streams.video[0]
        stream.codec_context.thread_count = 1
        iterator, current, stamp = None, None, None
        for timestamp in sorted(timestamps):
            requested = origin + Fraction(str(timestamp))
            if iterator is None or (stamp is not None and requested-stamp > 2):
                video.seek(int(requested/stream.time_base), stream=stream, backward=True)
                iterator = video.decode(stream)
            while stamp is None or stamp < requested:
                frame = next(iterator, None)
                if frame is None:
                    break
                validate_picture(frame)
                if frame.pts is None or frame.time_base is None:
                    raise ValueError("Cannot sample motion colors without video frame timestamps.")
                current, stamp = frame, frame.pts*frame.time_base
            if current is None:
                raise ValueError("No source picture available for motion color sampling.")
            yield timestamp, current.to_image()


def prepare_motion_colors(media, origin, motion, tracks, intervals, settings, *,
                          sampling_tracks=None, sampling_intervals=None):
    """Build small, serializable RGB endpoint tables shared by all workers."""
    from .visual_render import frame_sampled_tracks

    visible = defaultdict(list)
    for start, end, identifier in intervals:
        if start < end and identifier in tracks:
            visible[identifier].append((start, end))
    sampling_tracks = tracks if sampling_tracks is None else sampling_tracks
    group_windows = defaultdict(list)
    for start, end, identifier in intervals if sampling_intervals is None else sampling_intervals:
        if start < end and identifier in sampling_tracks:
            group_windows[identifier].append((start, end))
    requests, paths = defaultdict(list), {}
    for identifier, windows in visible.items():
        track = tracks[identifier]
        for index, record in enumerate(motion.records.get(identifier, [])):
            start, end, x0, y0, x1, y1, *_ = record
            if end <= start or not any(max(start, a) < min(end, b) for a, b in windows):
                continue
            left = positioned_track(track, (x0, y0), motion.dimensions)
            right = positioned_track(track, (x1, y1), motion.dimensions)
            if left["bbox"] == right["bbox"]:
                continue
            paths[identifier, index] = [start, end, None, None]
            requests[start].append((identifier, index, 0, left))
            requests[end].append((identifier, index, 1, right))
    from .visual_timeline import merge_spans
    events = sorted((stamp, change, identifier) for identifier, windows in group_windows.items()
                    for start, end in merge_spans(windows) for stamp, change in ((start, 1), (end, -1)))
    active, next_event = set(), 0
    for timestamp, image in anchor_pictures(media, origin, requests) if requests else ():
        while next_event < len(events) and events[next_event][0] < timestamp:
            _, change, identifier = events[next_event]
            active.add(identifier) if change == 1 else active.discard(identifier)
            next_event += 1
        before = active.copy()
        while next_event < len(events) and events[next_event][0] <= timestamp:
            _, change, identifier = events[next_event]
            active.add(identifier) if change == 1 else active.discard(identifier)
            next_event += 1
        for identifier, index, side, endpoint in requests[timestamp]:
            # At a source track's departure, use its just-before-end group, while
            # sampling its exact final position on the target anchor picture.
            others = [motion.move(sampling_tracks[other], timestamp) for other in sorted(before if side else active)
                      if other != identifier]
            sampled = frame_sampled_tracks([endpoint, *others], image, motion.dimensions, settings)
            paths[identifier, index][side+2] = sampled[identifier]["style"]["background"]
    colors = defaultdict(list)
    for (identifier, _), record in paths.items():
        colors[identifier].append(tuple(record))
    for records in colors.values():
        records.sort(key=lambda record: record[0])
    return MotionColors(dict(colors)), {"motion_color_anchor_frames": len(requests),
                                       "motion_color_intervals": len(paths)}
