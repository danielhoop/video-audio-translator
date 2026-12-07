"""CPU counts and portable thread settings shared by CLI and backends."""

import math
import os
import re


class ThreadCount:
    """Backend option type for an integer count or a CPU percentage."""


def available_logical_cpus():
    count = getattr(os, "process_cpu_count", lambda: None)()
    if count is None and hasattr(os, "sched_getaffinity"):
        try:
            count = len(os.sched_getaffinity(0))
        except (OSError, NotImplementedError):
            pass
    return max(1, count or os.cpu_count() or 1)


def thread_setting(value):
    """Validate a setting while keeping percentages portable until resolved."""
    if isinstance(value, str):
        value = value.strip()
        if re.fullmatch(r"[+-]?\d+", value):
            value = int(value)
        elif re.fullmatch(r"(?:\d+(?:\.\d*)?|\.\d+)%", value) and 0 <= float(value[:-1]) <= 100:
            return value
    if type(value) is int and value > 0:
        return value
    raise ValueError("Expected a positive integer or a percentage from 0% to 100%.")


def resolve_thread_count(value, *, available=None):
    value = thread_setting(value)
    if isinstance(value, int):
        return value
    if available is None:
        available = available_logical_cpus()
    percent = float(value[:-1])
    return min(available, max(1, math.floor(available * percent / 100 + 0.5)))
