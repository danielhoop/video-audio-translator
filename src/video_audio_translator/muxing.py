"""Assemble translated MP4s, with optional prepared visual text rendering."""

import heapq
import json
import math
import sys
import time
from fractions import Fraction
from pathlib import Path

from .models import normalize_language
from .stage_warnings import warning_stage, warn
from .synthesis import publish, temporary_path
from .output import check_outputs
from .visual_progress import VideoProgress


def video_output_path(video: Path, audio_folder: Path, language: str,
                      output: Path | None = None, source=None) -> Path:
    if output is not None and output.expanduser().is_dir():
        audio_folder, output = output.expanduser().resolve(), None
    if output is not None:
        output = output.expanduser().resolve()
        if not output.suffix:
            output = output.with_suffix(".mp4")
        if output.suffix.lower() != ".mp4":
            raise ValueError("Video output must have an .mp4 suffix (or no suffix).")
        return output
    from .artifact_naming import artifact_stem

    return audio_folder / f"{artifact_stem(video.stem, normalize_language(language), 'video', source)}.mp4"


def check_video_output(output: Path, inputs: list[Path], overwrite: bool | None) -> bool | None:
    if output in inputs:
        raise ValueError(f"Video output must not replace an input: {output}")
    return check_outputs((output,), inputs[0], None, overwrite)


def stream_start(stream) -> Fraction:
    if stream.start_time is None or stream.time_base is None:
        return Fraction(0)
    return stream.start_time * stream.time_base


def copy_stream(output, source):
    # PyAV renamed this API in version 14. Support existing installations too.
    if hasattr(output, "add_stream_from_template"):
        target = output.add_stream_from_template(source)
    else:
        target = output.add_stream(template=source)
    target.metadata.update(source.metadata)
    target.disposition = source.disposition
    return target


def replacement_track(args, video_path: Path, audio_path: Path) -> int:
    """Recover the selected source track from the narration's JSON report."""
    explicit = getattr(args, "audio_stream", None)
    if explicit is not None:
        track = explicit
    else:
        report_path = audio_path.with_suffix(".json")
        track = 0
        if report_path.is_file():
            report = json.loads(report_path.read_text(encoding="utf-8-sig"))
            if not isinstance(report, dict) or report.get("task") != "synthesize":
                raise ValueError(f"Expected a synthesis report at {report_path}. "
                                 "Specify --audio-stream to choose the replacement track explicitly.")
            recorded_audio = report.get("audio_path")
            source = report.get("source") or {}
            if not isinstance(source, dict):
                raise ValueError(f"Invalid source metadata in {report_path}.")
            recorded_video = source.get("path")
            if ((recorded_audio and Path(recorded_audio).expanduser().resolve() != audio_path)
                    or (recorded_video and Path(recorded_video).expanduser().resolve() != video_path)):
                raise ValueError(f"Synthesis report paths do not match the supplied media: {report_path}. "
                                 "Specify --audio-stream explicitly if the files have moved.")
            track = source.get("audio_stream", 0)
    if type(track) is not int or track < 0:
        raise ValueError("The replacement audio track must be a nonnegative integer (--audio-stream).")
    return track


def packets(container, streams, mapping, offset=Fraction(0)):
    for packet in container.demux(*streams):
        # Empty flush packets are not muxable. A nonempty packet with missing DTS
        # can be legitimate (for example a leading reordered video keyframe).
        if not packet.size:
            continue
        time_base = packet.time_base or packet.stream.time_base
        if time_base is None:
            raise ValueError("Cannot copy a packet without a time base.")
        shift = round(offset / time_base)
        if packet.pts is not None:
            packet.pts += shift
        if packet.dts is not None:
            packet.dts += shift
        stamp = packet.dts if packet.dts is not None else packet.pts
        if stamp is None:
            raise ValueError("Cannot copy a packet without presentation or decoding timestamps.")
        target = mapping[packet.stream.index]
        yield stamp * time_base, target, packet


def narration_range_start(audio_path):
    report_path = audio_path.with_suffix(".json")
    if not report_path.is_file():
        return 0.0
    report = json.loads(report_path.read_text(encoding="utf-8-sig"))
    value = ((report.get("source") or {}).get("time_range") or {}).get("start", 0.0)
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f"Invalid narration range offset in {report_path}.")
    return float(value)


def narration_language(args, audio_path):
    """Use the narration's saved language unless the caller overrides it."""
    if getattr(args, "language", None) is not None:
        return normalize_language(args.language)
    report_path = audio_path.with_suffix(".json")
    if report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8-sig"))
        if not isinstance(report, dict) or report.get("task") != "synthesize":
            raise ValueError(f"Expected a synthesis report at {report_path}. "
                             "Specify --language explicitly to set the narration language.")
        recorded_audio = report.get("audio_path")
        if (recorded_audio and Path(recorded_audio).expanduser().resolve() != audio_path
                and getattr(args, "audio_stream", None) is None):
            raise ValueError(f"Synthesis report audio path does not match the supplied narration: {report_path}. "
                             "Specify --audio-stream or --language explicitly if the file has moved.")
        language = report.get("language")
        if language is not None:
            if not isinstance(language, str):
                raise ValueError(f"Invalid narration language in {report_path}; specify --language explicitly.")
            return normalize_language(language)
    return "en"


@warning_stage('mux')
def run_mux(args) -> int:
    import av

    video_path = args.input.expanduser().resolve()
    audio_path = args.audio.expanduser().resolve()
    for path in (video_path, audio_path):
        if not path.is_file():
            raise ValueError(f"Input file not found: {path}")
    if video_path == audio_path:
        raise ValueError("The original video and replacement audio must be different files.")
    language = narration_language(args, audio_path)
    args.language = language  # Preserve the resolved language through ranged mux recursion.
    output_path = video_output_path(video_path, audio_path.parent, language, args.output)
    from .time_range import has_range

    if has_range(args) and (args.output is None or args.output.expanduser().is_dir() or getattr(args, "default_output", False)):
        from .artifact_naming import requested_source
        from .media import media_duration

        original = getattr(args, "original_video_path", video_path)
        source = requested_source(args, original, media_duration(original, video=True))
        output_path = video_output_path(original, audio_path.parent, language, args.output if args.output is not None and args.output.expanduser().is_dir() else None, source=source)
    from .white_noise import noise_volume, noisy_narration
    volume = noise_volume(getattr(args, "white_noise", 0.0))
    if volume:
        import argparse
        args.overwrite = check_video_output(output_path, [video_path, audio_path], args.overwrite)
        selected = argparse.Namespace(**vars(args))
        selected.output = output_path
        selected.audio_stream = replacement_track(args, video_path, audio_path)
        selected.white_noise = 0.0
        print(f"Preparing narration with pause noise at volume {volume:g} (five-minute pause limit).",
              file=sys.stderr, flush=True)
        with noisy_narration(audio_path, volume) as prepared:
            selected.audio = prepared
            status = run_mux(selected)
        args.result_video = selected.result_video
        if hasattr(selected, "result_render_report"):
            args.result_render_report = selected.result_render_report
        return status
    if getattr(args, "with_text", None) is not None:
        from .text_mux import run_text_mux

        return run_text_mux(args, video_path, audio_path, output_path, language)
    audio_stream = replacement_track(args, video_path, audio_path)
    args.overwrite = check_video_output(output_path, [video_path, audio_path], args.overwrite)
    from .time_range import has_range

    if has_range(args):
        return run_ranged_mux(args, video_path, audio_path, output_path, audio_stream)
    temporary = temporary_path(output_path)
    try:
        with av.open(str(video_path)) as video, av.open(str(audio_path)) as audio:
            videos = list(video.streams.video)
            if not videos:
                raise ValueError("The input has no video stream. Use synthesize for audio-only output.")
            if len(audio.streams.audio) != 1 or audio.streams.audio[0].codec_context.name != "aac":
                raise ValueError("Replacement audio must contain exactly one AAC track, such as synthesis M4A output.")
            narration = audio.streams.audio[0]
            narration_start = Fraction(str(narration_range_start(audio_path)))
            selected = None
            if video.streams.audio:
                if audio_stream >= len(video.streams.audio):
                    raise ValueError(f"Original video has {len(video.streams.audio)} audio tracks; "
                                     "use list-audio-tracks to choose --audio-stream.")
                selected = video.streams.audio[audio_stream]
                origin = stream_start(selected)
            else:
                if audio_stream != 0:
                    raise ValueError("Original video has no audio tracks; omit --audio-stream.")
                origin = min(stream_start(stream) for stream in videos)
            video_ends = [stream_start(stream) + stream.duration * stream.time_base
                          for stream in videos if stream.duration is not None and stream.time_base is not None]
            if video_ends and narration.duration is not None and narration.time_base is not None:
                overrun = origin + narration_start + narration.duration * narration.time_base - max(video_ends)
                if overrun > 0.1:
                    warn('NARRATION_PAST_PICTURE', f"Narration extends {float(overrun):.1f}s past the picture. "
                         "All audio is preserved; the video is not extended.", overrun_seconds=float(overrun))
            with av.open(str(temporary), mode="w", format="mp4", options={"movflags": "+faststart"}) as output:
                output.metadata.update(video.metadata)
                original_mapping = {}
                retained = []
                replacement = None
                # Keep original stream order, replacing the selected audio in place.
                for stream in video.streams:
                    if selected is not None and stream.index == selected.index:
                        replacement = copy_stream(output, narration)
                        replacement.disposition = selected.disposition
                    elif stream.type in ("video", "audio"):
                        original_mapping[stream.index] = copy_stream(output, stream)
                        retained.append(stream)
                if replacement is None:
                    replacement = copy_stream(output, narration)
                # MP4 language tags use ISO 639-2/T three-letter codes.
                codes = {"en": "eng", "de": "deu", "ru": "rus", "es": "spa",
                         "fr": "fra", "it": "ita", "pt": "por", "hi": "hin"}
                tag = codes.get(language.split("-")[0], language if len(language) == 3 else "und")
                replacement.metadata.update({"language": tag, "title": f"Translated narration ({language})"})
                output.start_encoding()  # All copied codecs must be compatible with MP4.
                print(f"Copying video and replacing audio track {audio_stream}; "
                      f"preserving {max(0, len(video.streams.audio) - 1)} other audio track(s): "
                      f"{output_path}", file=sys.stderr, flush=True)
                merged = heapq.merge(
                    packets(video, retained, original_mapping),
                    packets(audio, [narration], {narration.index: replacement},
                            origin + narration_start - stream_start(narration)),
                    key=lambda item: item[0],
                )
                progress_origin = min([origin] + [stream_start(stream) for stream in retained])
                progress_streams = [(stream_start(stream), stream) for stream in retained] + [(origin,narration)]
                duration = None
                if all(stream.duration is not None and stream.time_base is not None for _,stream in progress_streams):
                    duration = float(max(start + stream.duration*stream.time_base for start,stream in progress_streams)-progress_origin)
                progress = VideoProgress("Mux", duration)
                count = 0
                last_position = 0.0
                for timestamp, stream, packet in merged:
                    packet.stream = stream
                    output.mux(packet)
                    count += 1
                    last_position = max(last_position,float(timestamp-progress_origin))
                    progress.update(last_position, f"copied {count} packets | media {float(timestamp):.1f}s")
                if not count:
                    raise ValueError("No media packets were available to copy.")
        publish(temporary, output_path, args.overwrite)
        progress.update(last_position, f"copied {count} packets", complete=True)
    except av.error.FFmpegError as error:
        raise ValueError(f"Could not copy video/audio into MP4: {error}. "
                         "The original and synthesized audio are preserved. "
                         "The video and retained audio codecs must be compatible with MP4; "
                         "no re-encoding is performed.") from error
    finally:
        temporary.unlink(missing_ok=True)
    args.result_video = output_path
    print(f"Wrote translated video:\n{output_path}")
    return 0


def run_ranged_mux(args, video_path, audio_path, output_path, audio_stream):
    import argparse
    import av
    from .media_cut import cut_media
    from .time_range import selected_range

    with av.open(str(video_path)) as video:
        videos = list(video.streams.video)
        if not videos:
            raise ValueError("The input has no video stream.")
        if video.streams.audio and audio_stream >= len(video.streams.audio):
            raise ValueError("Invalid --audio-stream for mux; use list-audio-tracks.")
        origin = stream_start(video.streams.audio[audio_stream]) if video.streams.audio else stream_start(videos[0])
        ends = [stream_start(s) + s.duration * s.time_base for s in videos if s.duration is not None]
        if not ends:
            raise ValueError("Cannot determine video duration for range selection.")
        duration = float(max(ends) - origin)
        preselected = getattr(args, "preselected_video", False)
        start, end = selected_range(args, duration + args.range_from if preselected else duration)
    recorded_start = narration_range_start(audio_path)
    audio_start = start - recorded_start
    if audio_start < -0.001:
        raise ValueError("Narration starts after the requested video range; select matching narration.")
    cut_video = video_path if preselected else temporary_path(output_path)
    cut_audio = temporary_path(output_path)
    try:
        print(f"Encoding selected media range {start:g}–{end:g}s.", file=sys.stderr, flush=True)
        if not preselected:
            cut_media(video_path, cut_video, start, end, origin=float(origin))
        with av.open(str(audio_path)) as audio:
            audio_origin = float(stream_start(audio.streams.audio[0]))
        cut_media(audio_path, cut_audio, max(0, audio_start), end - recorded_start,
                  origin=audio_origin, audio_only=True)
        selected = argparse.Namespace(**vars(args))
        selected.input, selected.audio, selected.output = cut_video, cut_audio, output_path
        selected.default_output = False
        selected.range_from, selected.range_to, selected.sequence_length = 0.0, None, None
        selected.audio_stream = audio_stream
        status = run_mux(selected)
        args.result_video = selected.result_video
        return status
    finally:
        if not preselected:
            cut_video.unlink(missing_ok=True)
        cut_audio.unlink(missing_ok=True)
