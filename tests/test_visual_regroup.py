"""Ranged regrouping keeps outside families and shares CLI/GUI time syntax."""

import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_frame_similarity import group_similar_frames, frame_family_map
from video_audio_translator.visual_regroup_ui import regroup_defaults, parse_regroup_fields, RegroupDialog
from video_audio_translator.visual_review import ReviewSession


class RangedRegroupTests(unittest.TestCase):
    def test_interval_splits_crossing_family_and_preserves_other_families_and_text(self):
        data = family_document()
        original = copy.deepcopy(data)
        for method in ("static", "dynamic"):
            with self.subTest(method=method):
                result = group_similar_frames(data, family_builder=method, range_from=3, range_to=7,
                                              parent_position=2, minimum_frames=60)
                groups = result["processing"]["visual_review"]["similar_frame_groups"]
                self.assertEqual(groups[0], original["processing"]["visual_review"]["similar_frame_groups"][0])
                self.assertEqual(len(groups), 2)
                self.assertEqual(groups[1]["similar_frames"], [name(i) for i in range(4, 8)])
                self.assertEqual(groups[1]["parent_frame"], name(5))
                self.assertEqual(groups[1]["settings"]["range_to"], 7)
                self.assertNotIn(name(3), frame_family_map(result))
                self.assertNotIn(name(8), frame_family_map(result))
                self.assertEqual(result["tracks"], data["tracks"])
        self.assertEqual(data, original)

    def test_outside_children_get_remaining_parent_when_parent_is_regrouped(self):
        result = group_similar_frames(family_document(), range_from=2, range_to=3)
        groups = result["processing"]["visual_review"]["similar_frame_groups"]
        self.assertEqual(groups[1]["parent_frame"], name(4))
        self.assertEqual(groups[1]["child_frames"], [name(5)])
        self.assertEqual(groups[1]["similar_frames"], [name(4), name(5)])

    def test_cli_time_formats_duration_and_oversized_end_are_shared_by_both_commands(self):
        from video_audio_translator.cli import build_parser, run
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "input.json"
            source.write_text(json.dumps(family_document()), encoding="utf-8")
            parser = build_parser(use_config_defaults=False)
            for command in (["translate-video-text", "--regroup"], ["group-similar-frames"]):
                for end in (["--to", "00:01:39.000"], ["--sequence-length", "999,123"]):
                    output = Path(folder) / "out.json"
                    args = parser.parse_args([*command, "--input", str(source), "--output", str(output),
                                              "--from", "00:00:02,001", *end,
                                              "--parent-position", "1", "--overwrite"])
                    self.assertEqual(run(args, parser), 0)
                    groups = json.loads(output.read_text(encoding="utf-8"))["processing"]["visual_review"]["similar_frame_groups"]
                    self.assertEqual(groups[-1]["similar_frames"], [name(i) for i in range(4, 9)])
                    self.assertEqual(groups[-1]["settings"]["range_to"], 8)

    def test_invalid_or_empty_interval_does_not_mutate_document(self):
        data = family_document()
        original = copy.deepcopy(data)
        for values in ({"range_from": 4, "range_to": 4}, {"sequence_length": 0},
                       {"range_from": 8}, {"range_from": 0.1, "range_to": 0.2},
                       {"range_to": 2, "sequence_length": 3}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                group_similar_frames(data, **values)
        self.assertEqual(data, original)

    def test_gui_field_parser_and_saved_defaults(self):
        data = family_document()
        defaults = regroup_defaults(data, {})
        values = {key: "" if value is None else str(value) for key, value in defaults.items()}
        values.update(range_from="00:00:01,123", range_to="2.456", position_percent="2,5")
        parsed = parse_regroup_fields(values)
        self.assertEqual(parsed["range_from"], 1.123)
        self.assertEqual(parsed["range_to"], 2.456)
        self.assertEqual(parsed["position_percent"], 2.5)
        data["processing"]["visual_review"]["regroup_settings"] = parsed
        self.assertEqual(regroup_defaults(data, {}), parsed)


class RegroupDialogTests(unittest.TestCase):
    def setUp(self):
        import gc
        # Reclaim destroyed dialogs on Tk's thread before starting another worker.
        gc.collect()
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.root.destroy)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "visual.json"
        self.path.write_text(json.dumps(family_document()), encoding="utf-8")
        self.session = ReviewSession(self.path)
        self.owner = SimpleNamespace(root=self.root, session=self.session, review_config={},
                                     ensure_save_worker=Mock(), refresh_list=Mock(), status=tk.StringVar())
        self.browser = SimpleNamespace(owner=self.owner, session=self.session, window=self.root,
                                       stop_similar=Mock(), similar_only=tk.BooleanVar(),
                                       _show_family_filter=Mock(), refresh=Mock())

    def test_dialog_method_fields_save_and_undo(self):
        original = copy.deepcopy(self.session.document)
        dialog = RegroupDialog(self.browser)
        dialog.values["family_builder"].set("dynamic")
        dialog.update_method()
        self.assertEqual(str(dict(dialog.inputs)["minimum_frames"].cget("state")), "disabled")
        self.assertEqual(str(dict(dialog.inputs)["parent_position"].cget("state")), "normal")
        dialog.values["range_from"].set("00:00:03,000")
        dialog.values["range_to"].set("00:00:07.000")
        dialog.values["parent_position"].set("1")
        with patch("tkinter.messagebox.showerror") as error:
            dialog.apply()
            deadline = time.monotonic() + 5
            while dialog.busy and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
            self.assertFalse(dialog.busy)
            error.assert_not_called()
        review = self.session.document["processing"]["visual_review"]
        self.assertEqual(review["similar_frame_groups"][-1]["parent_frame"], name(4))
        self.assertEqual(review["regroup_settings"]["range_from"], 3)
        self.assertEqual(len(self.session.undo_stack), 1)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), self.session.document)
        self.session.undo()
        self.assertEqual(self.session.document, original)

    def test_edits_arriving_during_regroup_are_preserved_and_trigger_recalculation(self):
        import threading
        started, proceed = threading.Event(), threading.Event()
        calls = []

        def prepare(document, **parameters):
            calls.append(document)
            if len(calls) == 1:
                started.set()
                proceed.wait(3)
            return group_similar_frames(document, **parameters)

        dialog = RegroupDialog(self.browser)
        with patch("video_audio_translator.visual_regroup_ui.group_similar_frames", side_effect=prepare), \
             patch("tkinter.messagebox.showerror") as error:
            dialog.apply()
            self.assertTrue(started.wait(2))
            self.session.document = copy.deepcopy(self.session.document)
            self.session.document["tracks"][0]["text"] = "Concurrent translation or edit"
            proceed.set()
            deadline = time.monotonic() + 5
            while dialog.busy and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
            self.assertFalse(dialog.busy)
            error.assert_not_called()
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.session.document["tracks"][0]["text"], "Concurrent translation or edit")


if __name__ == "__main__":
    unittest.main()
