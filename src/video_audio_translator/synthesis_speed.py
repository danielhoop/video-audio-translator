"""Model-specific corrections to proportional, total synthesis speed targets."""

import math
from bisect import bisect_left


def speed_settings(model: dict) -> dict:
    raw = model.get("dynamic_speed_increase", {})
    label = "dynamic_speed_increase"
    if not isinstance(raw, dict) or set(raw) - {"fixed_factor", "lookup_table"}:
        raise ValueError(f"{label} must contain only fixed_factor and lookup_table.")
    result = {}
    for name, fallback in (("fixed_factor", 1.0), ("lookup_table", {})):
        entry = raw.get(name, {})
        if not isinstance(entry, dict) or set(entry) - {"enabled", "value"}:
            raise ValueError(f"{label}.{name} must contain enabled and value.")
        enabled = entry.get("enabled", False)
        if type(enabled) is not bool:
            raise ValueError(f"{label}.{name}.enabled must be a boolean.")
        value = entry.get("value", fallback)
        if name == "fixed_factor":
            if type(value) not in (int, float) or not math.isfinite(value) or value < 1:
                raise ValueError(f"{label}.fixed_factor.value must be finite and >= 1.")
        else:
            if not isinstance(value, dict) or (enabled and not value):
                raise ValueError(f"{label}.lookup_table.value must be an object, nonempty when enabled.")
            seen = set()
            for key, factor in value.items():
                try:
                    speed = float(key)
                except (TypeError, ValueError):
                    raise ValueError(f"{label} lookup keys must be positive finite speeds.") from None
                if (not isinstance(key, str) or not math.isfinite(speed) or speed <= 0
                        or speed in seen):
                    raise ValueError(f"{label} lookup keys must be unique positive finite speeds.")
                if type(factor) not in (int, float) or not math.isfinite(factor) or factor <= 0:
                    raise ValueError(f"{label} lookup factors must be positive finite numbers.")
                seen.add(speed)
        result[name] = {"enabled": enabled, "value": value}
    if all(entry["enabled"] for entry in result.values()):
        raise ValueError(f"{label}: fixed_factor and lookup_table are mutually exclusive.")
    return result


def next_speed(current_speed: float, duration: float, window: float, settings: dict, maximum: float = 2.0) -> dict:
    """Correct the total candidate once, including on subsequent retries."""
    if window <= 0 or duration <= 0:
        raise ValueError("Speed adjustment requires positive duration and source window.")
    candidate = current_speed * duration / window
    return correct_speed(candidate, settings, maximum)


def correct_speed(candidate: float, settings: dict, maximum: float = 2.0) -> dict:
    """Apply the model correction once to an already calculated total speed."""
    if not math.isfinite(maximum) or not 0.5 <= maximum <= 2.0:
        raise ValueError("--speedup-max must be between 0.5 and 2.0.")
    factor = 1.0
    lookup = None
    method = "none"
    if settings["fixed_factor"]["enabled"]:
        method = "fixed_factor"
        factor = settings[method]["value"]
    elif settings["lookup_table"]["enabled"]:
        method = "lookup_table"
        points = sorted((float(key), value) for key, value in settings[method]["value"].items())
        if points[0][0] <= candidate <= points[-1][0]:
            index = bisect_left([point[0] for point in points], candidate)
            right, value = points[index]
            if candidate == right:
                lookup = value
            else:
                left, previous = points[index - 1]
                lookup = previous + (value - previous) * (candidate - left) / (right - left)
            factor = max(1.0, lookup)
    corrected = candidate * factor
    return {"method": method, "uncorrected_total_speed": candidate,
            "lookup_value": lookup, "correction_factor": factor,
            "corrected_total_speed": corrected, "speed": min(maximum, corrected),
            "speed_capped": corrected > maximum}
