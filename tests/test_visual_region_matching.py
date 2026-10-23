"""Configurable region pairing is separate from whole-frame similarity."""

import json
import tempfile
import time
import unittest
from pathlib import Path

from test_visual_transfer import fixture
from video_audio_translator.visual_transfer import (REGION_MATCHING_DEFAULTS, transfer_plan,
    apply_transfer, frame_regions, frames_for_transfer, region_matching_settings)
from video_audio_translator.visual_review import ReviewSession, ReviewWindow
from video_audio_translator.visual_transfer_ui import TransferDialog


class RegionMatchingTests(unittest.TestCase):
    def setUp(self):
        self.document = fixture()
        self.source,self.target = frames_for_transfer(self.document)
        self.sources = frame_regions(self.document,self.source)
        self.destinations = frame_regions(self.document,self.target)

    def plan(self, **options):
        return transfer_plan(self.sources,self.destinations,"matched_keep",
                             dict(REGION_MATCHING_DEFAULTS,**options),[500,200])

    def test_exact_position_and_or_are_independent(self):
        self.assertEqual(self.plan()["pairs"],[(0,0)])
        self.assertEqual(self.plan(exact_text=False,position=True)["pairs"],[(0,0),(1,1)])
        self.assertEqual(self.plan(position=True,operator="And")["pairs"],[(0,0)])
        self.assertEqual(set(self.plan(position=True,operator="Or")["pairs"]),{(0,0),(1,1)})

    def test_tolerance_averages_corner_axes_and_uses_image_dimensions(self):
        self.assertEqual(self.plan(exact_text=False,position=True,position_percent=0.9)["pairs"],[])
        self.assertEqual(len(self.plan(exact_text=False,position=True,position_percent=1)["pairs"]),2)
        self.destinations[0]["bbox"][3] += 8  # One edge adds 4% / 4 to the mean.
        self.assertEqual(len(self.plan(exact_text=False,position=True)["pairs"]),2)
        self.destinations[0]["bbox"][3] += 16  # Mean now exceeds 3%.
        self.assertEqual(self.plan(exact_text=False,position=True)["pairs"],[(1,1)])
        self.assertEqual(set(self.plan(position=True,operator="Or")["pairs"]),{(0,0),(1,1)})

    def test_position_only_transfers_exclusion_despite_different_ocr(self):
        settings = dict(REGION_MATCHING_DEFAULTS,exact_text=False,position=True)
        apply_transfer(self.document,self.sources,self.target,"matched_keep",matching=settings)
        target = next(track for track in self.document["tracks"] if track["id"] == "t2")
        self.assertFalse(target["enabled"])
        self.assertEqual(target["text"],"Beta")
        self.assertEqual(target["raw_text"],"raw-c")
        self.assertEqual(target["bbox"],[160,20,240,50])
        self.assertEqual(target["review_history"][-1]["region_matching"],settings)

    def test_matching_remains_one_to_one(self):
        self.destinations[1]["bbox"] = [450,150,490,190]
        self.sources[1]["bbox"] = self.sources[0]["bbox"][:]
        plan = self.plan(exact_text=False,position=True)
        self.assertEqual(len(plan["pairs"]),1)
        self.assertTrue(plan["ambiguous"])

    def test_full_layout_retains_its_complete_replacement_semantics(self):
        settings = dict(REGION_MATCHING_DEFAULTS,position=True,position_percent=0)
        plan = transfer_plan(self.sources,self.destinations,"replace_layout",settings,[500,200])
        self.assertEqual(len(plan["pairs"]),2)

    def test_invalid_selection_or_tolerance_rejected_before_mutation(self):
        for options in (dict(exact_text=False,position=False),dict(position_percent=float("nan")),
                        dict(position_percent=-1),dict(operator="Neither")):
            with self.assertRaises(ValueError):
                self.plan(**options)


class RegionMatchingDesktopTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name)/"visual.json"
        self.path.write_text(json.dumps(fixture()),encoding="utf-8")
        self.owner = ReviewWindow(self.root,self.path,async_saves=True)
        self.owner.open_frames()
        self.browser = self.owner._frame_browser
        self.browser.tree.focus("sample-000001.jpg")

    def tearDown(self):
        self.owner.session.save_queue.shutdown()
        self.root.destroy()
        self.folder.cleanup()

    def pump(self,condition):
        deadline = time.monotonic()+5
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.005)
        self.assertTrue(condition())

    def test_dialog_settings_reach_background_transfer_and_are_remembered(self):
        dialog = TransferDialog(self.browser)
        self.assertEqual(dialog.review.cget("text"),"Apply to similar frames (review in the next step)")
        self.assertEqual(dialog.immediate.winfo_manager(),"")
        dialog.match_exact_text.set(False)
        dialog.match_position.set(True)
        dialog.match_position_threshold.set("2,5")
        dialog.find()
        self.pump(lambda:dialog.matches is not None)
        dialog.review.invoke()
        viewer = self.browser.candidate_review
        settings = dict(REGION_MATCHING_DEFAULTS,exact_text=False,position=True,position_percent=2.5)
        self.assertEqual(viewer.matching,settings)
        self.pump(lambda:not self.owner.session.save_queue.pending)
        self.assertEqual(region_matching_settings(ReviewSession(self.path).document),settings)
        viewer.accept_all_shown()
        viewer.accept()
        self.assertTrue(viewer.accepting)
        self.pump(lambda:not viewer.window.winfo_exists())
        self.assertFalse(self.owner.session.track("t2")["enabled"])
        self.assertEqual(self.owner.session.track("t2")["text"],"Beta")
        self.owner.session.undo()
        self.owner.refresh_list(force=True)
        self.assertTrue(self.owner.session.track("t2")["enabled"])
        self.assertEqual(self.owner.session.track("t2")["text"],"before C")

    def test_invalid_pairing_blocks_review_and_cancel_does_not_save(self):
        original = self.path.read_bytes()
        dialog = TransferDialog(self.browser)
        dialog.match_exact_text.set(False)
        dialog.match_position.set(False)
        dialog.find()
        self.assertIn("at least one",dialog.status.cget("text"))
        self.assertTrue(dialog.review.instate(["disabled"]))
        dialog.match_position.set(True)
        dialog.match_position_threshold.set("nan")
        dialog.find()
        self.assertIn("tolerance",dialog.status.cget("text"))
        dialog.window.destroy()
        self.assertEqual(self.path.read_bytes(),original)

    def test_legacy_review_preview_uses_selected_pairing(self):
        from video_audio_translator.visual_transfer_ui import CandidateReview
        source,target = frames_for_transfer(self.owner.session.document)
        settings = dict(REGION_MATCHING_DEFAULTS,exact_text=False,position=True)
        viewer = CandidateReview(self.browser,source,frame_regions(self.owner.session.document,source),
                                 [dict(target,distance_percent=0)],"matched_keep",matching=settings)
        self.assertEqual(viewer.plan["pairs"],[(0,0),(1,1)])
        viewer.window.destroy()
