"""Manual-region lifecycle and text-first motion across sampled frames."""

import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from unittest.mock import Mock
from types import SimpleNamespace

from test_visual_transfer import fixture
from video_audio_translator.visual_manual import add_region, ManualOCR
from video_audio_translator.visual_motion import TextMotion, match_elements, normalize_breaks
from video_audio_translator.visual_review import ReviewSession, frame_index
from video_audio_translator.video_translation import validate_visual
from video_audio_translator.visual_timeline import active_at


def element(text, x, y=0):
    return {"text": text, "bbox": [x, y, x+40, y+20]}


class MotionTests(unittest.TestCase):
    def test_dedicated_config_and_cli_distance_allow_zero_and_validate_range(self):
        from video_audio_translator.cli import build_parser
        from video_audio_translator.cli_defaults import default_value
        from video_audio_translator.visual_text import settings_from_config
        self.assertEqual(settings_from_config({})["text_motion_distance_percent"], 3)
        self.assertEqual(settings_from_config({})["text_motion_max_position_percent"], 15)
        for invalid in (-1, 101, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                settings_from_config({"video-translation": {"text_motion_max_position_percent": invalid}})
        self.assertEqual(settings_from_config({"video-translation": {"text_motion_distance_percent": 0}})["text_motion_distance_percent"], 0)
        with self.assertRaises(ValueError):
            settings_from_config({"video-translation": {"text_motion_distance_percent": 101}})
        parser = build_parser(use_config_defaults=False)
        for command, arguments in (("translate-video-text", ["--input", "video.mp4", "--target-language", "en"]),
                                   ("mux", ["--input", "video.mp4", "--audio", "audio.m4a"]),
                                   ("run", ["--input", "video.mp4", "--target-language", "en"])):
            args = parser.parse_args([command, *arguments, "--text-motion-distance-percent", "0",
                                      "--text-motion-max-position-percent", "15"])
            self.assertEqual(args.text_motion_distance_percent, 0)
            self.assertEqual(args.text_motion_max_position_percent, 15)
        self.assertEqual(default_value(None, 7, "text-motion-distance-percent", "run", {}), 7)
        self.assertEqual(default_value(None, 0, "text-motion-max-position-percent", "run", {}), 0)

    def test_text_distance_precedes_proximity_and_pairs_are_exclusive(self):
        left = [element("abcdefghij", 0), element("abcdefghik", 100)]
        right = [element("abcdefghik", 0), element("abcdefghij", 100)]
        self.assertEqual(match_elements(left, right, 15, dimensions=(1000, 1000)), [(0, 1, 0), (1, 0, 0)])
        duplicates = match_elements([element("EXIT", 0), element("EXIT", 5)],
                                    [element("EXIT", 4), element("EXIT", 100)], 0, dimensions=(1000, 1000))
        self.assertEqual(duplicates, [(1, 0, 0), (0, 1, 0)])

    def test_break_normalization_exact_fast_path_and_relative_denominator(self):
        self.assertEqual(normalize_breaks("one\r\ntwo\nthree"), "one two three")
        with patch("video_audio_translator.visual_transfer.bounded_levenshtein", side_effect=AssertionError):
            self.assertEqual(match_elements([element("one\nword", 0)], [element("one word", 4)], 0, dimensions=(1000, 1000)), [(0, 0, 0)])
            self.assertEqual(match_elements([element("one", 0)], [element("One", 0)], 0, dimensions=(1000, 1000)), [])
        a, b = [element("abcde", 0)], [element("abcdef", 0)]
        self.assertEqual(match_elements(a, b, 18, dimensions=(1000, 1000)), [])
        self.assertAlmostEqual(match_elements(a, b, 19, dimensions=(1000, 1000))[0][2], 100/5.5)

    def test_axis_cap_is_inclusive_and_uses_video_width_and_height_in_both_directions(self):
        source = [element("EXIT", 500, 250)]
        for dx, dy, allowed in ((150, 75, True), (-150, -75, True),
                                (150.01, 0, False), (0, 75.01, False),
                                (-150.01, 0, False), (0, -75.01, False)):
            with self.subTest(dx=dx, dy=dy):
                pairs = match_elements(source, [element("EXIT", 500+dx, 250+dy)], 0,
                                       dimensions=(1000, 500))
                self.assertEqual(bool(pairs), allowed)
        self.assertEqual(match_elements(source, [element("EXIT", 500.01, 250)], 0,
                         dimensions=(1000, 500), max_position_percent=0), [])

    def test_far_exact_match_is_excluded_before_scoring_or_claiming_nearby_candidates(self):
        with patch("video_audio_translator.visual_transfer.bounded_levenshtein", side_effect=AssertionError):
            self.assertEqual(match_elements([element("EXIT", 0)], [element("EXIT", 151)],
                             dimensions=(1000, 500)), [])
        pairs = match_elements([element("abcdefghij", 0)],
                               [element("abcdefghij", 151), element("abcdefghik", 50)], 15,
                               dimensions=(1000, 500))
        self.assertEqual([(i, j) for i, j, _ in pairs], [(0, 1)])

    def test_motion_plan_rejects_large_jumps_without_extending_or_suppressing_tracks(self):
        data = fixture()
        left, right = data["tracks"][0], data["tracks"][2]
        data["tracks"] = [left, right]
        left.update(text="EXIT", raw_text="EXIT", end=.8)
        right.update(text="EXIT", raw_text="EXIT", start=.8)
        right["observations"][0]["bbox"] = [110, 20, 190, 50]
        right["bbox"] = [110, 20, 190, 50]
        motion = TextMotion(data)
        self.assertFalse(motion.records)
        self.assertFalse(motion.incoming)
        self.assertFalse(motion.departures)
        self.assertIs(motion.timeline(left), left)
        self.assertIs(motion.timeline(right), right)
        self.assertEqual(motion.move(left, .5)["bbox"], left["bbox"])
        self.assertTrue(TextMotion(data, max_position_percent=25).records)
        data["processing"]["settings"] = {"text_motion_max_position_percent": 25}
        self.assertTrue(TextMotion(data).records)

    def motion_document(self):
        data = fixture()
        data["tracks"] = [data["tracks"][0]]
        track = data["tracks"][0]
        track.update(text="Label", raw_text="Label", end=3)
        track["observations"] = [dict(timestamp=time, sample_image=f"f-{index}.jpg", raw_text="Label",
                                      bbox=[x, 20, x+80, 50])
                                 for index, (time, x) in enumerate(((0, 10), (1.5, 100), (2.5, 160)))]
        track["review_frame"] = dict(timestamp=0, image="f-0.jpg")
        track["review_image"] = "f-0.jpg"
        return data

    def test_motion_uses_actual_time_and_holds_final_sample_without_changing_shape(self):
        data = self.motion_document()
        original = copy.deepcopy(data)
        motion = TextMotion(data, max_position_percent=100)
        track = data["tracks"][0]
        self.assertEqual(motion.move(track, .75)["bbox"], [55, 20, 135, 50])
        self.assertEqual(motion.move(track, 1.5)["bbox"], [100, 20, 180, 50])
        self.assertEqual(motion.move(track, 2.9)["bbox"], [160, 20, 240, 50])
        self.assertEqual(data, original)

    def test_observed_text_threshold_controls_shared_tracks_too(self):
        data = self.motion_document()
        data["tracks"][0]["observations"][1]["raw_text"] = "Other"
        motion = TextMotion(data, 0)
        self.assertFalse(motion.records)

    def test_cross_track_pair_extends_source_until_next_sample_and_hides_backdated_target(self):
        data = fixture()
        left, right = data["tracks"][0], data["tracks"][2]
        data["tracks"] = [left, right]
        left.update(text="Label", raw_text="Label", end=.8)
        right.update(text="Label", raw_text="Label", start=.8)
        motion = TextMotion(data)
        self.assertTrue(active_at(motion.timeline(left), .9))
        self.assertFalse(active_at(motion.timeline(right), .9))
        self.assertTrue(active_at(motion.timeline(right), 1))
        left["end"] = 1.08  # Existing end padding must not duplicate the successor.
        motion = TextMotion(data)
        self.assertFalse(active_at(motion.timeline(left), 1.04))

    def test_no_bridging_an_empty_sample_and_duplicate_timestamps(self):
        data = self.motion_document()
        data["frame_ocr"] = {"frames": [{"id": "blank", "timestamp": .5, "image": "blank.jpg"}]}
        motion = TextMotion(data)
        self.assertFalse(any(record[0] == 0 for record in motion.records.get("s1", [])))
        data = self.motion_document()
        data["frame_ocr"] = {"frames": [{"id": "duplicate", "timestamp": 0, "image": "duplicate.jpg"}]}
        motion = TextMotion(data)
        self.assertTrue(all(record[1] > record[0] for records in motion.records.values() for record in records))

    def test_encoded_video_moves_overlay_and_records_pixel_velocity(self):
        import av
        import numpy as np
        from PIL import Image
        from fractions import Fraction
        from video_audio_translator.visual_render import render_video
        from video_audio_translator.visual_text import DEFAULTS
        with tempfile.TemporaryDirectory() as folder:
            media, output = Path(folder)/"input.mp4", Path(folder)/"output.mp4"
            with av.open(str(media), "w") as container:
                stream = container.add_stream("libx264", rate=10)
                stream.width, stream.height, stream.pix_fmt = 500, 200, "yuv420p"
                for index in range(30):
                    frame = av.VideoFrame.from_image(Image.new("RGB", (500, 200), "white"))
                    frame.pts, frame.time_base = index, Fraction(1, 10)
                    for packet in stream.encode(frame):
                        container.mux(packet)
                for packet in stream.encode():
                    container.mux(packet)
            data = self.motion_document()
            data.update(stage="translated", target_language="en")
            data["tracks"][0].update(translated_text="Sun", style={"background": [255,255,255],
                                                                    "foreground": [0,0,0]})
            before = copy.deepcopy(data)
            args = SimpleNamespace(font=None, translated_audio=None, target_language="en", overwrite=True,
                                   text_motion_max_position_percent=100)
            with patch("video_audio_translator.visual_render.VideoProgress"), patch("builtins.print"):
                render_video(args, media, output, data, DEFAULTS)
            self.assertEqual(data, before)
            report = json.loads(output.with_suffix(".render.json").read_text(encoding="utf-8"))
            self.assertEqual(report["text_motion_distance_percent"], 3)
            self.assertEqual(report["text_motion_max_position_percent"], 100)
            self.assertAlmostEqual(report["text_motion"][0]["velocity_x"], 60)
            with av.open(str(output)) as container:
                frames = list(container.decode(video=0))
            self.assertEqual(len(frames), 30)
            positions = []
            for frame in (frames[0], frames[5]):
                pixels = frame.to_ndarray(format="rgb24")
                ys, xs = np.where(pixels.min(axis=2) < 80)
                self.assertTrue(len(xs))
                positions.append(int(xs.min()))
            self.assertAlmostEqual(positions[1] - positions[0], 30, delta=1)


class ManualTests(unittest.TestCase):
    def test_manual_ids_use_independent_one_based_counter_including_hidden_elements(self):
        from video_audio_translator.visual_ids import next_numbered_id
        from video_audio_translator.visual_manual import add_region
        data = self.session.document
        first, _, identifier = add_region(data, 'blank.jpg', [10, 10, 80, 40])
        self.assertEqual(identifier, 'mn-000001')
        _, _, second = add_region(first, 'blank.jpg', [100, 10, 180, 40])
        self.assertEqual(second, 'mn-000002')
        existing = [{'id': 'manual-legacy'}, {'id': 'm-00100'},
                    {'id': 'mn-00000'}, {'id': 'mn-00042', 'merge_hidden': True}]
        self.assertEqual(next_numbered_id(existing, 'mn'), 'mn-000043')
        self.assertEqual(next_numbered_id(existing, 'm'), 'm-000101')
        self.assertEqual(next_numbered_id([{'id': 'm-00042'}, {'id': 'me-000004'}], 'me'), 'me-000005')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/"visual.json"
        data = fixture()
        data["frame_ocr"] = {"frames": [{"id": "blank", "timestamp": 2, "image": None}]}
        data["processing"]["visual_review"] = {"similar_frame_groups": [{
            "parent_frame": "sample-000001.jpg", "child_frames": ["sample-000002.jpg"]}]}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.session = ReviewSession(self.path)

    def test_empty_frame_creation_clamps_reverse_drag_persists_and_delete_undo(self):
        identifier = self.session.add_text_region("blank.jpg", [600, 80, 450, 10], 270, "Single frame")
        self.assertEqual(identifier, 'mn-000001')
        validate_visual(self.session.document)
        track = self.session.track(identifier)
        self.assertEqual(track["bbox"], [450, 10, 500, 80])
        self.assertEqual((track["start"], track["end"]), (2, 3))
        self.assertIn(identifier, frame_index(self.session.document)[-1]["track_ids"])
        self.assertEqual(ReviewSession(self.path).track(identifier)["rotation"], 270)
        self.session.delete_text_region(identifier)
        self.assertNotIn(identifier, [t["id"] for t in self.session.document["tracks"]])
        self.session.undo()
        self.assertEqual(self.session.track(identifier)["bbox"], track["bbox"])
        self.session.undo()
        self.assertNotIn(identifier, [t["id"] for t in self.session.document["tracks"]])
        with self.assertRaises(ValueError):
            self.session.delete_text_region("s1")

    def test_family_covers_its_entire_duration_and_add_undo(self):
        identifier = self.session.add_text_region("sample-000002.jpg", [30, 10, 70, 50], 0, "Frame family")
        track = self.session.track(identifier)
        self.assertEqual((track["start"], track["end"]), (0, 2))
        self.session.undo()
        self.assertNotIn(identifier, [t["id"] for t in self.session.document["tracks"]])

    def test_single_frame_uses_next_sample_and_later_family_copy_expands_it(self):
        from video_audio_translator.visual_transfer import frames_for_transfer, frame_regions
        self.session.document["processing"]["interval"] = .25
        identifier = self.session.add_text_region("sample-000002.jpg", [30, 10, 70, 50], 0, "Single frame")
        track = self.session.track(identifier)
        self.assertEqual((track["start"], track["end"]), (1, 2))
        self.assertTrue(active_at(track, 1.9))
        self.assertFalse(active_at(track, .9))
        frames = {item["name"]: item for item in frames_for_transfer(self.session.document)}
        source = frames["sample-000002.jpg"]
        self.session.transfer_frames(frame_regions(self.session.document, source),
            [frames["sample-000001.jpg"]], "replace_layout", direct=True)
        track = self.session.track(identifier)
        self.assertTrue(active_at(track, .9))
        self.assertTrue(active_at(track, 1.9))
        self.assertEqual((track["start"], track["end"]), (1, 2))
        self.session.undo()
        self.assertFalse(active_at(self.session.track(identifier), .9))
        self.assertTrue(active_at(self.session.track(identifier), 1.9))

    def test_ocr_once_then_translation_and_stale_snapshot_protection(self):
        data = self.session.document
        data.update(stage="translated", target_language="en")
        self.session.enable_background_saves()
        saver = self.session.save_queue
        with patch.object(saver.manual_ocr, "recognize", return_value=dict(text="Sonne", raw_text="Sonne", confidence=.9)) as recognize, \
             patch("video_audio_translator.visual_retranslation.translate_again", return_value=("Sun", {})) as translate:
            identifier = self.session.add_text_region("blank.jpg", [10, 10, 90, 40], 90, "Single frame")
            self.session._commit()  # Overlapping snapshots reuse the same request.
            saver.shutdown()
        self.assertEqual(recognize.call_count, 1)
        self.assertEqual(translate.call_count, 1)
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        track = next(t for t in saved["tracks"] if t["id"] == identifier)
        self.assertEqual(track["translated_text"], "Sun")
        self.session.merge_dictionary_results(saved)
        self.assertEqual(self.session.track(identifier)["text"], "Sonne")
        self.session.document = dict(self.session.document, tracks=[dict(t, text="Edited") if t["id"] == identifier else t
                                                                  for t in self.session.document["tracks"]])
        self.session.merge_dictionary_results(saved)
        self.assertEqual(self.session.track(identifier)["text"], "Edited")

    def test_ocr_failure_and_empty_results_keep_editable_valid_region(self):
        working, _, identifier = add_region(self.session.document, "blank.jpg", [10, 10, 90, 40])
        for outcome in (RuntimeError("OCR unavailable"), {"text": "", "confidence": 0}):
            worker = ManualOCR()
            with patch.object(worker, "recognize", side_effect=outcome if isinstance(outcome, Exception) else None,
                              return_value=outcome if isinstance(outcome, dict) else None):
                result = worker.apply(working)
            validate_visual(result)
            track = next(t for t in result["tracks"] if t["id"] == identifier)
            self.assertTrue(track["enabled"])
            self.assertFalse(track.get("_translation_request"))
            self.assertTrue(track["review_reasons"])

    def test_manual_language_selection_precedes_translation_and_reuses_request(self):
        from video_audio_translator.visual_review_translation import ReviewTranslations
        working, _, identifier = add_region(self.session.document, "blank.jpg", [10, 10, 90, 40])
        working.update(secondary_source_language="en", target_language="fr", stage="translated")
        worker = ManualOCR()
        text = "The English text"
        frequency = lambda word, language: 6 if language == "en" else 0
        with patch.object(worker, "recognize", return_value=dict(text=text, raw_text=text, confidence=.95)) as recognize, \
             patch("wordfreq.zipf_frequency", side_effect=frequency) as detect, \
             patch("video_audio_translator.visual_retranslation.translate_again", return_value=("Texte anglais", {})) as translate:
            result = worker.apply(working)
            worker.apply(working)
            translated, errors = ReviewTranslations().apply(result)
        self.assertEqual(recognize.call_count, 1)
        self.assertEqual(detect.call_count, 6)  # Three words, two candidate languages, once per request.
        track = next(t for t in translated["tracks"] if t["id"] == identifier)
        self.assertEqual(track["language"], "en")
        self.assertEqual(track["language_evidence"]["selected"], "en")
        self.assertEqual(translate.call_args.args[2], "en")
        self.assertEqual(errors, [])
        self.session.document = working
        self.session.merge_dictionary_results(translated)
        self.assertEqual(self.session.track(identifier)["language"], "en")
        self.assertEqual(self.session.track(identifier)["translated_text"], "Texte anglais")

    def test_manual_language_uses_recorded_thresholds_and_primary_fallback(self):
        worker = ManualOCR()
        data = dict(self.session.document, secondary_source_language="en")
        for text, frequency in (("Die Sonne", lambda word, lang: 6 if lang == "de" else 0),
                                ("Quasar", lambda word, lang: 4),
                                ("2000", lambda word, lang: 0)):
            with self.subTest(text=text), patch("wordfreq.zipf_frequency", side_effect=frequency):
                result = worker.select_language(data, {"text": text})
                self.assertEqual(result["language"], "de")
        data["processing"] = dict(data["processing"], settings={"secondary_language_min_margin": 3})
        with patch("wordfreq.zipf_frequency", side_effect=lambda word, lang: 4 if lang == "en" else 2):
            result = worker.select_language(data, {"text": "English text"})
        self.assertEqual(result["language"], "de")
        with patch("wordfreq.zipf_frequency", side_effect=AssertionError("Primary-only needs no dictionary")):
            result = worker.select_language(self.session.document, {"text": "Some text"})
        self.assertEqual(result["language_evidence"]["method"], "primary-only")

    def test_detected_target_language_passes_through_without_translation_model(self):
        from video_audio_translator.visual_review_translation import ReviewTranslations
        working, _, identifier = add_region(self.session.document, "blank.jpg", [10, 10, 90, 40])
        working.update(secondary_source_language="en", target_language="en", stage="translated")
        text = "This English text is already in the target language."
        with patch.object(ManualOCR, "recognize", return_value={"text": text}), \
             patch("wordfreq.zipf_frequency", side_effect=lambda word, lang: 6 if lang == "en" else 0), \
             patch("video_audio_translator.visual_retranslation.translation_recipe", side_effect=AssertionError("No model needed")):
            saved, errors = ReviewTranslations().apply(ManualOCR().apply(working))
        self.assertEqual(errors, [])
        self.assertEqual(saved["tracks"][-1]["language"], "en")
        self.assertEqual(saved["tracks"][-1]["translated_text"], text)

    def test_pending_manual_language_choice_survives_detection_and_old_snapshot(self):
        working, _, identifier = add_region(self.session.document, "blank.jpg", [10, 10, 90, 40])
        working.update(secondary_source_language="en", target_language="fr", stage="translated")
        worker = ManualOCR()
        with patch.object(worker, "recognize", return_value={"text": "Die Sonne"}), \
             patch("wordfreq.zipf_frequency", side_effect=lambda word, lang: 6 if lang == "de" else 0):
            saved = worker.apply(working)
            chosen = copy.deepcopy(working)
            chosen["tracks"][-1]["language"] = "en"
            newer = worker.apply(chosen)
        self.assertEqual(newer["tracks"][-1]["language"], "en")
        self.assertEqual(newer["tracks"][-1]["language_evidence"]["selected"], "en")
        self.session.document = chosen
        self.session.merge_dictionary_results(saved)
        self.assertEqual(self.session.track(identifier)["language"], "en")
        self.assertTrue(self.session.track(identifier).get("_translation_request"))

    def test_manual_ocr_reads_word_boxes_in_rows_for_each_rotation(self):
        from PIL import Image

        class OCR:
            dependencies = {}
            def __init__(self, path, options): pass
            @staticmethod
            def validate_model(path): pass
            def recognize(self, image):
                # Deliberately shuffled, with the right word's top above the left.
                return [dict(text=text, confidence=.95,
                             polygon=[[x, y], [x+25, y], [x+25, y+12], [x, y+12]])
                        for text, x, y in (("row", 45, 40), ("world", 45, 8),
                                           ("Second", 5, 42), ("Hello", 5, 10))]

        for angle in (0, 90, 270):
            with self.subTest(angle=angle):
                working, _, identifier = add_region(self.session.document, "blank.jpg", [100, 20, 200, 120], angle)
                working["processing"]["ocr_identity"] = {
                    "model": {"name": "recorded", "model": {}},
                    "files": [{"path": str(self.path.parent/"model.bin")}], "options": {}}
                track = next(t for t in working["tracks"] if t["id"] == identifier)
                with patch("video_audio_translator.backend_registry.backend_class", return_value=OCR), \
                     patch("video_audio_translator.visual_transfer_ui.original_frame_image", return_value=Image.new("RGB", (500, 200))):
                    result = ManualOCR().recognize(working, track)
                self.assertEqual(result["text"], "Hello world\nSecond row")
                self.assertEqual(result["raw_text"], result["text"])
                self.assertEqual(result["line_count"], 2)
                self.assertEqual([line["text"] for line in result["lines"]], ["Hello", "world", "Second", "row"])
                self.assertEqual(len(result["lines"]), 4)  # Retain individual detection geometry.
                self.assertTrue(all(line["rotation"] == angle for line in result["lines"]))

    def test_recorded_ocr_reads_rotated_native_crop_and_stores_video_geometry(self):
        from PIL import Image
        from video_audio_translator.visual_text import bounds
        working, _, identifier = add_region(self.session.document, "blank.jpg", [100, 20, 200, 60], 90)
        working["processing"]["ocr_identity"] = {"model": {"name": "recorded", "model": {}},
            "files": [{"path": str(self.path.parent/"model.bin")}], "options": {}}
        sizes = []
        class OCR:
            dependencies = {}
            def __init__(self, path, options): pass
            @staticmethod
            def validate_model(path): pass
            def recognize(self, image):
                sizes.append(image.size)
                return [{"text": "Sonne", "confidence": .95,
                         "polygon": [[0, 0], [image.width, 0], [image.width, image.height], [0, image.height]]}]
        track = next(t for t in working["tracks"] if t["id"] == identifier)
        with patch("video_audio_translator.backend_registry.backend_class", return_value=OCR), \
             patch("video_audio_translator.visual_transfer_ui.original_frame_image", return_value=Image.new("RGB", (500, 200))) as frame:
            result = ManualOCR().recognize(working, track)
        self.assertEqual(sizes, [(40, 100)])
        self.assertEqual(bounds(result["lines"][0]["polygon"]), [100, 20, 200, 60])
        self.assertIs(frame.call_args.args[0], working)

    def original_frame_tool(self):
        from video_audio_translator.visual_manual_ui import AddTextTool
        tool = AddTextTool.__new__(AddTextTool)
        tool.owner = SimpleNamespace(session=self.session, status=Mock())
        tool.frame_name = Mock(return_value="blank.jpg")
        tool.canvas = Mock()
        tool.cancel = Mock()
        tool.on_loaded = Mock()
        tool.loading = False
        callbacks = []
        tool.canvas.after.side_effect = lambda delay, callback: callbacks.append(callback)
        return tool, callbacks

    def finish_original_frame(self, tool, callbacks):
        deadline = time.monotonic() + 5
        while tool.loading and time.monotonic() < deadline:
            if callbacks:
                callbacks.pop(0)()
            time.sleep(.001)
        self.assertFalse(tool.loading)

    def test_load_original_frame_displays_clean_image_and_manual_ocr_uses_it(self):
        from PIL import Image
        from video_audio_translator.visual_review_save import ReviewSaveQueue
        tool, callbacks = self.original_frame_tool()
        image = Image.new("RGB", (500, 200), "green")
        with patch("video_audio_translator.visual_transfer_ui.original_frame_image", return_value=image) as decode:
            tool.load_original()
            self.finish_original_frame(tool, callbacks)
        self.assertEqual(decode.call_args.args[1]["timestamp"], 2)
        tool.on_loaded.assert_called_once_with(image)
        working, _, identifier = add_region(self.session.document, "blank.jpg", [100, 20, 200, 60], 90)
        working["processing"]["ocr_identity"] = {"model": {"name": "recorded", "model": {}},
            "files": [{"path": str(self.path.parent/"model.bin")}], "options": {}}
        class OCR:
            dependencies = {}
            def __init__(self, path, options): pass
            @staticmethod
            def validate_model(path): pass
            def recognize(backend, crop):
                self.assertEqual(crop.size, (40, 100))
                self.assertEqual(crop.getpixel((10, 10)), (0, 128, 0))
                return []
        saver = ReviewSaveQueue(self.session)
        self.addCleanup(saver.shutdown)
        with patch("video_audio_translator.backend_registry.backend_class", return_value=OCR), \
             patch("video_audio_translator.visual_transfer_ui.original_frame_image", side_effect=AssertionError("Must reuse loaded pixels")):
            saver.manual_ocr.recognize(working, next(t for t in working["tracks"] if t["id"] == identifier))
        self.assertNotIn("original_frames", working)

    def test_missing_original_video_reports_path_and_preserves_current_image(self):
        tool, callbacks = self.original_frame_tool()
        missing = self.path.parent / "missing-video.mp4"
        self.session.document["source"]["path"] = str(missing)
        with patch("tkinter.messagebox.showerror") as errors:
            tool.load_original()
            self.finish_original_frame(tool, callbacks)
        self.assertIn(str(missing), errors.call_args.args[1])
        self.assertIn("could not be found", errors.call_args.args[1])
        tool.on_loaded.assert_not_called()
        self.assertEqual(self.session.original_frames, {})

    def test_original_frame_completion_does_not_replace_a_different_selected_frame(self):
        from PIL import Image
        tool, callbacks = self.original_frame_tool()
        with patch("video_audio_translator.visual_transfer_ui.original_frame_image", return_value=Image.new("RGB", (500, 200))):
            tool.load_original()
            tool.frame_name.return_value = "another.jpg"
            self.finish_original_frame(tool, callbacks)
        tool.on_loaded.assert_not_called()
        self.assertEqual(self.session.original_frames, {})

    def test_enlarged_frame_popup_has_add_text_and_maps_drag_to_video_pixels(self):
        import tkinter as tk
        from PIL import Image
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        owner = SimpleNamespace(root=root, session=self.session, _context_frame_name="blank.jpg",
            _current_image_data={"context": Image.new("RGB", (250, 100))}, _current_image_paths={},
            _opening_check=False, save_edits_before_navigation=Mock(return_value=True), status=Mock())
        ReviewWindow.open_image(owner, "context")
        root.update()
        popup = next(widget for widget in root.winfo_children() if isinstance(widget, tk.Toplevel))
        canvas = next(widget for widget in popup.winfo_children() if isinstance(widget, tk.Canvas))
        tool = canvas.add_text_tool
        self.assertEqual(tool.menu.entrycget(0, "label"), "Add text")
        self.assertEqual(tool.menu.entrycget(1, "label"), "Load original frame")
        tool.activate()
        x0, y0, x1, y1 = canvas.bbox(tool.image_item)
        tool.press(SimpleNamespace(x=x0+(x1-x0)*.1, y=y0+(y1-y0)*.1))
        tool.drag(SimpleNamespace(x=x0+(x1-x0)*.5, y=y0+(y1-y0)*.5))
        self.assertEqual(canvas.itemcget(tool.rectangle, "outline"), "#00cc00")
        with patch.object(tool, "options") as options:
            tool.release(SimpleNamespace(x=x0+(x1-x0)*.5, y=y0+(y1-y0)*.5))
        self.assertEqual(options.call_args.args[0], [50, 20, 250, 100])
        self.assertFalse(tool.active)
        owner.session = None
        self.assertIsNone(tool.frame_name())

    def test_creation_dialog_selects_new_element_and_displays_completed_ocr(self):
        import tkinter as tk
        from tkinter import ttk
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        owner = ReviewWindow(root, self.path)
        tool = owner.add_text_tool
        tool.session = owner.session
        tool.selected_frame = "blank.jpg"
        with patch("video_audio_translator.visual_manual.ManualOCR.recognize", return_value={
                "text": "Added text", "raw_text": "Added text", "confidence": .95}), \
             patch("tkinter.messagebox.showerror") as errors:
            tool.options([10, 10, 90, 40])
            dialog = next(widget for widget in root.winfo_children() if isinstance(widget, tk.Toplevel))
            dropdowns = [widget for widget in dialog.winfo_children() if isinstance(widget, ttk.Combobox)]
            self.assertEqual(dropdowns[0].cget("values"), ("0°", "90°", "−90°"))
            dropdowns[1].set("Single frame")
            buttons = next(widget for widget in dialog.winfo_children() if isinstance(widget, ttk.Frame))
            next(widget for widget in buttons.winfo_children() if widget.cget("text") == "OK").invoke()
            identifier = owner.identifier
            self.assertTrue(identifier.startswith("mn-"))
            deadline = time.monotonic() + 4
            while owner.session.track(identifier).get("_manual_ocr_request") and time.monotonic() < deadline:
                root.update()
                time.sleep(.01)
            self.assertEqual(owner.session.track(identifier)["text"], "Added text")
            self.assertEqual(owner.editor.get("1.0", "end-1c"), "Added text")
            self.assertEqual(owner.tree.selection(), (identifier,))
            owner._context_track_id = identifier
            owner.update_merge_menu()
            self.assertEqual(owner.menu.entrycget(owner.menu.index("Copy -> selected")+1, "label"), "Delete element")
            owner.session.save_queue.shutdown()
            self.assertFalse(errors.called, errors.call_args)


if __name__ == "__main__":
    unittest.main()
