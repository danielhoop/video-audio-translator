import tkinter as tk
from tkinter import ttk
import unittest

from video_audio_translator.visual_family_dividers import FamilyDividers


class FamilyDividerTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.geometry("400x260")
        self.addCleanup(self.root.destroy)
        self.tree = ttk.Treeview(self.root, columns=("name",), show="headings", height=8)
        self.tree.pack(fill="both", expand=True)
        self.names = [f"frame-{index}" for index in range(30)]
        for name in self.names:
            self.tree.insert("", "end", iid=name, values=(name,))
        self.dividers = FamilyDividers(self.tree)
        self.tree.configure(yscrollcommand=lambda *args: self.dividers.schedule())
        self.parents = {name: self.names[index // 4 * 4] for index, name in enumerate(self.names) if index % 4}
        self.dividers.set_families(self.parents)
        self.root.update()

    def visible_positions(self):
        return [int(line.place_info()["y"]) for line in self.dividers.lines if line.place_info()]

    def expected_positions(self):
        return sorted(box[1] + 1 for name in self.dividers.boundaries if (box := self.tree.bbox(name))
                      and self.tree.identify_row(box[1] + 1) == name)

    def test_boundaries_scroll_resize_and_family_updates(self):
        self.assertNotIn("frame-1", self.dividers.boundaries)
        self.assertIn("frame-4", self.dividers.boundaries)
        self.assertTrue(self.visible_positions())
        self.assertEqual(self.visible_positions(), self.expected_positions())
        self.tree.yview_moveto(.5)
        self.root.update()
        self.assertEqual(self.visible_positions(), self.expected_positions())
        self.root.geometry("500x350")
        self.root.update()
        self.assertEqual(self.visible_positions(), self.expected_positions())
        self.dividers.set_families({name: "frame-0" for name in self.names})
        self.root.update()
        self.assertFalse(self.visible_positions())
        self.assertEqual(self.tree.get_children(), tuple(self.names))

    def test_divider_forwards_right_click_to_actual_frame_row(self):
        events = []
        self.tree.bind("<Button-3>", lambda event: events.append(self.tree.identify_row(event.y)))
        line = next(line for line in self.dividers.lines if line.place_info())
        expected = self.tree.identify_row(line.winfo_y() + 1)
        line.event_generate("<Button-3>", x=10, y=1)
        self.root.update()
        self.assertEqual(events, [expected])


if __name__ == "__main__":
    unittest.main()
