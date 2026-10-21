"""Validated review thresholds stored with one visual JSON."""

import math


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
    result.update(validate_thresholds(processing.get("visual_review", {}).get("thresholds", {})))
    return validate_thresholds(result)


def apply_ocr_threshold(document, thresholds):
    tracks = []
    for track in document["tracks"]:
        if not track.get("reviewed") and track.get("enabled", True):
            track = dict(track)
            reasons = set(track.get("review_reasons", [])) - {"low-confidence"}
            if track["confidence"] * 100 < thresholds["ocr_confidence_percent"]:
                reasons.add("low-confidence")
            track["review_reasons"] = sorted(reasons)
        tracks.append(track)
    return dict(document, tracks=tracks)
