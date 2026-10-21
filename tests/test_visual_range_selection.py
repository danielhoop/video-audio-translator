"""Exercise actual Shift-arrow key events in the text and frame review tables."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_family_selection import family_document
from video_audio_translator.visual_review import ReviewWindow


class RangeSelectionTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(self.root.destroy)
        path = Path(folder.name) / "visual.json"
        path.write_text(json.dumps(family_document()), encoding="utf-8")
        self.path = path
        self.owner = ReviewWindow(self.root, path)
        self.owner.filter_var.set("All")
        self.owner.hide_similar.set(False)
        self.owner.refresh_list(force=True)
        self.owner.open_frames()
        self.browser = self.owner._frame_browser
        self.root.update()

    def choose(self, tree, index):
        rows = tree.get_children()
        tree.winfo_toplevel().lift()
        tree.focus_force()
        tree.selection_set(rows[index])
        tree.focus(rows[index])
        tree.see(rows[index])
        self.root.update()
        self.assertEqual(tree.focus_get(), tree)
        return rows

    def press(self, tree, key):
        tree.event_generate(key)
        self.root.update()

    def test_both_lists_extend_contract_and_cross_the_anchor(self):
        before = self.path.read_bytes()
        for tree in (self.owner.tree, self.browser.tree):
            with self.subTest(table=str(tree)):
                rows = self.choose(tree, 3)
                for key, selected, focused in (
                        ("<Shift-Down>", rows[3:5], rows[4]),
                        ("<Shift-Down>", rows[3:6], rows[5]),
                        ("<Shift-Up>", rows[3:5], rows[4]),
                        ("<Shift-Up>", rows[3:4], rows[3]),
                        ("<Shift-Up>", rows[2:4], rows[2]),
                        ("<Shift-Down>", rows[3:4], rows[3])):
                    with patch.object(tree, "see", wraps=tree.see) as see:
                        self.press(tree, key)
                    self.assertEqual(tree.selection(), selected)
                    self.assertEqual(tree.focus(), focused)
                    see.assert_called_with(focused)
        self.assertEqual(self.path.read_bytes(), before)

    def test_plain_arrows_reset_anchor_and_shift_home_end_share_it(self):
        for tree in (self.owner.tree, self.browser.tree):
            with self.subTest(table=str(tree)):
                rows = self.choose(tree, 3)
                self.press(tree, "<Shift-Down>")
                self.press(tree, "<Down>")
                self.assertEqual(tree.selection(), rows[5:6])
                self.press(tree, "<Shift-Up>")
                self.assertEqual(tree.selection(), rows[4:6])
                self.press(tree, "<Shift-Home>")
                self.assertEqual(tree.selection(), rows[:6])
                self.press(tree, "<Shift-End>")
                self.assertEqual(tree.selection(), rows[5:])

    def test_boundaries_do_not_wrap_and_empty_table_is_safe(self):
        for tree in (self.owner.tree, self.browser.tree):
            with self.subTest(table=str(tree)):
                rows = self.choose(tree, 0)
                self.press(tree, "<Shift-Up>")
                self.assertEqual(tree.selection(), rows[:1])
                self.press(tree, "<End>")
                self.press(tree, "<Shift-Down>")
                self.assertEqual(tree.selection(), rows[-1:])
                tree.delete(*tree.get_children())
                self.press(tree, "<Shift-Up>")
                self.press(tree, "<Shift-Down>")
                self.assertEqual(tree.selection(), ())


if __name__ == "__main__":
    unittest.main()
