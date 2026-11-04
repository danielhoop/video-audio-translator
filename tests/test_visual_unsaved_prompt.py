"""Save-first prompts preserve edits on cancellation and use the normal save queue."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewWindow


class UnsavedPromptTests(unittest.TestCase):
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
        self.path.write_text(json.dumps(family_document()), encoding="utf-8")
        self.owner = ReviewWindow(self.root, self.path)
        self.addCleanup(self.finish_queue)
        self.owner.filter_var.set("All")
        self.owner.hide_similar.set(False)
        self.owner.refresh_list(force=True)
        self.owner.open_frames(name(1))
        self.owner.editor.insert("end", " corrected")

    def finish_queue(self):
        if self.owner.session.save_queue:
            self.owner.session.save_queue.shutdown()

    def test_yes_saves_before_continuing_without_retargeting_selection(self):
        identifier = self.owner.identifier
        with patch("tkinter.messagebox.askyesnocancel", return_value=True) as prompt, \
                patch.object(self.owner._frame_browser, "refresh") as refresh:
            self.assertTrue(self.owner.discard_allowed())
        self.assertEqual(prompt.call_args.args[1], "Save edits before continuing?")
        self.assertEqual(self.owner.identifier, identifier)
        self.assertEqual(self.owner.session.track(identifier)["text"], "Alpha corrected")
        self.assertFalse(self.owner.dirty())
        refresh.assert_not_called()
        self.owner.session.save_queue.executor.submit(lambda: None).result(timeout=5)
        self.assertEqual(json.loads(self.path.read_text())["tracks"][0]["text"], "Alpha corrected")
        with patch("tkinter.messagebox.askyesnocancel") as prompt:
            self.assertTrue(self.owner.discard_allowed())
        prompt.assert_not_called()

    def test_no_discards_without_saving_and_continues(self):
        before = self.path.read_bytes()
        with patch("tkinter.messagebox.askyesnocancel", return_value=False):
            self.assertTrue(self.owner.discard_allowed())
        self.assertEqual(self.owner.editor.get("1.0", "end-1c"), "Alpha")
        self.assertFalse(self.owner.dirty())
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIsNone(self.owner.session.save_queue)

    def test_cancel_keeps_edits_and_stops_the_requested_action(self):
        before = self.path.read_bytes()
        with patch("tkinter.messagebox.askyesnocancel", return_value=None):
            self.assertFalse(self.owner.discard_allowed())
        self.assertEqual(self.owner.editor.get("1.0", "end-1c"), "Alpha corrected")
        self.assertTrue(self.owner.dirty())
        self.assertEqual(self.path.read_bytes(), before)

    def test_save_failure_keeps_edits_and_stops_the_requested_action(self):
        with patch("tkinter.messagebox.askyesnocancel", return_value=True), \
                patch.object(self.owner.session, "decide_editors", side_effect=ValueError("failed")), \
                patch("tkinter.messagebox.showerror") as error:
            self.assertFalse(self.owner.discard_allowed())
        error.assert_called_once()
        self.assertTrue(self.owner.dirty())

    def test_close_saves_and_waits_for_the_normal_pending_save_path(self):
        with patch("tkinter.messagebox.askyesnocancel", return_value=True), \
                patch.object(self.owner, "after_pending_saves") as wait:
            self.owner.close()
        wait.assert_called_once_with(self.owner._save_workspace_and_close)
        self.assertEqual(self.owner.session.track("text-1")["text"], "Alpha corrected")

    def test_save_first_prompt_keeps_translation_choice_separate(self):
        self.owner.session.document.update(stage="translated", target_language="en")
        self.owner.session.track("text-1")["translated_text"] = "Kept English"
        self.owner.show_current()
        self.owner.editor.insert("end", " corrected")
        with patch("tkinter.messagebox.askyesnocancel", return_value=True), \
                patch("tkinter.messagebox.askyesno", return_value=False) as translate:
            self.assertTrue(self.owner.discard_allowed())
        self.assertEqual(translate.call_args.args[1], "Trigger translation before saving?")
        saved = self.owner.session.track("text-1")
        self.assertEqual(saved["text"], "Alpha corrected")
        self.assertEqual(saved["translated_text"], "Kept English")
        self.assertTrue(saved["translation_outdated"])


if __name__ == "__main__":
    unittest.main()
