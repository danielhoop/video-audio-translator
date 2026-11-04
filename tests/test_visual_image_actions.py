import copy
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_visual_transfer import fixture
from video_audio_translator.visual_extension import ExtensionMode, prepare_extension
from video_audio_translator.visual_manual_ui import AddTextTool
from video_audio_translator.visual_review import ReviewSession
from video_audio_translator.visual_timeline import active_at


class ExtensionTests(unittest.TestCase):
    def test_extension_preserves_other_tracks_and_rejection_and_unhides_targets(self):
        data = fixture()
        data["tracks"][0]["hidden_spans"] = [{"start": 0, "end": 2}]
        original = copy.deepcopy(data)
        working, previous = prepare_extension(data, "s1", ["sample-000002.jpg"])
        self.assertTrue(active_at(working["tracks"][0], 1.5))
        self.assertFalse(active_at(working["tracks"][0], .5))
        self.assertEqual(working["tracks"][1:], data["tracks"][1:])
        self.assertEqual(data, original)
        self.assertEqual(previous, {"s1": original["tracks"][0]})
        rejected, _ = prepare_extension(data, "s2", ["sample-000002.jpg"])
        self.assertFalse(rejected["tracks"][1]["enabled"])
        with self.assertRaises(ValueError):
            prepare_extension(data, "s1", [])

    def test_extension_save_reload_and_undo(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "visual.json"
            path.write_text(json.dumps(fixture()), encoding="utf-8")
            session = ReviewSession(path)
            original = copy.deepcopy(session.document)
            working, previous = prepare_extension(session.document, "s1", ["sample-000002.jpg"])
            session.commit_frame_transfer(working, previous, propagate=False)
            self.assertTrue(active_at(ReviewSession(path).track("s1"), 1.5))
            session.undo()
            self.assertEqual(session.document["tracks"], original["tracks"])


class ImageMenuTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.document = fixture()
        self.owner = SimpleNamespace(
            session=SimpleNamespace(document=self.document, track=lambda identifier: next(
                track for track in self.document["tracks"] if track["id"] == identifier)),
            _opening_check=False)
        self.canvas = tk.Canvas(self.root)
        self.tool = AddTextTool(self.canvas, self.owner, lambda: "sample-000001.jpg", image_item=1)
        self.canvas.bbox = Mock(return_value=(10, 20, 510, 220))

    def popup_labels(self, x, y):
        with patch.object(tk.Menu, "tk_popup"), patch.object(tk.Menu, "grab_release"):
            self.tool.popup(SimpleNamespace(x=x, y=y, x_root=0, y_root=0))
        menu = self.tool.menu
        return [menu.entrycget(index, "label") for index in range(menu.index("end") + 1)
                if menu.type(index) == "command"]

    def test_image_hit_menus_for_included_rejected_and_empty_regions(self):
        labels = self.popup_labels(30, 50)
        self.assertIn("Reject selected", labels)
        self.assertIn("Hide selected", labels)
        self.assertNotIn("Accept selected", labels)
        labels = self.popup_labels(170, 50)
        self.assertIn("Accept selected", labels)
        self.assertNotIn("Reject selected", labels)
        self.assertNotIn("Hide selected", labels)
        self.assertEqual(self.popup_labels(400, 150), ["Add text", "Load original frame", "Rerun OCR"])

    def test_extension_image_menu_and_active_mode_actions(self):
        self.tool.extension = SimpleNamespace(source=None, start=Mock(), apply=Mock(), cancel=Mock())
        self.assertIn("Extend to other frames", self.popup_labels(30, 50))
        self.tool.extension.source = (self.owner.session, "s1")
        self.assertEqual(self.popup_labels(400, 150), ["Extend to frame(s)", "Cancel extension"])

    def test_image_rerun_uses_frame_browser_multiselection_or_current_image(self):
        with patch("video_audio_translator.visual_rerun_ui.rerun_frames") as rerun:
            self.tool.rerun_ocr()
            self.assertEqual(rerun.call_args.args[1], ["sample-000001.jpg"])
            self.tool.rerun_selection = lambda: ("sample-000001.jpg", "sample-000002.jpg")
            self.tool.rerun_ocr()
            self.assertEqual(rerun.call_args.args[1], ("sample-000001.jpg", "sample-000002.jpg"))

    def test_left_click_selects_element_or_reports_hidden_filter(self):
        self.owner.tree, self.owner.select = Mock(), Mock()
        self.owner.tree.get_children.return_value = ("s1", "s2")
        self.tool.press(SimpleNamespace(x=30, y=50))
        self.owner.tree.selection_set.assert_called_once_with("s1")
        self.owner.tree.focus.assert_called_once_with("s1")
        self.owner.select.assert_called_once()
        self.owner.tree.get_children.return_value = ("s2",)
        with patch("tkinter.messagebox.showinfo") as message:
            self.tool.press(SimpleNamespace(x=30, y=50))
        self.assertEqual(message.call_args.args[1],
                         "This element is hidden by a filter and therefore not visible in the list.")
        self.owner.tree.selection_set.assert_called_once()

    def test_element_actions_use_existing_rejection_flow_and_local_hide(self):
        self.owner.discard_allowed = Mock(return_value=True)
        self.owner.rejection_choice = Mock(return_value="reject")
        self.owner.refresh_list = Mock()
        self.owner.session.hide_element_in_frame_family = Mock()
        self.owner.session.decide_many = Mock()
        self.tool.element_action("s1", "reject")
        self.owner.rejection_choice.assert_called_once()
        self.owner.session.decide_many.assert_called_once_with(["s1"], "rejected", "text")
        self.tool.element_action("s1", "hide")
        self.owner.session.hide_element_in_frame_family.assert_called_once_with("s1", "sample-000001.jpg")
        self.tool.element_action("s2", "include")
        self.owner.session.decide_many.assert_called_with(["s2"], "accepted", "text")

    def test_extension_footer_buttons_and_frozen_source(self):
        from tkinter import ttk
        buttons = ttk.Frame(self.root)
        browser = SimpleNamespace(window=self.root, tree=self.canvas, copy_font="TkDefaultFont",
            _copy_busy=False, owner=SimpleNamespace(save_edits_before_navigation=lambda: True,
            discard_allowed=lambda: True, refresh_list=Mock(), status=Mock()),
            session=self.owner.session, cancel_copy_mode=Mock(), cancel_family_selection=Mock(),
            video_preview_button=ttk.Button(buttons), regroup_button=ttk.Button(buttons), refresh=Mock())
        browser.tree.selection = lambda: ("sample-000002.jpg",)
        browser.session.commit_frame_transfer = Mock()
        mode = ExtensionMode(browser, buttons)
        mode.start("s1")
        self.assertEqual(mode.source, (browser.session, "s1"))
        self.assertEqual(mode.apply_button.pack_info()["side"], "left")
        self.assertEqual(mode.cancel_button.pack_info()["side"], "left")
        self.assertIn("select target frames", mode.notice.cget("text"))
        mode.apply()
        self.assertIsNone(mode.source)
        browser.session.commit_frame_transfer.assert_called_once()
        working = browser.session.commit_frame_transfer.call_args.args[0]
        self.assertTrue(active_at(working["tracks"][0], 1.5))


if __name__ == "__main__":
    unittest.main()
