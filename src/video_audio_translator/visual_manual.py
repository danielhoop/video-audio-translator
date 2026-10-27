"""Manual visual regions and OCR jobs processed by the ordered save worker."""

import copy
import uuid
from pathlib import Path
from types import SimpleNamespace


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
                 review_frame=copy.deepcopy(frame), review_image=frame.get("image"),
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


class ManualOCR:
    def __init__(self, config_path=None):
        self.config_path = config_path
        self.completed = {}
        self.engines = {}

    def recognize(self, document, track):
        from .backend_registry import backend_class
        from .video_translation import ensure_packages, validate_lines, digest
        from .visual_transfer_ui import frame_image
        from .visual_text import settings_from_config, estimate_background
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
        # Always decode source pixels: review JPEGs can be resized and annotated.
        processing = dict(document.get("processing", {}), ocr_save_review_frames="none")
        session = SimpleNamespace(document=dict(document, processing=processing), review_directory=Path("."))
        image = frame_image(session, track["review_frame"])
        if image.size != (document["source"]["width"], document["source"]["height"]):
            raise ValueError("Source frame dimensions differ from the visual JSON.")
        crop = image.crop(tuple(track["bbox"]))
        crop_width, crop_height = crop.size
        if track["rotation"]:
            crop = crop.rotate(track["rotation"], expand=True)
        lines = self.engines[key].recognize(crop)
        validate_lines(lines, crop.width, crop.height)
        rows = _reading_rows(lines)
        lines = [line for row in rows for line in row]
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
        settings = settings_from_config(read_config(self.config_path))
        return dict(text=text, raw_text=text, confidence=min((line["confidence"] for line in lines), default=0.0),
                    line_count=max(1, len(rows)), lines=lines,
                    style=estimate_background(image, track["polygon"], settings))

    def apply(self, document, progress=None):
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
                    self.completed[request] = (self.recognize(document, original), None)
                except Exception as error:
                    self.completed[request] = ({}, str(error))
                if len(self.completed) > 1000:
                    self.completed.pop(next(iter(self.completed)))
            result, error = self.completed[request]
            track = dict(original, **result)
            track.pop("_manual_ocr_request", None)
            track["last_manual_ocr_request"] = request
            track["review_reasons"] = (["manual-ocr-error"] if error else
                                       ["manual-text-required"] if not track["text"] else [])
            if error:
                track["manual_ocr_error"] = error
            if track["text"] and track.get("enabled", True) and document.get("target_language"):
                track["_translation_request"] = request
                track["translation_status"] = "needs-translation"
            tracks.append(track)
        return dict(document, tracks=tracks)
