"""Pivot language selection, reverse mapping, and inference-free CLI/GUI routing."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.cli import build_parser, run
from video_audio_translator.gui_commands import actions, command_arguments, parsers, path_role
from video_audio_translator.video_translation import validate_visual, translation_plans, translate_tracks
from video_audio_translator.checkpoints import file_identity
from video_audio_translator.visual_pivot import select_translation_source, mirror_documents, confirm_region_replacement


def english_document():
    document = fixture()
    document.update(stage="translated", target_language="en")
    document["processing"]["visual_review"] = {"similar_frame_groups": [
        {"parent_frame": "sample-000001.jpg", "child_frames": ["sample-000002.jpg"]}]}
    for track in document["tracks"]:
        track["translated_text"] = "English " + track["id"]
    return document


class PivotTests(unittest.TestCase):
    def test_region_safety_prompt_counts_union_including_hidden_and_excluded(self):
        from video_audio_translator.output import OperationCancelled
        source = {"tracks": [{"manual_created": True, "merged_from": ["a", "b"]}]}
        destination = {"tracks": [
            {"manual_created": True, "enabled": False},
            {"merged_from": ["a", "b"], "merge_hidden": True}]}
        for answer in ("", "n", "no"):
            with self.subTest(answer=answer), patch("video_audio_translator.dependencies.interactive", return_value=True), \
                    patch("builtins.input", return_value=answer), patch("sys.stderr") as stderr:
                with self.assertRaises(OperationCancelled):
                    confirm_region_replacement(source, destination)
                message = "".join(call.args[0] for call in stderr.write.call_args_list)
                self.assertIn("input/source file contains 1", message)
                self.assertIn("output/destination file contains 2", message)
        with patch("video_audio_translator.dependencies.interactive", return_value=True), \
                patch("builtins.input", side_effect=EOFError), patch("sys.stderr"):
            with self.assertRaises(OperationCancelled):
                confirm_region_replacement(source, destination)
        with patch("video_audio_translator.dependencies.interactive", return_value=True), \
                patch("builtins.input", return_value="yes") as response, patch("sys.stderr"):
            confirm_region_replacement(source, destination)
            response.assert_called_once()
        with patch("video_audio_translator.dependencies.interactive", return_value=False), \
                patch("builtins.input", side_effect=AssertionError("No stdin in scripts")):
            with self.assertRaisesRegex(ValueError, "interactive terminal"):
                confirm_region_replacement(source, destination)
            confirm_region_replacement(source, source)
            confirm_region_replacement(destination, source)

    def test_region_safety_decline_preserves_destination_even_with_overwrite_true(self):
        from video_audio_translator.output import OperationCancelled
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder)/"source.json", Path(folder)/"destination.json"
            incoming, destination = english_document(), fixture()
            destination["tracks"][0]["manual_created"] = True
            source.write_text(json.dumps(incoming), encoding="utf-8")
            output.write_text(json.dumps(destination), encoding="utf-8")
            before = output.read_bytes()
            parser = build_parser()
            args = parser.parse_args(["translate-visual-text", "--mirror-back", "--mirror-attributes",
                "--mirror-added-deleted-regions", "--input", str(source), "--output", str(output), "--overwrite"])
            with patch("video_audio_translator.dependencies.interactive", return_value=True), \
                    patch("builtins.input", return_value="n"), patch("sys.stderr"):
                with self.assertRaises(OperationCancelled):
                    run(args, parser)
            self.assertEqual(output.read_bytes(), before)

    def test_mixed_ocr_target_pivot_uses_native_text_and_current_translations(self):
        data = english_document()
        data["secondary_source_language"] = "en"
        native = data["tracks"][2]
        native.update(language="en", text="Native English", translated_text="Old English",
                      translation_outdated=True, _translation_request="old-request")
        del data["tracks"][1]["translated_text"]
        before = copy.deepcopy(data)
        pivot = select_translation_source(data, "en")
        self.assertEqual(pivot["tracks"][0]["text"], "English s1")
        self.assertEqual(pivot["tracks"][2]["text"], "Native English")
        self.assertNotIn("translation_outdated", pivot["tracks"][2])
        self.assertNotIn("_translation_request", pivot["tracks"][2])
        self.assertEqual(pivot["secondary_source_language"], "de")
        self.assertEqual(pivot["tracks"][1]["language"], "de")
        self.assertEqual(data, before)
        args = build_parser().parse_args(["translate-video-text", "--input", "movie.mp4",
                                         "--source-language", "en", "--target-language", "ru"])
        args.secondary_source_language = "de"
        with patch("video_audio_translator.video_translation.model_config", return_value={"directory": "models/test"}):
            self.assertEqual(set(translation_plans(args, pivot)), {"en"})
        data["tracks"][0]["translation_outdated"] = True
        with patch("sys.stderr") as warning:
            select_translation_source(data, "en")
        self.assertTrue(warning.write.called)

    def test_video_command_reuses_target_language_json_and_publishes_pivot(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            media, english, russian = root/"movie.mp4", root/"movie.visual.en.json", root/"movie.visual.ru.json"
            media.write_bytes(b"media identity; no decoding required")
            document = english_document()
            document["secondary_source_language"] = "en"
            document["tracks"][0]["translation_outdated"] = True
            del document["tracks"][2]["translated_text"]
            document["tracks"][3].update(language="en", text="Native English")
            document["source"].update(file_identity(media))
            english.write_text(json.dumps(document), encoding="utf-8")
            parser = build_parser()
            args = parser.parse_args(["translate-video-text", "--input", str(media), "--source-language", "en",
                                      "--target-language", "ru", "--skip", "ocr", "--stop-after", "translate",
                                      "--ocr-output", str(english), "--translation-output", str(russian)])
            def translated(args, source, *unused):
                self.assertEqual(source["tracks"][0]["text"], "English s1")
                result = copy.deepcopy(source)
                for track in result["tracks"]:
                    if track["enabled"] and not track.get("pivot_source_missing"):
                        track["translated_text"] = "Русский"
                return result
            with patch("video_audio_translator.video_translation._translate_track_group", side_effect=translated), \
                 patch("video_audio_translator.visual_dictionary.DictionaryReview") as dictionary, \
                 patch("video_audio_translator.video_translation.ensure_packages") as packages:
                dictionary.return_value.settings = {"enabled": False}
                self.assertEqual(run(args, parser), 0)
                packages.assert_not_called()
            result = validate_visual(json.loads(russian.read_text(encoding="utf-8")))
            self.assertEqual((result["source_language"], result["target_language"]), ("en", "ru"))
            self.assertEqual(result["tracks"][0]["translated_text"], "Русский")
            self.assertTrue(result["tracks"][2]["enabled"])
            self.assertNotIn("translated_text", result["tracks"][2])
            self.assertEqual(json.loads(english.read_text(encoding="utf-8")), document)

    def test_pivot_translates_english_and_preserves_ocr(self):
        original = english_document()
        before = copy.deepcopy(original)
        source = select_translation_source(original, "en")
        args = build_parser().parse_args(["translate-video-text", "--input", "video.mp4",
                                         "--source-language", "en", "--target-language", "ru"])
        def fake_translate(args, document, *unused):
            result = copy.deepcopy(document)
            for track in result["tracks"]:
                if track["enabled"]:
                    self.assertTrue(track["text"].startswith("English"))
                    track["translated_text"] = "Русский"
            return result
        with patch("video_audio_translator.video_translation._translate_track_group", side_effect=fake_translate):
            result = translate_tracks(args, source, Path("out.json"), {}, Path("model"))
        validate_visual(result)
        self.assertEqual(result["source_language"], "en")
        self.assertEqual(result["target_language"], "ru")
        self.assertEqual(result["ocr_source_language"], "de")
        for old, new in zip(original["tracks"], result["tracks"]):
            self.assertEqual(new["text"], old["translated_text"])
            for key in ("raw_text", "observations", "confidence", "review_image"):
                self.assertEqual(new[key], old[key])
        self.assertEqual(original, before)

    def test_missing_or_stale_enabled_translation_warns_without_blocking_pivot(self):
        for key, value in (("translated_text", None), ("translation_outdated", True), ("_translation_request", "pending")):
            data = english_document()
            data["tracks"][0][key] = value
            before = copy.deepcopy(data)
            with patch("sys.stderr") as warning:
                pivot = select_translation_source(data, "en")
            self.assertTrue(warning.write.called)
            self.assertEqual(data, before)
            track = pivot["tracks"][0]
            self.assertTrue(track["enabled"])
            if key == "translated_text":
                self.assertTrue(track["pivot_source_missing"])
                self.assertEqual(track["language"], "de")
                self.assertEqual(pivot["processing"]["visual_pivot"]["missing_translation_tracks"], [track["id"]])
            else:
                self.assertEqual(track["text"], "English s1")
                self.assertNotIn("_translation_request", track)
                self.assertNotIn("translation_outdated", track)
            validate_visual(pivot)
        with self.assertRaisesRegex(ValueError, "metadata"):
            select_translation_source(english_document(), "fr")

    def test_rejected_untranslated_regions_keep_language_and_need_no_pair_model(self):
        data = english_document()
        del data["tracks"][1]["translated_text"]
        pivot = select_translation_source(data, "en")
        self.assertEqual(pivot["tracks"][1]["language"], "de")
        self.assertEqual(pivot["secondary_source_language"], "de")
        args = build_parser().parse_args(["translate-video-text", "--input", "movie.mp4",
                                         "--source-language", "en", "--target-language", "ru"])
        args.secondary_source_language = "de"
        with patch("video_audio_translator.video_translation.model_config", return_value={"directory": "models/test"}) as model:
            self.assertEqual(set(translation_plans(args, pivot)), {"en"})
            self.assertEqual(model.call_count, 1)
        pivot["target_language"] = "ru"
        mirrored = mirror_documents(pivot, data)
        self.assertEqual(mirrored["tracks"][0]["translated_text"], "English s1")
        self.assertNotIn("translated_text", mirrored["tracks"][1])

    def test_mirror_maps_shared_language_and_all_technical_fields(self):
        destination = english_document()
        before = copy.deepcopy(destination)
        source = select_translation_source(destination, "en")
        source["target_language"] = "ru"
        for track in source["tracks"]:
            track["translated_text"] = "Русский"
        track = source["tracks"][0]
        track.update(text="Corrected English", enabled=False, done=True, sample_background=True,
                     rotation=90, custom_technical_attribute={"value": 1})
        source["processing"]["visual_review"]["similar_frame_groups"] = []
        result = mirror_documents(source, destination, mirror_attributes=True)
        self.assertEqual(result["tracks"][0]["translated_text"], "Corrected English")
        for old, new in zip(destination["tracks"], result["tracks"]):
            for key in ("text", "language", "raw_text", "observations", "confidence"):
                self.assertEqual(new[key], old[key])
        self.assertFalse(result["tracks"][0]["enabled"])
        self.assertEqual(result["tracks"][0]["custom_technical_attribute"], {"value": 1})
        self.assertEqual(result["processing"]["visual_review"]["similar_frame_groups"], [])
        self.assertIn("frame_text_lengths", result)
        self.assertEqual(destination, before)

    def test_default_mirrors_text_only_preserving_flags_layout_families_and_regions(self):
        en = english_document()
        ru = select_translation_source(en, "en")
        ru["target_language"] = "ru"
        ru["tracks"][0].update(text="New English", enabled=False, reviewed=False, rotation=90,
                                review_reasons=["changed"], custom_technical_attribute=True)
        ru["processing"]["visual_review"]["similar_frame_groups"] = []
        ru["tracks"].reverse()
        result = mirror_documents(ru, en)
        self.assertEqual([t["id"] for t in result["tracks"]], [t["id"] for t in en["tracks"]])
        self.assertEqual(result["processing"]["visual_review"], en["processing"]["visual_review"])
        first = result["tracks"][0]
        self.assertEqual(first["translated_text"], "New English")
        for key in ("enabled", "reviewed", "review_reasons", "polygon", "bbox", "review_status"):
            self.assertEqual(first[key], en["tracks"][0][key])
        self.assertNotIn("rotation", first)
        self.assertNotIn("custom_technical_attribute", first)
        for key, value in en["tracks"][-1].items():
            self.assertEqual(result["tracks"][-1][key], value)

    def test_mirror_rejects_unrelated_or_ambiguous_files(self):
        destination = english_document()
        source = select_translation_source(destination, "en")
        source["target_language"] = "ru"
        for mutation, message in ((lambda d: d["source"].update(path="elsewhere.mp4"), "same media"),
                                  (lambda d: d.update(target_language="de"), "exactly one")):
            changed = copy.deepcopy(source)
            mutation(changed)
            with self.assertRaisesRegex(ValueError, message):
                mirror_documents(changed, destination)

    def test_mirror_tolerates_timing_roundoff_but_rejects_real_range_or_media_changes(self):
        destination = fixture()
        source = english_document()
        source["source"]["duration"] = 3.0000000000000004
        result = mirror_documents(source, destination)
        self.assertEqual(result["source"], destination["source"])
        for field, value in (("duration", 3.01), ("time_origin", 0.01),
                             ("width", 501), ("path", "other.mp4")):
            changed = copy.deepcopy(source)
            changed["source"][field] = value
            with self.assertRaisesRegex(ValueError, "same media and time range"):
                mirror_documents(changed, destination)

    def test_mirror_new_original_language_regions_without_raw_ocr(self):
        destination = fixture()
        source = english_document()
        new = copy.deepcopy(source["tracks"][0])
        new.update(id="new-german", text="Korrigierter deutscher Text")
        new.pop("raw_text")
        source["tracks"].append(new)
        with self.assertRaisesRegex(ValueError, "region IDs differ"):
            mirror_documents(source, destination)
        result = mirror_documents(source, destination, mirror_attributes=True,
                                  mirror_added_deleted_regions=True)
        self.assertEqual(result["tracks"][-1]["text"], new["text"])
        self.assertNotIn("translated_text", result["tracks"][-1])
        source["secondary_source_language"] = "fr"
        source["tracks"][-1]["language"] = "fr"
        with self.assertRaisesRegex(ValueError, "lacks original-language OCR evidence"):
            mirror_documents(source, destination, mirror_attributes=True,
                             mirror_added_deleted_regions=True)

    def test_mirror_mixed_source_back_to_original_ocr(self):
        destination = fixture()
        destination["secondary_source_language"] = "en"
        destination["tracks"][0].update(language="en", text="Native English")
        source = copy.deepcopy(destination)
        source.update(stage="translated", target_language="en")
        source["tracks"][0]["text"] = "Corrected native English"
        source["tracks"][1]["text"] = "Korrigiertes Deutsch"
        for track in source["tracks"]:
            track["translated_text"] = "Translation"
        new = copy.deepcopy(source["tracks"][0])
        new["id"] = "new-native"
        new.pop("raw_text")
        source["tracks"].append(new)
        result = mirror_documents(source, destination, mirror_attributes=True,
                                  mirror_added_deleted_regions=True)
        self.assertEqual(result["tracks"][0]["text"], "Corrected native English")
        self.assertEqual(result["tracks"][1]["text"], "Korrigiertes Deutsch")
        self.assertEqual(result["tracks"][-1]["language"], "en")
        self.assertTrue(all("translated_text" not in track for track in result["tracks"]))

    def test_full_mirror_preserves_hidden_excluded_manual_and_merged_elements(self):
        destination = fixture()
        source = english_document()
        source["tracks"][0].update(enabled=False, merge_hidden=True, merged_into="me-000001",
                                   copy_backup=True, hidden_spans=[{"start": 0, "end": 0.5}])
        for identifier, attributes in (
                ("manual-new", {"manual_created": True, "manual_scope": "frame"}),
                ("me-000001", {"merged_from": ["s1", "s2"], "merge_hidden": False})):
            track = copy.deepcopy(source["tracks"][1])
            track.update(id=identifier, **attributes)
            source["tracks"].append(track)
        result = mirror_documents(source, destination, mirror_attributes=True,
                                  mirror_added_deleted_regions=True)
        self.assertEqual([t["id"] for t in result["tracks"]], [t["id"] for t in source["tracks"]])
        for incoming, mirrored in zip(source["tracks"], result["tracks"]):
            for key in ("enabled", "merge_hidden", "merged_into", "merged_from", "copy_backup",
                        "hidden_spans", "manual_created", "manual_scope", "bbox", "polygon",
                        "start", "end", "text", "reviewed", "review_status", "review_reasons"):
                self.assertEqual(mirrored.get(key), incoming.get(key), (incoming["id"], key))
        self.assertEqual(result["processing"]["visual_review"], source["processing"]["visual_review"])

    def test_added_and_deleted_regions_follow_the_reviewed_layout(self):
        en = english_document()
        ru = select_translation_source(en, "en")
        ru["target_language"] = "ru"
        ru["tracks"].pop()
        new = copy.deepcopy(ru["tracks"][0])
        new.update(id="new-region", text="New English", raw_text="Original German", translated_text="Русский")
        ru["tracks"].append(new)
        for attributes in (False, True):
            with self.assertRaisesRegex(ValueError, "region IDs differ.*1 added, 1 deleted"):
                mirror_documents(ru, en, mirror_attributes=attributes)
        result = mirror_documents(ru, en, mirror_attributes=True, mirror_added_deleted_regions=True)
        self.assertEqual([t["id"] for t in result["tracks"]], [t["id"] for t in ru["tracks"]])
        self.assertEqual(result["tracks"][-1]["text"], "Original German")
        self.assertEqual(result["tracks"][-1]["translated_text"], "New English")

    def test_mirror_cli_alias_and_gui_and_overwrite_without_inference(self):
        parser = build_parser()
        gui_parser = parsers()["translate-video-text"]
        self.assertIn("mirror_back", {a.dest for a in actions(gui_parser)})
        self.assertIn("mirror_attributes", {a.dest for a in actions(gui_parser)})
        self.assertIn("mirror_added_deleted_regions", {a.dest for a in actions(gui_parser)})
        arguments = command_arguments("translate-video-text", {"mirror_back": "true", "mirror_attributes": "true", "mirror_added_deleted_regions": "true", "input": "ru.json", "output": "en.json"}, gui_parser)
        self.assertTrue(parser.parse_args(arguments).mirror_back)
        self.assertTrue(parser.parse_args(arguments).mirror_attributes)
        self.assertTrue(parser.parse_args(arguments).mirror_added_deleted_regions)
        invalid = parser.parse_args(["translate-video-text", "--input", "video.mp4", "--mirror-attributes"])
        with self.assertRaisesRegex(ValueError, "require --mirror-back"):
            run(invalid, parser)
        invalid = parser.parse_args(["translate-video-text", "--input", "ru.json", "--mirror-back", "--mirror-added-deleted-regions"])
        with self.assertRaisesRegex(ValueError, "requires --mirror-attributes"):
            run(invalid, parser)
        input_action = next(a for a in actions(gui_parser) if a.dest == "input")
        self.assertEqual(path_role("translate-video-text", input_action), "visual-or-media")
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder)/"ru.json", Path(folder)/"en.json"
            en = english_document()
            ru = select_translation_source(en, "en")
            ru["target_language"] = "ru"
            ru["tracks"][0]["text"] = "Revised English"
            ru["tracks"][0]["enabled"] = False
            source.write_text(json.dumps(ru), encoding="utf-8")
            output.write_text(json.dumps(en), encoding="utf-8")
            before = output.read_bytes()
            args = parser.parse_args(["translate-visual-text", "--mirror-back", "--input", str(source), "--output", str(output), "--overwrite", "false"])
            with self.assertRaises(Exception):
                run(args, parser)
            self.assertEqual(output.read_bytes(), before)
            args.overwrite = None
            with patch("video_audio_translator.video_translation.ensure_packages") as packages, \
                    patch("builtins.input", side_effect=AssertionError("Mirror-back must not prompt")):
                self.assertEqual(run(args, parser), 0)
                packages.assert_not_called()
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["tracks"][0]["translated_text"], "Revised English")
            self.assertTrue(json.loads(output.read_text(encoding="utf-8"))["tracks"][0]["enabled"])
            args.mirror_attributes = True
            self.assertEqual(run(args, parser), 0)
            self.assertFalse(json.loads(output.read_text(encoding="utf-8"))["tracks"][0]["enabled"])
            ru["tracks"].pop()
            source.write_text(json.dumps(ru), encoding="utf-8")
            before_mismatch = output.read_bytes()
            with self.assertRaisesRegex(ValueError, "region IDs differ"):
                run(args, parser)
            self.assertEqual(output.read_bytes(), before_mismatch)
            args.mirror_added_deleted_regions = True
            self.assertEqual(run(args, parser), 0)
            self.assertEqual(len(json.loads(output.read_text(encoding="utf-8"))["tracks"]), len(ru["tracks"]))


if __name__ == "__main__":
    unittest.main()
