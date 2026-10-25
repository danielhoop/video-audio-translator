"""Optional, asynchronous final-text previews for the review windows."""

import json
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace


def preview_languages(document):
    if not document.get("source_language") or not document.get("target_language"):
        return ()
    return tuple(dict.fromkeys(language for language in (
        document["source_language"], document.get("secondary_source_language"), document["target_language"])
                              if language))


def preview_tracks(document, language=None):
    """Select saved source or target text without modifying the document."""
    tracks = [dict(track) for track in document["tracks"]]
    if language is None or language == document.get("target_language"):
        return tracks
    if language not in preview_languages(document):
        raise ValueError("Preview language is absent from this visual JSON.")
    for track in tracks:
        track["translated_text"] = (track["text"] if track.get("language", document["source_language"]) == language else None)
        track.pop("translation_status", None)
        track.pop("_translation_request", None)
    return tracks


class FinalTextPreview:
    """Render one frame at a time, replacing queued work with the latest request."""

    def __init__(self, window, config):
        from .visual_text import settings_from_config

        self.window = window
        self.settings = settings_from_config(config)
        self.font_config = config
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

    def request(self, image, document, frame_name, timestamp, callback, *, language=None):
        self.invalidate()
        # Session edits replace these values; keep a detached top-level snapshot
        # so the worker never reads the session's changing track list.
        tracks = preview_tracks(document, language)
        dimensions = (document["source"]["width"], document["source"]["height"])
        settings = dict(self.settings)
        from .visual_review_settings import target_font
        settings["font"] = target_font(document) or settings["font"]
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
        from .visual_render import resolve_font, make_patch, track_render_reason, check_patch_overlap, frame_sampled_tracks
        from .visual_review import frame_references
        from .visual_timeline import active_at

        font = resolve_font(SimpleNamespace(font=None, font_config=getattr(self, "font_config", None)), settings)
        # Sample original pixels before shared layout moves or erases any box.
        skipped = []
        prepared = []
        active_tracks = [track for track in tracks if not track_render_reason(track) and (
            active_at(track, timestamp) if timestamp is not None else
            frame_name in frame_references(track))]
        sampled_tracks = frame_sampled_tracks(active_tracks, image, dimensions, settings)
        for original in active_tracks:
            track = sampled_tracks[original["id"]]
            keys = ("id", "translated_text", "bbox", "rotation", "line_count", "style")
            key = json.dumps([dimensions, font, settings, {k: track.get(k) for k in keys}], sort_keys=True)
            try:
                if key not in self.cache:
                    self.cache[key] = make_patch(track, dimensions, font, settings)
                    cached_patch = self.cache[key][0]
                    self.cache_bytes += cached_patch.width * cached_patch.height * 3
                patch, _, layout = self.cache[key]
                self.cache.move_to_end(key)
                while len(self.cache) > 64 or self.cache_bytes > 32 * 1024 * 1024:
                    old_patch = self.cache.popitem(last=False)[1][0]
                    self.cache_bytes -= old_patch.width * old_patch.height * 3
                check_patch_overlap(track, layout, tracks, timestamp=timestamp)
                prepared.append({"id": track["id"], "patch": patch, "layout": layout})
            except ValueError as error:
                skipped.append(f"{track['id']}: {error}")
        from .visual_overlap import compose_patches
        result, diagnostics = compose_patches(image, prepared, dimensions, settings["minimum_font_size"])
        fallbacks = [item["id"] for item in diagnostics["placements"] if item["fallback_reason"]]
        layout_note = (" · Original positions retained: " + ", ".join(fallbacks) if fallbacks else "")
        if diagnostics["remaining_overlaps"]:
            layout_note += f" · Remaining overlaps: {len(diagnostics['remaining_overlaps'])}"
        note = "Final text preview" + (" · Unrendered: " + "; ".join(skipped) if skipped else "")
        return result, note + layout_note

    def _destroyed(self, event):
        if event.widget is not self.window or self.closed:
            return
        self.closed = True
        self.invalidate()
        if self.poll is not None:
            self.window.after_cancel(self.poll)
        self.executor.shutdown(wait=False, cancel_futures=True)
