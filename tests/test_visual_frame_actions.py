"""Frame acceptance and an independent, composable frame-elements filter."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewWindow


class FrameActionTests(unittest.TestCase):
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
        for track in data["tracks"]:
            track.update(reviewed=False, enabled=False, review_status="rejected",
                         review_reasons=["low-confidence"], translated_text="Saved translation")
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.owner = ReviewWindow(self.root, self.path)
        self.owner.open_frames()
        self.browser = self.owner._frame_browser

    def select_frames(self, *indices):
        self.browser.hide_similar.set(False)
        self.browser.refresh()
        self.browser.tree.selection_set([name(index) for index in indices])
        self.browser.tree.focus(name(indices[0]))

    def test_accept_all_selected_frames_preserves_text_and_undoes_one_batch(self):
        self.select_frames(2, 4)
        session = self.owner.session
        before = copy.deepcopy(session.document)
        self.browser.frame_menu.invoke("Accept all text in this frame")
        for index in (2, 4):
            track = session.track(f"text-{index}")
            self.assertTrue(track["enabled"])
            self.assertTrue(track["reviewed"])
            self.assertTrue(track["done"])
            self.assertEqual(track["review_reasons"], [])
            self.assertEqual(track["text"], before["tracks"][index - 1]["text"])
            self.assertEqual(track["translated_text"], "Saved translation")
        self.assertEqual(session.track("text-6"), before["tracks"][5])
        self.assertEqual(len(session.undo_stack), 1)
        session.undo()
        self.assertEqual(session.document, before)

    def test_selected_frame_filter_composes_without_using_regex(self):
        self.select_frames(2, 4)
        self.owner.search_regex.set(True)
        self.owner.hide_similar.set(True)
        self.owner.search.set("old query")
        self.browser.frame_menu.invoke("View all text elements in frame")
        self.assertFalse(self.browser.window.winfo_exists())
        self.assertEqual(self.owner.selected_frames_filter, frozenset((name(2), name(4))))
        self.assertEqual(set(self.owner.tree.get_children()), {"text-2", "text-4"})
        self.assertTrue(self.owner.search_regex.get())
        self.assertEqual(self.owner.search.get(), "")
        self.assertTrue(self.owner.hide_similar.get())
        self.assertEqual(self.owner.selected_frames_controls.winfo_manager(), "pack")
        self.assertIn("Elements from selected frames", self.owner.selected_frames_label.cget("text"))
        self.owner.search.set("text-2")
        self.owner.refresh_list(force=True)
        self.assertEqual(self.owner.tree.get_children(), ("text-2",))
        self.owner.filter_var.set("Accepted")
        self.owner.refresh_list(force=True)
        self.assertEqual(self.owner.tree.get_children(), ())
        self.owner.clear_selected_frames_button.invoke()
        self.assertIsNone(self.owner.selected_frames_filter)
        self.assertFalse(self.owner.selected_frames_controls.winfo_manager())
        self.assertEqual(self.owner.search.get(), "text-2")
        self.assertTrue(self.owner.search_regex.get())
        self.assertEqual(self.owner.filter_var.get(), "Accepted")

    def test_scope_includes_unobserved_timeline_text_and_menu_order(self):
        session = self.owner.session
        # Shared text spans the selected frame without an observation there.
        session.track("text-1")["end"] = 2
        self.owner.set_selected_frames_filter([name(2)])
        self.assertEqual(set(self.owner.tree.get_children()), {"text-1", "text-2"})
        self.owner.clear_selected_frames_filter()
        self.owner.hide_similar.set(False)
        self.owner.search.set(name(2))
        self.owner.refresh_list(force=True)
        self.assertEqual(set(self.owner.tree.get_children()), {"text-1", "text-2"})
        labels = []
        for index in range(self.browser.frame_menu.index("end") + 1):
            if self.browser.frame_menu.type(index) == "command":
                labels.append(self.browser.frame_menu.entrycget(index, "label"))
        self.assertEqual(labels[labels.index("View frame family") + 1], "View all text elements in frame")
        self.assertEqual(labels[0], "Accept all text in this frame")

    def test_family_clear_button_is_right_of_label_and_both_align_at_bottom(self):
        self.select_frames(1)
        self.browser.view_frame_family()
        self.browser.window.update_idletasks()
        label, button = self.browser.family_filter_label, self.browser.clear_family_button
        controls = self.browser.family_filter_controls.pack_slaves()
        self.assertEqual(controls.index(button), controls.index(label) + 1)
        self.assertEqual(label.pack_info()["side"], "left")
        self.assertEqual(button.pack_info()["side"], "left")
        self.assertEqual(self.browser.family_filter_controls.pack_info()["anchor"], "s")
        self.assertEqual(label.pack_info()["anchor"], "s")
        self.assertEqual(button.pack_info()["anchor"], "s")


if __name__ == "__main__":
    unittest.main()
