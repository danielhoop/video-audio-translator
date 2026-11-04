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


def frame_selection(image, box, dimensions):
    """Match the merge preview's purple outline and fixed four-pixel stroke."""
    from PIL import ImageDraw
    result = image.copy()
    scaled = [value * (image.width / dimensions[0] if index % 2 == 0 else image.height / dimensions[1])
              for index, value in enumerate(box)]
    ImageDraw.Draw(result).rectangle(scaled, outline="#a020f0", width=4)
    return result


def frame_selected_track(image, document, identifier, timestamp, *, max_position_percent=None):
    from .visual_motion import TextMotion
    from .visual_timeline import display_spans
    track = next((track for track in document["tracks"] if track["id"] == identifier), None)
    if track is None or timestamp is None:
        return image
    motion = TextMotion(document, max_position_percent=max_position_percent)
    track = motion.timeline(track)
    if not any(start <= timestamp < end for start, end in display_spans(track, include_hidden=True)):
        return image
    track = motion.move(track, timestamp)
    return frame_selection(image, track["bbox"], (document["source"]["width"], document["source"]["height"]))



def annotate_tracks(image, document, timestamp, identifiers=None, *, framed=False, labelled=False,
                    max_position_percent=None):
    """Annotate active tracks, optionally restricted to selected identifiers."""
    from PIL import ImageDraw
    from .visual_motion import TextMotion
    from .visual_timeline import active_at, display_spans
    if timestamp is None:
        return image
    selected = None if identifiers is None else set(identifiers)
    motion = TextMotion(document, max_position_percent=max_position_percent)
    result = image.copy()
    dimensions = (document["source"]["width"], document["source"]["height"])
    for track in document["tracks"]:
        track = motion.timeline(track)
        if (selected is not None and track["id"] not in selected) or (
                selected is None and (not track.get("enabled", True) or not active_at(track, timestamp))) or (
                selected is not None and not any(start <= timestamp < end for start, end in display_spans(track, include_hidden=True))):
            continue
        track = motion.move(track, timestamp)
        if framed:
            result = frame_selection(result, track["bbox"], dimensions)
        if labelled:
            x, y = track["bbox"][:2]
            ImageDraw.Draw(result).text((x * image.width / dimensions[0], y * image.height / dimensions[1]),
                                        track["id"], fill="#a020f0", stroke_width=1, stroke_fill="white")
    return result

def labelled_patch(patch, layout, identifier, font_path, dimensions):
    """Add a small footer before arranging boxes, without changing cached patches."""
    from PIL import Image, ImageDraw, ImageFont

    size = max(9, min(27, round(layout["font_size"] * 0.45)))
    font = ImageFont.truetype(font_path, size)
    while size > 1 and font.getlength(identifier) > max(1, patch.width - 6):
        size -= 1
        font = ImageFont.truetype(font_path, size)
    bounds = font.getbbox(identifier)
    footer = max(1, bounds[3] - bounds[1]) + 6
    enlarged = Image.new("RGB", (patch.width, patch.height + footer), tuple(layout["background"]))
    enlarged.paste(patch, (0, 0))
    draw = ImageDraw.Draw(enlarged)
    draw.text((max(0, patch.width - 3 - bounds[2]), patch.height + 3 - bounds[1]),
              identifier, font=font, fill=tuple(layout["foreground"]))
    x0, y0, x1, y1 = layout["bbox"]
    overflow = max(0, y1 + footer - dimensions[1])
    return enlarged, dict(layout, bbox=[x0, y0 - overflow, x1, y1 + footer - overflow])


class FinalTextPreview:
    """Render one frame at a time, replacing queued work with the latest request."""

    def __init__(self, window, config):
        from .visual_text import settings_from_config

        self.window = window
        self.settings = settings_from_config(config)
        self.font_config = config
        # A windowless instance provides the same compositor to video playback.
        self.executor = (ThreadPoolExecutor(max_workers=1, thread_name_prefix="review-preview")
                         if window is not None else None)
        self.future = None
        self.pending = None
        self.generation = 0
        self.poll = None
        self.closed = False
        self.cache = OrderedDict()
        self.cache_bytes = 0
        if window is not None:
            window.bind("<Destroy>", self._destroyed, add="+")

    def invalidate(self):
        self.generation += 1
        self.pending = None

    def request(self, image, document, frame_name, timestamp, callback, *, language=None, labelled=False,
                selected_id=None, selected_ids=None, frame_all=False, framed=True):
        self.invalidate()
        # Session edits replace these values; keep a detached top-level snapshot
        # so the worker never reads the session's changing track list.
        tracks = preview_tracks(document, language)
        dimensions = (document["source"]["width"], document["source"]["height"])
        settings = dict(self.settings)
        settings["preview_labelled"] = labelled
        settings["preview_selected_id"] = selected_id
        settings["preview_selected_ids"] = selected_ids
        settings["preview_frame_all"] = frame_all
        settings["preview_framed"] = framed
        from .visual_review_settings import target_font
        settings["font"] = target_font(document) or settings["font"]
        motion_document = dict(document, tracks=[dict(track) for track in document["tracks"]])
        self.pending = (self.generation, image, tracks, dimensions, settings, frame_name, timestamp, motion_document, callback)
        if self.future is None:
            self._start()

    def _start(self):
        request, self.pending = self.pending, None
        self.active = request
        self.future = self.executor.submit(self._render_request, *request[1:-1])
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

    def _render_request(self, image, tracks, dimensions, settings, frame_name, timestamp, document):
        if timestamp is not None:
            import math
            from pathlib import Path
            from fractions import Fraction
            from .visual_motion import TextMotion
            from .visual_render import track_render_reason
            from .visual_timeline import display_spans
            motion = TextMotion(document, settings.get("text_motion_distance_percent", 3.0),
                                max_position_percent=settings.get("text_motion_max_position_percent", 15.0))
            tracks = [motion.timeline(track) for track in tracks]
            media = document.get("source", {}).get("path")
            if media and Path(media).is_file():
                from .motion_colors import prepare_motion_colors
                eligible = {track["id"]: track for track in tracks if not track_render_reason(track)}
                intervals = [(start, end, identifier) for identifier, track in eligible.items()
                             for start, end in display_spans(track)]
                window = [(max(start, timestamp), min(end, math.nextafter(timestamp, math.inf)), identifier)
                          for start, end, identifier in intervals if start <= timestamp < end]
                colors, _ = prepare_motion_colors(
                    Path(media), Fraction(str(document["source"]["time_origin"])), motion, eligible, window, settings,
                    sampling_tracks=eligible, sampling_intervals=intervals)
                settings = dict(settings, preview_motion_styles=colors.styles_at(timestamp, eligible, settings))
            tracks = [motion.move(track, timestamp) for track in tracks]
        return self._render(image, tracks, dimensions, settings, frame_name, timestamp)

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
        sampled_tracks = frame_sampled_tracks(active_tracks, image, dimensions, settings,
                                              style_overrides=settings.get("preview_motion_styles"))
        for original in active_tracks:
            track = sampled_tracks[original["id"]]
            dx, dy = track.get("_motion_offset", (0, 0))
            patch_track = track
            if dx or dy:
                box = track["bbox"]
                patch_track = dict(track, bbox=[box[0]-dx, box[1]-dy, box[2]-dx, box[3]-dy])
            keys = ("id", "translated_text", "bbox", "rotation", "line_count", "style")
            patch_settings = {key: value for key, value in settings.items() if not key.startswith("preview_")}
            key = json.dumps([dimensions, font, patch_settings, {k: patch_track.get(k) for k in keys}], sort_keys=True)
            try:
                if key not in self.cache:
                    self.cache[key] = make_patch(patch_track, dimensions, font, settings)
                    cached_patch = self.cache[key][0]
                    self.cache_bytes += cached_patch.width * cached_patch.height * 3
                patch, _, layout = self.cache[key]
                if dx or dy:
                    from .visual_motion import shifted_layout
                    layout = shifted_layout(layout, dx, dy)
                self.cache.move_to_end(key)
                while len(self.cache) > 64 or self.cache_bytes > 32 * 1024 * 1024:
                    old_patch = self.cache.popitem(last=False)[1][0]
                    self.cache_bytes -= old_patch.width * old_patch.height * 3
                check_patch_overlap(track, layout, tracks, timestamp=timestamp)
                if settings.get("preview_labelled") and (settings.get("preview_selected_ids") is None or track["id"] in settings["preview_selected_ids"]):
                    patch, layout = labelled_patch(patch, layout, track["id"], font, dimensions)
                item = {"id": track["id"], "patch": patch, "layout": layout}
                if track.get("translation_status") == "already-target-language":
                    item["preserve_bbox"] = track["bbox"]
                prepared.append(item)
            except ValueError as error:
                skipped.append(f"{track['id']}: {error}")
        from .visual_overlap import compose_patches
        result, diagnostics = compose_patches(image, prepared, dimensions, settings["minimum_font_size"])
        selected_ids = settings.get("preview_selected_ids")
        if selected_ids is None and settings.get("preview_selected_id"):
            selected_ids = [settings["preview_selected_id"]]
        frame_ids = ({track["id"] for track in tracks if track.get("enabled", True) and (active_at(track, timestamp) if timestamp is not None else frame_name in frame_references(track))} if settings.get("preview_frame_all")
                     else set(selected_ids or ()) if settings.get("preview_framed", True) else set())
        placed = set()
        for placement in diagnostics["placements"]:
            if placement["id"] in frame_ids:
                result = frame_selection(result, placement["bbox"], dimensions)
                placed.add(placement["id"])
        if timestamp is not None:
            from .visual_timeline import active_at
            for track in tracks:
                if (track["id"] in frame_ids - placed and track.get("enabled", True)
                        and active_at(track, timestamp)):
                    result = frame_selection(result, track["bbox"], dimensions)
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
