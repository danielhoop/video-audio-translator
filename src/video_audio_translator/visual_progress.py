"""Bounded, timestamp-based progress for visual analysis and encoding."""

import math
import sys
import time
from .progress import format_progress


def video_duration(stream, container, preview_seconds=None):
    duration = None
    if stream.duration is not None and stream.time_base is not None:
        duration = float(stream.duration * stream.time_base)
    elif stream.frames and stream.average_rate:
        duration = float(stream.frames / stream.average_rate)
    elif container.duration is not None:
        import av

        duration = float(container.duration / av.time_base)
    if duration is not None and (not math.isfinite(duration) or duration <= 0):
        duration = None
    if preview_seconds is not None:
        duration = min(duration, preview_seconds) if duration is not None else preview_seconds
    return duration


class VideoProgress:
    def __init__(self, label, duration):
        self.label = label
        self.duration = duration if duration is not None and math.isfinite(duration) and duration > 0 else None
        self.last_percent = -1
        self.initial_percent = 0
        self.reported_unknown = False
        self.started = time.monotonic()

    def update(self, elapsed, detail, *, complete=False):
        now = time.monotonic()
        elapsed = max(0.0, elapsed)
        percent = 100 if complete else min(99, int(elapsed * 100 / self.duration)) if self.duration else None
        if percent is not None and percent <= self.last_percent:
            return
        if percent is None and self.reported_unknown:
            return
        if percent is None:
            status = f"{elapsed:.1f}s | duration unknown"
            self.reported_unknown = True
        else:
            if not complete:
                percent = max(self.last_percent, percent)
            timeline = f"{elapsed:.1f}/{self.duration:.1f}s" if self.duration else f"{elapsed:.1f}s"
            status = timeline
            self.last_percent = percent
        print(format_progress(percent, now-self.started, self.label, f"{status} | {detail}",
                              initial_percent=self.initial_percent), file=sys.stderr, flush=True)
