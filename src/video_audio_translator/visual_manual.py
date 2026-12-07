"""Manual visual regions and OCR jobs processed by the ordered save worker."""

import copy
import uuid
from pathlib import Path

from .visual_merge_text import UNCERTAIN_READING_ORDER


def frame_reference(frame):
    """Keep frame identity and seek information without copying OCR and membership lists."""
    return {key: frame[key] for key in ('id', 'name', 'timestamp', 'pts', 'time_base', 'image')
            if key in frame}


def queue_merge_ocr(document, identifier, *, frame_document=None, frame=None):
    """Use rectangle OCR, retaining ordered text only as a fallback."""
    from .visual_review import frame_index
    from .visual_review_settings import auto_translate_after_merge

    track = next(item for item in document['tracks'] if item['id'] == identifier)
    if frame is None:
        children = set(track['merged_from'])
        frame = next((frame for frame in frame_index(frame_document or document)
                      if children.issubset(frame['track_ids'])), None)
    if frame is None:
        return
    track['_merge_ocr_fallback'] = track['text']
    track['_merge_ocr_translate'] = auto_translate_after_merge(document)
    track['text'] = ''
    track['review_frame'] = frame_reference(frame)
    track['_manual_ocr_request'] = uuid.uuid4().hex
    track.pop('_translation_request', None)
    if track.get('translated_text'):
        track['translation_outdated'] = True
    uncertain_order = UNCERTAIN_READING_ORDER in track.get('review_reasons', [])
    track['review_reasons'] = ['merge-ocr-pending']
    if uncertain_order:
        track['review_reasons'].append(UNCERTAIN_READING_ORDER)


def add_region(document, frame_name, box, rotation=0, scope="Single frame"):
    from .visual_review import frame_index
    from .visual_frame_similarity import frame_family_map
    from .visual_timeline import stored_spans

    frames = frame_index(document)
    frame = next(item for item in frames if item["name"] == frame_name)
    if rotation not in (0, 90, 270) or scope not in ("Frame family", "Single frame"):
        raise ValueError("Invalid manual text rotation or scope.")
    width, height = document["source"]["width"], document["source"]["height"]
    x0, x1 = sorted((max(0, min(width, box[0])), max(0, min(width, box[2]))))
    y0, y1 = sorted((max(0, min(height, box[1])), max(0, min(height, box[3]))))
    if x1 - x0 < 1 or y1 - y0 < 1:
        raise ValueError("Draw a rectangle at least one video pixel wide and high.")
    members = [frame]
    if scope == "Frame family":
        families = frame_family_map(document)
        family = families.get(frame_name)
        if family:
            members = [item for item in frames if families.get(item["name"]) == family]
    duration = document["source"]["duration"]
    windows = [(item["timestamp"], min((other["timestamp"] for other in frames
                if other["timestamp"] > item["timestamp"]), default=duration)) for item in members]
    start, end = min(a for a, _ in windows), max(b for _, b in windows)
    if end <= start:
        raise ValueError("This frame has no display duration.")
    from .visual_ids import next_numbered_id
    identifier = next_numbered_id(document["tracks"], "mn")
    polygon = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    track = dict(id=identifier, manual_created=True, manual_scope=scope,
                 start=start, end=end, display_spans=stored_spans([(start, end)]),
                 bbox=[x0, y0, x1, y1], polygon=polygon, rotation=rotation,
                 text="", raw_text="", confidence=0.0, line_count=1, lines=[],
                 language=document["source_language"], enabled=True, reviewed=False,
                 review_reasons=["manual-ocr-pending"], observations=[],
                 review_frame=frame_reference(frame), review_image=frame.get("image"),
                 sample_background=True, style={}, _manual_ocr_request=uuid.uuid4().hex)
    working = dict(document, tracks=[*document["tracks"], track])
    working.pop("frame_text_lengths", None)
    return working, {identifier: None}, identifier


def _reading_rows(lines):
    """Order upright OCR fragments by row, tolerating uneven word-box tops."""
    from .visual_text import bounds

    rows = []
    for line in sorted(lines, key=lambda item: (bounds(item["polygon"])[1], bounds(item["polygon"])[0])):
        box = bounds(line["polygon"])

        def shares_row(other):
            previous = bounds(other["polygon"])
            overlap = min(box[3], previous[3]) - max(box[1], previous[1])
            height = min(box[3] - box[1], previous[3] - previous[1])
            return height > 0 and overlap >= height * 0.5

        # Compare every member so a tall box cannot chain distinct rows together.
        row = next((row for row in rows if all(shares_row(other) for other in row)), None)
        if row is None:
            rows.append([line])
        else:
            row.append(line)
    for row in rows:
        row.sort(key=lambda item: bounds(item["polygon"])[0])
    return rows


def merge_ocr_key(frame, box):
    return (frame.get('pts'), str(frame.get('time_base')), frame['timestamp'], tuple(box))


def recognize_region(image, track, engine, settings):
    """Recognize a native-resolution crop of a clean, caller-owned frame."""
    from .video_translation import validate_lines
    from .visual_text import estimate_background
    crop = image.crop(tuple(track["bbox"]))
    crop_width, crop_height = crop.size
    if track["rotation"]:
        crop = crop.rotate(track["rotation"], expand=True)
    lines = engine.recognize(crop)
    validate_lines(lines, crop.width, crop.height)
    rows = _reading_rows(lines)
    # The recognizer may retain the crop-relative lines in its cache.
    lines = [dict(line) for row in rows for line in row]
    text = "\n".join(" ".join(line["text"] for line in row) for row in rows)
    # Keep stored line geometry in the same native coordinates as ordinary OCR.
    x0, y0, x1, y1 = track["bbox"]
    for line in lines:
        polygon = []
        for x, y in line["polygon"]:
            if track["rotation"] == 90:
                x, y = crop_width-y, x
            elif track["rotation"] == 270:
                x, y = y, crop_height-x
            polygon.append([x0 + x*(x1-x0)/crop_width, y0 + y*(y1-y0)/crop_height])
        line["polygon"] = polygon
        line["rotation"] = track["rotation"]
    return dict(text=text, raw_text=text, confidence=min((line["confidence"] for line in lines), default=0.0),
                line_count=max(1, len(rows)), lines=lines,
                style=estimate_background(image, track["polygon"], settings))


class ManualOCR:
    def __init__(self, config_path=None, *, review_directory=Path("."), original_frames=None, merge_results=None,
                 config=None):
        self.config_path = config_path
        self.config = config
        self.review_directory = review_directory
        self.original_frames = original_frames if original_frames is not None else {}
        self.completed = {}
        self.engines = {}
        self.merge_results = merge_results if merge_results is not None else {}

    def recognize(self, document, track):
        cached = self.merge_results.get(merge_ocr_key(track['review_frame'], track['bbox']))
        if cached is not None:
            return copy.deepcopy(cached)
        from .backend_registry import backend_class
        from .video_translation import ensure_packages, digest
        from .visual_transfer_ui import original_frame_image
        from .visual_text import settings_from_config
        from .backend_registry import read_config

        identity = document.get("processing", {}).get("ocr_identity", {})
        definition = identity.get("model")
        if not definition or not identity.get("files"):
            raise ValueError("This JSON has no recorded OCR model. Enter the text manually.")
        adapter = backend_class("ocr", definition["name"], self.config_path, model=definition["model"])
        adapter = type("RecordedManualOCR", (adapter,), {"configuration": definition})
        path = Path(identity["files"][0]["path"]).parent
        options = identity.get("options", {})
        key = digest([definition, str(path), options])
        if key not in self.engines:
            ensure_packages(adapter.dependencies, False)
            adapter.validate_model(path)
            self.engines[key] = adapter(path, options)
        image = self.original_frames.get(track['review_frame'].get('name'))
        if image is None:
            image = original_frame_image(document, track["review_frame"])
        return recognize_region(image, track, self.engines[key],
                                settings_from_config(read_config(self.config_path)))


    def select_language(self, document, result):
        from .backend_registry import read_config
        from .visual_text import select_source_language, settings_from_config

        primary = document["source_language"]
        secondary = document.get("secondary_source_language")
        settings = settings_from_config(self.config if self.config is not None else read_config(self.config_path))
        recorded = document.get("processing", {}).get("settings", {})
        # Use the thresholds recorded by the original OCR run when available.
        keys = ("dictionary_min_zipf", "secondary_language_min_margin", "secondary_language_min_coverage")
        settings = settings_from_config({"video-translation": {
            **settings, **{key: recorded[key] for key in keys if key in recorded}}})
        if secondary:
            from wordfreq import zipf_frequency
        else:
            zipf_frequency = None  # Primary-only selection needs no dictionary.
        language, evidence = select_source_language(result["text"], primary, secondary, settings, zipf_frequency)
        return dict(result, language=language, language_evidence=evidence)

    def apply(self, document, progress=None):
        from .visual_text import ocr_include_argument, ocr_include_pattern, ocr_include_stage, DEFAULT_OCR_INCLUDE, text_character_count
        include = ocr_include_pattern(ocr_include_argument(document.get("processing", {}).get("ocr_include", DEFAULT_OCR_INCLUDE)))
        stage = ocr_include_stage(document.get("processing", {}).get("ocr_include_stage", "single"))
        tracks = []
        for original in document["tracks"]:
            request = original.get("_manual_ocr_request")
            if not request:
                tracks.append(original)
                continue
            if original["text"].strip():
                track = dict(original)
                track.pop("_manual_ocr_request", None)
                tracks.append(track)
                continue
            if request not in self.completed:
                if progress:
                    progress(f"Reading manually added text {original['id']}…")
                try:
                    result = self.recognize(document, original)
                    if result.get("text", "").strip():
                        if progress:
                            progress(f"Detecting language for manually added text {original['id']}…")
                        result = self.select_language(document, result)
                    self.completed[request] = (result, None)
                except Exception as error:
                    self.completed[request] = ({}, str(error))
                if len(self.completed) > 1000:
                    self.completed.pop(next(iter(self.completed)))
            result, error = self.completed[request]
            fallback = original.get('_merge_ocr_fallback', '')
            # A multiline crop can occasionally be misread as a short fragment.
            # Only reject a nonempty result when both signals are poor; different
            # OCR runs can legitimately produce different text and line breaks.
            compact = lambda value: sum(char.isalnum() for char in value)
            poor_merge = (fallback and result.get('text', '').strip()
                          and result.get('confidence', 1.0) < 0.5
                          and compact(result['text']) < compact(fallback) * 0.5)
            used_fallback = fallback and (error or not result.get('text', '').strip() or poor_merge)
            if used_fallback:
                result = dict(text=original['_merge_ocr_fallback'])
                error = error or ('OCR returned a short, low-confidence result; used ordered constituent text.'
                                  if poor_merge else 'OCR returned no text; used ordered constituent text.')
            track = dict(original, **result)
            track.pop('_merge_ocr_fallback', None)
            translate_merge = track.pop('_merge_ocr_translate', True)
            # A language selected by the user while OCR was pending wins.
            if original.get("language", document["source_language"]) != document["source_language"]:
                track["language"] = original["language"]
                if "language_evidence" in track:
                    track["language_evidence"] = dict(track["language_evidence"], selected=track["language"],
                                                      reason="manual-selection")
            track.pop("_manual_ocr_request", None)
            track["last_manual_ocr_request"] = request
            track["review_reasons"] = (["manual-ocr-error"] if error else
                                       ["manual-text-required"] if not track["text"] else [])
            if used_fallback and UNCERTAIN_READING_ORDER in original.get("review_reasons", []):
                track["review_reasons"].append(UNCERTAIN_READING_ORDER)
            if error:
                track["manual_ocr_error"] = error
            if (stage == "single" and not error and track["text"].strip() and include is not None
                    and include.search(result.get("raw_text") or result.get("text") or "") is None and not original.get("reviewed")):
                track.update(enabled=False, reviewed=True, review_status="rejected", review_reasons=[],
                    automatic_discard={"reason": "ocr-include-no-match", "pattern": include.pattern,
                        "minimum_characters": document.get("processing", {}).get("ocr_min_length", 3),
                        "character_count": text_character_count(track["text"])})
            if track["text"] and track.get("enabled", True) and document.get("target_language") and translate_merge:
                track["_translation_request"] = request
                track["translation_status"] = "needs-translation"
            tracks.append(track)
        result = dict(document, tracks=tracks)
        if stage == "merged":
            from .visual_ocr_include import reassess_ocr_include
            result = reassess_ocr_include(result, final_only=True)
        return result
