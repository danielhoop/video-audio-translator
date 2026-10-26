"""Bounded, sequential benchmark. Run from the repository root; never a full movie.

All modes use one native codec thread and the configured preset's B-frame settings.
Temporary videos are removed on exit; the optional JSON result contains timings.
"""

import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import time

from video_audio_translator.backend_registry import read_config
from video_audio_translator.cli import build_parser
from video_audio_translator.text_mux import select_visual_range
from video_audio_translator.video_translation import load_visual
from video_audio_translator.visual_progress import video_duration
from video_audio_translator.visual_render import preflight_render, render_video
from video_audio_translator.visual_text import settings_from_config


def signature(path, measurements=None):
    import av
    with av.open(str(path)) as container:
        timestamps, b_frames = [], 0
        for frame in container.decode(video=0):
            timestamps.append(str(frame.pts * frame.time_base))
            b_frames += frame.pict_type == av.video.frame.PictureType.B
    if measurements is not None:
        measurements.update(decoded_b_frames=b_frames, output_bytes=path.stat().st_size)
    audio = []
    with av.open(str(path)) as container:
        for stream in container.streams.audio:
            digest = hashlib.sha256()
            with av.open(str(path)) as source:
                for packet in source.demux(source.streams[stream.index]):
                    if packet.size:
                        digest.update(str((packet.pts * packet.time_base, packet.dts * packet.time_base)).encode())
                        digest.update(bytes(packet))
            audio.append(digest.hexdigest())
    return timestamps, audio


def main():
    import av
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--visual", required=True, type=Path)
    parser.add_argument("--audio", required=True, type=Path)
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--from", dest="start", type=float, default=0, help="Excerpt start in seconds.")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--chunks", type=int, help="Override automatic chunk sizing.")
    parser.add_argument("--b-frames", type=int, help="Override the preset for comparisons; 0 disables B frames.")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--modes", nargs="+", choices=("serial", "frames", "chunks"), default=["serial", "frames", "chunks"])
    parser.add_argument("--result", type=Path)
    options = parser.parse_args()
    if (not 0 < options.seconds <= 120 or not 0 <= options.start < float("inf")
            or not 1 <= options.workers <= 20 or (options.chunks is not None and not 1 <= options.chunks <= 64)
            or (options.b_frames is not None and not 0 <= options.b_frames <= 16)
            or not 1 <= options.repeats <= 3):
        parser.error("Use 0 < seconds <= 120, 1..20 workers, 1..64 chunks, 0..16 B frames and 1..3 repeats.")
    media, audio = options.input.resolve(), options.audio.resolve()
    if options.result:
        result = options.result.resolve()
        if result in {media, audio, options.visual.resolve(), audio.with_suffix(".json")} or result.exists():
            parser.error("--result must name a new file separate from the input artifacts.")
    document = load_visual(options.visual.resolve(), media, None, None)
    language = document["target_language"]
    args = build_parser().parse_args(["mux", "--input", str(media), "--audio", str(audio),
        "--with-text", str(options.visual.resolve()), "--from", str(options.start), "--sequence-length", str(options.seconds),
        "--language", language, "--overwrite", "--auto-install", "false", "--audio-stream", "0"])
    args.translated_audio, args.target_language = audio, language
    args._render_codec_threads, args._render_b_frames = 1, options.b_frames
    with av.open(str(media)) as source:
        document = select_visual_range(document, args, video_duration(source.streams.video[0], source))
    settings = settings_from_config(read_config())
    records, expected = [], None
    with tempfile.TemporaryDirectory(prefix="chunk-benchmark-", dir=media.parent) as folder:
        for repeat in range(options.repeats):
            # Reverse the second pass to reduce ordering/thermal bias.
            modes = options.modes if repeat % 2 == 0 else options.modes[::-1]
            for mode in modes:
                args.render_threads = 1 if mode == "serial" else options.workers
                args._render_chunks, args._render_chunk_count = mode == "chunks", options.chunks
                destination = Path(folder) / f"{repeat}-{mode}.mp4"
                preflight_render(args, media, settings, document)
                started = time.monotonic()
                render_video(args, media, destination, document, settings)
                total = time.monotonic() - started
                report = json.loads(destination.with_suffix(".render.json").read_text(encoding="utf-8"))
                measurements = {}
                current = signature(destination, measurements)
                if expected is not None and current != expected:
                    raise AssertionError("Frame timestamps/count or audio packet contents/timestamps differ between modes.")
                expected = current
                record = {"mode": mode, "repeat": repeat + 1, "workers": args.render_threads,
                    "native_codec_threads": 1, "b_frames": options.b_frames, "frames": report["frames"],
                    **measurements,
                    "start": options.start, "seconds": options.seconds, "total_seconds": total,
                    **{key: report[key] for key in ("rendering_seconds", "preparation_seconds", "motion_preparation_seconds",
                        "worker_initialization_seconds", "chunk_rendering_seconds", "chunk_count",
                        "motion_color_preparation_seconds", "motion_color_anchor_frames", "motion_color_intervals") if key in report}}
                records.append(record)
                print("BENCHMARK " + json.dumps(record), flush=True)
    if options.result:
        options.result.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    print("Verified identical video timestamps and audio packets across modes; temporary media removed.")


if __name__ == "__main__":
    main()
