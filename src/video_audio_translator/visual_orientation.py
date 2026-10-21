"""Selective quarter-turn OCR and coordinate transforms; no inference imports."""

import copy
import re


def rotation_angles(value):
    if not isinstance(value, str):
        raise ValueError("--ocr-rotation must be 90,270 (or 90,-90), 90, 270, or none.")
    if value.strip().lower() == "none":
        return ()
    try:
        parts = value.split(",")
        numbers = tuple(int(part.strip()) for part in parts)
        if not numbers or any(angle not in (90, 270, -90, -270) for angle in numbers):
            raise ValueError()
        angles = tuple(dict.fromkeys(angle % 360 for angle in numbers))
    except ValueError:
        raise ValueError("--ocr-rotation accepts 90 and/or 270 (-90), or none.") from None
    return angles


def rotation_argument(value):
    rotation_angles(value)
    return value


def rotate_box(box, dimensions, angle):
    """Map a box through a PIL counterclockwise quarter turn."""
    x0, y0, x1, y1 = box
    width, height = dimensions
    if angle == 90:
        return [y0, width-x1, y1, width-x0]
    if angle == 270:
        return [height-y1, x0, height-y0, x1]
    raise ValueError("Expected a quarter-turn angle.")


def upright_vertical_lines(image, lines, angles, recognize, frequency, languages):
    """Retry tall detected regions only; retain original source coordinates."""
    from .visual_text import bounds

    result = copy.deepcopy(lines)
    for line in result:
        box = bounds(line["polygon"])
        width, height = box[2]-box[0], box[3]-box[1]
        if not angles or height < 16 or height < 1.5*width:
            continue
        # A little surrounding background avoids clipping detector-edge glyphs.
        margin = max(2, round(width*0.1))
        crop = image.crop((max(0, int(box[0])-margin), max(0, int(box[1])-margin),
                           min(image.width, int(box[2]+0.999)+margin),
                           min(image.height, int(box[3]+0.999)+margin)))
        candidates = []
        for angle in angles:
            recognized = recognize(crop.rotate(angle, expand=True), angle)
            ordered = sorted(recognized, key=lambda item: (bounds(item["polygon"])[1], bounds(item["polygon"])[0]))
            text = " ".join(item["text"] for item in ordered).strip()
            if not text:
                continue
            confidence = min(item["confidence"] for item in ordered)
            words = re.findall(r"[^\W\d_]{3,}", text, re.UNICODE)
            plausibility = max((sum(frequency(word, language) for word in words)/len(words)
                                for language in languages), default=0) if words else 0
            # Widely spaced diagram lettering can be returned as "Ladu n g".
            # Consider the joined reading for direction scoring only; preserve
            # the recognized text for review instead of silently correcting it.
            compact = re.sub(r"\s+", "", text)
            if compact.isalpha():
                plausibility = max([plausibility] + [frequency(compact, language) for language in languages])
            candidates.append({"angle": angle, "text": text, "confidence": confidence,
                               "score": confidence + 0.08*min(5, plausibility)})
        ranked = sorted(candidates, key=lambda item: item["score"], reverse=True)
        line["rotation_recognition"] = {"original_text": line["text"],
                                         "original_confidence": line["confidence"],
                                         "candidates": candidates,
                                         "ambiguous": not ranked or (len(ranked) > 1 and
                                             ranked[0]["score"]-ranked[1]["score"] < 0.1)}
        if ranked:
            selected = ranked[0]
            line.update(text=selected["text"], confidence=selected["confidence"],
                        rotation=selected["angle"])
    return result
