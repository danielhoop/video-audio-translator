"""Validated review thresholds stored with one visual JSON."""

import math
from pathlib import Path


def apply_review_defaults(document, config):
    """Resolve visual preferences from command, metadata, project and global sources."""
    import copy
    from .backend_registry import config_precedence, read_config_layers
    precedence = config_precedence()
    layers = read_config_layers()
    if not layers["project"]:
        layers["global"] = config
    defaults = config.get("visual-review", {})
    if not defaults and not document.get("processing", {}).get("visual_review"):
        return document
    from .config_mirror import validate_review_defaults
    validate_review_defaults(defaults)
    result = copy.deepcopy(document)
    saved = result.setdefault("processing", {}).get("visual_review", {})
    def overlay(base, values):
        for key, value in values.items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                overlay(base[key], value)
            else:
                base[key] = copy.deepcopy(value)
        return base
    sources = {
        "metadata": saved,
        "project": layers["project"].get("visual-review", {}),
        "global": layers["global"].get("visual-review", defaults),
    }
    resolved = {}
    for source in reversed(precedence):
        if source == "arguments":
            continue
        values = sources[source]
        if isinstance(values, dict):
            overlay(resolved, values)
    result["processing"]["visual_review"] = resolved
    return result


def validate_target_font(value, *, config_path=None, config=None, auto_install=False):
    """Validate a named/local font; retain names for portable review metadata."""
    if not isinstance(value, str):
        raise ValueError("Visual target font must be a configured name, font file path or blank.")
    if not value.strip():
        return ""
    from .backend_registry import read_config
    from .fonts import font_selection, resolve_named_font
    config = config if config is not None else read_config(config_path)
    name, _, _ = font_selection(value, config)
    path = Path(resolve_named_font(value, config=config, config_path=config_path, auto_install=auto_install))
    if not path.is_file():
        raise ValueError(f"Font file not found: {path}")
    from PIL import ImageFont
    try:
        ImageFont.truetype(str(path), 20)
    except OSError as error:
        raise ValueError(f"Not a usable TrueType/OpenType font: {path}") from error
    return name or str(path)


def target_font(document):
    return document.get("processing", {}).get("visual_review", {}).get("target_font") or None


def overlap_argument(value):
    """Parse a CLI/config overlap; bare numbers retain pixel semantics."""
    import re
    if isinstance(value, dict):
        return validate_axis_overlap(value)
    match = re.fullmatch(r"\s*([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))\s*(px|%)?\s*", str(value))
    if not match:
        raise ValueError("Merge overlap requires a finite number with px or %, for example 20px or 20%.")
    return validate_axis_overlap({"value": float(match[1]), "unit": match[2] or "px"})


def validate_axis_overlap(value):
    if (not isinstance(value, dict) or set(value) != {"value", "unit"}
            or type(value["value"]) not in (int, float) or not math.isfinite(value["value"])
            or value["unit"] not in ("%", "px")):
        raise ValueError("Merge overlap requires a finite number and a unit of % or px.")
    return dict(value)


def validate_merge_overlap(value):
    if not isinstance(value, dict) or set(value) != {"horizontal", "vertical"}:
        raise ValueError("Merge overlap requires horizontal and vertical settings.")
    return {axis: validate_axis_overlap(value[axis]) for axis in ("horizontal", "vertical")}


def merge_overlap(document):
    saved = document.get("processing", {}).get("visual_review", {}).get("merge_overlap")
    # A former shared threshold does not override the new independent defaults.
    if saved is None or (isinstance(saved, dict) and set(saved) == {"value", "unit"}):
        saved = {"horizontal": {"value": -1.2, "unit": "%"}, "vertical": {"value": -1.2, "unit": "%"}}
    return validate_merge_overlap(saved)


def merge_detection_overlap(document):
    """Resolve frame-relative percentages to pixel thresholds for detection."""
    settings = merge_overlap(document)
    for axis, setting in settings.items():
        if setting["unit"] == "%":
            dimension = document.get("source", {}).get("width" if axis == "horizontal" else "height")
            if not isinstance(dimension, (int, float)) or isinstance(dimension, bool) or not math.isfinite(dimension) or dimension <= 0:
                raise ValueError("Frame width and height are required to resolve percentage merge thresholds.")
            setting["value"] = setting["value"] * dimension / 100
            setting["unit"] = "px"
        setting["value"] = int(round(setting["value"]))
    return settings


def validate_merge_text(value):
    if (not isinstance(value, dict) or set(value) != {"remove_hyphen", "dictionary_check_after_removal"}
            or any(type(flag) is not bool for flag in value.values())):
        raise ValueError("Merge text settings require boolean remove_hyphen and dictionary_check_after_removal.")
    return dict(value)


def merge_text_settings(document):
    saved = document.get("processing", {}).get("visual_review", {}).get("merge_text", {})
    if not isinstance(saved, dict):
        raise ValueError("Merge text settings must be an object.")
    return validate_merge_text({"remove_hyphen": True, "dictionary_check_after_removal": True, **saved})


def auto_translate_after_merge(document):
    value = document.get("processing", {}).get("visual_review", {}).get("auto_translate_after_merge", True)
    if type(value) is not bool:
        raise ValueError("Auto translate after merge must be true or false.")
    return value


KEYS = ("ocr_confidence_percent", "source_coverage_percent", "translation_coverage_percent", "numeric_skip_percent")
DEFAULTS = {
    "ocr_confidence_percent": 85,
    "source_coverage_percent": 80,
    "translation_coverage_percent": 80,
    "numeric_skip_percent": 75,
}


def validate_thresholds(values):
    if not isinstance(values, dict) or set(values) - set(KEYS):
        raise ValueError("Unknown review threshold setting.")
    for key, value in values.items():
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError(f"{key} must be a finite percentage from 0 to 100.")
    return dict(values)


def review_thresholds(document, config=None):
    config = config or {}
    dictionary = config.get("dictionary-review", {})
    processing = document.get("processing", {})
    result = dict(DEFAULTS)
    result["ocr_confidence_percent"] = 100 * processing.get("settings", {}).get(
        "ocr_review_confidence", config.get("video-translation", {}).get("ocr_review_confidence", .85))
    result["source_coverage_percent"] = dictionary.get("minimum_coverage_percent", DEFAULTS["source_coverage_percent"])
    result["translation_coverage_percent"] = dictionary.get("minimum_coverage_percent", DEFAULTS["translation_coverage_percent"])
    result["numeric_skip_percent"] = dictionary.get("numeric_skip_percent", DEFAULTS["numeric_skip_percent"])
    result.update(validate_thresholds(config.get("visual-review", {}).get("thresholds", {})))
    result.update(validate_thresholds(processing.get("visual_review", {}).get("thresholds", {})))
    return validate_thresholds(result)


def apply_ocr_threshold(document, thresholds):
    tracks = []
    for track in document["tracks"]:
        if not track.get("reviewed") and track.get("enabled", True):
            reasons = set(track.get("review_reasons", [])) - {"low-confidence"}
            if track["confidence"] * 100 < thresholds["ocr_confidence_percent"]:
                reasons.add("low-confidence")
            reasons = sorted(reasons)
            if reasons != track.get("review_reasons"):
                track = dict(track, review_reasons=reasons)
        tracks.append(track)
    return dict(document, tracks=tracks)
