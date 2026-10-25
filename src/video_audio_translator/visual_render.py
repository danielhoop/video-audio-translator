"""Composite cached text patches on original frames and optionally replace narration."""

import heapq
import math
import os
import sys
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path
from collections import OrderedDict

from .muxing import copy_stream, packets, replacement_track, stream_start, narration_range_start
from .stage_warnings import warn, inherit_warnings, attach_warnings
from .synthesis import publish, temporary_path
from .visual_text import validate_picture, readable_colors
from .visual_progress import VideoProgress
from .visual_overlap import compose_patches


# Legacy diagnostic blocking is off; shared composition rearranges active textboxes.
BLOCK_OVERLAPPING_TEXT = False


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


def wrap_text(draw, text, font, width):
    lines = []
    for paragraph in text.splitlines() or [text]:
        current = ""
        for word in paragraph.split():
            if draw.textbbox((0, 0), word, font=font)[2] > width:
                return None
            candidate = f"{current} {word}".strip()
            if current and draw.textbbox((0, 0), candidate, font=font)[2] > width:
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


def make_patch(track, dimensions, font_path, settings):
    from PIL import Image, ImageDraw, ImageFont

    angle = track.get("rotation", 0)
    if angle:
        from .visual_orientation import rotate_box
        if angle not in (90, 270):
            raise ValueError("Visual rotation must be 0, 90 or 270.")
        upright_dimensions = (dimensions[1], dimensions[0])
        upright = dict(track, rotation=0, bbox=rotate_box(track["bbox"], dimensions, angle))
        patch, _, layout = make_patch(upright, upright_dimensions, font_path, settings)
        patch = patch.rotate(-angle, expand=True)
        for key in ("bbox", "original_bbox"):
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
    patch = Image.new("RGB", (width, height), tuple(background))
    draw = ImageDraw.Draw(patch)
    original_box = list(box)
    minimum_size = settings["minimum_font_size"]
    if minimum_size > 2*max(dimensions):
        raise ValueError("minimum_font_size is too large for the video frame.")
    max_size = max(settings["minimum_font_size"], round((y1-y0)/max(1, track.get("line_count", 1))))
    # Guard manual JSON edits from allocating arbitrarily large fonts.
    max_size = max(minimum_size, min(max_size, height, 512))
    for size in range(max_size, minimum_size-1, -1):
        font = ImageFont.truetype(font_path, size)
        missing = font.getmask("\U0010ffff")
        missing_key = (missing.size, bytes(missing))
        for char in set(text)-set("\n\r\t "):
            mask = font.getmask(char)
            if (mask.size, bytes(mask)) == missing_key:
                raise ValueError(f"Font lacks character {char!r}; choose another --font.")
        spacing = max(1, round(size*0.15))
        wrapped = wrap_text(draw, text, font, width-2*pad)
        if wrapped is None:
            continue
        extent = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=spacing)
        tw, th = extent[2]-extent[0], extent[3]-extent[1]
        if tw <= width-2*pad and th <= height-2*pad:
            multiline = "\n" in wrapped
            left = pad if multiline else (width-tw)/2
            draw.multiline_text((left-extent[0], (height-th)/2-extent[1]), wrapped,
                                font=font, fill=tuple(foreground), spacing=spacing,
                                align="left" if multiline else "center")
            return patch, tuple(box[:2]), {"font_size": size, "lines": wrapped.splitlines(), "bbox": box,
                                         "background": background, "foreground": foreground,
                                         "contrast": ratio, "color_fallback": fallback, "enlarged": False}
    # The last attempt always uses the minimum font. Keep it when expanding;
    # retrying a larger font would make the fallback unnecessarily obtrusive.
    box, wrapped, extent, growth = enlarged_layout(draw, text, font, original_box, dimensions, pad, spacing)
    width, height = box[2]-box[0], box[3]-box[1]
    patch = Image.new("RGB", (width, height), tuple(background))
    draw = ImageDraw.Draw(patch)
    tw, th = extent[2]-extent[0], extent[3]-extent[1]
    multiline = "\n" in wrapped
    left = pad if multiline else (width-tw)/2
    draw.multiline_text((left-extent[0], (height-th)/2-extent[1]), wrapped,
                        font=font, fill=tuple(foreground), spacing=spacing,
                        align="left" if multiline else "center")
    return patch, tuple(box[:2]), {"font_size": minimum_size, "lines": wrapped.splitlines(), "bbox": box,
                                 "original_bbox": original_box, "enlarged": True,
                                 "growth_pixels": growth,
                                 "background": background, "foreground": foreground,
                                 "contrast": ratio, "color_fallback": fallback}


def frame_sampled_track(track, image, dimensions, settings, *, pixels=None):
    """Use this picture's unmodified pixels for transferred-region colors."""
    if not track.get("sample_background", False):
        return track
    from .visual_text import estimate_background
    sx, sy = image.width / dimensions[0], image.height / dimensions[1]
    polygon = [[x * sx, y * sy] for x, y in track["polygon"]]
    style = estimate_background(image, polygon, settings, pixels=pixels)
    return dict(track, style=style)


def frame_sampled_tracks(tracks, image, dimensions, settings, *, pixels=None):
    """Share border estimates within connected overlaps on this original frame.

    Callers supply only the tracks actually rendered on the current frame.
    Ordinary isolated tracks retain their saved style; transferred tracks keep
    their existing per-frame sampling even in single mode.
    """
    from .visual_text import estimate_background

    grouped = settings.get("text_background_sampling", "grouped") == "grouped"
    groups = []
    for track in tracks:
        box = track["bbox"]
        touching = [group for group in groups if any(
            min(box[2], other["bbox"][2]) > max(box[0], other["bbox"][0]) and
            min(box[3], other["bbox"][3]) > max(box[1], other["bbox"][1])
            for other in group)] if grouped else []
        merged = [track]
        for group in touching:
            merged.extend(group)
            groups.remove(group)
        groups.append(merged)
    if pixels is None and any(len(group) > 1 or group[0].get("sample_background") for group in groups):
        import numpy as np
        # All estimates use original pixels, before callers draw any overlays.
        pixels = np.asarray(image.convert("RGB"))
    sampled = {}
    sx, sy = image.width / dimensions[0], image.height / dimensions[1]
    for group in groups:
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
    """Why a track must retain its original pixels, shared with review previews."""
    if track.get("copy_backup", False):
        return "hard-copy backup"
    if track.get("merge_hidden", False):
        return "hidden by merge/split"
    if not track["enabled"]:
        return "disabled"
    if track.get("_translation_request"):
        return "translation is pending"
    if track.get("translation_status") == "already-target-language":
        return "already in target language; original text preserved"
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


def render_video(args, media, destination, document, settings):
    inherit_warnings(document)
    import av
    from .video_translation import stage_json

    settings = dict(settings)
    args.resolved_visual_font = resolve_font(args, settings, document)
    mode = getattr(args, "text_background_sampling", None) or settings.get("text_background_sampling", "grouped")
    settings["text_background_sampling"] = mode
    hide_text_for_review = getattr(args, "hide_text_for_review", False)

    report_path = destination.with_suffix(".render.json")
    entries, report_tracks = [], []
    base_layouts, overlap_layouts = {}, []
    dimensions = document["source"]["width"], document["source"]["height"]
    duration = document["source"]["duration"]
    from .time_range import has_range

    ranged = has_range(args)
    narration_start = (Fraction(str(narration_range_start(args.translated_audio)))
                       if args.translated_audio else Fraction(0))
    progress = VideoProgress("Rendering visual text", duration)
    last_elapsed = 0.0
    for track in document["tracks"]:
        reason = track_render_reason(track, hide_text_for_review=hide_text_for_review)
        if reason is None:
            try:
                patch, position, layout = make_patch(track, dimensions, args.resolved_visual_font, settings)
                base_layouts[track["id"]] = layout
                # A padded block must not cover another label, translated or otherwise.
                intervals, blocked = patch_render_intervals(track, layout, document["tracks"])
                if not intervals:
                    check_patch_overlap(track, layout, document["tracks"])
                for start, end in intervals:
                    entries.append((start, end, patch, position, track["id"]))
                report = {"id": track["id"], "rendered": True,
                          "notes": track["review_reasons"], **layout}
                if track.get("sample_background"):
                    report["background_sampling"] = "per-frame"
                if blocked or "display_spans" in track or "hidden_spans" in track:
                    report.update(rendered_intervals=[{"start": start, "end": end} for start, end in intervals],
                                  blocked_intervals=blocked)
                report_tracks.append(report)
            except ValueError as error:
                reason = str(error)
        if reason:
            print(f"Visual track {track['id']} kept unchanged: {reason}", file=sys.stderr)
            report_tracks.append({"id": track["id"], "rendered": False, "reason": reason})
    entries.sort(key=lambda e: e[0])
    temporary = temporary_path(destination)
    report_temporary = None
    count = 0
    try:
        with ExitStack() as stack:
            video = stack.enter_context(av.open(str(media)))
            # Independent demuxers allow bounded, DTS-ordered merging with delayed video encoding.
            original_audio = stack.enter_context(av.open(str(media)))
            translated = (stack.enter_context(av.open(str(args.translated_audio))) if args.translated_audio else None)
            output = stack.enter_context(av.open(str(temporary), "w", format="mp4", options={"movflags": "+faststart"}))
            source = video.streams.video[0]
            if (source.width, source.height) != dimensions:
                raise ValueError("Visual JSON dimensions do not match the original video.")
            output.metadata.update(video.metadata)
            selected_index = inspect_audio(args, video, translated) if translated else None
            selected = video.streams.audio[selected_index] if translated and video.streams.audio else None
            narration = translated.streams.audio[0] if translated else None
            mapping, retained, replacement, encoded = {}, [], None, None
            for stream in video.streams:
                if stream.type == "video":
                    encoded = output.add_stream(settings["encoder"], rate=source.average_rate or Fraction(25))
                    encoded.width, encoded.height, encoded.pix_fmt = source.width, source.height, "yuv420p"
                    encoded.time_base = source.time_base
                    encoded.codec_context.time_base = source.time_base
                    encoded.codec_context.sample_aspect_ratio = source.codec_context.sample_aspect_ratio or Fraction(1)
                    encoded.options = {"crf": str(settings["crf"]), "preset": settings["preset"]}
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
            origin = Fraction(str(document["source"]["time_origin"]))
            end = origin + Fraction(str(document["source"]["duration"]))
            if narration and narration.duration is not None:
                audio_origin = (stream_start(selected) if selected else stream_start(source)) + narration_start
                overrun = audio_origin + narration.duration*narration.time_base - end
                if overrun > Fraction(1, 10) and not ranged:
                    warn('NARRATION_PAST_PICTURE', f"Narration extends {float(overrun):.1f}s past picture; audio is preserved.",
                         overrun_seconds=float(overrun))

            def video_packets():
                nonlocal count, last_elapsed
                next_entry, active = 0, []
                render_tracks = {track["id"]: track for track in document["tracks"]}
                dynamic_patches = OrderedDict()
                layout_cache = OrderedDict()
                previous_plan = None
                dynamic_bytes = 0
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
                    if active:
                        image = frame.to_image()
                        sampled_tracks = frame_sampled_tracks(
                            [render_tracks[entry[4]] for entry in active], image, dimensions, settings)
                        prepared = []
                        for _, _, patch, position, identifier in active:
                            layout = base_layouts[identifier]
                            sampled = sampled_tracks[identifier]
                            if sampled is not render_tracks[identifier]:
                                style = sampled["style"]
                                key = (identifier, tuple(style["background"]), tuple(style["foreground"]))
                                if key not in dynamic_patches:
                                    new_patch, new_position, new_layout = make_patch(sampled, dimensions, args.resolved_visual_font, settings)
                                    dynamic_patches[key] = (new_patch, new_position, new_layout)
                                    dynamic_bytes += new_patch.width * new_patch.height * 3
                                patch, position, layout = dynamic_patches[key]
                                dynamic_patches.move_to_end(key)
                                while len(dynamic_patches) > 64 or dynamic_bytes > 32 * 1024 * 1024:
                                    old_patch, _, _ = dynamic_patches.popitem(last=False)[1]
                                    dynamic_bytes -= old_patch.width * old_patch.height * 3
                            prepared.append({"id": identifier, "patch": patch, "layout": layout})
                        image, diagnostics = compose_patches(image, prepared, dimensions,
                                                             settings["minimum_font_size"], layout_cache=layout_cache)
                        if diagnostics != previous_plan:
                            overlap_layouts.append({"start": t, **diagnostics})
                            previous_plan = diagnostics
                        rendered = av.VideoFrame.from_image(image)
                    else:
                        if previous_plan is not None:
                            overlap_layouts.append({"start": t, "placements": [], "remaining_overlaps": [], "passes": []})
                            previous_plan = None
                        rendered = frame.reformat(format="yuv420p")
                    rendered.pts = (round((frame.pts * frame.time_base - origin) / frame.time_base)
                                    if ranged else frame.pts)
                    rendered.time_base = frame.time_base
                    rendered.pict_type = 0
                    for packet in encoded.encode(rendered):
                        yield packet.dts*packet.time_base, encoded, packet
                    count += 1
                    frame_duration = getattr(frame, "duration", 0)
                    step = float(frame_duration*frame.time_base) if frame_duration else 1/float(source.average_rate or 25)
                    last_elapsed = max(last_elapsed, t+step)
                    progress.update(last_elapsed, f"{count} frames")
                for packet in encoded.encode():
                    yield packet.dts*packet.time_base, encoded, packet

            def trim(iterator, lower=origin, upper=end):
                for stamp, target, packet in iterator:
                    if not ranged:
                        yield stamp, target, packet
                        continue
                    if stamp < lower:
                        continue
                    if ranged and stamp >= upper:
                        continue
                    shift = round(origin / packet.time_base)
                    if packet.pts is not None:
                        packet.pts -= shift
                    if packet.dts is not None:
                        packet.dts -= shift
                    yield stamp - origin, target, packet

            sources = [video_packets()]
            if retained:
                sources.append(trim(packets(original_audio, retained, mapping)))
            if translated:
                offset = ((stream_start(selected) if selected else stream_start(source))
                          + narration_start - stream_start(narration))
                sources.append(trim(packets(translated, [narration], {narration.index: replacement}, offset)))
            for _, target, packet in heapq.merge(*sources, key=lambda v: v[0]):
                packet.stream = target
                output.mux(packet)
            if not count:
                raise ValueError("No video frames were rendered.")
        report_temporary = stage_json(report_path, attach_warnings({
            "schema_version": "1.0", "kind": "visual-render", "source": document["source"],
            "target_language": args.target_language,
            "text_background_sampling": mode,
            "hide_text_for_review": hide_text_for_review,
            "video": str(destination), "frames": count, "font": str(args.resolved_visual_font),
            "translated_audio": str(args.translated_audio) if args.translated_audio else None,
            "tracks": report_tracks, "overlap_layouts": overlap_layouts}))
        publish(temporary, destination, args.overwrite)
        publish(report_temporary, report_path, args.overwrite)
        progress.update(last_elapsed, f"{count} frames", complete=True)
    finally:
        temporary.unlink(missing_ok=True)
        if report_temporary is not None:
            report_temporary.unlink(missing_ok=True)
    rendered_count = sum(track["rendered"] for track in report_tracks)
    print(f"Rendered {rendered_count}/{len(document['tracks'])} visual tracks. Report: {report_path}")
    args.result_render_json = report_path
