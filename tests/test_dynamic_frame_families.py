"""Chained frame families, propagation and comparison text selection."""

import copy
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_frame_similarity import group_similar_frames
from video_audio_translator.visual_review import ReviewSession
from video_audio_translator.visual_transfer import (
    SIMILARITY_DEFAULTS, combined_similar_frames, frame_regions, frames_for_transfer,
    frame_similarity_settings, validate_similarity_settings,
)


def drifting_document():
    data = family_document()
    data["processing"]["visual_review"] = {}
    for index, track in enumerate(data["tracks"]):
        box = [10 + index * 10, 20, 90 + index * 10, 50]
        track["bbox"] = box
        track["polygon"] = [[box[0], 20], [box[2], 20], [box[2], 50], [box[0], 50]]
        track["observations"][0]["bbox"] = copy.deepcopy(box)
        track["text"] = f"Child {index}"
    return data


class DynamicFamiliesTests(unittest.TestCase):
    def test_translate_video_text_regroup_bypasses_inference_and_preserves_content(self):
        from video_audio_translator.cli import build_parser, run
        session = self.session(drifting_document())
        parser = build_parser(use_config_defaults=False)
        for builder in ("static", "dynamic"):
            with self.subTest(builder=builder):
                output = session.path.with_name(f"{builder}.json")
                args = parser.parse_args([
                    "translate-video-text", "--regroup", "--input", str(session.path),
                    "--output", str(output), "--family-builder", builder,
                    "--lookahead-seconds", "2", "--minimum-frames", "60",
                    "--position-threshold", "1.1", "--count-threshold", "0",
                    "--parent-position", "1"])
                with patch("video_audio_translator.video_translation.ensure_packages") as packages, \
                     patch("video_audio_translator.video_translation.model_config") as model:
                    self.assertEqual(run(args, parser), 0)
                packages.assert_not_called()
                model.assert_not_called()
                result = json.loads(output.read_text(encoding="utf-8"))
                groups = result["processing"]["visual_review"].pop("similar_frame_groups")
                self.assertEqual(result, session.document)
                self.assertEqual(groups[0]["settings"]["family_builder"], builder)
                expected = [name(1), name(2)] if builder == "static" else [name(1), name(2), name(3)]
                self.assertEqual(groups[0]["similar_frames"], expected)
        self.assertEqual(json.loads(session.path.read_text(encoding="utf-8")), session.document)

    def test_translate_video_text_regroup_in_place_obeys_overwrite(self):
        from video_audio_translator.cli import build_parser, run
        session = self.session(drifting_document())
        original = session.path.read_bytes()
        parser = build_parser(use_config_defaults=False)
        base = ["translate-video-text", "--regroup", "--input", str(session.path)]
        for flags in ([], ["--overwrite", "false"]):
            with self.subTest(flags=flags), patch("sys.stdin.isatty", return_value=False):
                with self.assertRaises((ValueError, FileExistsError)):
                    run(parser.parse_args(base + flags), parser)
            self.assertEqual(session.path.read_bytes(), original)
        self.assertEqual(run(parser.parse_args(base + ["--overwrite"]), parser), 0)
        self.assertIn("similar_frame_groups", json.loads(session.path.read_text(encoding="utf-8"))["processing"]["visual_review"])

    def test_regroup_invalid_parameters_do_not_change_input(self):
        from video_audio_translator.cli import build_parser, run
        session = self.session(drifting_document())
        original = session.path.read_bytes()
        parser = build_parser(use_config_defaults=False)
        for flag, value in (("--lookahead-seconds", "0"), ("--minimum-frames", "0"),
                            ("--parent-position", "0"), ("--position-threshold", "nan"),
                            ("--count-threshold", "101")):
            with self.subTest(flag=flag):
                args = parser.parse_args(["translate-video-text", "--regroup", "--input", str(session.path),
                                          "--overwrite", flag, value])
                with self.assertRaises(ValueError):
                    run(args, parser)
                self.assertEqual(session.path.read_bytes(), original)

    def test_cli_and_config_select_builder_and_shared_interval(self):
        from video_audio_translator.cli import build_parser
        from video_audio_translator.visual_text import settings_from_config
        parser = build_parser(use_config_defaults=False)
        for command in ("group-similar-frames", "translate-video-text"):
            args = parser.parse_args([command, "--input", "input.json", "--family-builder", "dynamic",
                                      "--lookahead-seconds", "12.5"])
            self.assertEqual(args.family_builder, "dynamic")
            self.assertEqual(args.lookahead_seconds, 12.5)
        self.assertEqual(settings_from_config({})["family_builder"], "dynamic")
        from video_audio_translator.backend_registry import read_config
        self.assertEqual(settings_from_config(read_config())["family_builder"], "dynamic")
        self.assertEqual(SIMILARITY_DEFAULTS["family_builder"], "dynamic")
        with self.assertRaises(ValueError):
            settings_from_config({"video-translation": {"family_builder": "unknown"}})
        for options in ({"family_builder": "unknown"}, {"text_source": "unknown"},
                        {"lookahead_seconds": 0}, {"lookahead_seconds": float("inf")}):
            with self.assertRaises(ValueError):
                validate_similarity_settings(dict(SIMILARITY_DEFAULTS, **options))

    def group(self, data, **options):
        result = group_similar_frames(data, position_percent=1.1, minimum_frames=60,
                                      parent_position=1, **options)
        return result["processing"]["visual_review"]["similar_frame_groups"]

    def session(self, data):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name) / "visual.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return ReviewSession(path)

    def test_dynamic_follows_drift_static_keeps_original_reference(self):
        data = drifting_document()
        before = copy.deepcopy(data)
        static = self.group(data, family_builder="static")
        dynamic = self.group(data, family_builder="dynamic")
        self.assertEqual(static[0]["similar_frames"], [name(1), name(2)])
        self.assertEqual(dynamic[0]["similar_frames"], [name(i) for i in range(1, 9)])
        self.assertEqual(dynamic[0]["settings"]["family_builder"], "dynamic")
        self.assertEqual(data, before)

    def test_regroup_command_publishes_dynamic_groups_with_shared_interval(self):
        from video_audio_translator.cli import build_parser
        from video_audio_translator.video_translation import run_group_similar_frames
        session = self.session(drifting_document())
        args = build_parser(use_config_defaults=False).parse_args([
            "group-similar-frames", "--input", str(session.path), "--family-builder", "dynamic",
            "--lookahead-seconds", "2", "--position-threshold", "1.1", "--parent-position", "1", "--overwrite"])
        self.assertEqual(run_group_similar_frames(args), 0)
        result = json.loads(session.path.read_text(encoding="utf-8"))
        group = result["processing"]["visual_review"]["similar_frame_groups"][0]
        self.assertEqual(group["similar_frames"], [name(1), name(2), name(3)])
        self.assertEqual(group["settings"]["family_builder"], "dynamic")
        self.assertEqual(result["tracks"], session.document["tracks"])

    def test_dynamic_stops_on_mismatch_and_hard_interval_even_with_minimum_samples(self):
        data = drifting_document()
        groups = self.group(data, family_builder="dynamic", lookahead_seconds=2)
        self.assertEqual(groups[0]["similar_frames"], [name(1), name(2), name(3)])
        # Static's existing minimum-sample extension remains supported.
        static = self.group(data, family_builder="static", lookahead_seconds=0.5)
        self.assertEqual(static[0]["similar_frames"], [name(1), name(2)])
        data["tracks"][2]["observations"][0]["bbox"] = [300, 20, 380, 50]
        groups = self.group(data, family_builder="dynamic")
        self.assertEqual(groups[0]["similar_frames"], [name(1), name(2)])
        self.assertNotIn(name(4), groups[0]["child_frames"])

    def test_chained_parent_edits_follow_child_geometry_and_undo(self):
        data = drifting_document()
        review = data["processing"]["visual_review"]
        review["similar_frame_groups"] = [{"parent_frame": name(2),
                                            "child_frames": [name(1), name(3), name(4)]}]
        review["frame_similarity"] = dict(SIMILARITY_DEFAULTS, family_builder="dynamic")
        session = self.session(data)
        session.decide_editors("text-2", "accepted", "Corrected parent", "", "de")
        for identifier in ("text-1", "text-3", "text-4"):
            self.assertEqual(session.track(identifier)["text"], "Corrected parent")
        # A second edit must still use sampled positions after layout propagation.
        session.decide_editors("text-2", "accepted", "Again", "", "de")
        self.assertEqual(session.track("text-4")["text"], "Again")
        session.undo()
        session.undo()
        self.assertEqual(session.document, data)

    def test_hard_copy_shares_source_across_all_chosen_frames(self):
        data = drifting_document()
        data["processing"]["visual_review"]["frame_similarity"] = dict(
            SIMILARITY_DEFAULTS, family_builder="dynamic", lookahead_seconds=2)
        session = self.session(data)
        frames = frames_for_transfer(data)
        sources = frame_regions(data, frames[0])
        matching = dict(exact_text=False, position=True, operator="And", position_percent=3)
        session.transfer_frames(sources, frames[1:], "replace_layout", matching=matching)
        self.assertEqual([frame["track_ids"] for frame in frames_for_transfer(session.document)],
                         [["text-1"]] * 8)
        self.assertTrue(all(session.track(f"text-{index}")["copy_backup"] for index in range(2, 9)))
        session.undo()
        self.assertEqual(session.document, data)

    def test_parent_save_uses_saved_family_method_and_chains_both_directions(self):
        data = drifting_document()
        review = data["processing"]["visual_review"]
        review["child_track_matching"] = dict(exact_text=False, position=True, operator="And", position_percent=1.1)
        review["similar_frame_groups"] = [{"parent_frame": name(4),
            "child_frames": [name(i) for i in range(1, 9) if i != 4],
            "settings": {"family_builder": "dynamic", "lookahead_seconds": 60}}]
        # Similar-frame search can have different settings from this family.
        review["frame_similarity"] = dict(SIMILARITY_DEFAULTS, family_builder="static", lookahead_seconds=0.1)
        parent = data["tracks"][3]
        parent["bbox"] = [210, 20, 290, 50]
        parent["polygon"] = [[210, 20], [290, 20], [290, 50], [210, 50]]
        session = self.session(data)
        for text in ("Corrected parent", "Second correction"):
            session.decide_editors("text-4", "accepted", text, "", "de")
            for index in range(1, 9):
                self.assertEqual(session.track(f"text-{index}")["text"], text)
                self.assertEqual(session.track(f"text-{index}")["bbox"], parent["bbox"])
                self.assertEqual(session.track(f"text-{index}")["observations"],
                                 data["tracks"][index - 1]["observations"])
        session.undo()
        session.undo()
        self.assertEqual(session.document, data)

    def test_dynamic_parent_save_stops_each_direction_independently(self):
        for broken in (3, 5):
            with self.subTest(broken=broken):
                data = drifting_document()
                review = data["processing"]["visual_review"]
                review["similar_frame_groups"] = [{"parent_frame": name(4),
                    "child_frames": [name(i) for i in range(1, 9) if i != 4],
                    "settings": {"family_builder": "dynamic", "lookahead_seconds": 60}}]
                data["tracks"][broken - 1]["observations"][0]["bbox"] = [300, 20, 380, 50]
                session = self.session(data)
                session.decide_editors("text-4", "accepted", "Corrected parent", "", "de")
                for index in range(1, 9):
                    expected = f"Child {index - 1}" if (index <= 3 if broken == 3 else index >= 5) else "Corrected parent"
                    self.assertEqual(session.track(f"text-{index}")["text"], expected)

    def test_static_family_keeps_parent_reference_even_when_search_is_dynamic(self):
        data = drifting_document()
        data["processing"]["visual_review"]["child_track_matching"] = dict(
            exact_text=False, position=True, operator="And", position_percent=1.1)
        data["processing"]["visual_review"]["similar_frame_groups"] = [{"parent_frame": name(4),
            "child_frames": [name(i) for i in range(1, 9) if i != 4],
            "settings": {"family_builder": "static", "lookahead_seconds": 60}}]
        session = self.session(data)
        session.decide_editors("text-4", "accepted", "Corrected parent", "", "de")
        self.assertEqual(session.track("text-3")["text"], "Corrected parent")
        self.assertEqual(session.track("text-5")["text"], "Corrected parent")
        self.assertEqual(session.track("text-1")["text"], "Child 0")
        self.assertEqual(session.track("text-8")["text"], "Child 7")

    def test_image_less_parent_is_found_from_sample_timestamp(self):
        data = drifting_document()
        data["processing"]["visual_review"]["similar_frame_groups"] = [{"parent_frame": name(4),
            "child_frames": [name(i) for i in range(1, 9) if i != 4],
            "settings": {"family_builder": "dynamic", "lookahead_seconds": 60}}]
        data["frame_ocr"] = {"frames": [{"id": f"sample-{i:06d}", "timestamp": i - 1,
                                         "image": None} for i in range(1, 9)]}
        parent = data["tracks"][3]
        parent["review_image"] = name(3)
        parent["review_frame"]["image"] = name(3)
        parent["observations"][0]["sample_image"] = None
        session = self.session(data)
        session.decide_editors("text-4", "accepted", "Corrected parent", "", "de")
        for index in range(1, 9):
            self.assertEqual(session.track(f"text-{index}")["text"], "Corrected parent")

    def test_matched_copy_reaches_drifting_child_that_static_cannot_match(self):
        data = drifting_document()
        data["processing"]["visual_review"]["frame_similarity"] = dict(SIMILARITY_DEFAULTS, family_builder="static")
        matching = dict(exact_text=False, position=True, operator="And", position_percent=1.5)
        frames = frames_for_transfer(data)
        sources = frame_regions(data, frames[0])
        static, _ = ReviewSession.prepare_frame_transfer(data, sources, frames[1:3], "matched_keep", matching=matching)
        self.assertEqual(static["tracks"][2]["text"], "Child 2")
        data["processing"]["visual_review"]["frame_similarity"] = dict(SIMILARITY_DEFAULTS, family_builder="dynamic")
        dynamic, _ = ReviewSession.prepare_frame_transfer(data, sources, frames[1:3], "matched_keep", matching=matching)
        self.assertEqual(dynamic["tracks"][2]["text"], "Child 0")

    def test_unmatched_child_stops_edited_region_propagation(self):
        data = drifting_document()
        review = data["processing"]["visual_review"]
        review["similar_frame_groups"] = [{"parent_frame": name(1),
                                            "child_frames": [name(2), name(3), name(4)]}]
        review["frame_similarity"] = dict(SIMILARITY_DEFAULTS, family_builder="dynamic")
        data["tracks"][2]["observations"][0]["bbox"] = [300, 20, 380, 50]
        session = self.session(data)
        session.decide_editors("text-1", "accepted", "Corrected parent", "", "de")
        self.assertEqual(session.track("text-2")["text"], "Corrected parent")
        for index in (3, 4):
            self.assertEqual(session.track(f"text-{index}")["text"], f"Child {index-1}")

    def test_copy_uses_selected_sample_when_a_track_spans_multiple_frames(self):
        data = drifting_document()
        data["tracks"] = [data["tracks"][0], data["tracks"][2]]
        parent = data["tracks"][0]
        parent["end"] = 2
        parent["observations"].append(dict(parent["observations"][0], timestamp=1, sample_image=name(2)))
        data["processing"]["visual_review"]["frame_similarity"] = dict(
            SIMILARITY_DEFAULTS, family_builder="dynamic", lookahead_seconds=1)
        frames = frames_for_transfer(data)
        sources = frame_regions(data, frames[1])
        matching = dict(exact_text=True, position=False, operator="And", position_percent=3)
        result, _ = ReviewSession.prepare_frame_transfer(data, sources, frames[2:], "matched_keep", matching=matching)
        self.assertEqual(result["tracks"][1]["text"], "Child 0")

    def test_original_and_corrected_levenshtein_choices(self):
        data = drifting_document()
        data["tracks"][1]["observations"][0]["raw_text"] = "Unrelated OCR"
        data["tracks"][0]["text"] = data["tracks"][1]["text"] = "Same correction"
        frames = frames_for_transfer(data)[:2]
        settings = dict(SIMILARITY_DEFAULTS, rectangles=False, text=True, text_percent=0)
        self.assertEqual(combined_similar_frames(frames[0], frames[1:], settings), [])
        result = combined_similar_frames(frames[0], frames[1:], dict(settings, text_source="corrected"))
        self.assertEqual([frame["name"] for frame in result], [name(2)])
        legacy = {key: value for key, value in SIMILARITY_DEFAULTS.items()
                  if key not in ("family_builder", "text_source", "lookahead_seconds")}
        data["processing"]["visual_review"]["frame_similarity"] = legacy
        self.assertEqual(frame_similarity_settings(data), SIMILARITY_DEFAULTS)

    def test_dynamic_similarity_uses_consecutive_references_and_stops(self):
        frames = frames_for_transfer(drifting_document())
        settings = dict(SIMILARITY_DEFAULTS, family_builder="dynamic", position_percent=1.1,
                        lookahead_seconds=3)
        result = combined_similar_frames(frames[0], frames, settings)
        self.assertEqual([frame["name"] for frame in result], [name(2), name(3), name(4)])
        frames[2]["rectangles"] = [[300, 20, 380, 50]]
        result = combined_similar_frames(frames[0], frames, settings)
        self.assertEqual([frame["name"] for frame in result], [name(2)])


if __name__ == "__main__":
    unittest.main()
