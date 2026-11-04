"""Selected and similar frame copying share the persisted mode and transfer rules."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.visual_review import ReviewSession, ReviewWindow
from video_audio_translator.visual_transfer import (MODES, frame_transfer_mode, frame_similarity_settings,
                                                   region_matching_settings, frames_for_transfer, frame_regions)
from video_audio_translator.visual_transfer_ui import TransferDialog, GridCandidateReview
from video_audio_translator.video_translation import validate_visual


class CopyModePersistenceTests(unittest.TestCase):
    def test_default_validation_and_failed_save(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "visual.json"
            original = fixture()
            path.write_text(json.dumps(original), encoding="utf-8")
            session = ReviewSession(path)
            self.assertEqual(frame_transfer_mode(session.document), "matched_keep")
            with patch.object(session, "_commit", side_effect=OSError("failed")):
                with self.assertRaises(OSError):
                    session.save_transfer_mode("replace_layout")
            self.assertEqual(session.document, original)
            for invalid in ("unknown", [], 1):
                with self.assertRaises(ValueError):
                    session.save_transfer_mode(invalid)
            session.save_transfer_mode("matched_disable")
            self.assertEqual(frame_transfer_mode(ReviewSession(path).document), "matched_disable")
            invalid = copy.deepcopy(session.document)
            invalid["processing"]["visual_review"]["frame_transfer_mode"] = "invalid"
            with self.assertRaisesRegex(ValueError, "frame_transfer_mode"):
                validate_visual(invalid)

    def test_direct_family_transfer_reaches_all_members_without_touching_other_families(self):
        from test_visual_family_selection import family_document, name
        document = family_document()
        review = document["processing"]["visual_review"]
        review["frame_similarity"] = dict(frame_similarity_settings(document),
                                          family_builder="dynamic", lookahead_seconds=0.1)
        document["tracks"][3].update(text="Child source", translated_text="Child translation")
        document["tracks"][3]["bbox"] = [15, 20, 95, 50]
        document["tracks"][3]["polygon"] = [[15, 20], [95, 20], [95, 50], [15, 50]]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "visual.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            session = ReviewSession(path)
            frames = {frame["name"]: frame for frame in frames_for_transfer(document)}
            sources = frame_regions(document, frames[name(4)])
            session.transfer_frames(sources, [frames[name(3)], frames[name(5)]],
                                    "replace_layout", allow_ambiguous=True, direct=True)
            for index in (3, 5):
                self.assertTrue(session.track(f"text-{index}")["copy_backup"])
            displayed = {frame["name"]: frame["track_ids"] for frame in frames_for_transfer(session.document)}
            self.assertEqual(displayed[name(3)], ["text-4"])
            self.assertEqual(displayed[name(5)], ["text-4"])
            self.assertEqual(session.track("text-4")["translated_text"], "Child translation")
            for index in (1, 2, 6, 7, 8):
                self.assertEqual(session.track(f"text-{index}"), document["tracks"][index - 1])
            self.assertEqual(len(session.undo_stack), 1)
            session.undo()
            self.assertEqual(session.document["tracks"], document["tracks"])


class SelectedCopyModeTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(self.root.destroy)
        self.path = Path(folder.name) / "visual.json"
        self.path.write_text(json.dumps(fixture()), encoding="utf-8")
        self.owner = ReviewWindow(self.root, self.path)
        self.owner.open_frames()
        self.browser = self.owner._frame_browser
        self.source, self.target = "sample-000001.jpg", "sample-000002.jpg"

    def start(self, mode):
        self.browser.tree.focus(self.source)
        self.browser.tree.selection_set(self.source)
        self.browser.start_copy_mode()
        self.browser.copy_mode.set(MODES[mode])
        self.browser.copy_mode_changed()
        self.browser.tree.selection_set(self.target)
        self.browser.tree.focus(self.target)

    def test_dropdown_is_right_of_cancel_and_only_visible_in_copy_mode(self):
        browser = self.browser
        self.assertFalse(browser.copy_mode_box.winfo_manager())
        self.start("replace_layout")
        buttons = browser.copy_button.master.pack_slaves()
        self.assertEqual(buttons.index(browser.copy_mode_box), buttons.index(browser.cancel_copy_button) + 1)
        self.assertEqual(tuple(browser.copy_mode_box.cget("values")), tuple(MODES.values()))
        browser.cancel_copy_mode()
        self.assertFalse(browser.copy_mode_box.winfo_manager())
        self.assertEqual(frame_transfer_mode(ReviewSession(self.path).document), "replace_layout")

    def test_all_three_modes_apply_the_expected_matching_and_layout(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                self.start(mode)
                self.browser.copy_to_selected_frames()
                session = self.owner.session
                if mode == "replace_layout":
                    displayed = {frame["name"]: frame["track_ids"] for frame in frames_for_transfer(session.document)}
                    self.assertEqual(displayed[self.target], ["s1", "s2"])
                    self.assertTrue(session.track("t1")["copy_backup"])
                    self.assertEqual(session.track("t1")["text"], "before A")
                else:
                    self.assertEqual(session.track("t1")["text"], "Alpha")
                if mode == "matched_keep":
                    self.assertEqual(session.track("t2")["text"], "before C")
                    self.assertTrue(session.track("t2")["enabled"])
                else:
                    self.assertFalse(session.track("t2")["enabled"])
                self.assertEqual(session.track("t1")["bbox"], [20, 20, 100, 50])
                self.assertFalse(self.browser.copy_mode_box.winfo_manager())
                session.undo()
                self.owner.refresh_list(force=True)

    def test_selected_and_similar_dialog_remember_one_default(self):
        self.start("replace_layout")
        self.browser.cancel_copy_mode()
        self.browser.tree.focus(self.source)
        dialog = TransferDialog(self.browser)
        self.assertEqual(dialog.mode.get(), MODES["replace_layout"])
        dialog.mode.set(MODES["matched_disable"])
        dialog.matches = []
        dialog.selected_settings = frame_similarity_settings(self.owner.session.document)
        dialog.selected_matching = region_matching_settings(self.owner.session.document)
        dialog.proceed(True)
        self.assertEqual(frame_transfer_mode(ReviewSession(self.path).document), "matched_disable")
        self.browser.start_copy_mode()
        self.assertEqual(self.browser.copy_mode.get(), MODES["matched_disable"])
        self.browser.cancel_copy_mode()
        dialog = TransferDialog(self.browser)
        dialog.mode.set(MODES["matched_keep"])
        dialog.window.destroy()
        self.assertEqual(frame_transfer_mode(ReviewSession(self.path).document), "matched_disable")

    def test_grid_mode_choice_is_shared_with_selected_copy(self):
        source, target = frames_for_transfer(self.owner.session.document)
        viewer = GridCandidateReview(self.browser, source, frame_regions(self.owner.session.document, source),
                                     [dict(target, distance_percent=0)], "matched_keep")
        viewer.mode_value.set(MODES["replace_layout"])
        viewer.mode_changed()
        self.assertEqual(frame_transfer_mode(ReviewSession(self.path).document), "replace_layout")
        viewer.window.destroy()
        self.browser.tree.focus(self.source)
        self.browser.start_copy_mode()
        self.assertEqual(self.browser.copy_mode.get(), MODES["replace_layout"])

    def test_async_copy_receives_selected_mode_and_disables_dropdown(self):
        self.start("matched_disable")
        self.owner.async_saves = True
        with patch.object(self.owner, "transfer_frames_async") as transfer:
            self.browser.copy_to_selected_frames()
        self.assertEqual(transfer.call_args.args[2], "matched_disable")
        self.assertEqual(str(self.browser.copy_mode_box.cget("state")), "disabled")
        transfer.call_args.args[3](0, None)
        self.assertEqual(str(self.browser.copy_mode_box.cget("state")), "readonly")
        self.assertFalse(self.browser.copy_mode_box.winfo_manager())

    def family_setup(self):
        session = self.owner.session
        review = session.document.setdefault("processing", {}).setdefault("visual_review", {})
        review["similar_frame_groups"] = [{"parent_frame": self.source, "child_frames": [self.target]}]
        review["frame_similarity"] = dict(frame_similarity_settings(session.document),
                                          family_builder="dynamic", lookahead_seconds=0.1)
        session.track("t1")["text"] = "Family source"
        session.track("t1")["translated_text"] = "Translated family source"
        session.track("t1")["style"]["foreground"] = [20, 30, 40]
        self.browser.hide_similar.set(True)
        self.browser.refresh()
        # A child can be the source even when ordinary filters hide it.
        self.browser.focus_frame(self.target)
        self.browser.tree.focus(self.target)

    def test_copy_family_forces_full_layout_and_ignores_dynamic_limit(self):
        self.family_setup()
        session = self.owner.session
        before = copy.deepcopy(session.document)
        labels = [self.browser.frame_menu.entrycget(index, "label")
                  for index in range(self.browser.frame_menu.index("end") + 1)
                  if self.browser.frame_menu.type(index) != "separator"]
        self.assertEqual(labels[labels.index("Copy -> selected") + 1], "Copy 1:1 -> family")
        self.browser.frame_menu.invoke("Copy 1:1 -> family")
        self.assertTrue(session.track("s1")["copy_backup"])
        displayed = {frame["name"]: frame["track_ids"] for frame in frames_for_transfer(session.document)}
        self.assertEqual(displayed[self.source], ["t1", "t2"])
        self.assertEqual(session.track("t1")["translated_text"], "Translated family source")
        self.assertEqual(session.track("t1")["style"]["foreground"], [20, 30, 40])
        self.assertTrue(session.track("t1")["done"])
        for key, value in before["tracks"][2].items():
            self.assertEqual(session.track("t1")[key], value)
        self.assertEqual(session.track("s1")["start"], 0)
        self.assertEqual(frame_transfer_mode(session.document), "matched_keep")
        self.assertEqual(len(session.undo_stack), 1)
        session.undo()
        self.assertEqual(session.document["tracks"], before["tracks"])

    def test_async_family_copy_includes_hidden_children_and_forces_direct_mode(self):
        self.family_setup()
        self.browser.focus_frame(self.source)
        self.owner.async_saves = True
        with patch.object(self.owner, "transfer_frames_async") as transfer:
            self.browser.copy_to_family()
        self.assertEqual([frame["name"] for frame in transfer.call_args.args[1]], [self.target])
        self.assertEqual(transfer.call_args.args[2], "replace_layout")
        self.assertTrue(transfer.call_args.kwargs["direct"])
        self.assertTrue(transfer.call_args.kwargs["complete_review"])
        transfer.call_args.args[3](0, None)
        self.assertFalse(self.browser._copy_busy)

    def test_full_selected_copy_completes_source_shared_tracks_and_rejected_extras(self):
        from video_audio_translator.visual_review import needs_review
        session = self.owner.session
        for track in session.document["tracks"]:
            track.update(reviewed=False, done=False, review_reasons=["low-dictionary-coverage"])
        # One continuous region is shared between source and destination frames.
        source = session.track("s1")
        source["observations"].append({"timestamp": 1, "sample_image": self.target,
                                       "raw_text": source["raw_text"], "bbox": source["bbox"]})
        # An extra destination region must be rejected AND marked Done.
        extra = copy.deepcopy(session.track("t2"))
        extra["id"] = "extra"
        session.document["tracks"].append(extra)
        review = session.document["processing"].setdefault("visual_review", {})
        review["frame_similarity"] = dict(frame_similarity_settings(session.document),
                                          family_builder="dynamic", lookahead_seconds=0.1)
        before = copy.deepcopy(session.document)
        self.start("replace_layout")
        # Save-mode preference is independent of the transfer's undo entry.
        self.browser.copy_to_selected_frames()
        self.assertTrue(all(track.get("done") for track in session.document["tracks"]))
        self.assertFalse(any(needs_review(track) for track in session.document["tracks"]))
        self.assertTrue(all(self.owner.track_tag(track) == ("okay" if track.get("enabled", True) else "excluded") for track in session.document["tracks"]))
        self.assertFalse(session.track("s2")["enabled"])
        self.assertFalse(session.track("extra")["enabled"])
        self.assertEqual(session.track("s1")["text"], before["tracks"][0]["text"])
        session.undo()
        self.assertEqual(session.document["tracks"], before["tracks"])

    def test_full_family_copy_completes_unset_done_flags_including_source(self):
        from video_audio_translator.visual_review import needs_review
        self.family_setup()
        session = self.owner.session
        for track in session.document["tracks"]:
            track.update(reviewed=False, review_reasons=["low-dictionary-coverage"])
            track.pop("done", None)
        before = copy.deepcopy(session.document)
        self.browser.focus_frame(self.source)
        self.browser.copy_to_family()
        self.assertFalse(any(needs_review(track) for track in session.document["tracks"]))
        self.assertTrue(all(track.get("done") for track in session.document["tracks"]))
        self.assertFalse(session.track("s2")["enabled"])
        self.assertFalse(session.track("t2")["enabled"])
        session.undo()
        self.assertEqual(session.document["tracks"], before["tracks"])

    def test_full_copy_reuses_unobserved_active_source_tracks_instead_of_rendering_duplicates(self):
        from video_audio_translator.visual_render import track_render_reason
        for family in (False, True):
            with self.subTest(family=family):
                session = self.owner.session
                review = session.document["processing"].setdefault("visual_review", {})
                review["similar_frame_groups"] = [{"parent_frame": self.source, "child_frames": [self.target]}]
                # Source regions are already active at the destination timestamp,
                # but only their source-frame observations were recorded.
                session.track("s1")["end"] = 2
                session.track("s2")["end"] = 2
                before = copy.deepcopy(session.document)
                if family:
                    self.browser.focus_frame(self.source)
                    self.browser.copy_to_family()
                else:
                    self.start("replace_layout")
                    self.browser.copy_to_selected_frames()
                rendered = [track for track in session.document["tracks"]
                            if track["start"] <= 1 < track["end"] and not track_render_reason(
                                dict(track, translated_text=track["text"]))]
                self.assertEqual([track["id"] for track in rendered], ["s1"])
                self.assertEqual(len(session.document["tracks"]), 4)
                self.assertFalse(session.track("t1")["enabled"])
                self.assertFalse(session.track("t2")["enabled"])
                self.assertEqual(session.track("s1")["text"], "Alpha")
                session.undo()
                self.assertEqual(session.document["tracks"], before["tracks"])

    def test_image_less_parent_shows_all_source_texts_before_family_copy(self):
        session = self.owner.session
        review = session.document.setdefault("processing", {}).setdefault("visual_review", {})
        review["similar_frame_groups"] = [{"parent_frame": self.source, "child_frames": [self.target]}]
        source = session.track("s2")
        source.update(review_image=self.target, review_frame={"image": self.target, "timestamp": 0},
                      reviewed=False, enabled=True, review_status="pending", review_reasons=["low-confidence"])
        source["observations"] = [{"timestamp": 0, "sample_image": None,
                                   "raw_text": source["raw_text"], "bbox": source["bbox"]}]
        session.document["frame_ocr"] = {"frames": [
            {"id": "sample-000001", "timestamp": 0, "image": None},
            {"id": "sample-000002", "timestamp": 1, "image": self.target}]}
        self.owner.hide_similar.set(True)
        self.owner.filter_var.set("Needs review")
        self.owner.refresh_list(force=True)
        self.assertIn("s2", self.owner.tree.get_children())
        self.assertTrue(self.owner.tree.set("s2", "frame").startswith("sample-000001"))
        self.owner.set_frame_filter(self.source)
        self.assertEqual(set(self.owner.tree.get_children()), {"s1", "s2"})
        session.decide_many(["s2"], "accepted", "text")
        self.owner.refresh_list(force=True)
        self.browser.focus_frame(self.source)
        self.browser.copy_to_family()
        from video_audio_translator.visual_review import needs_review, frame_index
        tracks = {track["id"]: track for track in session.document["tracks"]}
        for frame in frame_index(session.document):
            self.assertFalse(any(needs_review(tracks[identifier]) for identifier in frame["track_ids"]))


if __name__ == "__main__":
    unittest.main()
