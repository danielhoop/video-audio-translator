"""Shared fixed-column console progress formatting, without optional dependencies."""

import math
from datetime import datetime, timedelta


def format_progress(percent, elapsed, label, detail="", *, initial_percent=0):
    """Show remaining seconds and the estimated local finish time."""
    percent = min(100, max(0, percent)) if percent is not None and math.isfinite(percent) else None
    elapsed = max(0, elapsed) if math.isfinite(elapsed) else None
    percentage = f"{int(percent):3d}%" if percent is not None else "---%"
    duration = f"{int(elapsed):4d}s" if elapsed is not None else "----s"
    eta = None
    if percent == 100:
        eta = 0
    elif percent is not None and elapsed is not None and percent > initial_percent:
        eta = math.ceil(elapsed * (100-percent) / (percent-initial_percent))
    now = datetime.now().astimezone()
    if eta is None:
        remaining = "----s, --:--"
    else:
        finish = (now + timedelta(seconds=eta)).astimezone()
        remaining = f"{eta:4d}s, {finish:%H:%M}"
    suffix = " | ".join(str(value) for value in (label, detail) if value)
    wallclock = now.strftime("%H:%M")
    return f"{percentage} | {wallclock} | elapsed {duration} | ETA {remaining}" + (f" | {suffix}" if suffix else "")
