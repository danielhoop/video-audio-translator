"""View preferences persist per JSON and stay shared between review screens."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewSession, ReviewWindow


class ViewPreferenceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "visual.json"
        self.data = family_document()
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        self.session = ReviewSession(self.path)

    def test_preferences_save_without_an_undo_entry_and_survive_family_undo(self):
        self.session.release_frames_from_parent([name(2)])
        self.session.save_view_settings(show_final_text=True, hide_children=False)
        self.assertEqual(len(self.session.undo_stack), 1)
        self.session.undo()
        restored = ReviewSession(self.path).document
        review = restored["processing"]["visual_review"]
        self.assertTrue(review["show_final_text"])
        self.assertFalse(review["hide_children"])
        self.assertEqual(review["similar_frame_groups"], self.data["processing"]["visual_review"]["similar_frame_groups"])
        self.assertEqual(restored["tracks"], self.data["tracks"])

    def test_failed_save_restores_document_and_invalid_values_are_rejected(self):
        with patch.object(self.session, "_commit", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                self.session.save_view_settings(show_final_text=True, hide_children=False)
        self.assertEqual(self.session.document, self.data)
        with self.assertRaises(ValueError):
            self.session.save_view_settings(show_final_text="true", hide_children=False)

    def test_background_snapshots_do_not_share_mutated_metadata(self):
        self.session.enable_background_saves()
        self.addCleanup(self.session.save_queue.shutdown)
        with patch.object(self.session.save_queue, "submit") as submit:
            self.session.save_view_settings(show_final_text=True, hide_children=True)
            first = submit.call_args.args[0]
            self.session.save_view_settings(show_final_text=False, hide_children=False)
            second = submit.call_args.args[0]
        self.assertTrue(first["processing"]["visual_review"]["show_final_text"])
        self.assertTrue(first["processing"]["visual_review"]["hide_children"])
        self.assertFalse(second["processing"]["visual_review"]["show_final_text"])
        self.assertFalse(second["processing"]["visual_review"]["hide_children"])


class ViewPreferenceWindowTests(unittest.TestCase):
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
        data = family_document()
        data["processing"]["visual_review"].update(show_final_text=False, hide_children=False)
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.owner = ReviewWindow(self.root, self.path)
        self.owner.filter_var.set("All")
        self.owner.refresh_list(force=True)
        self.owner.open_frames(name(1))
        self.browser = self.owner._frame_browser

    def test_show_final_text_is_shared_saved_and_preserves_unsaved_editor_text(self):
        self.assertIs(self.browser.show_final_text, self.owner.show_final_text)
        self.owner.editor.insert("end", " unsaved")
        edited = self.owner.editor.get("1.0", "end-1c")
        self.browser.show_final_text_box.invoke()
        self.assertTrue(self.owner.show_final_text.get())
        self.assertTrue(ReviewSession(self.path).document["processing"]["visual_review"]["show_final_text"])
        self.owner.show_final_text_box.invoke()
        self.assertFalse(self.browser.show_final_text.get())
        self.assertFalse(ReviewSession(self.path).document["processing"]["visual_review"]["show_final_text"])
        self.assertEqual(self.owner.editor.get("1.0", "end-1c"), edited)

    def test_hide_children_refreshes_both_screens_and_survives_reopening_frames(self):
        self.assertIs(self.browser.hide_similar, self.owner.hide_similar)
        self.owner.hide_children_box.invoke()
        self.assertTrue(self.browser.hide_similar.get())
        self.assertFalse(self.browser.tree.exists(name(2)))
        self.assertFalse(self.owner.tree.exists("text-2"))
        self.assertTrue(ReviewSession(self.path).document["processing"]["visual_review"]["hide_children"])
        self.browser.window.destroy()
        self.owner.open_frames(name(1))
        browser = self.owner._frame_browser
        self.assertTrue(browser.hide_similar.get())
        browser.hide_children_box.invoke()
        self.assertFalse(self.owner.hide_similar.get())
        self.assertTrue(self.owner.tree.exists("text-2"))
        self.assertTrue(browser.tree.exists(name(2)))
        self.assertFalse(ReviewSession(self.path).document["processing"]["visual_review"]["hide_children"])

    def test_loading_json_restores_its_own_values_and_older_json_uses_memory(self):
        self.owner.show_final_text_box.invoke()
        self.owner.hide_children_box.invoke()
        other = self.path.with_name("other.json")
        data = family_document()
        data["processing"]["visual_review"].update(show_final_text=False, hide_children=False)
        other.write_text(json.dumps(data), encoding="utf-8")
        self.owner.load(other)
        self.assertFalse(self.owner.show_final_text.get())
        self.assertFalse(self.owner.hide_similar.get())
        self.owner.load(self.path)
        self.assertTrue(self.owner.show_final_text.get())
        self.assertTrue(self.owner.hide_similar.get())
        older = self.path.with_name("older.json")
        older.write_text(json.dumps(family_document()), encoding="utf-8")
        self.owner.load(older)
        self.assertTrue(self.owner.show_final_text.get())
        self.assertTrue(self.owner.hide_similar.get())

    def test_failed_preference_save_reverts_shared_checkbox(self):
        with patch.object(self.owner.session, "_commit", side_effect=OSError("failed")), \
                patch("tkinter.messagebox.showerror") as error:
            self.browser.show_final_text_box.invoke()
        self.assertFalse(self.owner.show_final_text.get())
        self.assertFalse(self.browser.show_final_text.get())
        error.assert_called_once()

    def test_explicit_child_navigation_preserves_saved_hide_children_preference(self):
        self.owner.hide_children_box.invoke()
        self.assertTrue(self.owner.hide_similar.get())
        self.browser.focus_frame(name(2))
        self.assertTrue(self.owner.hide_similar.get())
        self.assertTrue(self.browser.tree.exists(name(2)))
        self.assertTrue(ReviewSession(self.path).document["processing"]["visual_review"]["hide_children"])

    def test_child_marker_omits_parent_number_already_in_family_column(self):
        label = self.browser.tree.set(name(2), "name")
        self.assertIn("[child]", label)
        self.assertNotIn("CHILD OF", label)
        self.assertEqual(self.browser.tree.set(name(2), "family"), Path(name(1)).stem)
        self.assertIn("[parent · 1 children]", self.browser.tree.set(name(1), "name"))


if __name__ == "__main__":
    unittest.main()
