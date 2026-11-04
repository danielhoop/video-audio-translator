"""Selected-frame replacement, family succession, sparse isolation and undo."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewSession, frame_index
from video_audio_translator.visual_rerun import replace_frames
from video_audio_translator.visual_frame_similarity import frame_parent_map
from video_audio_translator.visual_timeline import active_at
from video_audio_translator.visual_motion import TextMotion


def fresh_document(original, indices):
    fresh = copy.deepcopy(original)
    fresh["tracks"] = []
    fresh["processing"]["visual_review"] = {}
    fresh["frame_ocr"] = {"version": 1, "sort": "casefold_then_original", "separator": "\n", "frames": []}
    for index in indices:
        track = copy.deepcopy(original["tracks"][index - 1])
        track.update(id=f"t-{index:06d}", text="Fresh text", raw_text="Fresh text", bbox=[1, 2, 30, 40],
                     polygon=[[1, 2], [30, 2], [30, 40], [1, 40]],
                     start=index - 1, end=index, enabled=True, reviewed=False)
        fresh["tracks"].append(track)
        fresh["frame_ocr"]["frames"].append(dict(id=Path(name(index)).stem, image=name(index),
            timestamp=index - 1, raw_texts=["Fresh text"], raw_text="Fresh text", raw_text_length=10))
    return fresh


class RerunReplacementTests(unittest.TestCase):
    def test_movie_ocr_pipeline_reruns_exact_sparse_samples_from_clean_video(self):
        import av
        from fractions import Fraction
        from PIL import Image
        from video_audio_translator.visual_rerun import recognize_frames
        class OCR:
            dependencies, options, configuration = {}, {}, {}
            calls = 0
            def __init__(self, *args):
                pass
            @staticmethod
            def validate_model(path):
                pass
            @staticmethod
            def recognize(image):
                OCR.calls += 1
                return [{"text": "Temperatur", "confidence": .99,
                         "polygon": [[10, 20], [200, 20], [200, 50], [10, 50]]}]
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            media = folder / "source.mkv"
            with av.open(str(media), "w") as output:
                stream = output.add_stream("ffv1", rate=1)
                stream.width, stream.height, stream.pix_fmt = 500, 200, "yuv420p"
                for index in range(8):
                    frame = av.VideoFrame.from_image(Image.new("RGB", (500, 200), "gray"))
                    frame.pts, frame.time_base = index, Fraction(1)
                    output.mux(stream.encode(frame))
                output.mux(stream.encode())
            original = family_document()
            original["source"].update(path=str(media))
            original["processing"]["ocr_rotation"] = []
            original["processing"]["visual_review"]["auto_merge"] = False
            original["processing"]["ocr_identity"] = {
                "model": {"name": "fake", "model": {"backend": "fake", "files": []}},
                "files": [{"path": str(folder / "model.bin")}], "options": {}}
            dictionary = SimpleNamespace(settings={}, assess=lambda *args: None, flag=lambda *args: False)
            with patch("video_audio_translator.backend_registry.backend_class", return_value=OCR), \
                 patch("video_audio_translator.video_translation.ensure_model"), \
                 patch("video_audio_translator.visual_dictionary.DictionaryReview", return_value=dictionary):
                fresh = recognize_frames(original, [name(3), name(4), name(7)])
            self.assertGreaterEqual(OCR.calls, 2)
            self.assertEqual([frame["timestamp"] for frame in fresh["frame_ocr"]["frames"]], [2, 3, 6])
            self.assertEqual([frame["image"] for frame in fresh["frame_ocr"]["frames"]], [name(3), name(4), name(7)])
            result, _ = replace_frames(original, [name(3), name(4), name(7)], fresh)
            new = [track for track in result["tracks"] if track.get("rerun_ocr")]
            self.assertTrue(any(active_at(track, 2.5) for track in new))
            self.assertTrue(any(active_at(track, 6.5) for track in new))
            self.assertFalse(any(active_at(track, 4.5) for track in new))
            self.assertFalse(any(active_at(track, 5.5) for track in new))
            self.assertFalse(any(track.get("review_crop") for track in new))

    def test_parent_succession_and_shared_visibility_are_local(self):
        original = family_document()
        original["tracks"][0]["end"] = 8  # Shared across every frame.
        snapshot = copy.deepcopy(original)
        result, undo = replace_frames(original, [name(3)], fresh_document(original, [3]))
        children, parents = frame_parent_map(result)
        self.assertEqual(children[name(5)], name(4))
        self.assertNotIn(name(3), children)
        self.assertNotIn(name(3), parents)
        self.assertNotIn("text-3", {track["id"] for track in result["tracks"]})
        shared = next(track for track in result["tracks"] if track["id"] == "text-1")
        self.assertFalse(active_at(shared, 2.5))
        self.assertTrue(active_at(shared, 1.5))
        self.assertTrue(active_at(shared, 3.5))
        self.assertFalse(active_at(TextMotion(result).timeline(shared), 2.5))
        for index in (2, 4, 5, 6, 7, 8):
            self.assertEqual(next(track for track in result["tracks"] if track["id"] == f"text-{index}"), snapshot["tracks"][index-1])
        self.assertEqual(original, snapshot)
        self.assertEqual(undo[0][1], snapshot)

    def test_multiple_nonconsecutive_frames_group_only_among_selection(self):
        original = family_document()
        fresh = fresh_document(original, [3, 6])
        fresh["processing"]["visual_review"]["similar_frame_groups"] = [
            {"parent_frame": name(3), "child_frames": [name(6)]}]
        result, _ = replace_frames(original, [name(3), name(6)], fresh)
        children, _ = frame_parent_map(result)
        self.assertEqual(children[name(6)], name(3))
        self.assertEqual(children[name(5)], name(4))
        self.assertEqual(children[name(8)], name(7))
        self.assertEqual(next(t for t in result["tracks"] if t["id"] == "text-4"), original["tracks"][3])

    def test_blank_ocr_removes_specific_elements_but_keeps_frame_inventory(self):
        original = family_document()
        fresh = fresh_document(original, [])
        fresh["frame_ocr"]["frames"] = [dict(id=Path(name(4)).stem, image=name(4), timestamp=3,
                                                   raw_texts=[], raw_text="", raw_text_length=0)]
        result, _ = replace_frames(original, [name(4)], fresh)
        frame = next(frame for frame in frame_index(result) if frame["name"] == name(4))
        self.assertFalse(frame["track_ids"])
        self.assertNotIn("text-4", {track["id"] for track in result["tracks"]})

    def test_harmonization_reports_and_member_states_use_fresh_unique_ids(self):
        original = family_document()
        original["processing"]["visual_review"]["text_harmonization"] = {
            "groups": [{"group_id": "H1", "root_id": "text-1", "member_ids": ["text-1", "text-2"]}]}
        fresh = fresh_document(original, [3, 4])
        group = {"group_id": "H1", "root_id": "t-000003", "member_ids": ["t-000003", "t-000004"],
                 "original_states": {"t-000003": {"enabled": True}, "t-000004": {"enabled": True}}}
        fresh["processing"]["visual_review"]["text_harmonization"] = {"groups": [group]}
        fresh["tracks"][0]["harmonization"] = copy.deepcopy(group)
        result, _ = replace_frames(original, [name(3), name(4)], fresh)
        report = result["processing"]["visual_review"]["text_harmonization"]["groups"]
        self.assertEqual([group["group_id"] for group in report], ["H1", "H2"])
        new_ids = {track["id"] for track in result["tracks"] if track.get("rerun_ocr")}
        self.assertEqual(set(report[1]["member_ids"]), new_ids)
        self.assertEqual(set(report[1]["original_states"]), new_ids)
        root = next(track for track in result["tracks"] if track["id"] == report[1]["root_id"])
        self.assertEqual(root["harmonization"]["group_id"], "H2")

    def test_rerun_replaces_raw_evidence_and_undo_restores_entire_document(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "visual.json"
            original = family_document()
            path.write_text(json.dumps(original), encoding="utf-8")
            session = ReviewSession(path)
            result, undo = replace_frames(session.document, [name(3)], fresh_document(original, [3]))
            session.commit_family_update(result, undo)
            self.assertEqual(ReviewSession(path).document["frame_ocr"]["frames"][2]["raw_text"], "Fresh text")
            session.undo()
            self.assertEqual(session.document, original)
            self.assertEqual(ReviewSession(path).document, original)

    def test_family_detach_prompt_and_image_menu_entry(self):
        from video_audio_translator.visual_rerun_ui import rerun_frames
        session = SimpleNamespace(document=family_document())
        owner = SimpleNamespace(session=session, root=Mock(), save_edits_before_navigation=lambda: True,
                                after_pending_saves=Mock())
        with patch("tkinter.messagebox.askokcancel", return_value=False) as confirm:
            rerun_frames(owner, [name(4), name(5)])
        self.assertIn("This will remove the frame from its family.", confirm.call_args.args[1])
        owner.after_pending_saves.assert_not_called()
        with patch("tkinter.messagebox.askokcancel", return_value=False) as confirm:
            rerun_frames(owner, [name(3)])
        self.assertIn("parent role", confirm.call_args.args[1])

    def test_progress_dialog_applies_one_transaction_or_keeps_frames_on_cancel(self):
        import time
        import tkinter as tk
        from concurrent.futures import CancelledError
        from video_audio_translator.visual_rerun_ui import rerun_frames
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        for cancelled in (False, True):
            with self.subTest(cancelled=cancelled), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "visual.json"
                original = family_document()
                path.write_text(json.dumps(original), encoding="utf-8")
                session = ReviewSession(path)
                owner = SimpleNamespace(root=root, session=session, config_path=None, _frame_browser=None,
                    save_edits_before_navigation=lambda: True, after_pending_saves=lambda callback: callback(),
                    update_activity=Mock(), ensure_save_worker=Mock(), refresh_list=Mock(), status=Mock())
                fresh = fresh_document(original, [3])
                with patch("video_audio_translator.visual_rerun.recognize_frames", return_value=fresh,
                           side_effect=CancelledError() if cancelled else None), \
                     patch("tkinter.messagebox.askokcancel", return_value=True), \
                     patch("tkinter.messagebox.showerror") as errors:
                    rerun_frames(owner, [name(3)])
                    deadline = time.monotonic() + 3
                    while owner._ocr_rerun_active and time.monotonic() < deadline:
                        root.update()
                        time.sleep(.005)
                self.assertFalse(owner._ocr_rerun_active)
                self.assertEqual(owner._pending_transfers, 0)
                errors.assert_not_called()
                if cancelled:
                    self.assertEqual(session.document, original)
                    self.assertFalse(session.undo_stack)
                else:
                    self.assertEqual(len(session.undo_stack), 1)
                    owner.refresh_list.assert_called_once()


if __name__ == "__main__":
    unittest.main()
