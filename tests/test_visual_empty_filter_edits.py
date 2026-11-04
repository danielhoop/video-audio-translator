"""Pending edits survive an empty filtered table and frame-browser navigation."""

import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_visual_transfer import fixture
from video_audio_translator.visual_review import ReviewWindow


class EmptyFilterEditTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(self.root.destroy)
        self.path = Path(self.folder.name) / "visual.json"
        self.path.write_text(json.dumps(fixture()), encoding="utf-8")
        self.owner = ReviewWindow(self.root, self.path, dictionary_check=False)
        self.owner.ensure_save_worker = Mock()
        self.owner.filter_var.set("All")
        self.owner.refresh_list(force=True)

    def hide_edited_row(self):
        owner = self.owner
        owner.identifier = "s1"
        owner.tree.selection_set("s1")
        owner.show_current()
        owner.editor.insert("end", " corrected")
        owner.included_var.set(True)
        owner.toggle_inclusion()
        owner.search.set("no-match-for-any-text")
        owner.refresh_list(force=True, filters_changed=True)
        self.assertFalse(owner.tree.get_children())
        self.assertIsNone(owner.identifier)

    def test_delete_current_manual_element_then_navigate(self):
        owner = self.owner
        owner.session.track("s1")["manual_created"] = True
        owner.identifier = "s1"
        owner._context_track_id = "s1"
        owner.tree.selection_set("s1")
        owner.show_current()
        with patch("tkinter.messagebox.showerror") as errors:
            owner.delete_text_element()
            self.root.update_idletasks()
            self.assertTrue(owner.save_edits_before_navigation())
            owner.refresh_list(force=True)
        errors.assert_not_called()
        self.assertNotIn("s1", owner.tree.get_children())
        self.assertNotEqual(owner.identifier, "s1")
        self.assertIsNone(owner._context_track_id)
        self.assertFalse(owner.dirty())

    def test_refresh_after_document_replacement_removes_current_item(self):
        owner = self.owner
        owner.identifier = "s1"
        owner.show_current()
        owner.session.document["tracks"] = [t for t in owner.session.document["tracks"] if t["id"] != "s1"]
        owner.refresh_list(force=True)
        self.assertNotEqual(owner.identifier, "s1")
        self.assertFalse(owner.dirty())

    def test_save_hidden_draft_then_open_review_frames(self):
        self.hide_edited_row()
        self.assertEqual(self.owner._hidden_editor_draft["source"], "Alpha corrected")
        with patch("tkinter.messagebox.askyesnocancel", return_value=True), \
             patch("tkinter.messagebox.showerror") as errors:
            self.assertTrue(self.owner.discard_allowed())
            self.owner.open_frames()
        errors.assert_not_called()
        self.assertEqual(self.owner.session.track("s1")["text"], "Alpha corrected")
        self.assertIsNone(self.owner._pending_inclusion)
        self.assertIsNone(self.owner._hidden_editor_draft)
        self.assertIsNotNone(self.owner._frame_browser)

    def test_decline_discards_draft_and_cancel_retains_it(self):
        self.hide_edited_row()
        with patch("tkinter.messagebox.askyesnocancel", return_value=None):
            self.assertFalse(self.owner.discard_allowed())
        self.assertIsNotNone(self.owner._hidden_editor_draft)
        with patch("tkinter.messagebox.askyesnocancel", return_value=False):
            self.assertTrue(self.owner.discard_allowed())
        self.assertIsNone(self.owner._hidden_editor_draft)
        self.assertEqual(self.owner.session.track("s1")["text"], "Alpha")

    def test_orphaned_inclusion_saves_original_element_not_empty_editors(self):
        self.owner.identifier = None
        self.owner.show_current()
        self.owner._pending_inclusion = ("s2", True)
        with patch("tkinter.messagebox.showerror") as errors:
            self.assertTrue(self.owner.save_edits_before_navigation())
        errors.assert_not_called()
        self.assertTrue(self.owner.session.track("s2")["enabled"])
        self.assertEqual(self.owner.session.track("s2")["text"], "Beta")

    def test_missing_pending_element_has_a_nonempty_error_and_keeps_pending_edit(self):
        self.owner.identifier = None
        self.owner._pending_inclusion = ("missing-element", True)
        with patch("tkinter.messagebox.showerror") as errors:
            self.assertFalse(self.owner.save_edits_before_navigation())
        self.assertIn("missing-element", errors.call_args.args[1])
        self.assertEqual(self.owner._pending_inclusion, ("missing-element", True))


if __name__ == "__main__":
    unittest.main()
