"""Review table boundary navigation and range selection."""

import unittest
from unittest.mock import Mock

from video_audio_translator.visual_review_widgets import bind_table_boundaries


class TableBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.rows = ("a", "b", "c", "d", "e")
        self.focused = "c"
        self.selected = ("c",)
        self.bindings = {}
        self.tree = Mock()
        self.tree.get_children.return_value = self.rows
        self.tree.focus.side_effect = self.focus
        self.tree.selection.side_effect = lambda: self.selected
        self.tree.selection_set.side_effect = self.select
        self.tree.bind.side_effect = self.bindings.__setitem__

    def focus(self, row=None):
        if row is not None:
            self.focused = row
        return self.focused

    def select(self, rows):
        self.selected = (rows,) if isinstance(rows, str) else tuple(rows)

    def press(self, key):
        self.assertEqual(self.bindings[key](None), "break")

    def test_shift_boundaries_select_inclusive_range_and_keep_anchor(self):
        bind_table_boundaries(self.tree)
        self.press("<Shift-Home>")
        self.assertEqual(self.selected, ("a", "b", "c"))
        self.assertEqual(self.focused, "a")
        self.tree.see.assert_called_with("a")
        self.press("<Shift-End>")
        self.assertEqual(self.selected, ("c", "d", "e"))
        self.assertEqual(self.focused, "e")

    def test_existing_text_table_anchor_is_preserved(self):
        self.focused = "d"
        moved = Mock()
        bind_table_boundaries(self.tree, moved, lambda: "b")
        self.press("<Shift-Home>")
        self.assertEqual(self.selected, ("a", "b"))
        moved.assert_called_with("b")

    def test_plain_boundaries_replace_selection_and_reset_anchor(self):
        moved = Mock()
        bind_table_boundaries(self.tree, moved)
        for key, row in (("<Home>", "a"), ("<End>", "e")):
            self.press(key)
            self.assertEqual(self.selected, (row,))
            self.assertEqual(self.focused, row)
            moved.assert_called_with(row)

    def test_empty_table_and_stale_anchor(self):
        bind_table_boundaries(self.tree, get_anchor=lambda: "deleted")
        self.press("<Shift-Home>")
        self.assertEqual(self.selected, ("a", "b", "c"))
        self.tree.get_children.return_value = ()
        for key in self.bindings:
            self.press(key)


if __name__ == "__main__":
    unittest.main()
