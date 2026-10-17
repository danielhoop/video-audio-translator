"""Copy video and AAC packets into a translated MP4 without re-encoding."""

import heapq
import sys
import time
from fractions import Fraction
from pathlib import Path

from .models import normalize_language
from .synthesis import publish, temporary_path


def video_output_path(video: Path, audio_folder: Path, language: str,
                      output: Path | None = None) -> Path:
    if output is not None:
        output = output.expanduser().resolve()
        if not output.suffix:
            output = output.with_suffix(".mp4")
        if output.suffix.lower() != ".mp4":
            raise ValueError("Video output must have an .mp4 suffix (or no suffix).")
        return output
    return audio_folder / f"{video.stem}.{normalize_language(language)}.mp4"


def check_video_output(output: Path, inputs: list[Path], overwrite: bool) -> None:
    if output in inputs:
        raise ValueError(f"Video output must not replace an input: {output}")
    if output.exists() and (not overwrite or not output.is_file()):
        raise ValueError(f"Output already exists: {output}. Use --overwrite to replace files.")
    ancestor = output.parent
    while not ancestor.exists():
        ancestor = ancestor.parent
    if not ancestor.is_dir():
        raise ValueError(f"Output parent is not a directory: {ancestor}")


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
    return target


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


def run_mux(args) -> int:
    import av

    video_path = args.input.expanduser().resolve()
    audio_path = args.audio.expanduser().resolve()
    language = normalize_language(args.language)
    output_path = video_output_path(video_path, audio_path.parent, language, args.output)
    for path in (video_path, audio_path):
        if not path.is_file():
            raise ValueError(f"Input file not found: {path}")
    if video_path == audio_path:
        raise ValueError("The original video and replacement audio must be different files.")
    if args.audio_stream < 0:
        raise ValueError("--audio-stream must be nonnegative.")
    check_video_output(output_path, [video_path, audio_path], args.overwrite)
    temporary = temporary_path(output_path)
    try:
        with av.open(str(video_path)) as video, av.open(str(audio_path)) as audio:
            videos = list(video.streams.video)
            if not videos:
                raise ValueError("The input has no video stream. Use synthesize for audio-only output.")
            if len(audio.streams.audio) != 1 or audio.streams.audio[0].codec_context.name != "aac":
                raise ValueError("Replacement audio must contain exactly one AAC track, such as synthesis M4A output.")
            narration = audio.streams.audio[0]
            if video.streams.audio:
                if args.audio_stream >= len(video.streams.audio):
                    raise ValueError(f"Original video has {len(video.streams.audio)} audio tracks; "
                                     "use list-audio-tracks to choose --audio-stream.")
                origin = stream_start(video.streams.audio[args.audio_stream])
            else:
                if args.audio_stream != 0:
                    raise ValueError("Original video has no audio tracks; omit --audio-stream.")
                origin = min(stream_start(stream) for stream in videos)
            video_ends = [stream_start(stream) + stream.duration * stream.time_base
                          for stream in videos if stream.duration is not None and stream.time_base is not None]
            if video_ends and narration.duration is not None and narration.time_base is not None:
                overrun = origin + narration.duration * narration.time_base - max(video_ends)
                if overrun > 0.1:
                    print(f"Warning: narration extends {float(overrun):.1f}s past the picture. "
                          "All audio is preserved; the video is not extended.", file=sys.stderr, flush=True)
            with av.open(str(temporary), mode="w", format="mp4", options={"movflags": "+faststart"}) as output:
                output.metadata.update(video.metadata)
                video_mapping = {stream.index: copy_stream(output, stream) for stream in videos}
                replacement = copy_stream(output, narration)
                # MP4 language tags use ISO 639-2/T three-letter codes.
                codes = {"en": "eng", "de": "deu", "ru": "rus", "es": "spa",
                         "fr": "fra", "it": "ita", "pt": "por", "hi": "hin"}
                tag = codes.get(language.split("-")[0], language if len(language) == 3 else "und")
                replacement.metadata.update({"language": tag, "title": f"Translated narration ({language})"})
                output.start_encoding()  # Fail clearly if the video codec cannot be copied into MP4.
                print(f"Copying video and replacing audio: {output_path}", file=sys.stderr, flush=True)
                merged = heapq.merge(
                    packets(video, videos, video_mapping),
                    packets(audio, [narration], {narration.index: replacement},
                            origin - stream_start(narration)),
                    key=lambda item: item[0],
                )
                last_report = time.monotonic()
                count = 0
                for timestamp, stream, packet in merged:
                    packet.stream = stream
                    output.mux(packet)
                    count += 1
                    now = time.monotonic()
                    if now - last_report >= 5:
                        print(f"  copied {count} packets | media {float(timestamp):.1f}s",
                              file=sys.stderr, flush=True)
                        last_report = now
                if not count:
                    raise ValueError("No media packets were available to copy.")
        publish(temporary, output_path, args.overwrite)
    except av.error.FFmpegError as error:
        raise ValueError(f"Could not copy video/AAC into MP4: {error}. "
                         "The original and synthesized audio are preserved. "
                         "The video codec must be compatible with MP4; no video re-encoding is performed.") from error
    finally:
        temporary.unlink(missing_ok=True)
    args.result_video = output_path
    print(f"Wrote translated video:\n{output_path}")
    return 0
