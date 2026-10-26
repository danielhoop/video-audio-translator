"""Independent video encoding; audio is muxed once by the caller.

Chunk boundaries partition the original presentation timeline, never the visual
document. Motion, visibility and sampled geometry keep their global coordinates.
"""

from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from fractions import Fraction
from multiprocessing import get_context
from collections import deque
from itertools import chain
import time
import math


_state = None


def chunk_plan(duration, workers, chunk_count=None):
    """Balance long sections without spawning many processes for tiny previews."""
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Video duration must be finite and positive.")
    if type(workers) is not int or workers < 1:
        raise ValueError("Render worker count must be a positive integer.")
    if chunk_count is None:
        # Three jobs per worker balance complex slides against plain footage.
        # Bound long jobs to two minutes and keep short previews near two seconds
        # per job to avoid spending more time seeking than rendering.
        chunk_count = min(max(workers * 3, math.ceil(duration / 120)), max(1, int(duration / 2)))
    if type(chunk_count) is not int or chunk_count < 1:
        raise ValueError("Chunk count must be a positive integer.")
    return min(workers, chunk_count), chunk_count


def _initialize(context, intervals, media, origin, ranged, barrier, counters, cancelled):
    global _state
    import av
    from .visual_render import FramePainter

    _state = (FramePainter(**context), intervals, media, origin, ranged, counters, cancelled)
    barrier.wait()


def _ready():
    return True


def _render_chunk(index, start, end, path):
    import av
    from .visual_text import validate_picture

    painter, intervals, media, origin, ranged, counters, cancelled = _state
    if cancelled.is_set():
        raise RuntimeError("Chunk rendering cancelled.")
    count, first, previous, layouts = 0, None, object(), []
    frame_clock, presentation_order = [], {}
    packet_count, decode_lead = 0, 0
    with av.open(str(media)) as video, av.open(str(path), "w", format="mp4") as output:
        source = video.streams.video[0]
        source_time_base = source.time_base
        # Each process already owns a core; avoid N workers each creating N threads.
        source.codec_context.thread_count = 1
        encoded = output.add_stream(painter.settings["encoder"], rate=source.average_rate or Fraction(25))
        encoded.width, encoded.height, encoded.pix_fmt = *painter.dimensions, "yuv420p"
        encoded.time_base = encoded.codec_context.time_base = source.time_base
        encoded.codec_context.thread_count = 1
        encoded.codec_context.sample_aspect_ratio = source.codec_context.sample_aspect_ratio or Fraction(1)
        # Let the configured preset select B frames, as in sequential rendering.
        encoded.options = {"crf": str(painter.settings["crf"]), "preset": painter.settings["preset"]}
        if painter.settings.get("_render_b_frames") is not None:
            encoded.options["bf"] = str(painter.settings["_render_b_frames"])
        output.start_encoding()
        b_frames_enabled = encoded.codec_context.has_b_frames
        frame_step = 1 / (source.average_rate or Fraction(25))

        def mux_encoded(packet):
            nonlocal packet_count, decode_lead
            if packet.pts is None:
                raise ValueError("Encoded video packet has no presentation timestamp.")
            stamp = packet.pts * packet.time_base
            if stamp not in presentation_order:
                raise ValueError("Encoded video packet does not match an input frame timestamp.")
            # Number of presentation slots needed before this packet can decode.
            # Measure actual reordering, including very short final chunks, rather
            # than assuming every independent encoder has the same DTS offset.
            decode_lead = max(decode_lead, packet_count - presentation_order[stamp])
            packet_count += 1
            output.mux(packet)
        video.seek(int((origin + start) / source.time_base), stream=source, backward=True)
        next_entry, active = 0, []
        for frame in video.decode(source):
            if cancelled.is_set():
                raise RuntimeError("Chunk rendering cancelled.")
            validate_picture(frame)
            if frame.pts is None or frame.time_base is None:
                raise ValueError("Cannot render video without frame timestamps.")
            stamp = frame.pts * frame.time_base
            timestamp = stamp - origin
            if timestamp < start:
                continue
            if timestamp >= end:
                break
            if first is None:
                first = stamp
            t = float(timestamp)
            active = [entry for entry in active if entry[1] > t]
            while next_entry < len(intervals) and intervals[next_entry][0] <= t:
                entry = intervals[next_entry]
                if entry[1] > t:
                    active.append(entry)
                next_entry += 1
            if active:
                image, diagnostics = painter.paint(frame.to_image(), t, [entry[2] for entry in active])
                rendered = av.VideoFrame.from_image(image)
            else:
                rendered, diagnostics = frame.reformat(format="yuv420p"), None
            if diagnostics != previous:
                layouts.append((t, diagnostics))
                previous = diagnostics
            rendered.pts = round((stamp - first) / source.time_base)
            rendered.time_base, rendered.pict_type = source.time_base, 0
            presentation_order[rendered.pts * source_time_base] = count
            frame_clock.append(rendered.pts)
            for packet in encoded.encode(rendered):
                mux_encoded(packet)
            count += 1
            frame_duration = getattr(frame, "duration", 0)
            step = frame_duration * frame.time_base if frame_duration else 1 / (source.average_rate or 25)
            with counters.get_lock():
                counters[index * 2] = float(min(end, timestamp + step) - start)
                counters[index * 2 + 1] = count
        for packet in encoded.encode():
            mux_encoded(packet)
        if packet_count != count:
            raise ValueError("Encoded video packet count does not match its input frames.")
    with counters.get_lock():
        counters[index * 2] = float(end - start)
    # Quantize to the original frame clock just like the single-worker path;
    # the temporary MP4 may use a finer time base than the input container.
    offset = (round((first - origin if ranged else first) / source_time_base) * source_time_base
              if first is not None else None)
    return {"path": path, "offset": offset, "start": float(start), "end": float(end),
            "frames": count, "layouts": layouts, "frame_clock": frame_clock, "time_base": source_time_base,
            "frame_step": frame_step, "decode_reorder_frames": decode_lead, "b_frames_enabled": b_frames_enabled}


def render_chunks(media, folder, context, entries, origin, duration, ranged, workers, progress, chunk_count=None):
    """Render short-lived MP4s using persistent workers; return in source order."""
    if context["settings"]["encoder"] != "libx264":
        raise ValueError("Independent chunk rendering requires libx264. Use --render-threads 1 for another encoder.")
    workers, chunk_count = chunk_plan(duration, workers, chunk_count)
    duration = Fraction(str(duration))
    context = dict(context, workers=workers)
    spawn = get_context("spawn")
    counters, cancelled = spawn.Array("d", chunk_count * 2), spawn.Event()
    intervals = [(entry[0], entry[1], entry[4]) for entry in entries]
    started = time.monotonic()
    results = [None] * chunk_count
    pending = {}
    with ProcessPoolExecutor(max_workers=workers, mp_context=spawn, initializer=_initialize,
            initargs=(context, intervals, media, origin, ranged,
                      spawn.Barrier(workers, timeout=120), counters, cancelled)) as pool:
        try:
            warmups = [pool.submit(_ready) for _ in range(workers)]
            for future in warmups:
                future.result()
            initialization_seconds = time.monotonic() - started
            progress.started = time.monotonic()
            pending = {pool.submit(_render_chunk, index, duration * index / chunk_count,
                duration * (index + 1) / chunk_count, folder / f"chunk-{index:04d}.mp4"): index
                for index in range(chunk_count)}
            while pending:
                done, _ = wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
                for future in done:
                    results[pending.pop(future)] = future.result()
                with counters.get_lock():
                    completed = sum(counters[::2])
                    frames = int(sum(counters[1::2]))
                progress.update(completed, f"{frames} frames")
            rendering_seconds = time.monotonic() - progress.started
        finally:
            cancelled.set()
            for future in pending:
                future.cancel()
    return results, {"chunk_count": chunk_count, "render_workers": workers,
                     "worker_initialization_seconds": initialization_seconds,
                     "chunk_rendering_seconds": rendering_seconds, "encoder_threads_per_worker": 1,
                     "decoder_threads_per_worker": 1,
                     "b_frames_enabled": any(result["b_frames_enabled"] for result in results),
                     "decode_reorder_frames": max(result["decode_reorder_frames"] for result in results),
                     "chunks": [{key: result[key] for key in ("start", "end", "frames", "decode_reorder_frames")}
                                for result in results]}


def chunk_packets(results, target):
    """Restore original timestamps and concatenate encoded packets without encoding."""
    import av
    from .muxing import packets

    nonempty = [result for result in results if result["frames"]]
    if not nonempty:
        return
    lead = max(result["decode_reorder_frames"] for result in nonempty)
    clock = (result["offset"] + stamp * result["time_base"] for result in nonempty for stamp in result["frame_clock"])
    first_stamp = next(clock)
    second_stamp = next(clock, None)
    step = second_stamp-first_stamp if second_stamp is not None else nonempty[0]["frame_step"]
    clock = chain([first_stamp], [] if second_stamp is None else [second_stamp], clock)
    history = deque()
    packet_index = 0
    previous_dts, identity = None, None
    for result in results:
        if not result["frames"]:
            continue
        with av.open(str(result["path"])) as chunk:
            stream = chunk.streams.video[0]
            current = (stream.codec_context.extradata, stream.width, stream.height, stream.time_base)
            if identity is not None and current != identity:
                raise ValueError("Incompatible independently encoded video chunks.")
            identity = current
            first = True
            for _, _, packet in packets(chunk, [stream], {stream.index: target}, result["offset"]):
                if first and not packet.is_keyframe:
                    raise ValueError("Encoded video chunk must begin with a keyframe.")
                # Use one decode clock across the whole movie. Packet order stays
                # unchanged and PTS stays on the original timeline. The clock is
                # delayed by the measured maximum reordering depth, so DTS <= PTS
                # even when adjacent chunks have different delays or VFR spacing.
                presentation_stamp = next(clock, None)
                if presentation_stamp is None:
                    raise ValueError("Too many encoded video packets for the original frame clock.")
                history.append(presentation_stamp)
                stamp = first_stamp + (packet_index-lead)*step if packet_index < lead else history.popleft()
                packet.dts = round(stamp / packet.time_base)
                stamp = packet.dts * packet.time_base
                if packet.pts is None or packet.dts > packet.pts:
                    raise ValueError("Encoded video decode timestamp exceeds its presentation timestamp.")
                if previous_dts is not None and stamp <= previous_dts:
                    raise ValueError("Non-increasing video timestamps at chunk boundary.")
                first, previous_dts = False, stamp
                packet_index += 1
                yield stamp, target, packet
    if packet_index != sum(result["frames"] for result in nonempty):
        raise ValueError("Missing encoded video packets at chunk boundary.")
