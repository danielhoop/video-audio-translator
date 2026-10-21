"""Optional, asynchronous final-text previews for the review windows."""

import json
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace


class FinalTextPreview:
    """Render one frame at a time, replacing queued work with the latest request."""

    def __init__(self, window, config):
        from .visual_text import settings_from_config

        self.window = window
        self.settings = settings_from_config(config)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="review-preview")
        self.future = None
        self.pending = None
        self.generation = 0
        self.poll = None
        self.closed = False
        self.cache = OrderedDict()
        self.cache_bytes = 0
        window.bind("<Destroy>", self._destroyed, add="+")

    def invalidate(self):
        self.generation += 1
        self.pending = None

    def request(self, image, document, frame_name, timestamp, callback):
        self.invalidate()
        # Session edits replace these values; keep a detached top-level snapshot
        # so the worker never reads the session's changing track list.
        tracks = [dict(track) for track in document["tracks"]]
        dimensions = (document["source"]["width"], document["source"]["height"])
        settings = dict(self.settings)
        self.pending = (self.generation, image, tracks, dimensions, settings, frame_name, timestamp, callback)
        if self.future is None:
            self._start()

    def _start(self):
        request, self.pending = self.pending, None
        self.active = request
        self.future = self.executor.submit(self._render, *request[1:-1])
        self.poll = self.window.after(40, self._poll)

    def _poll(self):
        self.poll = None
        if not self.future.done():
            self.poll = self.window.after(40, self._poll)
            return
        try:
            image, note = self.future.result()
        except Exception as error:
            image, note = self.active[1], f"Final text preview unavailable: {error}"
        self.future = None
        if self.active[0] == self.generation:
            self.active[-1](image, note)
        self.active = None
        if self.pending is not None:
            self._start()

    def _render(self, image, tracks, dimensions, settings, frame_name, timestamp):
        from .visual_render import resolve_font, make_patch, track_render_reason, check_patch_overlap, frame_sampled_track
        from .visual_review import frame_references

        font = resolve_font(SimpleNamespace(font=None), settings)
        result = image.copy()
        # Construct text in export coordinates, then scale only the overlay to
        # the saved sample. Leave all original pixels outside patches intact.
        skipped = []
        pixels = None
        if any(track.get("sample_background") for track in tracks):
            import numpy as np
            pixels = np.asarray(image)
        for track in tracks:
            active = (track["start"] <= timestamp < track["end"] if timestamp is not None else
                      frame_name in frame_references(track))
            if not active or track_render_reason(track):
                continue
            track = frame_sampled_track(track, image, dimensions, settings, pixels=pixels)
            keys = ("id", "translated_text", "bbox", "rotation", "line_count", "style")
            key = json.dumps([dimensions, font, settings, {k: track.get(k) for k in keys}], sort_keys=True)
            try:
                if key not in self.cache:
                    self.cache[key] = make_patch(track, dimensions, font, settings)
                    cached_patch = self.cache[key][0]
                    self.cache_bytes += cached_patch.width * cached_patch.height * 3
                patch, position, layout = self.cache[key]
                self.cache.move_to_end(key)
                while len(self.cache) > 64 or self.cache_bytes > 32 * 1024 * 1024:
                    old_patch = self.cache.popitem(last=False)[1][0]
                    self.cache_bytes -= old_patch.width * old_patch.height * 3
                check_patch_overlap(track, layout, tracks, timestamp=timestamp)
                if result.size != dimensions:
                    from PIL import Image
                    sx, sy = result.width / dimensions[0], result.height / dimensions[1]
                    x, y = round(position[0] * sx), round(position[1] * sy)
                    width = max(1, round((position[0] + patch.width) * sx) - x)
                    height = max(1, round((position[1] + patch.height) * sy) - y)
                    result.paste(patch.resize((width, height), Image.Resampling.LANCZOS), (x, y))
                else:
                    result.paste(patch, position)
            except ValueError as error:
                skipped.append(f"{track['id']}: {error}")
        note = "Final text preview" + (" · Unrendered: " + "; ".join(skipped) if skipped else "")
        return result, note

    def _destroyed(self, event):
        if event.widget is not self.window or self.closed:
            return
        self.closed = True
        self.invalidate()
        if self.poll is not None:
            self.window.after_cancel(self.poll)
        self.executor.shutdown(wait=False, cancel_futures=True)
