"""Ordered process compositing through bounded shared RGB frame buffers."""

import atexit
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context, shared_memory


_painter = None
_memory = None


def _initialize(context, memory_name, barrier):
    global _painter, _memory
    from .visual_render import FramePainter
    _painter = FramePainter(**context)
    _memory = shared_memory.SharedMemory(name=memory_name)
    atexit.register(_memory.close)
    barrier.wait()


def _ready():
    return True


def _paint(slot, timestamp, identifiers):
    import numpy as np
    from PIL import Image
    width, height = _painter.dimensions
    pixels = np.ndarray((height, width, 3), dtype=np.uint8, buffer=_memory.buf,
                        offset=slot * width * height * 3)
    image, diagnostics = _painter.paint(Image.fromarray(pixels), timestamp, identifiers)
    pixels[:] = np.asarray(image)
    return diagnostics


def process_render_frames(jobs, context, workers, on_ready, origin, ranged, rate):
    import av
    import numpy as np

    width, height = context["dimensions"]
    frame_bytes = width * height * 3
    slots = workers * 2
    memory = shared_memory.SharedMemory(create=True, size=frame_bytes * slots)
    pending = deque()
    available = deque(range(slots))
    spawn = get_context("spawn")
    try:
        with ProcessPoolExecutor(max_workers=workers, mp_context=spawn,
                                 initializer=_initialize,
                                 initargs=(context, memory.name, spawn.Barrier(workers, timeout=120))) as pool:
            try:
                warmups = [pool.submit(_ready) for _ in range(workers)]
                for future in warmups:
                    future.result()
                # Process imports/context setup are preparation, not frame ETA.
                on_ready()
                iterator = iter(jobs)
                exhausted = False
                while pending or not exhausted:
                    while len(pending) < slots and not exhausted:
                        try:
                            frame, timestamp, active = next(iterator)
                        except StopIteration:
                            exhausted = True
                            break
                        slot, future = None, None
                        if active:
                            slot = available.popleft()
                            pixels = np.ndarray((height, width, 3), dtype=np.uint8, buffer=memory.buf,
                                                offset=slot * frame_bytes)
                            pixels[:] = frame.to_ndarray(format="rgb24")
                            future = pool.submit(_paint, slot, timestamp, [entry[4] for entry in active])
                        pending.append((frame, timestamp, slot, future))
                    if not pending:
                        break
                    frame, timestamp, slot, future = pending.popleft()
                    diagnostics = None
                    if future is not None:
                        diagnostics = future.result()
                        pixels = np.ndarray((height, width, 3), dtype=np.uint8, buffer=memory.buf,
                                            offset=slot * frame_bytes)
                        rendered = av.VideoFrame.from_ndarray(pixels, format="rgb24")
                    else:
                        rendered = frame.reformat(format="yuv420p")
                    rendered.pts = (round((frame.pts * frame.time_base - origin) / frame.time_base)
                                    if ranged else frame.pts)
                    rendered.time_base = frame.time_base
                    rendered.pict_type = 0
                    duration = getattr(frame, "duration", 0)
                    step = float(duration * frame.time_base) if duration else 1 / float(rate)
                    if slot is not None:
                        available.append(slot)
                    yield rendered, timestamp, step, diagnostics
            finally:
                for _, _, _, future in pending:
                    if future is not None:
                        future.cancel()
    finally:
        memory.close()
        memory.unlink()
