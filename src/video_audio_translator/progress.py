"""Shared fixed-column console progress formatting, without optional dependencies."""

import math
from datetime import datetime


def format_progress(percent, elapsed, label, detail="", *, initial_percent=0):
    """Local wall-clock time accompanies ETA based on work completed this run."""
    percent = min(100, max(0, percent)) if percent is not None and math.isfinite(percent) else None
    elapsed = max(0, elapsed) if math.isfinite(elapsed) else None
    percentage = f"{int(percent):3d}%" if percent is not None else "---%"
    duration = f"{int(elapsed):4d}s" if elapsed is not None else "----s"
    eta = None
    if percent == 100:
        eta = 0
    elif percent is not None and elapsed is not None and percent > initial_percent:
        eta = math.ceil(elapsed * (100-percent) / (percent-initial_percent))
    remaining = f"{eta:4d}s" if eta is not None else "----s"
    suffix = " | ".join(str(value) for value in (label, detail) if value)
    wallclock = datetime.now().strftime("%H:%M")
    return f"{percentage} | {wallclock} | elapsed {duration} | ETA {remaining}" + (f" | {suffix}" if suffix else "")
