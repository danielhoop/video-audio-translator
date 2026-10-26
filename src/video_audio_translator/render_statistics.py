"""Cheap pre-render estimates on the video's nominal presentation-frame clock."""

from collections import defaultdict
from fractions import Fraction
from math import ceil

from .visual_timeline import merge_spans


def motion_frame_statistics(motion, tracks, intervals, duration, rate, clock_offset=0):
    """Count frames with any rendered text and any moving rendered text.

    Intervals are the final prepared (start, end, track_id) visibility windows.
    Count unions, rather than counting overlapping labels multiple times. Motion
    means a nonconstant interpolated position, including subpixel movement; a
    stationary label held at a previously moved position is not moving.
    """
    rate = Fraction(rate)
    clock_offset = Fraction(clock_offset)
    visible = defaultdict(list)
    for start, end, identifier in intervals:
        start, end = max(0, start), min(duration, end)
        if start < end:
            visible[identifier].append((start, end))
    all_visible, all_moving = [], []
    for identifier, windows in visible.items():
        windows = merge_spans(windows)
        all_visible.extend(windows)
        track = tracks[identifier]
        box = track["bbox"]
        limits = (max(0, motion.dimensions[0] - (box[2]-box[0])),
                  max(0, motion.dimensions[1] - (box[3]-box[1])))
        moving = []
        for start, end, x0, y0, x1, y1, *_ in motion.records.get(identifier, []):
            if end <= start:
                continue
            for a, b, limit in zip((x0, y0), (x1, y1), limits):
                if a == b or limit <= 0:
                    continue
                # TextMotion.move clamps positions into the picture. A path
                # wholly beyond an edge is stationary after that clamping.
                left, right = sorted(((0-a)/(b-a), (limit-a)/(b-a)))
                left, right = max(0, left), min(1, right)
                if left < right:
                    moving.append((start+left*(end-start), start+right*(end-start)))
        moving = merge_spans(moving)
        i = j = 0
        while i < len(windows) and j < len(moving):
            left, right = max(windows[i][0], moving[j][0]), min(windows[i][1], moving[j][1])
            if left < right:
                all_moving.append((left, right))
            if windows[i][1] <= moving[j][1]:
                i += 1
            else:
                j += 1

    def count(spans):
        # Half-open visibility intervals: include a frame at start, exclude end.
        # Offset accounts for selections starting between original frame times.
        def index(timestamp):
            return max(0, ceil((Fraction(str(timestamp))+clock_offset)*rate))
        return sum(index(end)-index(start) for start, end in merge_spans(spans))

    text_frames, moving_frames = count(all_visible), count(all_moving)
    return {"estimated": True, "frame_rate": float(rate), "text_frames": text_frames,
            "moving_text_frames": moving_frames, "static_only_text_frames": text_frames-moving_frames,
            "moving_text_percent": moving_frames*100/text_frames if text_frames else 0.0}
