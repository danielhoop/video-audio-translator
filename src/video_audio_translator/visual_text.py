"""Pure geometry, review and style rules for stationary visual text."""

import math
import re
import unicodedata

DEFAULT_OCR_INCLUDE = "[a-zA-Z]"


def ocr_include_pattern(value):
    """An optional search pattern that OCR text must match to be included."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("--ocr-include must be a regular expression or null.")
    try:
        return re.compile(value)
    except re.error as error:
        raise ValueError(f"Invalid --ocr-include regular expression: {error}") from error


def ocr_include_argument(value):
    if value is False or value is None or (isinstance(value, str) and value.strip().lower() in ("", "false")):
        return None
    ocr_include_pattern(value)
    return value


def ocr_include_stage(value):
    if value not in ("single", "merged"):
        raise ValueError("--ocr-include-stage must be single or merged.")
    return value


DEFAULTS = {
    "secondary_language_min_margin": 0.8, "secondary_language_min_coverage": 0.7,
    "probe_interval": 0.1, "probe_width": 480, "scene_threshold": 0.22,
    "change_threshold": 0.035, "region_change_threshold": 0.16,
    "force_ocr_seconds": 5.0, "background_offset": 0.12,
    # Retained for compatibility with existing configs; median sampling ignores
    # these former patch-size and consistency-check settings.
    "background_patch": 0.12, "color_bin_size": 24, "color_tolerance": 40,
    "minimum_dominance": 0.65, "foreground_palette": ["#ffffff", "#111111"],
    "minimum_contrast": 4.5, "padding": 0.10, "minimum_font_size": 10,
    "end_padding_ms": 80, "ocr_review_confidence": 0.85,
    "dictionary_min_zipf": 2.0, "max_rotation_degrees": 3.0,
    "encoder": "libx264", "crf": 20, "preset": "medium",
    "font": None,
    "retry_ocr_scale": 2.0, "max_ocr_retries_per_sample": 3, "max_geometry_drift": 2.0,
    "similar_frame_lookahead_seconds": 60.0, "similar_frame_minimum_frames": 60,
    "similar_frame_parent_position": 2, "similar_frame_position_percent": 3.0,
    "similar_frame_count_percent": 20.0, "similar_frame_text_percent": 10.0,
    "family_builder": "dynamic",
    "text_background_sampling": "grouped",
    "text_motion_distance_percent": 3.0,
    "text_motion_max_position_percent": 15.0,
}


def settings_from_config(config, *, ocr_review_confidence=None):
    settings = {**DEFAULTS, **config.get("video-translation", {})}
    if settings["family_builder"] not in ("static", "dynamic"):
        raise ValueError("video-translation.family_builder must be static or dynamic.")
    if settings["text_background_sampling"] not in ("single", "grouped"):
        raise ValueError("video-translation.text_background_sampling must be single or grouped.")
    if ocr_review_confidence is not None:
        settings["ocr_review_confidence"] = ocr_review_confidence
    for key, value in settings.items():
        if key not in DEFAULTS:
            raise ValueError(f"Unknown video-translation setting {key!r}.")
        if key == "foreground_palette":
            if not isinstance(value, list) or not value or any(
                    not isinstance(v, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", v) for v in value):
                raise ValueError("foreground_palette requires #RRGGBB colors.")
        elif key == "font":
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError("video-translation.font must be a configured name, file path or null.")
        elif isinstance(DEFAULTS[key], str):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Invalid video-translation.{key}.")
        else:
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError(f"video-translation.{key} must be finite and nonnegative.")
            if type(DEFAULTS[key]) is int and type(value) is not int:
                raise ValueError(f"video-translation.{key} must be an integer.")
    for key in ("probe_interval", "probe_width", "force_ocr_seconds", "color_bin_size", "minimum_font_size", "retry_ocr_scale",
                "similar_frame_lookahead_seconds", "similar_frame_minimum_frames", "similar_frame_parent_position"):
        if settings[key] <= 0:
            raise ValueError(f"video-translation.{key} must be positive.")
    for key in ("scene_threshold", "change_threshold", "region_change_threshold", "minimum_dominance", "ocr_review_confidence", "secondary_language_min_coverage"):
        if not 0 <= settings[key] <= 1:
            raise ValueError(f"video-translation.{key} must be in [0, 1].")
    if settings["color_bin_size"] > 256 or settings["crf"] > 51:
        raise ValueError("color_bin_size must be <=256 and crf <=51.")
    from .visual_motion import distance_percent
    distance_percent(settings["text_motion_distance_percent"])
    distance_percent(settings["text_motion_max_position_percent"])
    if (settings["similar_frame_position_percent"] > 100 or settings["similar_frame_count_percent"] > 100
            or settings["similar_frame_text_percent"] > 100
            or settings["similar_frame_minimum_frames"] != int(settings["similar_frame_minimum_frames"])
            or settings["similar_frame_parent_position"] != int(settings["similar_frame_parent_position"])):
        raise ValueError("Similar-frame thresholds must be percentages <=100; frame and parent positions must be integers.")
    if not 1 <= settings["retry_ocr_scale"] <= 4 or settings["max_ocr_retries_per_sample"] > 16:
        raise ValueError("retry_ocr_scale must be in [1, 4]; max_ocr_retries_per_sample must be <=16.")
    return settings


def confusable_text(text):
    """Used only for tracking disagreements, never as translation input/cache text."""
    return normalized_text(text).translate(str.maketrans({"I": "|", "l": "|", "1": "|", "O": "o", "0": "o"}))


def text_character_count(text):
    """Count letters/digits; whitespace, punctuation and logo symbols add no evidence."""
    return sum(character.isalnum() for character in unicodedata.normalize("NFC", text))


def select_source_language(text, primary, secondary, settings, frequency):
    """Dictionary plausibility, deliberately separate from recognition confidence."""
    if not secondary:
        return primary, {"method": "primary-only", "selected": primary}
    words = [w for w in re.findall(r"[^\W\d_]+", text, re.UNICODE) if len(w) >= 2]
    scores = {}
    total = sum(len(word) for word in words)
    for language in (primary, secondary):
        values = [(len(word), frequency(word, language)) for word in words]
        scores[language] = {
            "mean_zipf": sum(length*score for length,score in values)/total if total else 0,
            "known_fraction": sum(length for length,score in values if score >= settings["dictionary_min_zipf"])/total if total else 0,
        }
    first, second = scores[primary], scores[secondary]
    margin = second["mean_zipf"]-first["mean_zipf"]
    selected = primary
    if (total and margin > 0 and margin >= settings["secondary_language_min_margin"]
            and second["known_fraction"] >= settings["secondary_language_min_coverage"]
            and second["known_fraction"] >= first["known_fraction"]
            and (first["known_fraction"] < settings["secondary_language_min_coverage"]
                 or margin >= 1.5*settings["secondary_language_min_margin"])):
        selected = secondary
    return selected, {"method": "dictionary-plausibility", "selected": selected,
                      "scores": scores, "reason": "secondary-more-plausible" if selected == secondary else
                      "primary-preferred" if total else "no-word-evidence"}


def normalized_text(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def validate_picture(frame):
    if getattr(frame, "rotation", 0):
        raise ValueError("Rotated video is unsupported; normalize orientation first.")
    if any(component.bits > 8 for component in frame.format.components) or int(getattr(frame, "color_trc", 0)) in (16, 18):
        raise ValueError("High-bit-depth/HDR video needs color conversion before visual translation.")


def bounds(polygon):
    return [min(p[0] for p in polygon), min(p[1] for p in polygon),
            max(p[0] for p in polygon), max(p[1] for p in polygon)]


def box_overlap(a, b):
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - intersection
    return intersection / union if union else 0


def group_lines(lines):
    """Conservatively join vertically adjacent, left-aligned OCR lines."""
    groups = []
    for line in sorted(lines, key=lambda l: (bounds(l["polygon"])[1], bounds(l["polygon"])[0])):
        box = bounds(line["polygon"])
        vertical = line.get("rotation", 0) != 0 or box[3]-box[1] > 1.5*(box[2]-box[0])
        group = next((g for g in reversed(groups) if
                      not vertical and not g.get("vertical")
                      and line.get("rotation", 0) == g["lines"][0].get("rotation", 0)
                      and 0 <= box[1] - g["bbox"][3] <= 0.65 * (box[3]-box[1])
                      and abs(box[0]-g["bbox"][0]) <= 0.8 * (box[3]-box[1])), None)
        if group is None:
            groups.append({"lines": [line], "bbox": box, "vertical": vertical,
                           "rotation": line.get("rotation", 0)})
        else:
            group["lines"].append(line)
            group["bbox"] = [min(box[0], group["bbox"][0]), group["bbox"][1],
                             max(box[2], group["bbox"][2]), box[3]]
    for group in groups:
        group["raw_text"] = "\n".join(l["text"].strip() for l in group["lines"]).strip()
        group["confidence"] = min(l["confidence"] for l in group["lines"])
    return groups


def concatenate_ocr_letters(text, language, frequency, minimum_zipf=2.0):
    """Join edge letter fragments once, with conservative dictionary evidence."""
    tokens = list(re.finditer(r"\w+|[^\w\s]+", text))
    proposals = []
    for index, token in enumerate(tokens):
        word = token.group()
        if not word.isalpha() or len(word) < 2:
            continue
        original_score = frequency(word, language)
        # A common intact word is evidence for keeping separate symbols/words,
        # e.g. "a round", "I am", or a diagram's "Strom I".
        if original_score >= max(4.0, minimum_zipf):
            continue
        first, last = index, index
        while first > 0:
            previous = tokens[first-1]
            if (len(previous.group()) != 1 or not previous.group().isalpha() or
                    not re.fullmatch(r"[ \t]+", text[previous.end():tokens[first].start()])):
                break
            first -= 1
        while last+1 < len(tokens):
            following = tokens[last+1]
            if (len(following.group()) != 1 or not following.group().isalpha() or
                    not re.fullmatch(r"[ \t]+", text[tokens[last].end():following.start()])):
                break
            last += 1
        spans = {(first,index), (index,last), (first,last)}
        for left, right in sorted(spans):
            if left == right:
                continue
            joined = "".join(item.group() for item in tokens[left:right+1])
            score = frequency(joined, language)
            if score < minimum_zipf or score < original_score+0.75:
                continue
            start, end = tokens[left].start(), tokens[right].end()
            proposals.append({"reason": "auto-concat", "from": text[start:end], "to": joined,
                              "start": start, "end": end, "language": language,
                              "original_word_zipf": original_score, "joined_word_zipf": score})
    selected = []
    for proposal in sorted(proposals, key=lambda item: (item["joined_word_zipf"]-item["original_word_zipf"],
                                                       item["end"]-item["start"]), reverse=True):
        if not any(proposal["start"] < item["end"] and item["start"] < proposal["end"] for item in selected):
            selected.append(proposal)
    for item in sorted(selected, key=lambda item: item["start"], reverse=True):
        text = text[:item["start"]] + item["to"] + text[item["end"]:]
    return text, sorted(selected, key=lambda item: item["start"])


def review_text(text, language, confidence, settings, frequency, glossary):
    """Suggest limited confusable substitutions; never silently spell-correct."""
    text = text.strip()
    if text in glossary:
        return glossary[text].strip(), [], [{"from": text, "to": glossary[text].strip(), "reason": "glossary"}]
    reasons, suggestions = [], []
    if confidence < settings["ocr_review_confidence"]:
        reasons.append("low-confidence")
    for token in re.findall(r"[^\W_]+(?:[-’'][^\W_]+)*", text, re.UNICODE):
        if len(token) < 3 or token.isdigit():
            continue
        score = frequency(token, language)
        if score >= settings["dictionary_min_zipf"]:
            continue
        alternatives = set()
        for index, char in enumerate(token):
            for replacement in {"0": "Oo", "O": "0", "1": "Il", "I": "l", "l": "I"}.get(char, ""):
                candidate = token[:index] + replacement + token[index+1:]
                if frequency(candidate, language) >= settings["dictionary_min_zipf"]:
                    alternatives.add(candidate)
        if alternatives:
            reasons.append("ocr-ambiguity")
            suggestions.append({"token": token, "alternatives": sorted(alternatives)})
        else:
            # Informational: compounds, names and technical terms need not be in a dictionary.
            suggestions.append({"token": token, "reason": "not-in-dictionary"})
    return text, sorted(set(reasons)), suggestions


def luminance(rgb):
    values = [v/255 for v in rgb]
    values = [v/12.92 if v <= 0.04045 else ((v+0.055)/1.055)**2.4 for v in values]
    return sum(v*w for v, w in zip(values, (0.2126, 0.7152, 0.0722)))


def contrast(a, b):
    lo, hi = sorted((luminance(a), luminance(b)))
    return (hi+0.05)/(lo+0.05)


def readable_colors(background, palette, minimum):
    """Prefer configured colors; contrast wins over matching the source picture."""
    foreground = max(palette, key=lambda color: contrast(background, color))
    fallback = False
    if contrast(background, foreground) < minimum:
        foreground = max(((0, 0, 0), (255, 255, 255)), key=lambda color: contrast(background, color))
        fallback = True
    if contrast(background, foreground) < minimum:
        background, foreground = (0, 0, 0), (255, 255, 255)
    return list(background), list(foreground), contrast(background, foreground), fallback


def estimate_background(image, polygon, settings, *, pixels=None, polygons=None):
    """Pool eight 3x3 border patches per polygon and take their RGB median."""
    import numpy as np

    if image.width <= 0 or image.height <= 0:
        raise ValueError("Cannot sample background from an empty image.")
    # Rendering already provides RGB pictures. Crop just the tiny patches rather
    # than copying the entire frame into an array to read 72 pixels per region.
    rgb = (image if image.mode == "RGB" else image.convert("RGB")) if pixels is None else None
    patch_width, patch_height = min(3, image.width), min(3, image.height)
    samples = []
    for region in polygons if polygons is not None else [polygon]:
        points = np.array(region, dtype=float)
        center = points.mean(axis=0)
        height = max(1, (np.linalg.norm(points[3]-points[0]) + np.linalg.norm(points[2]-points[1]))/2)
        offset = max(2, height * settings["background_offset"])
        midpoints = (points + np.roll(points, -1, axis=0)) / 2
        for point in np.concatenate((points, midpoints)):
            vector = point - center
            vector /= max(1, np.linalg.norm(vector))
            x, y = np.rint(point + vector * (offset + 1)).astype(int)
            # Translate the whole patch into the picture, preserving all nine
            # samples at edges instead of clipping or dropping a position.
            x0 = min(max(0, x-1), image.width-patch_width)
            y0 = min(max(0, y-1), image.height-patch_height)
            x1, y1 = x0+patch_width, y0+patch_height
            if pixels is None:
                patch = np.asarray(rgb.crop((x0, y0, x1, y1)))
            else:
                patch = pixels[y0:y1, x0:x1]
            samples.append(patch.reshape(-1, 3))
    if not samples:
        raise ValueError("Background sampling needs at least one polygon.")
    color = np.median(np.concatenate(samples), axis=0).astype(int).tolist()
    palette = [tuple(bytes.fromhex(v[1:])) for v in settings["foreground_palette"]]
    color, foreground, ratio, fallback = readable_colors(color, palette, settings["minimum_contrast"])
    return {"background": color, "foreground": foreground, "method": "outside-border-median-3x3",
            "contrast": ratio, "color_fallback": fallback}


def rotation(polygon):
    a, b, c, d = polygon
    return max(abs(math.degrees(math.atan2(b[1]-a[1], b[0]-a[0]))),
               abs(math.degrees(math.atan2(c[1]-d[1], c[0]-d[0]))),
               abs(math.degrees(math.atan2(d[0]-a[0], d[1]-a[1]))),
               abs(math.degrees(math.atan2(c[0]-b[0], c[1]-b[1]))))
