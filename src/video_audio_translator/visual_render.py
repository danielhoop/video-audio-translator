"""Composite cached text patches on original frames and optionally replace narration."""

import heapq
import math
import os
import sys
import time
from contextlib import ExitStack, closing
from fractions import Fraction
from pathlib import Path
from collections import OrderedDict
from threading import local

from .render_threads import ordered_render_map, render_thread_count

from .muxing import copy_stream, packets, replacement_track, stream_start, narration_range_start
from .stage_warnings import warn, inherit_warnings, attach_warnings
from .synthesis import publish, temporary_path
from .visual_text import validate_picture, readable_colors
from .visual_progress import VideoProgress
from .visual_overlap import compose_patches


# Legacy diagnostic blocking is off; shared composition rearranges active textboxes.
BLOCK_OVERLAPPING_TEXT = False
_text_resources = local()


def resolve_font(args, settings, document=None):
    from PIL import ImageFont
    from .visual_review_settings import target_font
    from .fonts import resolve_named_font
    explicit = args.font or target_font(document or {}) or settings["font"]
    candidates = [resolve_named_font(explicit, config=getattr(args, "font_config", None),
                                     config_path=getattr(args, "config_path", None),
                                     auto_install=getattr(args, "auto_install", False))] if explicit else [
        str(Path(os.environ.get("WINDIR", "C:/Windows"))/"Fonts"/"arial.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf",
    ]
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, 20).path
        except OSError:
            continue
    raise ValueError("No usable font found. Supply --font NAME_OR_PATH to a TrueType/OpenType font covering the target language.")


def inspect_audio(args, video, audio):
    if len(audio.streams.audio) != 1 or audio.streams.audio[0].codec_context.name != "aac":
        argument = "--audio" if getattr(args, "command", None) == "mux" else "--translated-audio"
        raise ValueError(f"{argument} must contain exactly one AAC audio track (synthesis M4A output).")
    track = replacement_track(args, args.input.expanduser().resolve(), args.translated_audio)
    if video.streams.audio and track >= len(video.streams.audio):
        raise ValueError("--audio-stream exceeds the original audio track count; use list-audio-tracks.")
    if not video.streams.audio and track != 0:
        raise ValueError("Original video has no audio; omit --audio-stream or use 0.")
    return track


def preflight_render(args, media, settings, document=None):
    import av

    workers = render_thread_count(getattr(args, "render_threads", None))
    if workers > 1 and getattr(args, "_render_chunks", True) and settings["encoder"] != "libx264":
        raise ValueError("Independent chunk rendering requires libx264. Use --render-threads 1 for another encoder.")
    args.resolved_visual_font = resolve_font(args, settings, document)
    with av.open(str(media)) as video:
        if len(video.streams.video) != 1:
            raise ValueError("Visual rendering currently requires exactly one video stream.")
        stream = video.streams.video[0]
        if stream.width % 2 or stream.height % 2:
            raise ValueError("Visual rendering currently requires even video dimensions for yuv420p.")
        if stream.metadata.get("rotate", "0") not in ("0", "", None):
            raise ValueError("Rotated video metadata is unsupported; normalize orientation first.")
        if stream.codec_context.format and any(c.bits > 8 for c in stream.codec_context.format.components):
            raise ValueError("High-bit-depth/HDR video is unsupported by the initial 8-bit visual renderer.")
        first_frame = next(video.decode(stream), None)
        if first_frame is None:
            raise ValueError("Video contains no decoded frames.")
        validate_picture(first_frame)
        try:
            av.Codec(settings["encoder"], "w")
        except Exception as error:
            raise ValueError(f"Video encoder {settings['encoder']!r} is unavailable: {error}") from error
        if args.translated_audio:
            if media == args.translated_audio:
                raise ValueError("--translated-audio must differ from --input.")
            with av.open(str(args.translated_audio)) as audio:
                inspect_audio(args, video, audio)


def render_font(font_path, size, identity):
    from PIL import ImageFont
    if not hasattr(_text_resources, "fonts"):
        _text_resources.fonts = OrderedDict()
    fonts = _text_resources.fonts
    key = identity, size
    if key not in fonts:
        fonts[key] = ImageFont.truetype(font_path, size)
        fonts[key]._vat_metric_key = key
    fonts.move_to_end(key)
    if len(fonts) > 128:
        fonts.popitem(last=False)
    return fonts[key]


def text_bounds(draw, text, font):
    identity = getattr(font, "_vat_metric_key", None)
    if identity is None:
        return draw.textbbox((0, 0), text, font=font)
    if not hasattr(_text_resources, "bounds"):
        _text_resources.bounds = OrderedDict()
    cache = _text_resources.bounds
    key = identity, text
    if key not in cache:
        cache[key] = draw.textbbox((0, 0), text, font=font)
    cache.move_to_end(key)
    if len(cache) > 8192:
        cache.popitem(last=False)
    return cache[key]


def wrap_text(draw, text, font, width):
    lines = []
    for paragraph in text.splitlines() or [text]:
        current = ""
        for word in paragraph.split():
            if text_bounds(draw, word, font)[2] > width:
                return None
            candidate = f"{current} {word}".strip()
            if current and text_bounds(draw, candidate, font)[2] > width:
                lines.append(current)
                current = word
            else:
                current = candidate
        if current:
            lines.append(current)
    return "\n".join(lines)


def enlarged_layout(draw, text, font, original_box, dimensions, pad, spacing):
    """Find the smallest uniform four-sided growth that fits at the minimum font."""
    original_width = original_box[2]-original_box[0]
    original_height = original_box[3]-original_box[1]
    maximum = math.ceil(max(dimensions[0]-original_width, dimensions[1]-original_height)/2)

    def measure(growth):
        width = min(dimensions[0], original_width+2*growth)
        height = min(dimensions[1], original_height+2*growth)
        if width <= 2*pad or height <= 2*pad:
            return None
        wrapped = wrap_text(draw, text, font, width-2*pad)
        if wrapped is None:
            return None
        extent = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=spacing)
        tw, th = extent[2]-extent[0], extent[3]-extent[1]
        if tw > width-2*pad or th > height-2*pad:
            return None
        # Center first. When an edge prevents half the growth, transfer it to
        # the opposite side, retaining the full size until the frame is full.
        left = min(max(0, round((original_box[0]+original_box[2]-width)/2)), dimensions[0]-width)
        top = min(max(0, round((original_box[1]+original_box[3]-height)/2)), dimensions[1]-height)
        box = [left, top, left+width, top+height]
        return box, wrapped, extent

    if measure(maximum) is None:
        raise ValueError("Translation does not fit within the video frame even after enlarging the box at minimum_font_size.")
    # Wrapping gets no taller as the width increases. Binary search finds the
    # first fitting pixel of uniform growth without testing every frame width.
    lo, hi = 1, maximum
    while lo < hi:
        middle = (lo+hi)//2
        if measure(middle) is None:
            lo = middle+1
        else:
            hi = middle
    box, wrapped, extent = measure(hi)
    return box, wrapped, extent, hi


def compact_text_patch(patch, layout, text_height, padding):
    """Keep glyphs in place but remove excess vertical margins from layout."""
    top = max(0, math.floor((patch.height - text_height) / 2) - padding)
    bottom = min(patch.height, math.ceil((patch.height + text_height) / 2) + padding)
    if top or bottom < patch.height:
        source_box = layout.get("original_bbox", layout["bbox"])
        x0, y0, x1, _ = layout["bbox"]
        patch = patch.crop((0, top, patch.width, bottom))
        layout = dict(layout, bbox=[x0, y0 + top, x1, y0 + bottom], erase_bbox=list(source_box))
    return patch, tuple(layout["bbox"][:2]), layout


def validate_font_characters(font, text):
    missing = font.getmask("\U0010ffff")
    missing_key = (missing.size, bytes(missing))
    for char in set(text)-set("\n\r\t "):
        mask = font.getmask(char)
        if (mask.size, bytes(mask)) == missing_key:
            raise ValueError(f"Font lacks character {char!r}; choose another --font.")


def remember_text_recipe(key, recipe):
    from PIL import Image, ImageDraw
    canvas, xy, wrapped, size, spacing, alignment, *_ = recipe
    # Bounding-box compensation can put the font origin above the canvas even
    # when all ink fits. Pillow's fractional negative origins can lose the top
    # glyph row during rasterization. Use a whole-pixel origin on both axes so
    # centering never changes the glyph mask (including the first line).
    xy = tuple(round(value) for value in xy)
    recipe = (canvas, xy, wrapped, size, spacing, alignment, *recipe[6:])
    mask = Image.new("L", canvas, 0)
    ImageDraw.Draw(mask).multiline_text(xy, wrapped, font=render_font(key[0][0], size, key[0]),
                                      fill=255, spacing=spacing, align=alignment)
    recipe = (*recipe, mask)
    if not hasattr(_text_resources, "recipes"):
        _text_resources.recipes = OrderedDict()
    _text_resources.recipes[key] = recipe
    _text_resources.recipes.move_to_end(key)
    if len(_text_resources.recipes) > 64:
        _text_resources.recipes.popitem(last=False)
    _text_resources.last_recipe = key, recipe


def paint_text_recipe(recipe, font_path, identity, background, foreground, ratio, fallback):
    from PIL import Image
    canvas, xy, wrapped, size, spacing, alignment, layout, text_height, pad, mask = recipe
    patch = Image.new("RGB", canvas, tuple(background))
    patch.paste(tuple(foreground), (0, 0), mask)
    return compact_text_patch(patch, dict(layout, background=background, foreground=foreground,
                                        contrast=ratio, color_fallback=fallback), text_height, pad)


def make_patch(track, dimensions, font_path, settings):
    from PIL import Image, ImageDraw

    angle = track.get("rotation", 0)
    if angle:
        from .visual_orientation import rotate_box
        if angle not in (90, 270):
            raise ValueError("Visual rotation must be 0, 90 or 270.")
        upright_dimensions = (dimensions[1], dimensions[0])
        upright = dict(track, rotation=0, bbox=rotate_box(track["bbox"], dimensions, angle))
        patch, _, layout = make_patch(upright, upright_dimensions, font_path, settings)
        patch = patch.rotate(-angle, expand=True)
        for key in ("bbox", "original_bbox", "erase_bbox", "fit_bbox"):
            if key in layout:
                layout[key] = rotate_box(layout[key], upright_dimensions, 360-angle)
        layout["rotation"] = angle
        return patch, tuple(layout["bbox"][:2]), layout

    text = track["translated_text"]
    x0, y0, x1, y1 = track["bbox"]
    pad = max(2, round((y1-y0)*settings["padding"]))
    box = [max(0, math.floor(x0)-pad), max(0, math.floor(y0)-pad),
           min(dimensions[0], math.ceil(x1)+pad), min(dimensions[1], math.ceil(y1)+pad)]
    width, height = box[2]-box[0], box[3]-box[1]
    style = track.get("style", {})
    for key in ("background", "foreground"):
        color = style.get(key)
        if not isinstance(color, list) or len(color) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in color):
            raise ValueError(f"Track {track['id']} requires an RGB {key} color.")
    palette = [style["foreground"], *(list(bytes.fromhex(color[1:])) for color in settings["foreground_palette"])]
    background, foreground, ratio, fallback = readable_colors(style["background"], palette, settings["minimum_contrast"])
    original_box = list(box)
    minimum_size = settings["minimum_font_size"]
    if minimum_size > 2*max(dimensions):
        raise ValueError("minimum_font_size is too large for the video frame.")
    # Corrected/translated text can have different line breaks from the OCR.
    # Size every element from the text being rendered, retaining raw evidence.
    line_count = len(text.splitlines())
    max_size = max(settings["minimum_font_size"], round((y1-y0)/max(1, line_count)))
    # Guard manual JSON edits from allocating arbitrarily large fonts.
    max_size = max(minimum_size, min(max_size, height, 512))
    font_stat = Path(font_path).stat()
    font_identity = str(font_path), font_stat.st_mtime_ns, font_stat.st_size
    recipe_key = (font_identity, text, tuple(original_box), tuple(dimensions), minimum_size, max_size, pad)
    recipe = getattr(_text_resources, "base_recipes", {}).get(recipe_key)
    if recipe is None:
        recipe = getattr(_text_resources, "recipes", {}).get(recipe_key)
    if recipe is not None:
        _text_resources.last_recipe = recipe_key, recipe
        return paint_text_recipe(recipe, font_path, font_identity, background, foreground, ratio, fallback)
    draw = ImageDraw.Draw(Image.new("L", (1, 1)))
    best = None
    low, high = minimum_size, max_size
    while low <= high:
        size = (low + high) // 2
        font = render_font(font_path, size, font_identity)
        spacing = max(1, round(size*0.15))
        wrapped = wrap_text(draw, text, font, width-2*pad)
        extent = (draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=spacing)
                  if wrapped is not None else None)
        fits = (extent is not None and extent[2]-extent[0] <= width-2*pad
                and extent[3]-extent[1] <= height-2*pad)
        if fits:
            best = size, font, wrapped, extent
            low = size+1
        else:
            high = size-1
    if best is not None:
        size, font, wrapped, extent = best
        spacing = max(1, round(size*0.15))
        tw, th = extent[2]-extent[0], extent[3]-extent[1]
        validate_font_characters(font, text)
        multiline = "\n" in wrapped
        left = pad if multiline else (width-tw)/2
        layout = {"font_size": size, "lines": wrapped.splitlines(), "bbox": box,
                  "background": background, "foreground": foreground,
                  "contrast": ratio, "color_fallback": fallback, "enlarged": False}
        remember_text_recipe(recipe_key, ((width, height), (left-extent[0], (height-th)/2-extent[1]),
                             wrapped, size, spacing, "left" if multiline else "center", layout, th, pad))
        return paint_text_recipe(_text_resources.last_recipe[1], font_path, font_identity,
                                 background, foreground, ratio, fallback)
    # The last attempt always uses the minimum font. Keep it when expanding;
    # retrying a larger font would make the fallback unnecessarily obtrusive.
    font = render_font(font_path, minimum_size, font_identity)
    spacing = max(1, round(minimum_size*0.15))
    validate_font_characters(font, text)
    box, wrapped, extent, growth = enlarged_layout(draw, text, font, original_box, dimensions, pad, spacing)
    width, height = box[2]-box[0], box[3]-box[1]
    tw, th = extent[2]-extent[0], extent[3]-extent[1]
    multiline = "\n" in wrapped
    left = pad if multiline else (width-tw)/2
    layout = {"font_size": minimum_size, "lines": wrapped.splitlines(), "bbox": box,
              "original_bbox": original_box, "enlarged": True, "fit_bbox": list(box), "growth_pixels": growth,
              "background": background, "foreground": foreground, "contrast": ratio, "color_fallback": fallback}
    remember_text_recipe(recipe_key, ((width, height), (left-extent[0], (height-th)/2-extent[1]),
                         wrapped, minimum_size, spacing, "left" if multiline else "center", layout, th, pad))
    return paint_text_recipe(_text_resources.last_recipe[1], font_path, font_identity,
                             background, foreground, ratio, fallback)


def frame_sampled_track(track, image, dimensions, settings, *, pixels=None):
    """Use this picture's unmodified pixels for transferred-region colors."""
    if not track.get("sample_background", False):
        return track
    from .visual_text import estimate_background
    sx, sy = image.width / dimensions[0], image.height / dimensions[1]
    polygon = [[x * sx, y * sy] for x, y in track["polygon"]]
    style = estimate_background(image, polygon, settings, pixels=pixels)
    return dict(track, style=style)


def frame_sampled_tracks(tracks, image, dimensions, settings, *, pixels=None, group_cache=None, style_overrides=None):
    """Share border estimates within connected overlaps on this original frame.

    Callers supply only the tracks actually rendered on the current frame.
    Ordinary isolated tracks retain their saved style; transferred tracks keep
    their existing per-frame sampling even in single mode.
    """
    from .visual_text import estimate_background

    grouped = settings.get("text_background_sampling", "grouped") == "grouped"
    key = grouped, tuple(tuple(track["bbox"]) for track in tracks)
    groups = group_cache.get(key) if group_cache is not None else None
    if groups is None:
        groups = []
        for index, track in enumerate(tracks):
            box = track["bbox"]
            touching = [group for group in groups if any(
                min(box[2], tracks[other]["bbox"][2]) > max(box[0], tracks[other]["bbox"][0]) and
                min(box[3], tracks[other]["bbox"][3]) > max(box[1], tracks[other]["bbox"][1])
                for other in group)] if grouped else []
            merged = [index]
            for group in touching:
                merged.extend(group)
                groups.remove(group)
            groups.append(merged)
        if group_cache is not None:
            group_cache[key] = groups
            if len(group_cache) > 64:
                group_cache.pop(next(iter(group_cache)))
    groups = [[tracks[index] for index in group] for group in groups]
    sampled = {}
    sx, sy = image.width / dimensions[0], image.height / dimensions[1]
    for group in groups:
        interpolated = [style_overrides[track["id"]] for track in group
                        if style_overrides and track["id"] in style_overrides]
        if interpolated:
            # Keep a common background for an overlapping group. If several
            # members move, combine their interpolated colors, not frame pixels.
            from .motion_colors import combined_style
            style = combined_style(interpolated, settings)
            for track in group:
                sampled[track["id"]] = dict(track, style=style)
            continue
        if len(group) == 1:
            track = group[0]
            sampled[track["id"]] = frame_sampled_track(track, image, dimensions, settings, pixels=pixels)
            continue
        polygons = [[[x * sx, y * sy] for x, y in track["polygon"]] for track in group]
        style = estimate_background(image, polygons[0], settings, pixels=pixels, polygons=polygons)
        for track in group:
            sampled[track["id"]] = dict(track, style=style)
    return sampled


def track_render_reason(track, *, hide_text_for_review=False):
    """Why a track cannot participate in overlays, shared with review previews."""
    if track.get("copy_backup", False):
        return "hard-copy backup"
    if track.get("merge_hidden", False):
        return "hidden by merge/split"
    if not track["enabled"]:
        return "disabled"
    if track.get("_translation_request"):
        return "translation is pending"
    # Already-target text is eligible; shared composition only draws it if covered.
    if not track.get("translated_text"):
        return "no accepted translation"
    if hide_text_for_review and not track["reviewed"]:
        blocking = set(track["review_reasons"]) - {"moving-text", "complex-background", "low-contrast", "rotated-text"}
        if blocking:
            return ", ".join(sorted(blocking)) + "; edit JSON and set reviewed=true to accept"
    return None


def patch_overlap_tracks(track, layout, tracks, timestamp=None):
    """Find spatial blockers only during times when both labels exist."""
    if not BLOCK_OVERLAPPING_TEXT:
        return
    from .visual_timeline import display_spans, active_at
    box = layout["bbox"]
    if "erase_bbox" in layout:
        erase = layout["erase_bbox"]
        box = [min(box[0], erase[0]), min(box[1], erase[1]), max(box[2], erase[2]), max(box[3], erase[3])]
    for other in tracks:
        if other["id"] == track["id"] or other.get("copy_backup", False) or other.get("merge_hidden", False):
            continue
        if not any(max(a, c) < min(b, d) for a, b in display_spans(track) for c, d in display_spans(other)):
            continue
        if timestamp is not None and not active_at(other, timestamp):
            continue
        a = other["bbox"]
        if min(box[2], a[2]) > max(box[0], a[0]) and min(box[3], a[3]) > max(box[1], a[1]):
            yield other


def check_patch_overlap(track, layout, tracks, timestamp=None):
    other = next(patch_overlap_tracks(track, layout, tracks, timestamp), None)
    if other is not None:
        raise ValueError(f"Overlay would cover another text block ({other['id']}); adjust its bbox.")


def patch_render_intervals(track, layout, tracks):
    """Keep safe parts of a track instead of rejecting its entire lifetime."""
    from .visual_timeline import display_spans, subtract_spans
    blocked = sorted(({
        "start": max(start, other_start),
        "end": min(end, other_end),
        "track_id": other["id"],
    } for other in patch_overlap_tracks(track, layout, tracks)
      for start, end in display_spans(track) for other_start, other_end in display_spans(other)
      if max(start, other_start) < min(end, other_end)), key=lambda item: (item["start"], item["end"]))
    allowed = subtract_spans(display_spans(track), [(item["start"], item["end"]) for item in blocked])
    return allowed, blocked


class FramePainter:
    """Independent compositing state; no video decoder/encoder crosses processes."""
    def __init__(self, tracks, layouts, patches, dimensions, settings, font, motion, workers, recipes=None,
                 motion_colors=None, in_place=False):
        self.tracks, self.layouts, self.patches = tracks, layouts, patches
        self.dimensions, self.settings, self.font = dimensions, settings, font
        self.motion, self.workers = motion, workers
        self.motion_colors, self.in_place = motion_colors, in_place
        _text_resources.base_recipes = recipes or {}
        self.dynamic_patches, self.layout_cache, self.dynamic_bytes = OrderedDict(), OrderedDict(), 0
        self.group_cache = OrderedDict()
        self.geometry_ids, self.geometry_until, self.geometry_at = None, -math.inf, -math.inf
        self.moved_tracks, self.geometry_reuses = {}, 0

    def paint(self, image, t, active):
        from .visual_motion import shifted_layout
        dynamic_patches, layout_cache, dynamic_bytes = self.dynamic_patches, self.layout_cache, self.dynamic_bytes
        identifiers = tuple(active)
        if identifiers == self.geometry_ids and self.geometry_at <= t < self.geometry_until:
            moved_tracks = self.moved_tracks
            self.geometry_reuses += 1
        else:
            moved_tracks = {identifier: self.motion.move(self.tracks[identifier], t) for identifier in active}
            self.moved_tracks = moved_tracks
            self.geometry_ids, self.geometry_at = identifiers, t
            self.geometry_until = min((self.motion.static_until(self.tracks[identifier], t)
                                       for identifier in active), default=math.inf)
        sampled_tracks = frame_sampled_tracks(
            list(moved_tracks.values()), image, self.dimensions, self.settings, group_cache=self.group_cache,
            style_overrides=(self.motion_colors.styles_at(t, active, self.settings) if self.motion_colors else None))
        prepared = []
        for identifier in active:
            patch, position = self.patches[identifier]
            layout = self.layouts[identifier]
            sampled = sampled_tracks[identifier]
            if sampled is not self.tracks[identifier]:
                style = sampled["style"]
                key = (identifier, tuple(style["background"]), tuple(style["foreground"]))
                if key not in dynamic_patches:
                    base_sampled = dict(self.tracks[identifier], style=sampled["style"])
                    new_patch, new_position, new_layout = make_patch(base_sampled, self.dimensions, self.font, self.settings)
                    dynamic_patches[key] = (new_patch, new_position, new_layout)
                    dynamic_bytes += new_patch.width * new_patch.height * 3
                patch, position, layout = dynamic_patches[key]
                dynamic_patches.move_to_end(key)
                while len(dynamic_patches) > 64 or dynamic_bytes > max(1, 32 * 1024 * 1024 // self.workers):
                    old_patch, _, _ = dynamic_patches.popitem(last=False)[1]
                    dynamic_bytes -= old_patch.width * old_patch.height * 3
            moved = moved_tracks[identifier]
            dx = moved["bbox"][0] - self.tracks[identifier]["bbox"][0]
            dy = moved["bbox"][1] - self.tracks[identifier]["bbox"][1]
            if dx or dy:
                layout = shifted_layout(layout, dx, dy)
            item = {"id": identifier, "patch": patch, "layout": layout}
            if moved.get("translation_status") == "already-target-language":
                item["preserve_bbox"] = moved["bbox"]
            prepared.append(item)
        image, diagnostics = compose_patches(image, prepared, self.dimensions,
                                             self.settings["minimum_font_size"], layout_cache=layout_cache,
                                             in_place=self.in_place)
        self.dynamic_bytes = dynamic_bytes
        return image, diagnostics


def render_video(args, media, destination, document, settings):
    inherit_warnings(document)
    import av
    from .video_translation import stage_json

    settings = dict(settings)
    if getattr(args, "_render_b_frames", None) is not None:
        settings["_render_b_frames"] = args._render_b_frames
    render_threads = render_thread_count(getattr(args, "render_threads", None))
    # Benchmark tooling can still select the previous frame-worker implementation.
    chunk_mode = getattr(args, "_render_chunks", render_threads > 1)
    print(f"Rendering visual text with {render_threads} worker(s) "
          f"({'independent chunks' if chunk_mode else 'processes' if render_threads > 1 else 'single process'}).")
    args.resolved_visual_font = resolve_font(args, settings, document)
    mode = getattr(args, "text_background_sampling", None) or settings.get("text_background_sampling", "grouped")
    settings["text_background_sampling"] = mode
    from .visual_motion import TextMotion, distance_percent, shifted_layout
    threshold = getattr(args, "text_motion_distance_percent", None)
    if threshold is None:
        threshold = settings.get("text_motion_distance_percent", 3.0)
    settings["text_motion_distance_percent"] = distance_percent(threshold)
    max_position = getattr(args, "text_motion_max_position_percent", None)
    if max_position is None:
        max_position = settings.get("text_motion_max_position_percent", 15.0)
    settings["text_motion_max_position_percent"] = distance_percent(max_position)
    timeline = document.get("_render_timeline")
    motion_source = timeline["document"] if timeline else document
    render_text_motion = getattr(args, "render_text_motion", True)
    if render_text_motion:
        print(f"Preparing visual motion for {len(motion_source['tracks'])} regions...", flush=True)
    else:
        print("Text motion disabled; using saved positions and visibility.", flush=True)
    motion_started = time.monotonic()
    motion = TextMotion(motion_source, threshold, max_position_percent=max_position, enabled=render_text_motion)
    tracks = [motion.timeline(track) for track in motion_source["tracks"]]
    motion_sampling_tracks = tracks
    if timeline:
        from .visual_motion import window_tracks
        tracks = window_tracks(tracks, timeline["offset"], document["source"]["duration"])
        motion = motion.rebased(timeline["offset"])
    document = dict(document, tracks=tracks)
    motion_seconds = time.monotonic()-motion_started
    if render_text_motion:
        print(f"Visual motion prepared in {motion_seconds:.1f}s.", flush=True)
    hide_text_for_review = getattr(args, "hide_text_for_review", False)

    report_path = destination.with_suffix(".render.json")
    entries, report_tracks = [], []
    base_layouts, overlap_layouts, text_recipes = {}, [], {}
    dimensions = document["source"]["width"], document["source"]["height"]
    duration = document["source"]["duration"]
    from .time_range import has_range

    ranged = has_range(args)
    narration_start = (Fraction(str(narration_range_start(args.translated_audio)))
                       if args.translated_audio else Fraction(0))
    last_elapsed = 0.0
    preparation_started = time.monotonic()

    def prepare_track(track):
        reason = track_render_reason(track, hide_text_for_review=hide_text_for_review)
        if reason is not None:
            return track, reason, None
        try:
            patch, position, layout = make_patch(track, dimensions, args.resolved_visual_font, settings)
            intervals, blocked = patch_render_intervals(track, layout, document["tracks"])
            if not intervals:
                check_patch_overlap(track, layout, document["tracks"])
            return track, None, (patch, position, layout, intervals, blocked,
                                 getattr(_text_resources, "last_recipe", None))
        except ValueError as error:
            return track, str(error), None

    with closing(ordered_render_map(prepare_track, document["tracks"], render_threads)) as prepared_tracks:
        for track, reason, prepared in prepared_tracks:
            if reason is None:
                patch, position, layout, intervals, blocked, recipe = prepared
                if recipe is not None:
                    text_recipes[recipe[0]] = recipe[1]
                base_layouts[track["id"]] = layout
                for start, end in intervals:
                    entries.append((start, end, patch, position, track["id"]))
                report = {"id": track["id"], "rendered": True,
                          "notes": track["review_reasons"], **layout}
                if track.get("translation_status") == "already-target-language":
                    report["render_when"] = "covered"
                if track.get("sample_background"):
                    report["background_sampling"] = "per-frame"
                if blocked or "display_spans" in track or "hidden_spans" in track:
                    report.update(rendered_intervals=[{"start": start, "end": end} for start, end in intervals],
                                  blocked_intervals=blocked)
                report_tracks.append(report)
            else:
                # Ordinary excluded/hidden regions are already recorded in the
                # report; thousands of per-region console lines delay startup.
                if getattr(args, "verbose", False) or track_render_reason(track, hide_text_for_review=hide_text_for_review) is None:
                    print(f"Visual track {track['id']} kept unchanged: {reason}", file=sys.stderr)
                report_tracks.append({"id": track["id"], "rendered": False, "reason": reason})
    from .render_statistics import motion_frame_statistics
    with av.open(str(media)) as statistics_video:
        statistics_stream = statistics_video.streams.video[0]
        motion_statistics = motion_frame_statistics(
            motion, {track["id"]: track for track in document["tracks"]},
            [(entry[0], entry[1], entry[4]) for entry in entries], duration,
            statistics_stream.average_rate or Fraction(25),
            Fraction(str(document["source"]["time_origin"]))-stream_start(statistics_stream))
    print(f"Text motion estimate ({motion_statistics['frame_rate']:g} fps): "
          f"{motion_statistics['moving_text_frames']:,}/{motion_statistics['text_frames']:,} "
          f"frames with rendered text moving ({motion_statistics['moving_text_percent']:.1f}%); "
          f"{motion_statistics['static_only_text_frames']:,} static-only text frames.", flush=True)
    from .motion_colors import prepare_motion_colors
    from .visual_timeline import display_spans
    selected_ids = {track["id"] for track in document["tracks"]}
    sampling_tracks = {track["id"]: track for track in motion_sampling_tracks
                       if track_render_reason(track, hide_text_for_review=hide_text_for_review) is None
                       and (track["id"] not in selected_ids or track["id"] in base_layouts)}
    sampling_offset = timeline["offset"] if timeline else 0
    sampling_intervals = [(start-sampling_offset, end-sampling_offset, identifier)
                          for identifier, track in sampling_tracks.items() for start, end in display_spans(track)]
    color_started = time.monotonic()
    if render_text_motion:
        print("Preparing background colors at motion anchors...", flush=True)
        motion_colors, motion_color_metrics = prepare_motion_colors(
            media, Fraction(str(document["source"]["time_origin"])), motion,
            {track["id"]: track for track in document["tracks"] if track["id"] in base_layouts},
            [(entry[0], entry[1], entry[4]) for entry in entries], settings,
            sampling_tracks=sampling_tracks, sampling_intervals=sampling_intervals)
        motion_color_seconds = time.monotonic()-color_started
        print(f"Motion colors prepared from {motion_color_metrics['motion_color_anchor_frames']:,} "
              f"anchor frames in {motion_color_seconds:.1f}s.", flush=True)
    else:
        from .motion_colors import MotionColors
        motion_colors = MotionColors()
        motion_color_metrics = {"motion_color_anchor_frames": 0, "motion_color_intervals": 0}
        motion_color_seconds = 0.0
    for track_report in report_tracks:
        if track_report["id"] in motion_colors.records:
            track_report["background_sampling"] = "motion-anchor-interpolation-with-frame-fallback"
    preparation_seconds = time.monotonic()-preparation_started
    progress = VideoProgress("Rendering visual text", duration)
    entries.sort(key=lambda e: e[0])
    render_tracks = {track["id"]: track for track in document["tracks"]}
    painter_context = dict(
        tracks={identifier: {key: value for key, value in track.items() if key in
            {"id", "bbox", "polygon", "style", "rotation", "sample_background", "translated_text", "translation_status"}}
            for identifier, track in render_tracks.items() if identifier in base_layouts},
        layouts=base_layouts,
        patches={entry[4]: (entry[2], entry[3]) for entry in entries},
        dimensions=dimensions, settings=settings, font=args.resolved_visual_font,
        motion=motion, workers=render_threads, recipes=text_recipes,
        motion_colors=motion_colors, in_place=True)
    origin = Fraction(str(document["source"]["time_origin"]))
    chunk_metrics = {}
    temporary = temporary_path(destination)
    report_temporary = None
    count = 0
    try:
        with ExitStack() as stack:
            chunks = None
            if chunk_mode:
                from tempfile import TemporaryDirectory
                from .render_chunks import render_chunks
                folder = stack.enter_context(TemporaryDirectory(prefix="visual-chunks-", dir=destination.parent))
                print("Initializing independent video chunk workers...", flush=True)
                chunks, chunk_metrics = render_chunks(
                    media, Path(folder), painter_context, entries, origin, duration, ranged,
                    render_threads, progress, getattr(args, "_render_chunk_count", None))
                count = sum(chunk["frames"] for chunk in chunks)
                last_elapsed = duration
                previous_plan = None
                for chunk in chunks:
                    for timestamp, diagnostics in chunk["layouts"]:
                        if diagnostics != previous_plan:
                            overlap_layouts.append({"start": timestamp, **(diagnostics if diagnostics is not None else
                                {"placements": [], "remaining_overlaps": [], "passes": []})})
                            previous_plan = diagnostics
                first_chunk = next((chunk for chunk in chunks if chunk["frames"]), None)
                if first_chunk is None:
                    raise ValueError("No video frames were rendered.")
                chunk_template = stack.enter_context(av.open(str(first_chunk["path"])))
            video = stack.enter_context(av.open(str(media)))
            # Independent demuxers allow bounded, DTS-ordered merging with delayed video encoding.
            original_audio = stack.enter_context(av.open(str(media)))
            translated = (stack.enter_context(av.open(str(args.translated_audio))) if args.translated_audio else None)
            output = stack.enter_context(av.open(str(temporary), "w", format="mp4", options={"movflags": "+faststart"}))
            source = video.streams.video[0]
            codec_threads = getattr(args, "_render_codec_threads", None)
            if codec_threads is not None or render_threads > 1:
                source.codec_context.thread_count = codec_threads if codec_threads is not None else render_threads
            if (source.width, source.height) != dimensions:
                raise ValueError("Visual JSON dimensions do not match the original video.")
            output.metadata.update(video.metadata)
            selected_index = inspect_audio(args, video, translated) if translated else None
            selected = video.streams.audio[selected_index] if translated and video.streams.audio else None
            narration = translated.streams.audio[0] if translated else None
            mapping, retained, replacement, encoded = {}, [], None, None
            for stream in video.streams:
                if stream.type == "video":
                    if chunk_mode:
                        encoded = copy_stream(output, chunk_template.streams.video[0])
                    else:
                        encoded = output.add_stream(settings["encoder"], rate=source.average_rate or Fraction(25))
                        if codec_threads is not None or render_threads > 1:
                            encoded.codec_context.thread_count = codec_threads if codec_threads is not None else render_threads
                        encoded.width, encoded.height, encoded.pix_fmt = source.width, source.height, "yuv420p"
                        encoded.time_base = source.time_base
                        encoded.codec_context.time_base = source.time_base
                        encoded.codec_context.sample_aspect_ratio = source.codec_context.sample_aspect_ratio or Fraction(1)
                        encoded.options = {"crf": str(settings["crf"]), "preset": settings["preset"]}
                        if getattr(args, "_render_b_frames", None) is not None:
                            encoded.options["bf"] = str(args._render_b_frames)
                    encoded.metadata.update(source.metadata)
                    encoded.disposition = source.disposition
                elif selected is not None and stream.index == selected.index:
                    replacement = copy_stream(output, narration)
                    replacement.disposition = selected.disposition
                elif stream.type == "audio":
                    original = original_audio.streams[stream.index]
                    retained.append(original)
                    mapping[stream.index] = copy_stream(output, original)
            if translated and replacement is None:
                replacement = copy_stream(output, narration)
            if replacement:
                codes = {"en": "eng", "de": "deu", "ru": "rus", "uk": "ukr", "fr": "fra", "it": "ita", "es": "spa"}
                replacement.metadata.update({"language": codes.get(args.target_language, "und"),
                                             "title": f"Translated narration ({args.target_language})"})
            output.start_encoding()
            end = origin + Fraction(str(document["source"]["duration"]))
            if narration and narration.duration is not None:
                audio_origin = (stream_start(selected) if selected else stream_start(source)) + narration_start
                overrun = audio_origin + narration.duration*narration.time_base - end
                if overrun > Fraction(1, 10) and not ranged:
                    warn('NARRATION_PAST_PICTURE', f"Narration extends {float(overrun):.1f}s past picture; audio is preserved.",
                         overrun_seconds=float(overrun))

            painter = FramePainter(**painter_context)

            def paint_frame(job):
                frame, t, active = job
                if active:
                    image, diagnostics = painter.paint(frame.to_image(), t, [entry[4] for entry in active])
                    rendered = av.VideoFrame.from_image(image)
                else:
                    diagnostics = None
                    rendered = frame.reformat(format="yuv420p")
                rendered.pts = (round((frame.pts * frame.time_base - origin) / frame.time_base)
                                if ranged else frame.pts)
                rendered.time_base = frame.time_base
                rendered.pict_type = 0
                frame_duration = getattr(frame, "duration", 0)
                step = float(frame_duration*frame.time_base) if frame_duration else 1/float(source.average_rate or 25)
                return rendered, t, step, diagnostics

            def frame_jobs():
                next_entry, active = 0, []
                if origin > stream_start(source):
                    video.seek(int(origin / source.time_base), stream=source, backward=True)
                for frame in video.decode(source):
                    validate_picture(frame)
                    if frame.pts is None or frame.time_base is None:
                        raise ValueError("Cannot render video without frame timestamps.")
                    t = float(frame.pts*frame.time_base-origin)
                    if t < -1e-6:
                        continue
                    if t >= duration:
                        break
                    active = [entry for entry in active if entry[1] > t]
                    while next_entry < len(entries) and entries[next_entry][0] <= t:
                        entry = entries[next_entry]
                        if entry[1] > t:
                            active.append(entry)
                        next_entry += 1
                    yield frame, t, tuple(active)

            def video_packets():
                nonlocal count, last_elapsed
                previous_plan = None
                if render_threads == 1:
                    progress.started = time.monotonic()
                from .render_processes import process_render_frames
                rendered_jobs = (process_render_frames(frame_jobs(), painter_context, render_threads,
                                 lambda: setattr(progress, "started", time.monotonic()), origin, ranged,
                                 source.average_rate or 25)
                                 if render_threads > 1 else ordered_render_map(paint_frame, frame_jobs(), 1))
                with closing(rendered_jobs) as rendered_frames:
                    for rendered, t, step, diagnostics in rendered_frames:
                        if diagnostics != previous_plan:
                            overlap_layouts.append({"start": t, **(diagnostics if diagnostics is not None else
                                {"placements": [], "remaining_overlaps": [], "passes": []})})
                            previous_plan = diagnostics
                        for packet in encoded.encode(rendered):
                            yield packet.dts*packet.time_base, encoded, packet
                        count += 1
                        last_elapsed = max(last_elapsed, t+step)
                        progress.update(last_elapsed, f"{count} frames")
                for packet in encoded.encode():
                    yield packet.dts*packet.time_base, encoded, packet

            def trim(iterator, lower=origin, upper=end, target_count=1):
                past_end = set()
                for stamp, target, packet in iterator:
                    if not ranged:
                        yield stamp, target, packet
                        continue
                    if stamp < lower:
                        continue
                    if ranged and stamp >= upper:
                        past_end.add(target.index)
                        if len(past_end) == target_count:
                            break
                        continue
                    shift = round(origin / packet.time_base)
                    if packet.pts is not None:
                        packet.pts -= shift
                    if packet.dts is not None:
                        packet.dts -= shift
                    yield stamp - origin, target, packet

            if chunk_mode:
                from .render_chunks import chunk_packets
                print("Concatenating encoded video chunks and attaching audio...", flush=True)
                sources = [chunk_packets(chunks, encoded)]
            else:
                sources = [video_packets()]
            stack.callback(sources[0].close)
            if retained:
                if ranged:
                    original_audio.seek(int(origin * av.time_base), backward=True)
                sources.append(trim(packets(original_audio, retained, mapping), target_count=len(retained)))
            if translated:
                offset = ((stream_start(selected) if selected else stream_start(source))
                          + narration_start - stream_start(narration))
                if ranged:
                    translated.seek(max(0, int((origin-offset) * av.time_base)), backward=True)
                sources.append(trim(packets(translated, [narration], {narration.index: replacement}, offset)))
            for _, target, packet in heapq.merge(*sources, key=lambda v: v[0]):
                packet.stream = target
                output.mux(packet)
            if not count:
                raise ValueError("No video frames were rendered.")
        report_temporary = stage_json(report_path, attach_warnings({
            "schema_version": "1.0", "kind": "visual-render", "source": document["source"],
            "target_language": args.target_language,
            "render_threads": render_threads,
            "render_parallelism": "chunks" if chunk_mode else "processes" if render_threads > 1 else "single",
            **chunk_metrics,
            "rendering_seconds": time.monotonic()-progress.started,
            "preparation_seconds": preparation_seconds,
            "motion_preparation_seconds": motion_seconds,
            "text_motion_statistics": motion_statistics,
            "motion_color_preparation_seconds": motion_color_seconds,
            **motion_color_metrics,
            "text_background_sampling": mode,
            "render_text_motion": render_text_motion,
            "text_motion_distance_percent": motion.threshold,
            "text_motion_max_position_percent": motion.max_position_percent,
            "text_motion": [{"id": identifier, "next_id": record[6], "start": record[0], "end": record[1],
                             "velocity_x": (record[4]-record[2])/(record[1]-record[0]),
                             "velocity_y": (record[5]-record[3])/(record[1]-record[0]),
                             "distance_percent": record[7]} for identifier, records in motion.records.items()
                            for record in records],
            "hide_text_for_review": hide_text_for_review,
            "video": str(destination), "frames": count, "font": str(args.resolved_visual_font),
            "translated_audio": str(args.translated_audio) if args.translated_audio else None,
            "tracks": report_tracks, "overlap_layouts": overlap_layouts}))
        publish(temporary, destination, args.overwrite)
        publish(report_temporary, report_path, args.overwrite)
        progress.update(last_elapsed, f"{count} frames", complete=True)
    finally:
        _text_resources.base_recipes = {}
        temporary.unlink(missing_ok=True)
        if report_temporary is not None:
            report_temporary.unlink(missing_ok=True)
    rendered_count = sum(track["rendered"] for track in report_tracks)
    print(f"Rendered {rendered_count}/{len(document['tracks'])} visual tracks. Report: {report_path}")
    args.result_render_json = report_path
