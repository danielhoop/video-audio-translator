"""Render prepared visual translations and attach prepared narration in one pass."""

import argparse
import copy
import math

from .output import check_outputs
from .time_range import has_range, requested_range, selected_range, range_metadata


def select_visual_range(document, args, duration):
    """Select within saved OCR coverage without changing the reviewed input JSON."""
    start, end = selected_range(args, duration)
    source = document["source"]
    coverage_start = (source.get("time_range") or {}).get("start", 0.0)
    if (type(coverage_start) not in (int, float) or not math.isfinite(coverage_start)
            or coverage_start < 0 or source["duration"] <= 0):
        raise ValueError("Visual JSON has invalid range coverage.")
    coverage_end = coverage_start + source["duration"]
    if start < coverage_start - 0.001 or end > coverage_end + 0.001:
        raise ValueError("Visual JSON does not cover the requested video range. "
                         "Select a covered --from and --to/--sequence-length range, or supply a full visual JSON.")
    if not has_range(args):
        return document
    result = copy.deepcopy(document)
    offset = start - coverage_start
    result["source"].update(time_origin=source["time_origin"] + offset, duration=end - start,
                            time_range=range_metadata(start, end), media_duration_seconds=duration,
                            range_request={"start": start, "end": requested_range(args)[1]})
    tracks = []
    for track in result["tracks"]:
        left = max(start, coverage_start + track["start"])
        right = min(end, coverage_start + track["end"])
        if right <= left:
            continue
        track["start"], track["end"] = left - start, right - start
        tracks.append(track)
    result["tracks"] = tracks
    # Rendering must build motion from the complete timeline, including anchors
    # and predecessor tracks just outside the requested window. This reference is
    # transient; neither the visual input nor the render report serializes it.
    result["_render_timeline"] = {"document": document, "offset": offset}
    return result


def run_text_mux(args, video_path, audio_path, output_path, language):
    import av
    from .backend_registry import read_config
    from .dependencies import ensure_dependencies
    from .video_translation import load_visual
    from .visual_progress import video_duration
    from .visual_text import settings_from_config

    text_path = args.with_text.expanduser().resolve()
    if not text_path.is_file():
        raise ValueError(f"Visual JSON not found: {text_path}")
    document = load_visual(text_path, video_path, None, language)
    with av.open(str(video_path)) as video:
        if not video.streams.video:
            raise ValueError("The input has no video stream.")
        duration = video_duration(video.streams.video[0], video)
    if duration is None:
        raise ValueError("Cannot determine video duration for visual text range validation.")
    document = select_visual_range(document, args, duration)
    report_path = output_path.with_suffix(".render.json")
    protected = {video_path, audio_path, audio_path.with_suffix(".json"), text_path}
    for name in ("config_path",):
        path = getattr(args, name, None)
        if path is not None:
            protected.add(path.expanduser().resolve())
    from .fonts import font_selection
    if getattr(args, "font", None):
        protected.add(font_selection(args.font, read_config(args.config_path))[1])
    for path in (output_path, report_path):
        if path in protected:
            raise ValueError(f"Visual mux output/report must not replace an input: {path}")
    args.overwrite = check_outputs((output_path, report_path), video_path, None, args.overwrite)
    ensure_dependencies(args)
    from .visual_render import preflight_render, render_video

    rendering = argparse.Namespace(**vars(args))
    rendering.input, rendering.translated_audio = video_path, audio_path
    rendering.target_language = language
    rendering.font = getattr(args, "font", None)
    settings = settings_from_config(read_config(args.config_path))
    preflight_render(rendering, video_path, settings)
    render_video(rendering, video_path, output_path, document, settings)
    args.result_video, args.result_render_report = output_path, report_path
    print(f"Wrote translated video:\n{output_path}")
    return 0
