"""Combined frame metrics and track search options, including live Tk controls."""

import copy
import json
import tempfile
import time
import unittest
from pathlib import Path

from test_visual_transfer import fixture
from video_audio_translator.visual_transfer import (SIMILARITY_DEFAULTS, combined_similar_frames,
    frame_similarity_settings, similar_frames)
from video_audio_translator.visual_review_search import track_search


class CombinedSimilarityTests(unittest.TestCase):
    def setUp(self):
        self.source = dict(name="source",raw_text="a"*100,raw_text_length=100,track_ids=["s"],
                           rectangles=[[100,100,200,200]],image_size=[1000,500],timestamp=0)
        self.frames = [dict(self.source,name="rectangles",raw_text="b"*100),
                       dict(self.source,name="text",rectangles=[[500,100,600,200]]),
                       dict(self.source,name="both",raw_text="a"*99+"b"),
                       dict(self.source,name="neither",raw_text="b"*100,rectangles=[[500,100,600,200]])]

    def names(self, **options):
        results = combined_similar_frames(self.source,[self.source]+self.frames,dict(SIMILARITY_DEFAULTS,**dict(options, family_builder="static")))
        return {frame["name"] for frame in results}

    def test_and_or_and_single_metric_selections(self):
        self.assertEqual(self.names(rectangles=True,text=True,operator="And"),{"both"})
        self.assertEqual(self.names(rectangles=True,text=True,operator="Or"),{"both","text","rectangles"})
        for operator in ("And","Or"):
            self.assertEqual(self.names(text=False,operator=operator),{"both","rectangles"})
            self.assertEqual(self.names(rectangles=False,text=True,operator=operator),{"both","text"})

    def test_results_keep_metric_evidence_and_do_not_mutate_input(self):
        before = copy.deepcopy(self.frames)
        result = combined_similar_frames(self.source,self.frames,dict(SIMILARITY_DEFAULTS,text=True,operator="Or",family_builder="static"))
        by_name = {frame["name"]:frame for frame in result}
        self.assertEqual(by_name["both"]["matched_metrics"],["rectangles","text"])
        self.assertEqual(by_name["text"]["text_distance_percent"],0)
        self.assertIsNone(by_name["text"]["rectangle_distance_percent"])
        self.assertEqual(self.frames,before)

    def test_text_length_tolerance_and_distance_are_independent(self):
        candidate = dict(self.source,name="longer",raw_text="a"*110,raw_text_length=110)
        self.assertEqual(similar_frames(self.source,[candidate],100,10),[])
        self.assertEqual(len(similar_frames(self.source,[candidate],10,11)),1)
        self.assertEqual(similar_frames(self.source,[candidate],1,11),[])
        self.assertEqual(len(similar_frames(self.source,[dict(self.source,name="exact")],0,0)),1)

    def test_disabled_all_and_invalid_values_are_rejected(self):
        for options in (dict(rectangles=False,text=False),dict(text_percent=float("nan")),dict(operator="X")):
            with self.assertRaises(ValueError):
                self.names(**options)
        doc = {"processing":{"visual_review":{"frame_transfer_threshold_percent":50}}}
        self.assertEqual(frame_similarity_settings(doc)["text_percent"],50)


class TrackSearchTests(unittest.TestCase):
    def test_literal_case_and_metacharacters(self):
        self.assertTrue(track_search("Sonne")("SONNE"))
        self.assertFalse(track_search("Sonne",match_case=True)("SONNE"))
        self.assertTrue(track_search("Straße")("STRASSE"))
        self.assertFalse(track_search("a.b")("axb"))
        self.assertTrue(track_search("a.b")("a.b"))

    def test_whole_word_unicode_and_phrases(self):
        match = track_search("sun",whole_word=True)
        self.assertTrue(match("The SUN, rises"))
        for text in ("sunlight","suns","_sun","sun2"):
            self.assertFalse(match(text))
        self.assertTrue(track_search("über",whole_word=True)("Über!"))
        self.assertFalse(track_search("über",whole_word=True)("darüber"))
        self.assertTrue(track_search("a.b",whole_word=True)("a.b!"))
        self.assertTrue(track_search("red sun",whole_word=True)("The red sun."))

    def test_regex_with_case_flag_and_invalid_pattern(self):
        pattern = r"\b(sun|moon)\d+\b"
        self.assertTrue(track_search(pattern,regex=True)("SUN12"))
        self.assertFalse(track_search(pattern,regex=True,match_case=True)("SUN12"))
        self.assertTrue(track_search(pattern,regex=True,match_case=True)("moon1"))
        with self.assertRaisesRegex(ValueError,"Invalid regular expression"):
            track_search("[",regex=True)


class SearchControlsDesktopTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name)/"visual.json"
        self.document = fixture()
        self.document.update(stage="translated",target_language="en")
        for track in self.document["tracks"]:
            track["translated_text"] = "Sunlight" if track["id"] == "s1" else "MOON"
        self.path.write_text(json.dumps(self.document),encoding="utf-8")
        self.owner = ReviewWindow(self.root,self.path)
        self.owner.filter_var.set("All")
        self.owner.refresh_list(force=True)

    def tearDown(self):
        self.root.destroy()
        self.folder.cleanup()

    def pump(self,condition):
        deadline = time.monotonic()+4
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.005)
        self.assertTrue(condition())

    def test_track_controls_filter_translations_ids_and_case(self):
        owner = self.owner
        owner.search.set("sun")
        owner.refresh_list()
        self.assertEqual(owner.tree.get_children(),("s1",))
        owner.search_whole_word.set(True)
        self.assertEqual(owner.tree.get_children(),())
        owner.search.set("moon")
        owner.refresh_list()
        self.assertEqual(len(owner.tree.get_children()),3)
        owner.search_match_case.set(True)
        self.assertEqual(owner.tree.get_children(),())
        owner.search_regex.set(True)
        self.assertFalse(owner.search_whole_word.get())
        owner.search_match_case.set(False)
        owner.search.set(r"^t[12]$")
        owner.refresh_list()
        self.assertEqual(set(owner.tree.get_children()),{"t1","t2"})
        owner.search.set("[")
        owner.refresh_list()
        self.assertIn("Invalid regular expression",owner.status.get())
        self.assertEqual(set(owner.tree.get_children()),{"t1","t2"})
        owner.search_whole_word.set(True)
        self.assertFalse(owner.search_regex.get())
        owner.search.set("Alpha")
        owner.refresh_list()
        self.assertEqual(owner.tree.get_children(),("s1",))
        self.assertEqual(self.path.read_text(encoding="utf-8"),json.dumps(self.document))

    def test_frame_navigation_resets_pattern_flags_and_shows_all_members(self):
        owner = self.owner
        owner.search_regex.set(True)
        owner.search_match_case.set(True)
        owner.set_frame_filter("sample-000001.jpg")
        self.assertFalse(owner.search_regex.get())
        self.assertFalse(owner.search_match_case.get())
        self.assertEqual(set(owner.tree.get_children()),{"s1","s2"})

    def test_combined_dialog_recomputes_and_remembers_all_settings(self):
        from video_audio_translator.visual_transfer_ui import TransferDialog
        owner = self.owner
        owner.open_frames()
        browser = owner._frame_browser
        browser.tree.focus("sample-000001.jpg")
        dialog = TransferDialog(browser)
        dialog.text_enabled.set(True)
        dialog.text_threshold.set("0")
        dialog.find()
        self.pump(lambda:dialog.matches is not None)
        self.assertEqual(dialog.matches,[])
        dialog.operator.set("Or")
        dialog.find()
        self.pump(lambda:dialog.matches is not None)
        self.assertEqual(len(dialog.matches),1)
        row = dialog.tree.get_children()[0]
        self.assertEqual(dialog.tree.set(row,"metrics"),"rectangles")
        dialog.proceed(True)
        saved = frame_similarity_settings(owner.session.document)
        self.assertEqual(saved,dict(SIMILARITY_DEFAULTS,text=True,text_percent=0,operator="Or"))
        browser.candidate_review.window.destroy()
        browser.tree.focus("sample-000001.jpg")
        reopened = TransferDialog(browser)
        self.assertTrue(reopened.text_enabled.get())
        self.assertEqual(reopened.operator.get(),"Or")
        reopened.rectangles_enabled.set(False)
        reopened.text_enabled.set(False)
        reopened.find()
        self.assertIn("at least one",reopened.status.cget("text"))
        self.assertTrue(reopened.review.instate(["disabled"]))
        reopened.window.destroy()
