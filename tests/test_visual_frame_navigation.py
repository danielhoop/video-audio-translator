"""Explicit frame navigation must select its target despite browser filters."""

import json
import tempfile
import unittest
from pathlib import Path

from test_visual_review import document
from video_audio_translator.visual_review import ReviewWindow


class FrameNavigationTests(unittest.TestCase):
    def test_jump_to_parent_keeps_filters_when_visible_and_clears_blocking_scopes(self):
        self.owner.open_frames()
        browser = self.owner._frame_browser
        before = self.path.read_bytes()
        browser.search.set('sample-')
        browser.refresh()
        browser.tree.selection_set('sample-000001.jpg')
        browser.tree.focus('sample-000001.jpg')
        index = browser.frame_menu.index('Release all children')
        self.assertEqual(browser.frame_menu.entrycget(index + 1, 'label'), 'Jump to parent')
        browser.frame_menu.invoke(index + 1)
        self.assertEqual(browser.tree.focus(), 'sample-000002.jpg')
        self.assertEqual(browser.tree.selection(), ('sample-000002.jpg',))
        self.assertEqual(browser.search.get(), 'sample-')
        browser.search.set('sample-000001')
        browser.refresh()
        self.assertFalse(browser.tree.exists('sample-000002.jpg'))
        self.assertEqual(browser.tree.focus(), 'sample-000001.jpg')
        browser.frame_menu.invoke(index + 1)
        self.assertEqual(browser.search.get(), '')
        self.assertEqual(browser.tree.focus(), 'sample-000002.jpg')
        self.assertEqual(browser.tree.selection(), ('sample-000002.jpg',))
        self.assertEqual(self.path.read_bytes(), before)

    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.errors = []
        self.root.report_callback_exception = lambda *error: self.errors.append(error)
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name)/"visual.json"
        data = document()
        for index, track in enumerate(data["tracks"],1):
            name = f"sample-{index:06d}.jpg"
            track.update(review_image=name,review_frame={"image":name,"timestamp":index-1})
            track["observations"] = [{"timestamp":index-1,"sample_image":name,"raw_text":track["raw_text"]}]
        data["processing"]["visual_review"] = {"similar_frame_groups":[{
            "parent_frame":"sample-000002.jpg","child_frames":["sample-000001.jpg"]}]}
        self.path.write_text(json.dumps(data),encoding="utf-8")
        self.owner = ReviewWindow(self.root,self.path)
        self.owner.hide_similar.set(False)
        self.owner.refresh_list(force=True)
        self.owner.identifier = "text-000001"
        self.owner._context_track_id = "text-000001"
        self.owner.show_current()

    def tearDown(self):
        self.root.destroy()
        self.folder.cleanup()
        self.assertEqual(self.errors,[])

    def check_target(self):
        browser = self.owner._frame_browser
        self.root.update()
        self.assertEqual(browser.tree.focus(),"sample-000001.jpg")
        self.assertEqual(browser.tree.selection(),("sample-000001.jpg",))
        self.assertEqual(browser.transfer_dialog.source["name"],"sample-000001.jpg")
        self.assertIn("sample-000001.jpg",browser.caption.cget("text"))
        # A subsequent save/owner refresh must preserve the explicit target.
        self.owner.refresh_list(force=True)
        self.root.update()
        self.assertEqual(browser.tree.focus(),"sample-000001.jpg")

    def test_transfer_opens_hidden_child_in_new_frame_browser(self):
        self.owner.frame_action("transfer")
        self.check_target()

    def test_transfer_reveals_child_in_reused_filtered_frame_browser(self):
        self.owner.open_frames(name="sample-000002.jpg")
        browser = self.owner._frame_browser
        browser.hide_similar.set(True)
        browser.family_filter = "sample-000002.jpg"
        browser.search.set("sample-000002.jpg")
        browser.refresh()
        self.assertFalse(browser.tree.exists("sample-000001.jpg"))
        self.owner.frame_action("transfer")
        self.check_target()

    def test_direct_frame_navigation_reveals_hidden_child(self):
        self.owner.open_frames(name="sample-000002.jpg")
        browser = self.owner._frame_browser
        browser.hide_similar.set(True)
        browser.refresh()
        self.assertFalse(browser.tree.exists("sample-000001.jpg"))
        self.assertTrue(browser.focus_frame("sample-000001.jpg"))
        self.assertEqual(browser.tree.focus(),"sample-000001.jpg")
        self.assertFalse(browser.focus_frame("missing.jpg"))

    def test_contains_accepted_text_uses_inclusion_even_when_not_reviewed(self):
        self.owner.open_frames()
        browser = self.owner._frame_browser
        browser.hide_similar.set(False)
        browser.filter.set("Contains accepted text")
        browser.refresh()
        self.assertFalse(self.owner.session.track("text-000001")["reviewed"])
        self.assertTrue(browser.tree.exists("sample-000001.jpg"))
        self.assertTrue(browser.tree.exists("sample-000002.jpg"))
        self.owner.session.decide("text-000002", "rejected")
        browser.refresh()
        self.assertTrue(browser.tree.exists("sample-000001.jpg"))
        self.assertFalse(browser.tree.exists("sample-000002.jpg"))
        browser.hide_children_box.invoke()
        self.assertFalse(browser.tree.exists("sample-000001.jpg"))
