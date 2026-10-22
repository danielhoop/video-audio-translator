import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.visual_review import ReviewWindow
from video_audio_translator.visual_transfer import frames_for_transfer, frame_regions, MODES
from video_audio_translator.visual_transfer_ui import GridCandidateReview


class GridReviewTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/"visual.json"
        self.path.write_text(json.dumps(fixture()),encoding="utf-8")
        self.owner = ReviewWindow(self.root,self.path)
        self.owner.open_frames()
        self.browser = self.owner._frame_browser
        self.source,self.target = frames_for_transfer(self.owner.session.document)
        self.sources = frame_regions(self.owner.session.document,self.source)

    def tearDown(self):
        self.root.destroy()
        self.temp.cleanup()

    def open(self, candidates=None):
        self.viewer = GridCandidateReview(self.browser,self.source,self.sources,
            candidates or [dict(self.target,distance_percent=2)],"matched_keep")
        self.root.update()
        return self.viewer

    def test_unchecked_selection_and_page_navigation_do_not_save(self):
        candidates = [dict(self.target,name=f"frame-{i}",distance_percent=2) for i in range(18)]
        before = copy.deepcopy(self.owner.session.document)
        viewer = self.open(candidates)
        self.assertEqual(len(viewer.variables),16)
        self.assertFalse(any(var.get() for var in viewer.variables.values()))
        viewer.toggle(candidates[0])
        viewer.navigate(1)
        self.assertEqual(len(viewer.variables),2)
        viewer.toggle(candidates[16])
        viewer.navigate(-1)
        self.assertTrue(viewer.variables["frame-0"].get())
        self.assertEqual(self.owner.session.document,before)
        viewer.rows.set("2")
        viewer.columns.set("3")
        viewer.resize_grid()
        self.assertEqual(len(viewer.variables),6)

    def test_mode_dropdown_preserves_page_selection_and_grid(self):
        candidates = [dict(self.target,name=f"frame-{i}") for i in range(18)]
        viewer = self.open(candidates)
        viewer.navigate(1)
        viewer.toggle(candidates[16])
        with patch.object(viewer,"show",wraps=viewer.show) as show:
            viewer.mode_value.set(MODES["matched_disable"])
            viewer.mode_box.event_generate("<<ComboboxSelected>>")
            self.assertEqual(viewer.mode,"matched_disable")
            self.assertEqual(viewer.position,1)
            self.assertEqual(viewer.selected,{"frame-16"})
            show.assert_not_called()

    def test_changed_filter_prunes_hidden_selections_and_restarts_first_page(self):
        candidates = [dict(self.target,name=f"frame-{i}") for i in range(18)]
        viewer = self.open(candidates)
        viewer.toggle(candidates[0])
        viewer.navigate(1)
        viewer.toggle(candidates[16])
        viewer.apply_settings(candidates[1:],viewer.settings,viewer.matching,viewer.mode)
        self.assertEqual(viewer.position,0)
        self.assertEqual(viewer.selected,{"frame-16"})
        self.assertEqual(set(viewer.variables),{f"frame-{i}" for i in range(1,17)})
        viewer.apply_settings([],viewer.settings,viewer.matching,viewer.mode)
        self.assertFalse(viewer.selected)
        self.assertEqual(viewer.position,0)
        self.assertIn("Page 1/1",viewer.caption.cget("text"))

    def test_unchanged_results_and_rectangle_matching_preserve_grid(self):
        candidates = [dict(self.target,name=f"frame-{i}") for i in range(18)]
        viewer = self.open(candidates)
        viewer.navigate(1)
        viewer.toggle(candidates[16])
        with patch.object(viewer,"show",wraps=viewer.show) as show:
            viewer.apply_settings(copy.deepcopy(candidates),dict(viewer.settings,position_percent=50),
                                  dict(viewer.matching,position=True),"replace_layout")
            self.assertEqual(viewer.position,1)
            self.assertEqual(viewer.selected,{"frame-16"})
            self.assertTrue(viewer.matching["position"])
            self.assertEqual(viewer.mode,"replace_layout")
            show.assert_not_called()

    def wait_settings_closed(self,dialog):
        deadline = time.monotonic()+5
        while dialog.window.winfo_exists() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.005)
        self.assertFalse(dialog.window.winfo_exists())

    def test_gear_settings_close_recalculates_latest_filter_and_persists_matching(self):
        viewer = self.open()
        viewer.toggle(self.target)
        # Browser focus must not change the grid's frozen reference.
        self.browser.tree.focus(self.target["name"])
        viewer.settings_button.invoke()
        dialog = viewer.settings_dialog
        self.assertEqual(dialog.source["name"],self.source["name"])
        dialog.position_threshold.set("0")
        dialog.match_position.set(True)
        dialog.match_position_threshold.set("2.5")
        dialog.family_builder.set("dynamic")
        dialog.text_source.set("corrected")
        dialog.lookahead_seconds.set("12.5")
        dialog.mode.set(MODES["matched_disable"])
        # Closing before the asynchronous result arrives applies the latest values.
        dialog.window.tk.call(dialog.window.protocol("WM_DELETE_WINDOW"))
        self.wait_settings_closed(dialog)
        self.assertEqual(viewer.candidates,[])
        self.assertFalse(viewer.selected)
        self.assertEqual(viewer.settings["position_percent"],0)
        self.assertEqual(viewer.settings["family_builder"],"dynamic")
        self.assertEqual(viewer.settings["text_source"],"corrected")
        self.assertEqual(viewer.settings["lookahead_seconds"],12.5)
        self.assertEqual(viewer.matching["position_percent"],2.5)
        self.assertEqual(viewer.mode,"matched_disable")
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["processing"]["visual_review"]["frame_region_matching"]["position_percent"],2.5)
        browser_settings = saved["processing"]["visual_review"]["frame_similarity"]
        self.assertEqual(browser_settings["family_builder"],"dynamic")
        self.browser.tree.focus(self.source["name"])
        from video_audio_translator.visual_transfer_ui import TransferDialog
        reopened = TransferDialog(self.browser)
        self.assertEqual(reopened.family_builder.get(),"dynamic")
        self.assertEqual(reopened.text_source.get(),"corrected")
        self.assertEqual(reopened.lookahead_seconds.get(),"12.5")
        reopened.window.destroy()

    def test_closing_gear_without_filter_changes_preserves_selection(self):
        viewer = self.open()
        viewer.toggle(self.target)
        with patch.object(viewer,"show",wraps=viewer.show) as show:
            viewer.open_settings()
            dialog = viewer.settings_dialog
            dialog.close_settings()
            self.wait_settings_closed(dialog)
            self.assertEqual(viewer.selected,{self.target["name"]})
            show.assert_not_called()

    def test_accept_only_checked_and_close_leaves_other_candidates_pending(self):
        target = dict(self.target,distance_percent=2)
        second = dict(target,name="other")
        viewer = self.open([target,second])
        viewer.toggle(target)
        viewer.accept()
        self.assertEqual(viewer.states[target["name"]],"Accepted")
        self.assertNotIn(second["name"],viewer.states)
        self.assertEqual(self.owner.session.track("t1")["text"],"Alpha")
        self.assertFalse(viewer.window.winfo_exists())

    def test_accept_all_shown_only_checks_current_page_without_saving(self):
        candidates = [dict(self.target,name=f"frame-{i}",distance_percent=2) for i in range(18)]
        viewer = self.open(candidates)
        original = self.path.read_bytes()
        viewer.accept_shown_button.invoke()
        self.assertEqual(viewer.selected,{f"frame-{i}" for i in range(16)})
        self.assertTrue(all(variable.get() for variable in viewer.variables.values()))
        viewer.navigate(1)
        self.assertFalse(any(variable.get() for variable in viewer.variables.values()))
        viewer.accept_shown_button.invoke()
        self.assertEqual(len(viewer.selected),18)
        self.assertEqual(self.path.read_bytes(),original)
        self.assertFalse(self.owner.session.undo_stack)

    def test_accept_all_shown_preserves_excluded_candidates(self):
        target = dict(self.target,distance_percent=2)
        second = dict(target,name="other")
        viewer = self.open([target,second])
        viewer.toggle(second)
        viewer.exclude()
        viewer.accept_shown_button.invoke()
        self.assertEqual(viewer.selected,{target["name"]})
        self.assertFalse(viewer.variables[second["name"]].get())

    def test_accept_selected_closes_only_after_successful_background_transfer(self):
        target = dict(self.target,distance_percent=2)
        viewer = self.open([target,dict(target,name="other")])
        viewer.toggle(target)
        with patch.object(self.owner,"async_saves",True), \
                patch.object(self.owner,"transfer_frames_async") as transfer, \
                patch("tkinter.messagebox.showerror"):
            viewer.accept_button.invoke()
            self.assertTrue(viewer.window.winfo_exists())
            self.assertTrue(viewer.accepting)
            transfer.call_args.args[3](None,ValueError("failed"))
            self.assertTrue(viewer.window.winfo_exists())
            viewer.toggle(target)
            viewer.accept_button.invoke()
            transfer.call_args.args[3](0,None)
        self.assertFalse(viewer.window.winfo_exists())
        self.assertNotIn("other",viewer.states)

    def test_double_click_cancels_pending_selection_and_opens_resizable_view(self):
        viewer = self.open()
        viewer.clicked(self.target)
        viewer.enlarge(self.target)
        self.assertIsNone(viewer.click_job)
        self.assertFalse(viewer.selected)
        popups = [child for child in viewer.window.winfo_children() if child.winfo_class() == "Toplevel"]
        self.assertEqual(len(popups),1)
        self.assertTrue(all(popups[0].resizable()))

    def test_thumbnails_are_loaded_and_published_without_blocking_selection(self):
        from PIL import Image
        with patch("video_audio_translator.visual_transfer_ui.frame_image",
                   side_effect=lambda *args:Image.new("RGB",(640,360),"blue")):
            viewer = self.open()
            deadline = time.monotonic()+3
            while time.monotonic() < deadline:
                self.root.update()
                labels = [cell.winfo_children()[0] for cell in viewer.sheet.winfo_children()]
                if labels and all(getattr(label,"image",None) is not None for label in labels):
                    break
                time.sleep(.01)
            self.assertTrue(all(getattr(label,"image",None) is not None for label in labels))
            viewer.toggle(self.target)
            self.assertTrue(viewer.selected)

    def test_restore_window_and_failed_batch_can_retry(self):
        viewer = self.open()
        viewer.window.attributes("-fullscreen",False)
        viewer.window.state("normal")
        viewer.window.geometry("950x650")
        self.root.update()
        saved = self.owner._similar_review_view
        viewer.window.destroy()
        viewer = self.open()
        self.assertEqual(viewer.window.state(),saved[1])
        self.assertEqual(viewer.window.geometry().split("+")[0],"950x650")
        viewer.toggle(self.target)
        with patch.object(self.owner.session,"transfer_frames",side_effect=ValueError("failed")), \
                patch("tkinter.messagebox.showerror"):
            viewer.accept()
        self.assertFalse(viewer.accepting)
        self.assertNotIn(self.target["name"],viewer.states)
        viewer.accept_remaining()
        self.assertFalse(viewer.window.winfo_exists())
