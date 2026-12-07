"""Temporary opt-in OCR diagnostics: set VAT_OCR_PROFILE to a new JSON path."""

import cProfile
from collections import defaultdict
from contextvars import ContextVar
from functools import wraps
import json
import os
from pathlib import Path
import platform
import pstats
import sys
from time import perf_counter, process_time


_current = ContextVar("visual_profile", default=None)


def measured(category, function, *args, **kwargs):
    profile = _current.get()
    if profile is None:
        return function(*args, **kwargs)
    started = perf_counter()
    try:
        return function(*args, **kwargs)
    finally:
        profile[category][0] += perf_counter() - started
        profile[category][1] += 1


def measured_frames(frames):
    iterator = iter(frames)
    while True:
        try:
            frame = measured("decode", next, iterator)
        except StopIteration:
            return
        yield frame


def profile_ocr(function):
    @wraps(function)
    def wrapped(args, *positional, **kwargs):
        destination = os.environ.get("VAT_OCR_PROFILE")
        if not destination or kwargs.get("_scan_part") is not None:
            return function(args, *positional, **kwargs)
        path = Path(destination).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        # Profiling never overwrites an existing file, including source artifacts.
        with path.open("x", encoding="utf-8") as output:
            categories = defaultdict(lambda: [0.0, 0])
            token = _current.set(categories)
            profile = cProfile.Profile()
            started, cpu_started = perf_counter(), process_time()
            result, error = None, None
            try:
                profile.enable()
                result = function(args, *positional, **kwargs)
                return result
            except BaseException as failure:
                error = type(failure).__name__
                raise
            finally:
                profile.disable()
                wall, cpu = perf_counter()-started, process_time()-cpu_started
                _current.reset(token)
                stats = pstats.Stats(profile).stats
                functions = [{"file": key[0], "line": key[1], "function": key[2],
                              "primitive_calls": value[0], "calls": value[1],
                              "self_seconds": value[2], "cumulative_seconds": value[3]}
                             for key, value in stats.items()]
                report = {"wall_seconds": wall, "process_cpu_seconds": cpu,
                          "status": "failed" if error else "complete", "error": error,
                          "python": sys.version, "platform": platform.platform(),
                          "logical_cpus": os.cpu_count(),
                          "settings": {name: getattr(args, name, None) for name in (
                              "source_language", "secondary_source_language", "range_from", "range_to", "sequence_length",
                              "video_translation_interval", "ocr_min_length", "ocr_review_confidence",
                              "ocr_backend_option", "ocr_threads", "resume")},
                          "categories": {name: {"seconds": value[0], "calls": value[1]}
                                         for name, value in categories.items()},
                          "functions": sorted(functions, key=lambda value: value["self_seconds"], reverse=True)}
                if result is not None:
                    report["stats"] = result["processing"]["stats"]
                    report["ocr_identity"] = result["processing"].get("ocr_identity")
                    report["ocr_threads"] = result["processing"].get("ocr_threads")
                    report["effective_settings"] = result["processing"].get("settings")
                    report["track_count"] = len(result["tracks"])
                    report["media"] = result["source"]
                json.dump(report, output, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                output.write("\n")
                print(f"OCR profile: {wall:.2f}s wall, {cpu:.2f}s process CPU; {path}", file=sys.stderr, flush=True)
    return wrapped
