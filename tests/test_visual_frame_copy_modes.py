"""Selected and similar frame copying share the persisted mode and transfer rules."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.visual_review import ReviewSession, ReviewWindow
from video_audio_translator.visual_transfer import (MODES, frame_transfer_mode, frame_similarity_settings,
                                                   region_matching_settings, frames_for_transfer, frame_regions)
from video_audio_translator.visual_transfer_ui import TransferDialog, GridCandidateReview
from video_audio_translator.video_translation import validate_visual


class CopyModePersistenceTests(unittest.TestCase):
    def test_default_validation_and_failed_save(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "visual.json"
            original = fixture()
            path.write_text(json.dumps(original), encoding="utf-8")
            session = ReviewSession(path)
            self.assertEqual(frame_transfer_mode(session.document), "matched_keep")
            with patch.object(session, "_commit", side_effect=OSError("failed")):
                with self.assertRaises(OSError):
                    session.save_transfer_mode("replace_layout")
            self.assertEqual(session.document, original)
            for invalid in ("unknown", [], 1):
                with self.assertRaises(ValueError):
                    session.save_transfer_mode(invalid)
            session.save_transfer_mode("matched_disable")
            self.assertEqual(frame_transfer_mode(ReviewSession(path).document), "matched_disable")
            invalid = copy.deepcopy(session.document)
            invalid["processing"]["visual_review"]["frame_transfer_mode"] = "invalid"
            with self.assertRaisesRegex(ValueError, "frame_transfer_mode"):
                validate_visual(invalid)


class SelectedCopyModeTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(self.root.destroy)
        self.path = Path(folder.name) / "visual.json"
        self.path.write_text(json.dumps(fixture()), encoding="utf-8")
        self.owner = ReviewWindow(self.root, self.path)
        self.owner.open_frames()
        self.browser = self.owner._frame_browser
        self.source, self.target = "sample-000001.jpg", "sample-000002.jpg"

    def start(self, mode):
        self.browser.tree.focus(self.source)
        self.browser.tree.selection_set(self.source)
        self.browser.start_copy_mode()
        self.browser.copy_mode.set(MODES[mode])
        self.browser.copy_mode_changed()
        self.browser.tree.selection_set(self.target)
        self.browser.tree.focus(self.target)

    def test_dropdown_is_right_of_cancel_and_only_visible_in_copy_mode(self):
        browser = self.browser
        self.assertFalse(browser.copy_mode_box.winfo_manager())
        self.start("replace_layout")
        buttons = browser.copy_button.master.pack_slaves()
        self.assertEqual(buttons.index(browser.copy_mode_box), buttons.index(browser.cancel_copy_button) + 1)
        self.assertEqual(tuple(browser.copy_mode_box.cget("values")), tuple(MODES.values()))
        browser.cancel_copy_mode()
        self.assertFalse(browser.copy_mode_box.winfo_manager())
        self.assertEqual(frame_transfer_mode(ReviewSession(self.path).document), "replace_layout")

    def test_all_three_modes_apply_the_expected_matching_and_layout(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                self.start(mode)
                self.browser.copy_to_selected_frames()
                session = self.owner.session
                self.assertEqual(session.track("t1")["text"], "Alpha")
                if mode == "matched_keep":
                    self.assertEqual(session.track("t2")["text"], "before C")
                    self.assertTrue(session.track("t2")["enabled"])
                else:
                    self.assertFalse(session.track("t2")["enabled"])
                self.assertEqual(session.track("t1")["bbox"],
                                 session.track("s1")["bbox"] if mode == "replace_layout" else [20, 20, 100, 50])
                self.assertFalse(self.browser.copy_mode_box.winfo_manager())
                session.undo()
                self.owner.refresh_list(force=True)

    def test_selected_and_similar_dialog_remember_one_default(self):
        self.start("replace_layout")
        self.browser.cancel_copy_mode()
        self.browser.tree.focus(self.source)
        dialog = TransferDialog(self.browser)
        self.assertEqual(dialog.mode.get(), MODES["replace_layout"])
        dialog.mode.set(MODES["matched_disable"])
        dialog.matches = []
        dialog.selected_settings = frame_similarity_settings(self.owner.session.document)
        dialog.selected_matching = region_matching_settings(self.owner.session.document)
        dialog.proceed(True)
        self.assertEqual(frame_transfer_mode(ReviewSession(self.path).document), "matched_disable")
        self.browser.start_copy_mode()
        self.assertEqual(self.browser.copy_mode.get(), MODES["matched_disable"])
        self.browser.cancel_copy_mode()
        dialog = TransferDialog(self.browser)
        dialog.mode.set(MODES["matched_keep"])
        dialog.window.destroy()
        self.assertEqual(frame_transfer_mode(ReviewSession(self.path).document), "matched_disable")

    def test_grid_mode_choice_is_shared_with_selected_copy(self):
        source, target = frames_for_transfer(self.owner.session.document)
        viewer = GridCandidateReview(self.browser, source, frame_regions(self.owner.session.document, source),
                                     [dict(target, distance_percent=0)], "matched_keep")
        viewer.mode_value.set(MODES["replace_layout"])
        viewer.mode_changed()
        self.assertEqual(frame_transfer_mode(ReviewSession(self.path).document), "replace_layout")
        viewer.window.destroy()
        self.browser.tree.focus(self.source)
        self.browser.start_copy_mode()
        self.assertEqual(self.browser.copy_mode.get(), MODES["replace_layout"])

    def test_async_copy_receives_selected_mode_and_disables_dropdown(self):
        self.start("matched_disable")
        self.owner.async_saves = True
        with patch.object(self.owner, "transfer_frames_async") as transfer:
            self.browser.copy_to_selected_frames()
        self.assertEqual(transfer.call_args.args[2], "matched_disable")
        self.assertEqual(str(self.browser.copy_mode_box.cget("state")), "disabled")
        transfer.call_args.args[3](0, None)
        self.assertEqual(str(self.browser.copy_mode_box.cget("state")), "readonly")
        self.assertFalse(self.browser.copy_mode_box.winfo_manager())


if __name__ == "__main__":
    unittest.main()
