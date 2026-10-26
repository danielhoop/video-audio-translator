"""Bounded, ordered frame rendering with independent worker caches."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
import os


def default_render_threads():
    """Use 75% of process-available logical CPUs, rounded down, at least one."""
    count = getattr(os, "process_cpu_count", lambda: None)()
    if count is None and hasattr(os, "sched_getaffinity"):
        try:
            count = len(os.sched_getaffinity(0))
        except (OSError, NotImplementedError):
            pass
    count = max(1, count or os.cpu_count() or 1)
    return max(1, count * 3 // 4)


def render_thread_count(value):
    if value is None:
        return default_render_threads()
    if type(value) is not int or value < 1:
        raise ValueError("--render-threads must be a positive integer.")
    return value


def ordered_render_map(function, jobs, threads):
    """Retain frame order, bounded lookahead, and propagate worker failures."""
    threads = render_thread_count(threads)
    if threads == 1:
        yield from map(function, jobs)
        return
    pending = deque()
    iterator = iter(jobs)
    with ThreadPoolExecutor(max_workers=threads, thread_name_prefix="visual-render") as executor:
        try:
            for _ in range(threads * 2):
                try:
                    job = next(iterator)
                except StopIteration:
                    break
                pending.append(executor.submit(function, job))
            while pending:
                yield pending.popleft().result()
                try:
                    job = next(iterator)
                except StopIteration:
                    continue
                pending.append(executor.submit(function, job))
        finally:
            for future in pending:
                future.cancel()
