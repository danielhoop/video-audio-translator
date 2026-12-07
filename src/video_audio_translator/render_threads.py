"""Bounded, ordered frame rendering with independent worker caches."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from .thread_settings import available_logical_cpus, resolve_thread_count


def default_render_threads():
    """Use 75% of process-available logical CPUs, rounded down, at least one."""
    return max(1, available_logical_cpus() * 3 // 4)


def render_thread_count(value):
    if value is None:
        return default_render_threads()
    return resolve_thread_count(value)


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
