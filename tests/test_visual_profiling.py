import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from video_audio_translator.visual_profiling import measured, measured_frames, profile_ocr


class ProfilingTests(unittest.TestCase):
    def test_opt_in_preserves_result_and_records_work(self):
        result = {"processing": {"stats": {"ocr_calls": 1}}, "tracks": [], "source": {}}
        @profile_ocr
        def analyze(args):
            self.assertEqual(list(measured_frames(iter([1, 2]))), [1, 2])
            self.assertEqual(measured("language_selection", str.upper, "sun"), "SUN")
            return result
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"profile.json"
            with patch.dict(os.environ, {"VAT_OCR_PROFILE": str(path)}):
                self.assertIs(analyze(SimpleNamespace(source_language="de")), result)
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(saved["status"], "complete")
                self.assertEqual(saved["stats"], result["processing"]["stats"])
                self.assertEqual(saved["categories"]["language_selection"]["calls"], 1)
                self.assertEqual(saved["categories"]["decode"]["calls"], 3)
                self.assertTrue(saved["functions"])
                with self.assertRaises(FileExistsError):
                    analyze(SimpleNamespace())

    def test_disabled_profiling_and_failure_keep_original_behavior(self):
        @profile_ocr
        def fail(args):
            raise ValueError("original failure")
        with patch.dict(os.environ, {"VAT_OCR_PROFILE": ""}):
            with self.assertRaisesRegex(ValueError, "original failure"):
                fail(SimpleNamespace())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"failed.json"
            with patch.dict(os.environ, {"VAT_OCR_PROFILE": str(path)}):
                with self.assertRaisesRegex(ValueError, "original failure"):
                    fail(SimpleNamespace())
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["error"], "ValueError")
            self.assertEqual(measured("anything", lambda: 42), 42)
