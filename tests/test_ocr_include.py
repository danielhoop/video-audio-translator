import copy
import io
import json
import tempfile
import tkinter as tk
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_visual_transfer import fixture
from video_audio_translator.cli import build_parser
from video_audio_translator.backend_registry import read_config
from video_audio_translator.visual_ocr_include import reassess_ocr_include
from video_audio_translator.visual_review import ReviewSession
from video_audio_translator.visual_review_settings import review_thresholds
from video_audio_translator.visual_manual import ManualOCR


class IncludePatternTests(unittest.TestCase):
    def test_cli_default_disable_and_invalid_pattern(self):
        parser = build_parser()
        self.assertEqual(parser.parse_args(["translate-video-text"]).ocr_include, "[a-zA-Z]")
        self.assertEqual(parser.parse_args(["translate-video-text"]).ocr_include_stage, "single")
        self.assertEqual(parser.parse_args(["translate-video-text", "--ocr-include-stage", "merged"]).ocr_include_stage, "merged")
        for value in ("false", "FALSE", ""):
            self.assertIsNone(parser.parse_args(["translate-video-text", "--ocr-include", value]).ocr_include)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["translate-video-text", "--ocr-include", "["])
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["translate-video-text", "--ocr-include-stage", "other"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            config = read_config()
            for value in (False, None, "", "false"):
                config["defaults"]["translate-video-text"]["ocr-include"] = value
                path.write_text(json.dumps(config), encoding="utf-8")
                self.assertIsNone(build_parser(path).parse_args(["translate-video-text"]).ocr_include)

    def test_reassessment_preserves_explicit_decisions_and_can_disable(self):
        data = fixture()
        for track in data["tracks"]:
            track.update(enabled=True, reviewed=False)
            track.pop("review_status", None)
        data["tracks"][0].update(text="12345", raw_text="12345")
        data["tracks"][1].update(text="67890", raw_text="67890", reviewed=True,
                                  review_status="accepted", review_history=[{"action": "accepted"}])
        original = copy.deepcopy(data)
        filtered = reassess_ocr_include(data)
        self.assertFalse(filtered["tracks"][0]["enabled"])
        self.assertTrue(filtered["tracks"][1]["enabled"])
        self.assertTrue(filtered["tracks"][2]["enabled"])
        self.assertEqual(data, original)
        filtered["processing"]["ocr_include"] = None
        restored = reassess_ocr_include(filtered)
        self.assertTrue(restored["tracks"][0]["enabled"])
        self.assertTrue(restored["tracks"][1]["reviewed"])

    def test_manual_numeric_ocr_uses_saved_pattern_and_preserves_explicit_review(self):
        data = fixture()
        track = data["tracks"][0]
        track.update(text="", raw_text="", reviewed=False, _manual_ocr_request="ocr-1")
        worker = ManualOCR()
        worker.recognize = Mock(return_value=dict(text="12345", raw_text="12345", confidence=.99))
        worker.select_language = Mock(side_effect=lambda document, result: result)
        result = worker.apply(data)
        self.assertFalse(result["tracks"][0]["enabled"])
        self.assertEqual(result["tracks"][0]["automatic_discard"]["pattern"], "[a-zA-Z]")
        # Merge the background result into the live pending placeholder.
        session = ReviewSession.__new__(ReviewSession)
        session.document = data
        session.merge_dictionary_results(result)
        self.assertFalse(session.track(track["id"])["enabled"])
        data["processing"]["ocr_include"] = None
        self.assertTrue(worker.apply(data)["tracks"][0]["enabled"])
        data["processing"]["ocr_include"] = "[a-zA-Z]"
        data["tracks"][0]["reviewed"] = True
        self.assertTrue(worker.apply(data)["tracks"][0]["enabled"])

    def test_file_threshold_dialog_loads_saves_and_reassesses_only_this_json(self):
        from video_audio_translator.visual_review_settings_ui import ThresholdDialog
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "visual.json"
            data = fixture()
            data["processing"]["ocr_include"] = "[a-zA-Z]"
            data["tracks"][0].update(text="12345", raw_text="12345", reviewed=False)
            data["tracks"][0].pop("review_status", None)
            path.write_text(json.dumps(data), encoding="utf-8")
            session = ReviewSession(path)
            session.save_review_thresholds({}, ocr_include="[a-zA-Z]")
            self.assertFalse(session.track("s1")["enabled"])
            owner = SimpleNamespace(root=root, session=session, review_config=read_config(), dictionary_check=False,
                current_thresholds=lambda: review_thresholds(session.document), ensure_save_worker=Mock(),
                dirty=lambda: False, refresh_list=Mock(), update_final_text_preview=Mock(), _frame_browser=None,
                identifier="s1", status=Mock())
            dialog = ThresholdDialog(owner)
            self.assertEqual(dialog.ocr_include.get(), "[a-zA-Z]")
            dialog.ocr_include.set("false")
            dialog.ocr_include_stage.set("merged")
            with patch("tkinter.messagebox.showerror") as errors:
                dialog.apply()
            errors.assert_not_called()
            self.assertIsNone(ReviewSession(path).document["processing"]["ocr_include"])
            self.assertEqual(ReviewSession(path).document["processing"]["ocr_include_stage"], "merged")
            self.assertTrue(session.track("s1")["enabled"])
            reopened = ThresholdDialog(owner)
            self.assertEqual(reopened.ocr_include.get(), "")
            self.assertEqual(reopened.ocr_include_stage.get(), "merged")
            reopened.window.destroy()

    def test_merged_stage_tests_final_blocks_and_retains_numeric_constituents(self):
        from test_visual_merge_timing import changing_labels
        from video_audio_translator.visual_merge_cli import auto_merge_document
        from video_audio_translator.visual_timeline import active_at
        data = changing_labels()
        data["processing"].update(ocr_include="[a-zA-Z]", ocr_include_stage="merged")
        args = SimpleNamespace(config_path=None, auto_merge=True, ocr_auto_merge_horizontal_overlap="20px", ocr_auto_merge_vertical_overlap="-5px")
        merged = auto_merge_document(data, args)
        for stamp in (.5, 1.5):
            visible = [track for track in merged["tracks"] if track.get("enabled") and active_at(track, stamp)]
            self.assertEqual(len(visible), 1)
            self.assertIn("10,000", visible[0]["text"])
        # The numeric tail remains an unmerged final block and must fail.
        self.assertFalse(any(track.get("enabled") and active_at(track, 2.5) for track in merged["tracks"]))
        self.assertTrue(next(track for track in merged["tracks"] if track["id"] == "shared")["enabled"])
        data["processing"]["ocr_include_stage"] = "single"
        single = auto_merge_document(reassess_ocr_include(data), args)
        self.assertFalse(any("10,000" in track["text"] and track.get("enabled") and active_at(track, .5)
                             for track in single["tracks"]))


if __name__ == "__main__":
    unittest.main()
