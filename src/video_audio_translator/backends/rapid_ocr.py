"""Local PP-OCR ONNX adapter. Every model path is explicit; no engine downloads."""

import logging
from pathlib import Path

from ..backend_registry import mapped_parameters
from ..models import model_filenames
from ..thread_settings import resolve_thread_count


def _show_rapidocr_message(record):
    return not (record.levelno == logging.WARNING and
                record.getMessage() == "The text detection result is empty")


class RapidOCRBackend:
    options = {}

    @classmethod
    def validate_model(cls, path: Path):
        missing = [n for n in model_filenames(cls.configuration["model"])
                   if not (path/n).is_file() or not (path/n).stat().st_size]
        if missing:
            raise ValueError(f"OCR model files missing from {path}: {', '.join(missing)}")
        for key in ("detection_file", "recognition_file", "classification_file"):
            if cls.configuration["model"].get(key) not in model_filenames(cls.configuration["model"]):
                raise ValueError(f"OCR {key} must reference a manifest file.")

    def __init__(self, path, options):
        from rapidocr import RapidOCR
        from rapidocr.utils.typings import OCRVersion, LangRec, LangDet, LangCls, ModelType, EngineType

        logger = logging.getLogger("RapidOCR")
        if _show_rapidocr_message not in logger.filters:
            logger.addFilter(_show_rapidocr_message)
        self.validate_model(path)
        model = self.configuration["model"]
        values = {"model_root": str(path), "detection_path": str(path/model["detection_file"]),
                  "recognition_path": str(path/model["recognition_file"]),
                  "classification_path": str(path/model["classification_file"])}
        params = dict(model["parameters"])
        params.update(mapped_parameters(self.configuration, "initialize", values))
        if isinstance(options.get("threads"), str):
            options = dict(options, threads=resolve_thread_count(options["threads"]))
        params.update(mapped_parameters(self.configuration, "options", options))
        for key, value in list(params.items()):
            field = key.split(".")[-1]
            enum = {"ocr_version": OCRVersion, "model_type": ModelType, "engine_type": EngineType}.get(field)
            if field == "lang_type":
                enum = {"Rec": LangRec, "Det": LangDet, "Cls": LangCls}[key.split(".")[0]]
            if enum is not None:
                params[key] = enum(value)
        self.engine = RapidOCR(params=params)

    def recognize(self, image):
        import numpy as np

        # RapidOCR's array interface expects BGR, PIL's RGB array does not carry its mode.
        result = self.engine(np.asarray(image.convert("RGB"))[:, :, ::-1].copy())
        if result.boxes is None or result.txts is None:
            return []
        return [{"polygon": box.tolist(), "text": text.strip(), "confidence": float(score)}
                for box, text, score in zip(result.boxes, result.txts, result.scores) if text.strip()]

    def recognize_crop(self, image):
        """Read an already detected, upright line without detecting it again."""
        import numpy as np

        previous = self.engine.use_det, self.engine.use_cls
        try:
            result = self.engine(np.asarray(image.convert("RGB"))[:, :, ::-1].copy(),
                                 use_det=False, use_cls=False)
        finally:
            # RapidOCR call overrides persist; restore full-frame behavior.
            self.engine.use_det, self.engine.use_cls = previous
        if result.txts is None:
            return []
        polygon = [[0, 0], [image.width, 0], [image.width, image.height], [0, image.height]]
        return [{"polygon": polygon, "text": text.strip(), "confidence": float(score)}
                for text, score in zip(result.txts, result.scores) if text.strip()]
