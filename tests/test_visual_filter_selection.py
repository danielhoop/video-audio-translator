"""Filtering preserves position by selecting the nearest visible row above it."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewWindow


class FilterSelectionTests(unittest.TestCase):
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
        path = Path(folder.name) / "visual.json"
        data = family_document()
        for index, track in enumerate(data["tracks"], 1):
            included = index in (2, 5, 7)
            track.update(enabled=included, reviewed=True,
                         review_status="accepted" if included else "rejected",
                         text="Visible text" if included else "Hidden text")
        path.write_text(json.dumps(data), encoding="utf-8")
        self.owner = ReviewWindow(self.root, path)
        self.owner.filter_var.set("All")
        self.owner.hide_similar.set(False)
        self.owner.refresh_list(force=True)
        self.owner.open_frames()
        self.browser = self.owner._frame_browser
        self.browser.hide_similar.set(False)
        self.browser.refresh()

    def choose_text(self, index):
        identifier = f"text-{index}"
        self.owner.identifier = identifier
        self.owner.tree.selection_set(identifier)
        self.owner.tree.focus(identifier)
        self.owner.show_current()

    def choose_frame(self, index):
        self.browser.tree.selection_set(name(index))
        self.browser.tree.focus(name(index))

    def test_frame_filter_selects_nearest_predecessor_and_scrolls_to_it(self):
        self.choose_frame(6)
        self.browser.filter.set("Contains accepted text")
        with patch.object(self.browser.tree, "see") as see:
            self.browser.refresh(reveal_selection=True)
        self.assertEqual(self.browser.tree.focus(), name(5))
        self.assertEqual(self.browser.tree.selection(), (name(5),))
        see.assert_called_with(name(5))

    def test_text_filter_selects_nearest_predecessor(self):
        self.choose_text(6)
        self.owner.filter_var.set("Accepted")
        with patch.object(self.owner.tree, "see") as see:
            self.owner.refresh_list()
        self.assertEqual(self.owner.identifier, "text-5")
        self.assertEqual(self.owner.tree.selection(), ("text-5",))
        see.assert_called_with("text-5")

    def test_text_filter_respects_descending_sort(self):
        self.owner.sort_reverse = True
        self.owner.refresh_list(force=True)
        self.choose_text(4)
        self.owner.filter_var.set("Accepted")
        self.owner.refresh_list()
        self.assertEqual(self.owner.identifier, "text-5")

    def test_search_in_both_lists_selects_nearest_visible_predecessor(self):
        self.choose_text(6)
        self.owner.search.set("Visible")
        self.owner.refresh_list()
        self.assertEqual(self.owner.identifier, "text-5")
        self.choose_frame(6)
        self.browser.search.set("Visible")
        self.browser.refresh()  # Search input is debounced in the GUI.
        self.assertEqual(self.browser.tree.focus(), name(5))

    def test_no_predecessor_falls_forward_and_empty_result_clears_selection(self):
        self.choose_text(1)
        self.owner.filter_var.set("Accepted")
        self.owner.refresh_list()
        self.assertEqual(self.owner.identifier, "text-2")
        self.choose_frame(1)
        self.browser.filter.set("Contains accepted text")
        self.browser.refresh()
        self.assertEqual(self.browser.tree.focus(), name(2))
        self.owner.search.set("No match anywhere")
        self.owner.refresh_list()
        self.assertIsNone(self.owner.identifier)
        self.assertEqual(self.owner.tree.selection(), ())
        self.browser.search.set("No match anywhere")
        self.browser.refresh()
        self.assertEqual(self.browser.tree.selection(), ())

    def test_visible_selection_is_kept_when_filter_changes(self):
        self.choose_text(7)
        self.owner.filter_var.set("Accepted")
        self.owner.refresh_list()
        self.assertEqual(self.owner.identifier, "text-7")
        self.choose_frame(7)
        self.browser.filter.set("Contains accepted text")
        self.browser.refresh()
        self.assertEqual(self.browser.tree.focus(), name(7))

    def test_incremental_needs_review_pruning_uses_predecessor_without_full_refresh(self):
        for track in self.owner.session.document["tracks"]:
            track.update(enabled=True, reviewed=False, done=False, review_reasons=["low-confidence"])
            track.pop("review_status", None)
        self.owner.filter_var.set("Needs review")
        self.owner.refresh_list(force=True)
        self.choose_text(6)
        self.owner.session.track("text-6")["done"] = True
        with patch.object(self.owner, "refresh_list") as rebuild:
            self.owner.refresh_after_decision(["text-6"], preferred="text-6")
        rebuild.assert_not_called()
        self.assertEqual(self.owner.identifier, "text-5")

    def test_checking_and_unchecking_hide_children_reveals_selection_in_both_lists(self):
        self.choose_text(6)
        self.choose_frame(6)
        for hidden in (True, False):
            with patch.object(self.owner.tree, "see") as text_see, \
                    patch.object(self.browser.tree, "see") as frame_see:
                self.owner.hide_children_box.invoke()
            self.assertEqual(self.owner.hide_similar.get(), hidden)
            text_see.assert_called_with("text-6")
            frame_see.assert_called_with(name(6))

    def test_hiding_selected_child_reveals_nearest_visible_parent_row(self):
        self.choose_text(4)
        self.choose_frame(4)
        with patch.object(self.owner.tree, "see") as text_see, \
                patch.object(self.browser.tree, "see") as frame_see:
            self.browser.hide_children_box.invoke()
        self.assertEqual(self.owner.identifier, "text-3")
        self.assertEqual(self.browser.tree.focus(), name(3))
        text_see.assert_called_with("text-3")
        frame_see.assert_called_with(name(3))

    def test_save_reveals_selected_frame_even_when_focus_stays_the_same(self):
        self.choose_text(6)
        self.choose_frame(6)
        self.owner.editor.insert("end", " corrected")
        with patch.object(self.owner.tree, "see") as text_see, \
                patch.object(self.browser.tree, "see") as frame_see:
            self.owner.decide("accepted", advance=False)
        text_see.assert_called_with("text-6")
        frame_see.assert_called_with(name(6))


if __name__ == "__main__":
    unittest.main()
