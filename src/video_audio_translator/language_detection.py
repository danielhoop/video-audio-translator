"""Conservative text language tags, independent of audio decoding windows."""

import copy
import math
import sys
from importlib.metadata import version

from .models import normalize_language


def annotate_languages(document: dict, threshold: float) -> dict:
    from lingua import LanguageDetectorBuilder

    if not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("--language-confidence-threshold must be between 0 and 1.")
    fallback = normalize_language(document["language"])
    detector = LanguageDetectorBuilder.from_all_languages().build()
    result = copy.deepcopy(document)
    switched = uncertain = 0
    print(f"Detecting segment languages locally; fallback {fallback}, "
          f"switch confidence > {threshold:g}.", file=sys.stderr, flush=True)
    for segment in result["segments"]:
        scores = detector.compute_language_confidence_values(segment["text"])
        top = scores[0] if scores else None
        code = top.language.iso_code_639_1 if top is not None else None
        proposed = code.name.lower() if code is not None else None
        confidence = float(top.value) if top is not None else 0.0
        if not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("Language detector returned an invalid confidence score.")
        used_fallback = proposed is None or (proposed != fallback and confidence <= threshold)
        selected = fallback if used_fallback else proposed
        segment["language"] = selected
        segment["language_detection"] = {
            "proposed_language": proposed, "confidence": confidence,
            "selected_language": selected, "fallback_language": fallback,
            "fallback_applied": used_fallback, "threshold": threshold,
            "review_recommended": used_fallback or confidence <= threshold,
        }
        switched += selected != fallback
        uncertain += used_fallback
    result["languages"] = sorted({segment["language"] for segment in result["segments"]})
    result["language_detection"] = {
        "backend": "lingua", "version": version("lingua-language-detector"),
        "fallback_language": fallback, "confidence_threshold": threshold,
        "decision_rule": "switch_only_when_confidence_strictly_exceeds_threshold",
        "scope": "transcript_segment_text", "switched_segments": switched,
        "fallback_segments": uncertain,
    }
    print(f"Language tagging complete: {switched} segments use another language; "
          f"{uncertain} use the conservative fallback. Review flags are in JSON.", file=sys.stderr, flush=True)
    return result
