"""Temporal OCR consolidation, effective family geometry, publication and stale edits."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.visual_harmonization import (
    harmonize_document, family_frames, validate_settings, prepare_harmonization, normalized, text_difference,
)
from video_audio_translator.visual_transfer import frames_for_transfer
from video_audio_translator.video_translation import validate_visual


def document(entries):
    data = fixture()
    template = data["tracks"][0]
    data["tracks"] = []
    data["source"]["duration"] = max(entry[0] for entry in entries) + 2
    data["frame_ocr"] = {"frames": [{"id": f"f-{i:06d}", "timestamp": i,
                                     "raw_text": "raw evidence", "raw_text_length": 12}
                                    for i in range(int(data["source"]["duration"]))]}
    for index, (stamp, text, offset) in enumerate(entries):
        track = copy.deepcopy(template)
        box = [10+offset, 20, 90+offset, 50]
        track.update(id=f"t-{index}", text=text, raw_text=text, start=stamp, end=stamp+1,
                     bbox=box, polygon=[[box[0], 20], [box[2], 20], [box[2], 50], [box[0], 50]],
                     reviewed=False, review_reasons=[], review_image=None, review_frame={},
                     observations=[{"timestamp": stamp, "raw_text": text, "bbox": box}])
        track.pop("review_status", None)
        data["tracks"].append(track)
    return data


class HarmonizationTests(unittest.TestCase):
    def test_fills_missing_frame_and_keeps_raw_evidence_and_one_box(self):
        original = document([(0, "Long label", 0), (2, "Long labeI", 2), (3, "Long label", 1)])
        before = copy.deepcopy(original)
        result = harmonize_document(original)
        root = result["tracks"][0]
        self.assertEqual(root["end"], 4)
        self.assertEqual(root["bbox"], [11, 20, 91, 50])
        self.assertEqual(root["harmonization"]["disabled_element_ids"], ["t-1", "t-2"])
        self.assertEqual(root["harmonization"]["bridged_spans"], [{"start": 1, "end": 2}])
        self.assertFalse(result["tracks"][1]["enabled"])
        self.assertEqual(result["frame_ocr"], original["frame_ocr"])
        self.assertEqual(result["tracks"][1]["observations"], original["tracks"][1]["observations"])
        self.assertEqual(original, before)
        validate_visual(result)

    def test_suppresses_transient_conflict_with_auditable_id_and_interval(self):
        result = harmonize_document(document([(0, "Long label", 0), (1, "OCR garbage", 1), (2, "Long label", 2)]))
        self.assertEqual(result["tracks"][0]["end"], 3)
        self.assertFalse(result["tracks"][1]["enabled"])
        group = result["tracks"][0]["harmonization"]
        self.assertEqual(set(group["disabled_element_ids"]), {"t-1", "t-2"})
        self.assertEqual(group["conflicts"][0]["disabled_spans"], [{"start": 1, "end": 2}])

    def test_time_threshold_has_rounding_tolerance_and_no_sample_count_limit(self):
        data = document([(0, "Label", 0), (3.009, "Label", 0)])
        self.assertIn("harmonization", harmonize_document(data, harmonization_lookahead_seconds=3)["tracks"][0])
        data = document([(0, "Label", 0), (3.011, "Label", 0)])
        self.assertNotIn("harmonization", harmonize_document(data, harmonization_lookahead_seconds=3)["tracks"][0])
        data = document([(0, "Label", 0), (0.5, "Label", 0)])
        data["tracks"][1]["start"] = 1.01
        data["frame_ocr"]["frames"] = [{"timestamp": i * 0.005} for i in range(100)]
        self.assertIn("harmonization", harmonize_document(data)["tracks"][0])

    def test_gap_fill_adds_inferred_observations_to_each_intervening_sample(self):
        data = document([(0, "Label", 0), (3, "Label", 0)])
        result = harmonize_document(data, harmonization_lookahead_seconds=3,
                                    gap_fill_lookahead_seconds=3)
        inserted = result["tracks"][0]["inserted_observations"]
        self.assertEqual([item["timestamp"] for item in inserted], [1, 2])
        self.assertTrue(all(item["inserted"] for item in inserted))
        self.assertEqual(result["frame_ocr"], data["frame_ocr"])
        from video_audio_translator.visual_review import frame_index
        indexed = {frame["timestamp"]: frame["track_ids"] for frame in frame_index(result)}
        self.assertIn("t-0", indexed[1])
        self.assertIn("t-0", indexed[2])

    def test_digits_and_known_scene_cuts_do_not_merge(self):
        data = document([(0, "Temperature 20 C", 0), (1, "Temperature 80 C", 0)])
        self.assertTrue(all(t["enabled"] for t in harmonize_document(data, text_percent=100)["tracks"]))
        data = document([(0, "Label", 0), (2, "Label", 0)])
        data["processing"]["scene_cuts"] = [1]
        self.assertNotIn("harmonization", harmonize_document(data)["tracks"][0])

    def test_numeric_and_manual_conflicts_block_bridging(self):
        for text, reviewed in (("Temperature 80", False), ("Other label", True)):
            data = document([(0, "Temperature 20", 0), (1, text, 0), (2, "Temperature 20", 0)])
            data["tracks"][1]["reviewed"] = reviewed
            result = harmonize_document(data)
            self.assertEqual(result["tracks"][0]["end"], 1)
            self.assertTrue(result["tracks"][1]["enabled"])

    def test_does_not_follow_a_drifting_chain_or_cross_positions(self):
        data = document([(0, "Label", 0), (1, "Label", 10), (2, "Label", 20)])
        result = harmonize_document(data, position_percent=1)
        self.assertEqual(result["tracks"][0]["end"], 2)
        self.assertTrue(result["tracks"][2]["enabled"])
        data = document([(0, "Label", 0), (1, "Label", 100)])
        self.assertTrue(all(t["enabled"] for t in harmonize_document(data)["tracks"]))

    def test_corner_comparison_uses_average_not_worst_corner_and_is_inclusive(self):
        data = document([(0, "Label", 0), (1, "Label", 0)])
        # One edge moves 4% of the width; the average of all coordinates is 1%.
        data["tracks"][1]["bbox"] = [10, 20, 110, 50]
        data["tracks"][1]["polygon"] = [[10, 20], [110, 20], [110, 50], [10, 50]]
        data["tracks"][1]["observations"][0]["bbox"] = [10, 20, 110, 50]
        self.assertEqual(harmonize_document(data, position_percent=1)["tracks"][0]["end"], 2)
        self.assertNotIn("harmonization", harmonize_document(data, position_percent=0.99)["tracks"][0])

    def test_comparison_preprocessing_removes_symbols_collapses_whitespace_and_trims(self):
        self.assertEqual(normalized(" \tÄpfel,\r\n   Öl!  42% €\t "), "Äpfel Öl 42")
        self.assertEqual(text_difference("  Long!\n\t label... ", "Long label"), 0)
        self.assertEqual(text_difference("e\u0301lan — 7%", "élan 7"), 0)
        self.assertEqual(text_difference("can't", "cant"), 0)
        self.assertGreater(text_difference("...", "!!!"), 100)
        self.assertGreater(text_difference("20.5", "205"), 100)

    def test_preprocessed_matches_preserve_all_original_text_and_raw_evidence(self):
        data = document([(0, "  Long!\n label... ", 0), (1, "Long label", 1)])
        result = harmonize_document(data, text_percent=0)
        self.assertEqual(result["tracks"][0]["end"], 2)
        for before, after in zip(data["tracks"], result["tracks"]):
            for key in ("text", "raw_text", "observations"):
                self.assertEqual(after[key], before[key])

    def test_concurrent_repeated_labels_are_matched_exclusively(self):
        result = harmonize_document(document([(0, "Label", 0), (0, "Label", 100),
                                               (1, "Label", 1), (1, "Label", 101)]))
        roots = [t for t in result["tracks"] if t.get("harmonization")]
        self.assertEqual(len(roots), 2)
        self.assertEqual({tuple(t["harmonization"]["member_ids"]) for t in roots},
                         {("t-0", "t-2"), ("t-1", "t-3")})

    def test_reviewed_decisions_and_incompatible_translations_survive(self):
        for field, value in (("reviewed", True), ("enabled", False), ("manual_created", True)):
            data = document([(0, "Label", 0), (1, "Label", 0)])
            data["tracks"][0][field] = value
            self.assertEqual(harmonize_document(data)["tracks"], data["tracks"])
        data = document([(0, "Label", 0), (1, "Label", 0)])
        data["tracks"][0]["translated_text"] = "One"
        data["tracks"][1]["translated_text"] = "Two"
        self.assertEqual(harmonize_document(data)["tracks"], data["tracks"])

    def test_existing_track_with_jitter_is_stabilized_without_motion_interpolation(self):
        from video_audio_translator.visual_motion import TextMotion
        data = document([(0, "Label", 0)])
        track = data["tracks"][0]
        track["end"] = 2
        track["observations"].append({"timestamp": 1, "raw_text": "Label", "bbox": [12, 20, 92, 50]})
        result = harmonize_document(data)
        self.assertEqual(result["tracks"][0]["bbox"], [11, 20, 91, 50])
        report = result["processing"]["visual_review"]["text_harmonization"]
        self.assertEqual(report["groups"], [])
        self.assertEqual(len(report["stabilizations"]), 1)
        self.assertNotIn("harmonization", result["tracks"][0])
        motion = TextMotion(result)
        self.assertIsNone(motion.position(result["tracks"][0], 0.5))
        self.assertIs(motion.timeline(result["tracks"][0]), result["tracks"][0])

    def test_seventeen_observations_of_one_element_do_not_create_a_group_or_rectangularize_polygon(self):
        data = document([(0, "feste/flüssige", 0)])
        data["source"]["duration"] = 18
        track = data["tracks"][0]
        track["end"] = 17.4
        track["polygon"] = [[11, 20], [90, 22], [90, 50], [10, 48]]
        track["observations"] = [{"timestamp": i, "raw_text": track["text"], "bbox": list(track["bbox"])}
                                 for i in range(17)]
        result = harmonize_document(data)
        report = result["processing"]["visual_review"]["text_harmonization"]
        self.assertEqual(report["groups"], [])
        self.assertEqual(report["stabilizations"], [])
        self.assertEqual(result["tracks"], data["tracks"])

    def test_recalculate_legacy_single_element_group_removes_its_group_role(self):
        from video_audio_translator.visual_harmonization_groups import roles, state
        data = document([(0, "Label", 0)])
        track = data["tracks"][0]
        track["end"] = 2
        track["observations"].append({"timestamp": 1, "raw_text": "Label", "bbox": list(track["bbox"])})
        baseline = copy.deepcopy(data["tracks"])
        original = state(track)
        track["sample_background"] = True
        group = {"group_id": "H1", "root_id": track["id"], "text": track["text"],
                 "member_ids": [track["id"]], "disabled_element_ids": [], "observation_count": 2,
                 "original_states": {track["id"]: original}, "applied_states": {track["id"]: state(track)}}
        track["harmonization"] = copy.deepcopy(group)
        data["processing"]["visual_review"] = {"text_harmonization": {"groups": [group]}}
        self.assertEqual(roles(data, [group]), {})
        result = prepare_harmonization(data, validate_settings({}), {})
        self.assertEqual(result["processing"]["visual_review"]["text_harmonization"]["groups"], [])
        self.assertEqual(result["tracks"], baseline)

    def test_single_element_stabilization_can_be_recalculated(self):
        data = document([(0, "Label", 0)])
        track = data["tracks"][0]
        track["end"] = 2
        track["observations"].append({"timestamp": 1, "raw_text": "Label", "bbox": [12, 20, 92, 50]})
        result = prepare_harmonization(data, validate_settings({}), {})
        repeated = prepare_harmonization(result, validate_settings({}), {})
        self.assertEqual(repeated["tracks"], result["tracks"])
        tightened = prepare_harmonization(result, validate_settings({"position_percent": 0}), {})
        self.assertEqual(tightened["tracks"], data["tracks"])

    def test_automatic_spatial_merges_can_be_harmonized_but_manual_merges_cannot(self):
        data = document([(0, "Long label", 0), (2, "Long label", 1)])
        for track in data["tracks"]:
            track.update(automatic_merge=True, merged_from=["a", "b"],
                         display_spans=[{"start": track["start"], "end": track["end"]}],
                         review_history=[{"action": "merge-elements"}])
        result = harmonize_document(data)
        self.assertEqual(result["tracks"][0]["display_spans"], [{"start": 0, "end": 3}])
        for track in data["tracks"]:
            track.pop("automatic_merge")
        self.assertEqual(harmonize_document(data)["tracks"], data["tracks"])

    def test_family_grouping_uses_stable_geometry_in_missing_and_conflicting_frames(self):
        data = document([(0, "Label", 0), (1, "Garbage", 1), (2, "Label", 2)])
        result = prepare_harmonization(data, validate_settings({}), {})
        frames = family_frames(result, frames_for_transfer(result))
        self.assertEqual([frame["track_ids"] for frame in frames[:3]], [["t-0"]] * 3)
        self.assertEqual([frame["rectangles"] for frame in frames[:3]], [[[11, 20, 91, 50]]] * 3)
        groups = result["processing"]["visual_review"]["similar_frame_groups"]
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]["child_frames"]), 2)

    def test_repeated_processing_is_idempotent(self):
        result = harmonize_document(document([(0, "Label", 0), (2, "Label", 1)]))
        self.assertEqual(harmonize_document(result), result)

    def test_recalculation_with_tighter_threshold_splits_old_automatic_group(self):
        data = document([(0, "Label", 0), (2, "Label", 2), (4, "Label", 4)])
        first = prepare_harmonization(data, validate_settings({}), {})
        self.assertEqual(first["tracks"][0]["end"], 5)
        result = prepare_harmonization(first, validate_settings({"position_percent": 0}), {})
        self.assertEqual(result["processing"]["visual_review"]["text_harmonization"]["groups"], [])
        self.assertEqual(result["tracks"], data["tracks"])
        self.assertEqual(result["processing"]["visual_review"]["text_harmonization"]["recalculated_roots"], ["t-0"])

    def test_recalculation_with_looser_text_threshold_joins_previously_separate_elements(self):
        data = document([(0, "Long label", 0), (2, "Long labeI", 1)])
        first = prepare_harmonization(data, validate_settings({"text_percent": 0}), {})
        self.assertTrue(all(t["enabled"] for t in first["tracks"]))
        result = prepare_harmonization(first, validate_settings({"text_percent": 10}), {})
        self.assertEqual(result["tracks"][0]["end"], 3)
        self.assertFalse(result["tracks"][1]["enabled"])
        self.assertEqual(result["frame_ocr"], data["frame_ocr"])

    def test_recalculation_protects_manual_groups_and_later_review_edits(self):
        from video_audio_translator.visual_harmonization_groups import change_groups, groups
        data = document([(0, "Label", 0), (2, "Label", 2)])
        for kind in ("manual", "reviewed", "moved"):
            first = prepare_harmonization(data, validate_settings({}), {})
            if kind == "manual":
                first = change_groups(first, "define", "t-1", ["t-1"])
            elif kind == "reviewed":
                first["tracks"][0].update(reviewed=True, text="Manually corrected")
            else:
                first["tracks"][0]["bbox"] = [20, 20, 100, 50]
                first["tracks"][0]["polygon"] = [[20, 20], [100, 20], [100, 50], [20, 50]]
            result = prepare_harmonization(first, validate_settings({"position_percent": 0}), {})
            self.assertEqual(result["tracks"], first["tracks"])
            self.assertEqual(groups(result), groups(first))

    def test_validates_thresholds_without_dependencies(self):
        for kwargs in ({"position_percent": -1}, {"text_percent": 101}, {"harmonization_lookahead_seconds": float("nan")},
                       {"unknown": 1}):
            with self.assertRaises(ValueError):
                harmonize_document(document([(0, "Label", 0)]), **kwargs)

    def test_cli_writes_separate_json_and_respects_overwrite(self):
        from video_audio_translator.cli import build_parser, run
        from video_audio_translator.output import OperationCancelled
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.json"
            original = json.dumps(document([(0, "Label", 0), (2, "Label", 1)]))
            source.write_text(original, encoding="utf-8")
            parser = build_parser(use_config_defaults=False)
            args = parser.parse_args(["harmonize-video-text", "--input", str(source)])
            with patch("video_audio_translator.video_translation.ensure_packages") as packages:
                self.assertEqual(run(args, parser), 0)
            packages.assert_not_called()
            output = source.with_name("input.harmonized.json")
            result = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(result["tracks"][0]["end"], 3)
            self.assertEqual(source.read_text(encoding="utf-8"), original)
            args.overwrite = False
            with self.assertRaises((ValueError, OperationCancelled, FileExistsError)):
                run(args, parser)

    def test_gui_commit_preserves_whole_batch_undo_and_rejects_stale_results(self):
        from video_audio_translator.visual_harmonization_ui import commit_proposal
        from video_audio_translator.visual_review import ReviewSession
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.json"
            path.write_text(json.dumps(document([(0, "Label", 0), (2, "Label", 1)])), encoding="utf-8")
            session = ReviewSession(path)
            original = session.document
            updated = prepare_harmonization(original, validate_settings({}), {})
            self.assertEqual(commit_proposal(session, original, updated), 2)
            self.assertEqual(len(session.undo_stack), 1)
            with self.assertRaises(ValueError):
                commit_proposal(session, original, updated)
            session.undo()
            self.assertEqual(session.document["tracks"], original["tracks"])
            self.assertEqual(session.document["processing"], original["processing"])

    def test_gui_can_save_thresholds_when_no_text_matches(self):
        from video_audio_translator.visual_harmonization_ui import commit_proposal
        from video_audio_translator.visual_review import ReviewSession
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.json"
            path.write_text(json.dumps(document([(0, "Label", 0)])), encoding="utf-8")
            session = ReviewSession(path)
            original = session.document
            updated = prepare_harmonization(original, validate_settings({"position_percent": 2}), {})
            self.assertEqual(commit_proposal(session, original, updated), 0)
            self.assertEqual(session.document["processing"]["visual_review"]["text_harmonization"]["settings"]["position_percent"], 2)
            session.undo()
            self.assertEqual(session.document["processing"], original["processing"])

    def test_review_dialog_analyzes_off_thread_then_applies_one_undo_batch(self):
        import threading
        import time
        import tkinter as tk
        from tkinter import ttk
        from types import SimpleNamespace
        from unittest.mock import Mock
        from video_audio_translator.visual_harmonization_ui import open_harmonization
        from video_audio_translator.visual_review import ReviewSession
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.json"
            path.write_text(json.dumps(document([(0, "Label", 0), (2, "Label", 1)])), encoding="utf-8")
            session = ReviewSession(path)
            original = session.document
            window = SimpleNamespace(root=root, session=session, config_path=None,
                save_edits_before_navigation=lambda: True, refresh_list=Mock(), save_status=tk.StringVar(root))
            calls = []
            def prepare(*args):
                calls.append(threading.current_thread().name)
                return prepare_harmonization(*args)
            with patch("video_audio_translator.visual_harmonization.prepare_harmonization", side_effect=prepare):
                open_harmonization(window)
                dialog = next(child for child in root.winfo_children() if isinstance(child, tk.Toplevel))
                def buttons(widget):
                    return [child for child in widget.winfo_children() if isinstance(child, ttk.Button)] + [
                        found for child in widget.winfo_children() for found in buttons(child)]
                controls = {button.cget("text"): button for button in buttons(dialog)}
                controls["Recalculate"].invoke()
                deadline = time.monotonic() + 5
                while window._pending_transfers and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertEqual(window._pending_transfers, 0)
                self.assertEqual(calls, ["visual-harmonization"])
                self.assertIs(session.document, original)
                self.assertEqual(str(controls["Apply proposal"].cget("state")), "normal")
                with patch("tkinter.messagebox.askyesno", return_value=False) as confirmation:
                    controls["Apply proposal"].invoke()
                self.assertIs(session.document, original)
                self.assertEqual(len(session.undo_stack), 0)
                self.assertIn("make no further changes", confirmation.call_args.args[1])
                with patch("tkinter.messagebox.askyesno", return_value=True):
                    controls["Apply proposal"].invoke()
                self.assertEqual(session.document["tracks"][0]["end"], 3)
                self.assertEqual(len(session.undo_stack), 1)
                window.refresh_list.assert_called_once()


if __name__ == "__main__":
    unittest.main()
