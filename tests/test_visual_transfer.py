"""Raw similarity, all transfer modes, transactional publication and review UI."""

import copy
import itertools
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video_audio_translator.visual_review import ReviewSession
from video_audio_translator.visual_transfer import (bounded_levenshtein,similar_frames,frames_for_transfer,
                                                   frame_regions,transfer_plan)


def fixture():
    tracks = []
    for identifier,raw,text,time,x,enabled in (("s1","raw-a","Alpha",0,10,True),
                    ("s2","raw-b","Beta",0,150,False),("t1","raw-a","before A",1,20,True),
                    ("t2","raw-c","before C",1,160,True)):
        box = [x,20,x+80,50]
        image = f"sample-{time+1:06d}.jpg"
        tracks.append({"id":identifier,"raw_text":raw,"text":text,"start":time,"end":time+1,
                       "language":"de","bbox":box,"polygon":[[x,20],[x+80,20],[x+80,50],[x,50]],
                       "confidence":0.95,"line_count":1,"enabled":enabled,"reviewed":True,
                       "review_status":"accepted" if enabled else "rejected","review_reasons":[],
                       "style":{"background":[0,0,0],"foreground":[255,255,255]},
                       "review_image":image,"review_frame":{"image":image,"timestamp":time},
                       "observations":[{"timestamp":time,"sample_image":image,"raw_text":raw,"bbox":box}]})
    return {"schema_version":"1.0","kind":"visual-text","stage":"ocr","source_language":"de",
            "source":{"path":"missing.mp4","width":500,"height":200,"duration":3,"time_origin":0},
            "processing":{"interval":1},"tracks":tracks}


def full_distance(a,b):
    previous = list(range(len(b)+1))
    for i,char in enumerate(a,1):
        row = [i]
        for j,other in enumerate(b,1):
            row.append(min(row[-1]+1,previous[j]+1,previous[j-1]+(char != other)))
        previous = row
    return previous[-1]


class SimilarityTests(unittest.TestCase):
    def test_banded_distance_matches_reference_for_insertions_deletions_and_substitutions(self):
        words = ["".join(chars) for length in range(4) for chars in itertools.product("ab",repeat=length)]
        for a in words:
            for b in words:
                exact = full_distance(a,b)
                for limit in range(4):
                    actual = bounded_levenshtein(a,b,limit)
                    self.assertEqual(actual,exact) if exact <= limit else self.assertGreater(actual,limit)

    def test_average_length_normalization_prefilter_and_raw_snapshots(self):
        source = {"name":"s","raw_text":"a"*100,"raw_text_length":100,"timestamp":0,"track_ids":["s"]}
        candidate = dict(source,name="c",raw_text="a"*100+"b"*10,raw_text_length=110,timestamp=1)
        results = similar_frames(source,[source,candidate],10)
        self.assertEqual(len(results),1)
        self.assertAlmostEqual(results[0]["distance_percent"],10/105*100)
        self.assertEqual(similar_frames(source,[dict(candidate,raw_text="a"*120,raw_text_length=120)],100),[])
        self.assertEqual(similar_frames(source,[dict(candidate,raw_text=source["raw_text"],raw_text_length=100)],0)[0]["distance"],0)
        self.assertEqual(similar_frames(dict(source,raw_text=""),[candidate],100),[])

    def test_edited_text_does_not_change_fallback_similarity(self):
        data = fixture()
        before = frames_for_transfer(data)
        data["tracks"][0]["text"] = "An extensive manually corrected reading"
        after = frames_for_transfer(data)
        self.assertNotEqual(after[0]["corrected_text"], before[0]["corrected_text"])
        self.assertEqual([{k: v for k, v in frame.items() if k != "corrected_text"} for frame in after],
                         [{k: v for k, v in frame.items() if k != "corrected_text"} for frame in before])

    def test_precomputed_summaries_include_samples_without_a_saved_image(self):
        data = fixture()
        data["tracks"][0]["observations"].append({"timestamp":2,"raw_text":"raw-a","sample_image":None})
        data["frame_ocr"] = {"frames":[{"id":"sample-000003","timestamp":2,"image":None,
                                             "raw_text":"raw-a","raw_text_length":5,"raw_texts":["raw-a"]}]}
        frame = frames_for_transfer(data)[-1]
        self.assertEqual(frame["name"],"sample-000003.jpg")
        # The OCR summary remains, but an observation outside the track's
        # display lifetime must not become a visible text element.
        self.assertEqual(frame["track_ids"],[])
        self.assertEqual(frame["raw_text"], "raw-a")


class TransferSessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/"visual.de.json"
        self.data = fixture()
        self.path.write_text(json.dumps(self.data),encoding="utf-8")
        self.session = ReviewSession(self.path)
        self.source,self.target = frames_for_transfer(self.session.document)
        self.sources = frame_regions(self.session.document,self.source)

    def tearDown(self):
        self.temp.cleanup()

    def test_rectangle_thresholds_are_persisted_separately_from_text(self):
        self.session.save_transfer_threshold(50)
        self.session.save_transfer_threshold(2.5,"rectangles",15)
        reopened = ReviewSession(self.path)
        self.assertEqual(reopened.transfer_threshold(),50)
        self.assertEqual(reopened.transfer_threshold("rectangles"),2.5)
        self.assertEqual(reopened.document["processing"]["visual_review"]["frame_rectangle_count_threshold_percent"],15)

    def test_matching_keep_and_matching_disable_preserve_destination_geometry_and_raw(self):
        for mode in ("matched_keep","matched_disable"):
            self.session.transfer_frames(self.sources,[self.target],mode)
            target = self.session.track("t1")
            self.assertEqual(target["text"],"Alpha")
            self.assertEqual(target["raw_text"],"raw-a")
            self.assertEqual(target["bbox"],[20,20,100,50])
            self.assertEqual((target["start"],target["end"]),(1,2))
            self.assertEqual(self.session.track("t2")["enabled"],mode == "matched_keep")
            self.session.undo()
            self.assertEqual(self.session.document,self.data)

    def test_layout_mode_transfers_rectangles_and_decisions_without_overwriting_raw(self):
        self.session.transfer_frames(self.sources,[self.target],"replace_layout")
        displayed = {frame["name"]: frame["track_ids"] for frame in frames_for_transfer(self.session.document)}
        self.assertEqual(displayed[self.target["name"]], ["s1", "s2"])
        self.assertEqual(self.session.track("t1")["bbox"], [20, 20, 100, 50])
        self.assertEqual(self.session.track("t2")["text"],"before C")
        self.assertFalse(self.session.track("t2")["enabled"])
        self.assertEqual(self.session.track("t2")["raw_text"],"raw-c")
        self.assertTrue(self.session.track("t1")["copy_backup"])
        self.assertTrue(self.session.track("t2")["copy_backup"])
        self.assertNotIn("sample_background", self.session.track("s1"))
        self.session.undo()
        self.assertEqual(self.session.document,self.data)

    def test_layout_reuses_authoritative_regions_without_creating_duplicate_tracks(self):
        original_raw = {frame["name"]:frame["raw_text"] for frame in frames_for_transfer(self.session.document)}
        self.target["track_ids"] = ["t1"]
        self.session.transfer_frames(self.sources,[self.target],"replace_layout")
        created = [track for track in self.session.document["tracks"] if track["id"].startswith("transfer-")]
        self.assertEqual(created, [])
        self.assertEqual(len(self.session.document["tracks"]), len(self.data["tracks"]))
        displayed = {frame["name"]: frame["track_ids"] for frame in frames_for_transfer(self.session.document)}
        self.assertEqual(displayed[self.target["name"]], ["s1", "s2"])
        self.assertEqual({frame["name"]:frame["raw_text"] for frame in frames_for_transfer(self.session.document)},original_raw)
        self.session.undo()
        self.assertEqual(self.session.document,self.data)

    def test_shared_track_layout_copy_retains_source_style_and_is_undoable(self):
        track = self.session.track("s1")
        track["end"] = 2
        track["observations"].append({"timestamp": 1, "sample_image": self.target["image"],
                                      "raw_text": "raw-a", "bbox": track["bbox"]})
        original = copy.deepcopy(self.session.document)
        target = dict(self.target, track_ids=["s1"])
        self.session.transfer_frames(self.sources[:1], [target], "replace_layout")
        self.assertEqual(self.session.track("s1")["style"], original["tracks"][0]["style"])
        self.assertEqual(self.session.track("s1")["display_spans"], [{"start": 0, "end": 2}])
        self.session.undo()
        self.assertEqual(self.session.document, original)

    def test_duplicate_text_uses_position_and_equal_distance_requires_review(self):
        destinations = frame_regions(self.session.document,self.target)
        destinations[0]["bbox"] = self.sources[0]["bbox"]
        destinations[1]["bbox"] = self.sources[0]["bbox"]
        destinations[1]["match_raw_text"] = "raw-a"
        self.assertTrue(transfer_plan(self.sources,destinations,"matched_keep")["ambiguous"])
        destinations[1]["bbox"] = [300,20,380,50]
        self.assertFalse(transfer_plan(self.sources,destinations,"matched_keep")["ambiguous"])

    def test_failed_publication_leaves_document_and_undo_stack_untouched(self):
        with patch.object(self.session,"_commit",side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.session.transfer_frames(self.sources,[self.target],"replace_layout")
        self.assertEqual(self.session.document,self.data)
        self.assertEqual(self.session.undo_stack,[])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")),self.data)

    def test_threshold_is_persisted_but_undo_does_not_reset_preference(self):
        self.session.save_transfer_threshold(3.25)
        self.session.transfer_frames(self.sources,[self.target],"matched_keep")
        self.session.undo()
        self.assertEqual(ReviewSession(self.path).transfer_threshold(),3.25)

    def test_identical_transfer_is_a_noop_without_duplicate_history_or_undo(self):
        self.session.transfer_frames(self.sources,[self.target],"matched_keep")
        before = copy.deepcopy(self.session.document)
        fingerprint = self.session.fingerprint
        count = self.session.transfer_frames(self.sources,[self.target],"matched_keep")
        self.assertEqual(count,0)
        self.assertEqual(self.session.document,before)
        self.assertEqual(self.session.fingerprint,fingerprint)
        self.assertEqual(len(self.session.undo_stack),1)

    def test_multiple_frames_publish_as_one_batch_and_undo_preserves_translations(self):
        self.session.document["tracks"][0]["translated_text"] = "English Alpha"
        for track in copy.deepcopy(self.session.document["tracks"][2:]):
            track["id"] += "-third"
            track.update(start=2,end=3,review_image="sample-000003.jpg",
                         review_frame={"image":"sample-000003.jpg","timestamp":2})
            track["observations"] = [{"timestamp":2,"sample_image":"sample-000003.jpg","raw_text":track["raw_text"]}]
            self.session.document["tracks"].append(track)
        self.session._commit()
        original = copy.deepcopy(self.session.document)
        frames = frames_for_transfer(self.session.document)
        sources = frame_regions(self.session.document,frames[0])
        self.session.transfer_frames(sources,frames[1:],"matched_keep")
        self.assertEqual(len(self.session.undo_stack),1)
        for identifier in ("t1","t1-third"):
            self.assertEqual(self.session.track(identifier)["translated_text"],"English Alpha")
        self.session.undo()
        self.assertEqual(self.session.document,original)


class TransferDesktopTests(TransferSessionTests):
    def test_candidate_rows_and_region_details_advance_and_show_completion(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        from video_audio_translator.visual_transfer_ui import CandidateReview
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            data = fixture()
            for track in copy.deepcopy(data["tracks"][2:]):
                track["id"] += "-third"
                track["text"] = "third "+track["text"]
                track.update(start=2,end=3,review_image="sample-000003.jpg",
                             review_frame={"timestamp":2,"image":"sample-000003.jpg"},
                             observations=[{"timestamp":2,"sample_image":"sample-000003.jpg","raw_text":track["raw_text"]}])
                data["tracks"].append(track)
            self.path.write_text(json.dumps(data),encoding="utf-8")
            owner = ReviewWindow(root,self.path)
            owner.open_frames()
            frames = frames_for_transfer(owner.session.document)
            candidates = [dict(frame,distance_percent=9.09) for frame in frames[1:]]
            viewer = CandidateReview(owner._frame_browser,frames[0],frame_regions(owner.session.document,frames[0]),candidates,"matched_keep")
            self.assertEqual(len(viewer.candidate_tree.get_children()),2)
            initial = [viewer.tree.item(row,"values") for row in viewer.tree.get_children()]
            self.assertTrue(any("Keep" in row[0] for row in initial))
            self.assertTrue(any("Not transferred" in row[0] for row in initial))
            viewer.accept()
            self.assertEqual(viewer.position,1)
            self.assertEqual(viewer.candidate_tree.set("0","state"),"Accepted")
            changed = [viewer.tree.item(row,"values") for row in viewer.tree.get_children()]
            self.assertTrue(any("third before A" in row[1] for row in changed))
            viewer.candidate_tree.selection_set("0")
            root.update()
            self.assertEqual(viewer.position,0)
            self.assertTrue(viewer.previous_button.instate(["disabled"]))
            rows = [viewer.tree.item(row,"values") for row in viewer.tree.get_children()]
            self.assertTrue(any("Already matches" in row[0] for row in rows))
            owner.undo()
            self.assertEqual(viewer.candidate_tree.set("0","state"),"Pending")
            viewer.accept()
            viewer.exclude()
            self.assertEqual(viewer.states[candidates[1]["name"]],"Excluded; no changes saved")
            self.assertFalse(viewer.window.winfo_exists())
        finally:
            root.destroy()

    def test_undo_refreshes_when_display_returns_to_original_destination_tracks(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            owner = ReviewWindow(root,self.path)
            target = dict(self.target,track_ids=["t1"])
            owner.session.transfer_frames(self.sources,[target],"replace_layout")
            owner.set_selected_frames_filter([self.target["name"]])
            self.assertEqual(set(owner.tree.get_children()), {"s1", "s2"})
            with patch("tkinter.messagebox.showerror") as error:
                owner.undo()
                error.assert_not_called()
            self.assertEqual(set(owner.tree.get_children()), {"t1", "t2"})
        finally:
            root.destroy()

    def test_dialog_finds_matches_applies_without_review_and_remembers_decimal_threshold(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        from video_audio_translator.visual_transfer_ui import TransferDialog
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            owner = ReviewWindow(root,self.path)
            owner.open_frames()
            browser = owner._frame_browser
            browser.tree.focus(self.source["name"])
            dialog = TransferDialog(browser)
            dialog.rectangles_enabled.set(False)
            dialog.text_enabled.set(True)
            dialog.text_threshold.set("10,25")
            root.after(600,root.quit)
            root.mainloop()
            self.assertEqual(len(dialog.matches),1)
            with patch("tkinter.messagebox.showinfo"):
                dialog.proceed(False)
            self.assertEqual(owner.session.track("t1")["text"],"Alpha")
            self.assertEqual(owner.session.transfer_threshold(),10.25)
            owner.undo()
            self.assertEqual(owner.session.track("t1")["text"],"before A")
            browser.tree.focus(self.source["name"])
            before = self.path.read_bytes()
            reopened = TransferDialog(browser)
            reopened.rectangles_enabled.set(False)
            reopened.text_enabled.set(True)
            self.assertEqual(float(reopened.text_threshold.get()),10.25)
            reopened.text_threshold.set("2")
            reopened.window.destroy()
            self.assertEqual(self.path.read_bytes(),before)
        finally:
            root.destroy()

    def test_review_accept_exclude_navigation_and_no_change_before_accept(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        from video_audio_translator.visual_transfer_ui import CandidateReview,TransferDialog
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            owner = ReviewWindow(root,self.path)
            owner.open_frames()
            browser = owner._frame_browser
            before = copy.deepcopy(owner.session.document)
            target = dict(self.target,distance_percent=9.09)
            viewer = CandidateReview(browser,self.source,self.sources,[target],"matched_keep")
            root.update()
            self.assertEqual(owner.session.document,before)
            viewer.accept()
            self.assertEqual(owner.session.track("t1")["text"],"Alpha")
            self.assertEqual(owner.session.track("t2")["text"],"before C")
            self.assertFalse(viewer.window.winfo_exists())
            owner.undo()
            self.assertEqual(owner.session.document,before)
            browser.tree.focus(self.source["name"])
            dialog = TransferDialog(browser)
            dialog.text_threshold.set("12,5")
            dialog.find()
            root.update()
            self.assertEqual(owner.session.document,before)
            dialog.window.destroy()
        finally:
            root.destroy()
