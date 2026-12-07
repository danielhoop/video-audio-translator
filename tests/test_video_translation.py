"""Behavior checks for visual OCR, review, reuse and real media rendering."""

import copy
import io
import json
import tempfile
import unittest
from fractions import Fraction
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from video_audio_translator.backend_registry import read_config
from video_audio_translator.cli import build_parser
from video_audio_translator.config_validation import validate_defaults
from video_audio_translator.video_translation import (VisualCache, analyze_video, load_visual,
                                                     save_json, translate_tracks, run_video_translation,
                                                     ocr_options, available_ocr_threads, ocr_cache_signature)
from video_audio_translator.visual_text import (DEFAULTS, bounds, estimate_background, group_lines,
                                              review_text, settings_from_config, validate_picture,
                                              text_character_count, select_source_language)


try:
    import av
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    import wordfreq
    MEDIA_AVAILABLE = True
except ImportError:
    MEDIA_AVAILABLE = False


class CoreTests(unittest.TestCase):
    def test_review_filter_cli_and_configured_pipeline_default(self):
        commands = (("translate-video-text", ["--input", "movie.mp4"]),
                    ("mux", ["--input", "movie.mp4", "--audio", "speech.m4a"]),
                    ("run", ["--input", "movie.mp4", "--target-language", "en"]))
        for command, required in commands:
            for flags, expected in (([], False), (["--hide-text-for-review"], True),
                                    (["--hide-text-for-review", "false"], False)):
                with self.subTest(command=command, flags=flags):
                    args = build_parser().parse_args([command, *required, *flags])
                    self.assertEqual(args.hide_text_for_review, expected)
        config = read_config()
        config["defaults"]["translate-video-text"]["hide-text-for-review"] = True
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            self.assertTrue(build_parser(path).parse_args(["run", "--input", "movie.mp4", "--target-language", "en"]).hide_text_for_review)

    def test_target_language_copy_is_literal_even_when_review_filtered_or_excluded(self):
        args = SimpleNamespace(source_language="de", target_language="en", hide_text_for_review=True, config_path=None)
        tracks = [{"id":str(index), "text":"  The Sun\n& Earth  ", "language":"en",
                   "enabled":enabled, "reviewed":False, "review_reasons":["low-confidence"],
                   "translated_text":"Old text", "translation_outdated":True}
                  for index,enabled in enumerate((True,False))]
        doc = {"tracks":tracks, "processing":{}, "stage":"ocr", "source_language":"de"}
        original = copy.deepcopy(doc)
        with patch("video_audio_translator.video_translation.ensure_model") as setup, \
                patch("video_audio_translator.video_translation.backend_class") as backend, \
                patch("video_audio_translator.video_translation._translate_track_group") as translate:
            result = translate_tracks(args,doc,Path("unused.json"),None,None)
        setup.assert_not_called()
        backend.assert_not_called()
        translate.assert_not_called()
        self.assertEqual(doc,original)
        for before,after in zip(tracks,result["tracks"]):
            self.assertEqual(after["translated_text"],before["text"])
            self.assertEqual(after["translation_status"],"already-target-language")
            self.assertEqual(after["enabled"],before["enabled"])
            self.assertEqual(after["reviewed"],before["reviewed"])
            self.assertEqual(after["review_reasons"],before["review_reasons"])
            self.assertNotIn("translation_outdated",after)

    def test_review_frame_policy_defaults_and_config(self):
        parser = build_parser(use_config_defaults=False)
        self.assertEqual(parser.parse_args(["translate-video-text", "--input", "a.mp4"]).ocr_save_review_frames, "all")
        config = read_config()
        config["defaults"]["translate-video-text"]["ocr-save-review-frames"] = "none"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            validate_defaults(config)
            parser = build_parser(path)
            self.assertEqual(parser.parse_args(["translate-video-text", "--input", "a.mp4"]).ocr_save_review_frames, "none")
            self.assertEqual(parser.parse_args(["translate-video-text", "--input", "a.mp4", "--ocr-save-review-frames", "parent"]).ocr_save_review_frames, "parent")
            config["defaults"]["translate-video-text"]["ocr-save-review-frames"] = "invalid"
            with self.assertRaisesRegex(ValueError, "ocr-save-review-frames"):
                validate_defaults(config)

    def test_ocr_thread_config_cli_precedence_and_runtime_cap(self):
        from video_audio_translator.backend_registry import backend_class
        from video_audio_translator.models import model_config
        adapter = backend_class("ocr", model=model_config("ocr"))
        config = read_config()
        self.assertEqual(config["defaults"]["translate-video-text"]["ocr-threads"], "75%")
        config["defaults"]["translate-video-text"]["ocr-threads"] = 6
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            parser = build_parser(path)
            for flags, requested in (([],6), (["--ocr-threads","9"],9),
                                     (["--ocr-backend-option","threads=3"],3),
                                     (["--ocr-threads","7","--ocr-backend-option","threads=3"],7),
                                     (["--ocr-backend-option","threads=3","--ocr-threads","7"],7)):
                with self.subTest(flags=flags):
                    args = parser.parse_args(["translate-video-text","--input","a.mp4",*flags])
                    with patch("video_audio_translator.video_translation.available_ocr_threads", return_value=2):
                        options, metadata = ocr_options(args,adapter)
                    self.assertEqual(options["threads"],2)
                    self.assertEqual(metadata,{"requested":requested,"available":2,"effective":2})
            args = parser.parse_args(["translate-video-text","--input","a.mp4","--ocr-threads","1"])
            with patch("video_audio_translator.video_translation.available_ocr_threads", return_value=20):
                self.assertEqual(ocr_options(args,adapter)[0]["threads"],1)
            config["defaults"]["translate-video-text"]["ocr-threads"] = "75%"
            validate_defaults(config)
            path.write_text(json.dumps(config), encoding="utf-8")
            parser = build_parser(path)
            with patch("os.process_cpu_count", return_value=10, create=True):
                for flags, expected in (([], 8), (["--ocr-threads", "20%"], 2),
                                        (["--ocr-backend-option", "threads=50%"], 5)):
                    args = parser.parse_args(["translate-video-text", "--input", "a.mp4", *flags])
                    self.assertEqual(ocr_options(args, adapter)[0]["threads"], expected)
            args.ocr_threads = 0
            with self.assertRaisesRegex(ValueError,"ocr-threads"):
                ocr_options(args,adapter)
            config["defaults"]["translate-video-text"]["ocr-threads"] = 0
            with self.assertRaisesRegex(ValueError,"ocr-threads"):
                validate_defaults(config)
            path.write_text(json.dumps(config), encoding="utf-8")
            self.assertEqual(build_parser(path).parse_args(["translate-video-text","--input","a.mp4"]).ocr_threads,"75%")

    def test_run_inherits_scan_worker_settings_and_can_override_them(self):
        config = read_config()
        config["defaults"]["translate-video-text"]["ocr-scan-workers"] = "50%"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            parser = build_parser(path)
            args = parser.parse_args(["run", "--input", "a.mp4", "--target-language", "en"])
            self.assertEqual((args.ocr_scan_workers, args.ocr_threads), ("50%", "75%"))
            args = parser.parse_args(["run", "--input", "a.mp4", "--target-language", "en",
                                      "--ocr-scan-workers", "2", "--ocr-threads", "1"])
            self.assertEqual((args.ocr_scan_workers, args.ocr_threads), (2, 1))
            self.assertTrue(args.ocr_threads_explicit)

    def test_available_ocr_cpus_respects_process_limit_and_safe_fallback(self):
        with patch("video_audio_translator.video_translation.os.process_cpu_count", return_value=2, create=True), \
             patch("video_audio_translator.video_translation.os.cpu_count", return_value=20):
            self.assertEqual(available_ocr_threads(),2)
        with patch("video_audio_translator.video_translation.os.process_cpu_count", return_value=None, create=True), \
             patch("video_audio_translator.video_translation.os.sched_getaffinity", return_value={0,1,2}, create=True):
            self.assertEqual(available_ocr_threads(),3)
        with patch("video_audio_translator.video_translation.os.process_cpu_count", return_value=None, create=True), \
             patch("video_audio_translator.video_translation.os.sched_getaffinity", side_effect=OSError(), create=True), \
             patch("video_audio_translator.video_translation.os.cpu_count", return_value=None):
            self.assertEqual(available_ocr_threads(),1)

    def test_ocr_cache_reuses_older_thread_default_but_checks_recognition_settings(self):
        old = {"version":1,"model":{"options":{"threads":{"default":2,"type":"int"}}},
               "options":{"threads":2,"text_score":0.5}}
        new = copy.deepcopy(old)
        new["options"]["threads"] = 4
        new["model"]["options"]["threads"]["default"] = 4
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"ocr.jsonl"
            cache = VisualCache(path,old,True)
            cache.put("frame", [{"text":"Sonne"}])
            cache.finish()
            resumed = VisualCache(path,new,True,ocr_cache_signature)
            self.assertEqual(resumed.records["frame"],[{"text":"Sonne"}])
            resumed.put("second", [])
            resumed.finish()
            self.assertEqual(len(VisualCache(path,new,True,ocr_cache_signature).records),2)
            new["options"]["text_score"] = 0.9
            with self.assertRaisesRegex(ValueError,"identity"):
                VisualCache(path,new,True,ocr_cache_signature)

    def test_minimum_length_counts_unicode_letters_and_digits_not_separators(self):
        self.assertEqual(text_character_count(" A 8 ! © "),2)
        self.assertEqual(text_character_count("éöі"),3)
        self.assertEqual(text_character_count("e\u0301"),1)

    def test_secondary_language_uses_dictionary_evidence_and_primary_wins_ties(self):
        known = {"de":{"die":6,"sonne":5},"en":{"the":7,"sun":6}}
        frequency = lambda text,lang: known[lang].get(text.lower(),0)
        language,evidence = select_source_language("The Sun","de","en",DEFAULTS,frequency)
        self.assertEqual(language,"en")
        self.assertEqual(evidence["method"],"dictionary-plausibility")
        self.assertNotIn("confidence",evidence)
        self.assertEqual(select_source_language("Die Sonne","de","en",DEFAULTS,frequency)[0],"de")
        self.assertEqual(select_source_language("Quasar","de","en",DEFAULTS,lambda *args: 4)[0],"de")
        self.assertEqual(select_source_language("2000","de","en",DEFAULTS,frequency)[0],"de")

    def test_timeline_progress_is_bounded_and_completes_only_explicitly(self):
        from video_audio_translator.visual_progress import VideoProgress
        output = io.StringIO()
        with redirect_stderr(output), patch("video_audio_translator.visual_progress.time.monotonic", side_effect=[0,0,1,5,10,11]):
            progress = VideoProgress("Visual OCR", 200)
            progress.update(0,"0 calls")
            progress.update(20,"1 call")  # A new percentage reports immediately.
            progress.update(100,"10 calls")
            progress.update(250,"20 calls")  # Duration metadata may underestimate length.
            progress.update(250,"20 calls",complete=True)
        lines = output.getvalue().splitlines()
        self.assertEqual([line.split(" |")[0].strip() for line in lines], ["0%","10%","50%","99%","100%"])
        self.assertIn("100.0/200.0s",lines[2])
        self.assertRegex(lines[2], r"^ 50% \| \d{2}:\d{2} \| elapsed    5s \| ETA    5s, \d{2}:\d{2} \| Visual OCR")

    def test_render_progress_suppresses_same_percentage_even_after_long_delays(self):
        from video_audio_translator.visual_progress import VideoProgress
        output = io.StringIO()
        with redirect_stderr(output), patch("video_audio_translator.visual_progress.time.monotonic", side_effect=[0, 0, 10, 30, 60, 120]):
            progress = VideoProgress("Rendering visual text", 10212.8)
            for elapsed, frames in ((0.04, 1), (1, 25), (2, 50), (3, 75), (4, 100)):
                progress.update(elapsed, f"{frames} frames")
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(all(line.strip().startswith("0%") for line in lines))
        self.assertIn("1 frames", lines[0])

    def test_progress_duration_uses_video_length_and_preview_without_timestamp_offset(self):
        from video_audio_translator.visual_progress import video_duration, VideoProgress
        stream = SimpleNamespace(duration=100, time_base=Fraction(1,25), frames=100, average_rate=25, start_time=50)
        container = SimpleNamespace(duration=None)
        self.assertEqual(video_duration(stream,container),4)
        self.assertEqual(video_duration(stream,container,1.5),1.5)
        self.assertEqual(video_duration(stream,container,10),4)
        stream.duration, stream.frames = None,0
        self.assertIsNone(video_duration(stream,container))
        output = io.StringIO()
        with redirect_stderr(output):
            progress = VideoProgress("Visual OCR",None)
            progress.update(10,"2 calls")
            progress.update(10.5,"another call")
            progress.update(11,"3 calls",complete=True)
            progress.update(11,"3 calls",complete=True)
        self.assertEqual(len(output.getvalue().splitlines()), 2)
        self.assertIn("duration unknown",output.getvalue())
        self.assertIn("100%",output.getvalue())

    def test_reject_rotated_and_hdr_pictures(self):
        frame = SimpleNamespace(rotation=90)
        with self.assertRaisesRegex(ValueError, "Rotated"):
            validate_picture(frame)
        frame = SimpleNamespace(rotation=0, format=SimpleNamespace(components=[SimpleNamespace(bits=12)]), color_trc=1)
        with self.assertRaisesRegex(ValueError, "HDR"):
            validate_picture(frame)

    def test_defaults_and_cli(self):
        validate_defaults(read_config())
        args = build_parser().parse_args(["translate-video-text", "--input", "a.mp4", "--target-language", "en",
                                          "--translated-audio", "b.m4a", "--stop-after", "translate"])
        self.assertEqual(args.translated_audio, Path("b.m4a"))
        self.assertEqual(args.video_translation_interval, 1)
        with self.assertRaises(ValueError):
            settings_from_config({"video-translation": {"color_bin_size": 0}})

    def test_dictionary_suggests_without_rewriting_numbers_or_names(self):
        frequency = lambda text, language: 5 if text in {"Sonne", "Welt"} else 0
        original = "S0nne 2026 XYZium"
        text, reasons, suggestions = review_text(original, "de", 0.95, DEFAULTS, frequency, {})
        self.assertEqual(text, original)
        self.assertIn("ocr-ambiguity", reasons)
        self.assertEqual(suggestions[0]["alternatives"], ["Sonne"])
        self.assertEqual(review_text(original, "de", 0.4, DEFAULTS, frequency,
                                     {original: "Sonne 2026 XYZium"})[0], "Sonne 2026 XYZium")
        self.assertFalse(review_text("XYZium", "de", 0.95, DEFAULTS, frequency, {})[1])

    def test_ocr_review_threshold_config_cli_and_validation(self):
        config = read_config()
        config["video-translation"]["ocr_review_confidence"] = 0.9
        config["defaults"]["translate-video-text"]["ocr-review-confidence"] = 0.92
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            parser = build_parser(path)
            args = parser.parse_args(["translate-video-text", "--input", "a.mp4"])
            self.assertEqual(args.ocr_review_confidence,0.92)
            args = parser.parse_args(["translate-video-text", "--input", "a.mp4", "--ocr-review-confidence", "0.95"])
            settings = settings_from_config(config, ocr_review_confidence=args.ocr_review_confidence)
            self.assertEqual(settings["ocr_review_confidence"],0.95)
            self.assertEqual(settings_from_config(config)["ocr_review_confidence"],0.9)
            _, reasons, _ = review_text("Welt", "de", 0.94, settings, lambda *args: 5, {})
            self.assertIn("low-confidence",reasons)
            for invalid in (-0.1, 1.1, float("nan"), float("inf")):
                with self.subTest(value=invalid):
                    with self.assertRaises(ValueError):
                        settings_from_config(config,ocr_review_confidence=invalid)
            config["defaults"]["translate-video-text"]["ocr-review-confidence"] = 1.1
            with self.assertRaisesRegex(ValueError,"ocr-review-confidence"):
                validate_defaults(config)

    def test_lines_group_but_separate_columns_do_not(self):
        def line(text, x, y):
            return {"text": text, "confidence": 0.99, "polygon": [[x,y],[x+60,y],[x+60,y+20],[x,y+20]]}
        groups = group_lines([line("Guten", 10, 10), line("Tag", 10, 35), line("2026", 200, 10)])
        self.assertEqual(sorted(g["raw_text"] for g in groups), ["2026", "Guten\nTag"])

    def test_ocr_text_is_trimmed_before_storage_and_grouping(self):
        from video_audio_translator.video_translation import validate_lines
        lines = [{"text": " \tgalaxy  cluster\n ", "confidence": 0.99,
                  "polygon": [[10,10],[70,10],[70,30],[10,30]]}]
        validate_lines(lines, 100, 100)
        self.assertEqual(lines[0]["text"], "galaxy  cluster")
        self.assertEqual(group_lines(lines)[0]["raw_text"], "galaxy  cluster")
        lines[0]["text"] = "  galaxy  cluster  "
        self.assertEqual(group_lines(lines)[0]["raw_text"], "galaxy  cluster")

    def test_cache_ignores_only_torn_tail_and_rejects_identity_or_corruption(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/"cache.jsonl"
            cache = VisualCache(p, {"v": 1}, True)
            cache.put("a", "accepted")
            cache.finish()
            with p.open("ab") as f:
                f.write(b'{"key":')
            resumed = VisualCache(p, {"v": 1}, True)
            self.assertEqual(resumed.records, {"a": "accepted"})
            resumed.put("b", "next")
            resumed.finish()
            self.assertEqual(len(VisualCache(p, {"v": 1}, True).records), 2)
            with self.assertRaisesRegex(ValueError, "identity"):
                VisualCache(p, {"v": 2}, True)
            with p.open("ab") as f:
                f.write(b'bad record\n')
            with self.assertRaises(ValueError):
                VisualCache(p, {"v": 1}, True)

    def test_protect_inputs_and_cancel_before_setup(self):
        with tempfile.TemporaryDirectory() as folder:
            media = Path(folder)/"movie.mp4"
            media.write_bytes(b"source")
            args = build_parser().parse_args(["translate-video-text", "--input", str(media), "--target-language", "en",
                                              "--output", str(media)])
            args.invocation = []
            with patch("video_audio_translator.video_translation.ensure_packages") as setup:
                with self.assertRaisesRegex(ValueError, "replace an input"):
                    run_video_translation(args)
                setup.assert_not_called()
            self.assertEqual(media.read_bytes(), b"source")

    def test_nonempty_review_folder_stops_before_setup_without_prompt(self):
        for flags in ([], ["--overwrite", "false"]):
            for filename in ("f-000001.jpg", "sample-000001.jpg", "unrelated.txt", "nested/file.txt"):
                with self.subTest(flags=flags, filename=filename), tempfile.TemporaryDirectory() as folder:
                    root = Path(folder)
                    media = root / "movie.mp4"
                    media.write_bytes(b"source")
                    review = root / "custom.review"
                    existing = review / filename
                    existing.parent.mkdir(parents=True)
                    existing.write_bytes(b"keep")
                    args = build_parser().parse_args([
                        "translate-video-text", "--input", str(media), "--stop-after", "ocr",
                        "--ocr-output", str(root / "custom.json"), *flags])
                    with patch("video_audio_translator.video_translation.model_config") as model, \
                         patch("video_audio_translator.video_translation.ensure_packages") as setup, \
                         patch("builtins.input") as prompt:
                        with self.assertRaisesRegex(ValueError, "Review image folder already contains files"):
                            run_video_translation(args)
                        model.assert_not_called()
                        setup.assert_not_called()
                        prompt.assert_not_called()
                    self.assertEqual(existing.read_bytes(), b"keep")
                    self.assertFalse((root / "custom.json").exists())

    def test_review_folder_allows_empty_missing_or_explicit_overwrite(self):
        for state, flags in (("missing", []), ("empty", []), ("nonempty", ["--overwrite"])):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                media = root / "movie.mp4"
                media.write_bytes(b"source")
                review = root / "custom.review"
                if state != "missing":
                    review.mkdir()
                if state == "nonempty":
                    (review / "unrelated.txt").write_bytes(b"keep")
                args = build_parser().parse_args([
                    "translate-video-text", "--input", str(media), "--stop-after", "ocr",
                    "--ocr-output", str(root / "custom.json"), *flags])
                with patch("video_audio_translator.video_translation.model_config",
                           side_effect=RuntimeError("reached model setup")):
                    with self.assertRaisesRegex(RuntimeError, "reached model setup"):
                        run_video_translation(args)


@unittest.skipUnless(MEDIA_AVAILABLE, "Install video-text dependencies to run media checks")
class MediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.media = self.root/"source.mp4"
        self.audio = self.root/"narration.m4a"
        self.font = "C:/Windows/Fonts/arial.ttf"
        if not Path(self.font).exists():
            self.font = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
        self.args = build_parser().parse_args(["translate-video-text", "--input", str(self.media), "--target-language", "en",
                                              "--overwrite", "--auto-install", "false", "--font", self.font])
        self.args.invocation = ["translate-video-text"]
        # Media/render tests isolate the external post-OCR correction stage.
        self.args.ocr_auto_reject = self.args.ocr_auto_correct = False
        self.args.ocr_intelligent_phrase_merge = False
        self.args.ocr_scan_workers = 1  # In-process OCR doubles exercise the serial scanner.
        self.args.render_threads = 1  # Baseline media tests; explicit process parity is exercised separately.
        # General media tests need no spellchecker package or downloaded dictionaries.
        dictionary = SimpleNamespace(accepts=lambda word: wordfreq.zipf_frequency(word, "de") >= 2)
        patcher = patch("video_audio_translator.visual_dictionary.DictionaryReview.dictionary", return_value=dictionary)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.temp.cleanup()

    def test_auto_concat_preserves_raw_evidence_and_can_be_disabled_using_same_cache(self):
        self.create_media()
        model = {"backend":"fake", "directory":str(self.root), "files":[]}
        class OCR:
            dependencies, options, configuration, calls = {}, {}, {}, 0
            def __init__(self, *args): pass
            @staticmethod
            def validate_model(path): pass
            @staticmethod
            def recognize(image):
                OCR.calls += 1
                return [{"text":"Ladu n g", "confidence":0.99,
                         "polygon":[[20,20],[180,20],[180,50],[20,50]]}]
        path = self.root/"concat.json"
        with patch("video_audio_translator.video_translation.backend_class", return_value=OCR), \
             patch("video_audio_translator.video_translation.ensure_model"):
            document = analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, {})
            calls = OCR.calls
            track = document["tracks"][0]
            self.assertEqual(track["text"], "Ladung")
            self.assertEqual(track["raw_text"], "Ladu n g")
            self.assertEqual(track["dictionary_review"]["text"], "Ladung")
            self.assertEqual(track["dictionary_review"]["coverage_percent"], 100)
            frame_ocr = document["frame_ocr"]
            self.assertEqual(frame_ocr["version"], 1)
            self.assertEqual(len(frame_ocr["frames"]), document["processing"]["stats"]["samples"])
            self.assertTrue(all(frame["raw_text"] == "Ladu n g" for frame in frame_ocr["frames"]))
            self.assertTrue(all(frame["raw_text_length"] == 8 for frame in frame_ocr["frames"]))
            self.assertTrue(any(item["reason"] == "auto-concat" for item in track["suggestions"]))
            self.args.ocr_auto_concat = False
            disabled = analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, {})
            self.assertEqual(disabled["tracks"][0]["text"], "Ladu n g")
            self.assertIn("low-dictionary-coverage", disabled["tracks"][0]["review_reasons"])
            self.assertEqual(disabled["frame_ocr"], frame_ocr)
            self.assertEqual(OCR.calls, calls)

    def test_interrupted_ocr_resumes_without_overwriting_review_images(self):
        self.create_media(audio_tracks=0)
        self.args.stop_after = "ocr"
        self.args.overwrite = False
        path = self.args.ocr_output = self.root / "custom.json"
        model = {"backend": "fake", "directory": str(self.root / "model"), "files": [], "languages": ["de"]}

        class OCR:
            dependencies, options, configuration = {}, {}, {}
            validate_model = staticmethod(lambda path: None)
            recognize = staticmethod(lambda image: [{
                "text": "Temperatur", "confidence": 0.99,
                "polygon": [[35, 65], [205, 65], [205, 98], [35, 98]],
            }])

            def __init__(self, *args):
                pass

        with patch("video_audio_translator.video_translation.model_config", return_value=model), \
             patch("video_audio_translator.video_translation.backend_class", return_value=OCR), \
             patch("video_audio_translator.video_translation.ensure_model"):
            with patch("video_audio_translator.visual_merge_cli.auto_merge_document", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    run_video_translation(self.args)
            self.assertFalse(path.exists())
            checkpoint = path.with_suffix('.ocr-scan.json.gz')
            self.assertTrue(checkpoint.is_file())
            from video_audio_translator.video_translation import load_json
            legacy = path.with_suffix('.ocr-scan.json')
            legacy.write_text(json.dumps(load_json(checkpoint)), encoding='utf-8')
            checkpoint.unlink()
            with patch('av.open', side_effect=AssertionError('Completed scan decoded the video again')), \
                 patch('video_audio_translator.video_translation.save_json', side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    run_video_translation(self.args)
            images = path.with_suffix(".review")
            original = next(images.glob("*.jpg"))
            original.write_bytes(original.read_bytes() + b"preserve this image")
            before = original.read_bytes()
            missing = next(images.glob("*.png"))
            missing.unlink()

            self.args.resume = False
            with self.assertRaisesRegex(ValueError, "Review image folder already contains files"):
                run_video_translation(self.args)

            self.args.resume = True
            with patch.object(OCR, "recognize", side_effect=AssertionError("OCR cache was not reused")):
                self.assertEqual(run_video_translation(self.args), 0)
            self.assertEqual(original.read_bytes(), before)
            self.assertTrue(missing.is_file())
            self.assertGreater(json.loads(path.read_bytes())["processing"]["stats"]["cached_samples"], 0)

    def test_partial_ocr_checkpoint_resumes_tracking_from_saved_sample(self):
        from video_audio_translator import video_translation as visual

        self.create_media(audio_tracks=0)
        self.args.video_translation_interval = .4
        model = {'backend': 'fake', 'files': []}

        class OCR:
            dependencies, options, configuration = {}, {}, {}
            validate_model = staticmethod(lambda path: None)

            def __init__(self, *args):
                pass

            def recognize(self, image):
                return [{'text': 'Temperatur', 'confidence': .99,
                         'polygon': [[35, 65], [205, 65], [205, 98], [35, 98]]}]

        path = self.root / 'partial.json'
        save = visual.save_ocr_scan

        def interrupt(*args, resume_state=None):
            save(*args, resume_state=resume_state)
            if resume_state is not None and resume_state['milestone'] >= 30:
                raise KeyboardInterrupt

        with patch.object(visual, 'backend_class', return_value=OCR), patch.object(visual, 'ensure_model'):
            baseline = analyze_video(self.args, self.media, self.root / 'baseline.json', model, self.root, DEFAULTS, {})
            with patch.object(visual, 'save_ocr_scan', side_effect=interrupt):
                with self.assertRaises(KeyboardInterrupt):
                    analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, {}, scan_checkpoint=True)
            from video_audio_translator.video_translation import load_json
            saved = load_json(path.with_suffix('.ocr-scan.json.gz'))
            self.assertEqual(saved['resume_state']['milestone'], 30)
            self.assertFalse(path.exists())
            with redirect_stderr(io.StringIO()) as progress:
                resumed = analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, {}, scan_checkpoint=True)
            self.assertRegex(progress.getvalue().splitlines()[0], r'^ *30%.*Resumed checkpoint')
        for key in ('tracks', 'frame_ocr', 'source'):
            self.assertEqual(resumed[key], baseline[key])
        self.assertEqual(resumed['processing']['stats'], baseline['processing']['stats'])
        self.assertNotIn('resume_state', load_json(path.with_suffix('.ocr-scan.json.gz')))

    def create_media(self, audio_tracks=2, moving=False):
        """Nonzero video/audio origin catches accidental timestamp rebasing."""
        with av.open(str(self.media), "w") as out:
            video = out.add_stream("libx264", rate=25)
            video.width, video.height, video.pix_fmt = 320, 180, "yuv420p"
            video.codec_context.time_base = Fraction(1,25)
            audio = [out.add_stream("aac", rate=24000) for _ in range(audio_tracks)]
            for index, stream in enumerate(audio):
                stream.codec_context.layout = "mono"
                stream.metadata["handler_name"] = f"original-{index}"
            packets = []
            font = ImageFont.truetype(self.font, 32)
            for index in range(100):
                image = Image.new("RGB", (320, 180), (25,25,25) if index < 75 else (240,240,240))
                if index < 75:
                    ImageDraw.Draw(image).text((35 + (index*0.8 if moving else 0),60), "Temperatur", fill="white", font=font)
                frame = av.VideoFrame.from_image(image)
                frame.pts, frame.time_base = index+50, Fraction(1,25)
                packets.extend(video.encode(frame))
            packets.extend(video.encode())
            for stream in audio:
                for start in range(0, 96000, 1024):
                    length = min(1024,96000-start)
                    samples = (np.sin(np.arange(length)*0.1)*0.05).astype("float32").reshape(1,-1)
                    frame = av.AudioFrame.from_ndarray(samples, format="fltp", layout="mono")
                    frame.sample_rate, frame.time_base, frame.pts = 24000, Fraction(1,24000), start+48000
                    packets.extend(stream.encode(frame))
                packets.extend(stream.encode())
            for packet in sorted(packets, key=lambda p: p.dts*p.time_base):
                out.mux(packet)
        with av.open(str(self.audio), "w") as out:
            stream = out.add_stream("aac", rate=24000)
            stream.codec_context.layout = "mono"
            for start in range(0,96000,1024):
                frame = av.AudioFrame.from_ndarray(np.zeros((1,min(1024,96000-start)), dtype="float32"),
                                                  format="fltp", layout="mono")
                frame.sample_rate, frame.time_base, frame.pts = 24000, Fraction(1,24000), start
                for packet in stream.encode(frame):
                    out.mux(packet)
            for packet in stream.encode():
                out.mux(packet)

    def document(self):
        from video_audio_translator.checkpoints import file_identity
        return {"schema_version": "1.0", "kind": "visual-text", "stage": "translated", "source_language": "de",
                "target_language": "en", "processing": {},
                "source": {**file_identity(self.media), "width": 320, "height": 180, "video_stream": 0,
                           "time_origin": 2.0, "duration": 4.0, "preview_seconds": None},
                "tracks": [{"id": "text-1", "start": 0, "end": 3, "bbox": [32, 58, 210, 98],
                            "polygon": [[32,58],[210,58],[210,98],[32,98]], "confidence": 0.99,
                            "text": "Temperatur", "translated_text": "Temperature", "raw_text": "Temperatur",
                            "reviewed": True, "enabled": True, "review_reasons": [], "line_count": 1,
                            "style": {"background": [25,25,25], "foreground": [255,255,255]}}]}

    def test_outside_border_median_ignores_lettering_without_classifying_background(self):
        image = Image.new("RGB", (320,180), (25,25,25))
        polygon = [[50,50],[250,50],[250,95],[50,95]]
        ImageDraw.Draw(image).rectangle((50,50,250,95), fill="white")
        style = estimate_background(image, polygon, DEFAULTS)
        self.assertEqual(style["background"], [25,25,25])
        self.assertEqual(style["method"], "outside-border-median-3x3")
        self.assertNotIn("flat", style)
        self.assertGreater(style["contrast"], 4.5)
        pixels = np.random.default_rng(4).integers(0,256,(180,320,3),dtype=np.uint8)
        self.assertNotIn("flat", estimate_background(Image.fromarray(pixels), polygon, DEFAULTS))

    def test_real_renderer_integrated_audio_preserves_timeline_and_original_other_track(self):
        from video_audio_translator.visual_render import preflight_render, render_video
        self.create_media()
        self.args.translated_audio = self.audio
        self.args.audio_stream = 0
        destination = self.root/"translated.mp4"
        document = self.document()
        preflight_render(self.args, self.media, DEFAULTS)
        render_video(self.args, self.media, destination, document, DEFAULTS)
        with av.open(str(destination)) as container:
            self.assertEqual(len(container.streams.audio), 2)
            self.assertEqual(container.streams.audio[1].metadata["handler_name"], "original-1")
            self.assertEqual(container.streams.audio[0].metadata["language"], "eng")
            frames = list(container.decode(video=0))
            self.assertEqual(len(frames),100)
            self.assertAlmostEqual(float(frames[0].pts*frames[0].time_base), 2.0, places=3)
            # All consecutive frames use the same overlay, with no sampled-frame holes.
            for frame in frames[:75]:
                image = frame.to_ndarray(format="rgb24")
                self.assertGreater(image[60:98,32:210].max(), 180)
            self.assertGreater(frames[76].to_ndarray(format="rgb24").mean(), 220)
        report = json.loads(destination.with_suffix(".render.json").read_text())
        self.assertTrue(report["tracks"][0]["rendered"])

    def test_parallel_renderer_matches_serial_pixels_timing_and_layout_reports(self):
        from video_audio_translator.visual_render import preflight_render, render_video
        self.create_media()
        self.args.translated_audio = self.audio
        self.args.audio_stream = 0
        document = self.document()
        document["tracks"][0].update(sample_background=True, end=4)
        other = copy.deepcopy(document["tracks"][0])
        other.update(id="overlap", bbox=[60, 80, 230, 120],
                     polygon=[[60,80],[230,80],[230,120],[60,120]],
                     translated_text="Second label", hidden_spans=[{"start": 1, "end": 2}])
        document["tracks"].append(other)
        original = copy.deepcopy(document)
        results = []
        settings = {**DEFAULTS, "crf": 0}
        for threads in (1, 4, 8, None):
            self.args.render_threads = threads
            destination = self.root / f"threads-{threads}.mp4"
            preflight_render(self.args, self.media, settings)
            errors = io.StringIO()
            with redirect_stderr(errors):
                render_video(self.args, self.media, destination, document, settings)
            self.assertNotIn("Preparing visual text", errors.getvalue())
            with av.open(str(destination)) as container:
                self.assertEqual(len(container.streams.audio), 2)
                frames = [(frame.pts * frame.time_base, frame.to_ndarray(format="rgb24"))
                          for frame in container.decode(video=0)]
            report = json.loads(destination.with_suffix(".render.json").read_text())
            from video_audio_translator.render_threads import render_thread_count
            self.assertEqual(report["render_threads"], render_thread_count(threads))
            results.append((frames, report))
        for frames, report in results[1:]:
            self.assertEqual(len(frames), len(results[0][0]))
            for (timestamp, pixels), (expected_time, expected_pixels) in zip(frames, results[0][0]):
                self.assertEqual(timestamp, expected_time)
                np.testing.assert_array_equal(pixels, expected_pixels)
            for field in ("overlap_layouts", "tracks", "frames", "text_motion"):
                self.assertEqual(report[field], results[0][1][field])
        self.assertEqual(document, original)

    def test_parallel_worker_failure_does_not_publish_outputs(self):
        from video_audio_translator.visual_render import preflight_render, render_video
        self.create_media(audio_tracks=0)
        self.args.render_threads = 1  # This test injects a local monkeypatch; subprocess faults are tested separately.
        destination = self.root / "worker-failure.mp4"
        document = self.document()
        preflight_render(self.args, self.media, DEFAULTS)
        with patch("video_audio_translator.visual_render.frame_sampled_tracks", side_effect=RuntimeError("Worker failed")):
            with self.assertRaisesRegex(RuntimeError, "Worker failed"):
                render_video(self.args, self.media, destination, document, DEFAULTS)
        self.assertFalse(destination.exists())
        self.assertFalse(destination.with_suffix(".render.json").exists())
        self.assertFalse(list(self.root.glob(".*worker-failure*.tmp")))

    def test_real_renderer_samples_changing_frame_background(self):
        from video_audio_translator.visual_render import preflight_render, render_video
        self.create_media(audio_tracks=0)
        document = self.document()
        track = document["tracks"][0]
        track.update(sample_background=True, end=4)
        track["style"]["background"] = [255, 0, 0]
        destination = self.root / "sampled.mp4"
        preflight_render(self.args, self.media, DEFAULTS)
        render_video(self.args, self.media, destination, document, DEFAULTS)
        with av.open(str(destination)) as container:
            images = [frame.to_ndarray(format="rgb24") for frame in container.decode(video=0)]
        for index, expected in ((10, 25), (90, 240)):
            self.assertTrue(np.all(np.abs(images[index][55, 29].astype(int) - expected) < 15))
        self.assertLess(images[90][60:98, 32:210].min(), 80)
        self.assertEqual(track["style"]["background"], [255, 0, 0])
        report = json.loads(destination.with_suffix(".render.json").read_text())
        self.assertEqual(report["tracks"][0]["background_sampling"], "per-frame")

    def test_export_and_review_share_overlap_positions_and_keep_source_geometry(self):
        from collections import OrderedDict
        from video_audio_translator.visual_render import preflight_render, render_video
        from video_audio_translator.visual_review_render import FinalTextPreview
        from video_audio_translator.visual_overlap import compose_patches
        self.create_media(audio_tracks=0)
        self.args.render_threads = 1  # Capture a local compositor call; process parity has separate coverage.
        document = self.document()
        other = copy.deepcopy(document["tracks"][0])
        other.update(id="lower", bbox=[60,80,230,120],
                     polygon=[[60,80],[230,80],[230,120],[60,120]], translated_text="Second label")
        document["tracks"].append(other)
        original = copy.deepcopy(document)
        destination = self.root/"rearranged.mp4"
        preflight_render(self.args,self.media,DEFAULTS)
        captured = []
        def compose(image, prepared, dimensions, minimum, **kwargs):
            result, diagnostics = compose_patches(image,prepared,dimensions,minimum,**kwargs)
            if not captured:
                captured.append((image.copy(),result.copy(),diagnostics))
            return result, diagnostics
        with patch("video_audio_translator.visual_render.compose_patches", side_effect=compose):
            render_video(self.args,self.media,destination,document,DEFAULTS)
        report = json.loads(destination.with_suffix(".render.json").read_text())
        plans = report["overlap_layouts"]
        self.assertTrue(any(p["moved"] for p in plans[0]["placements"]))
        self.assertFalse(plans[0]["remaining_overlaps"])
        preview = FinalTextPreview.__new__(FinalTextPreview)
        preview.cache,preview.cache_bytes = OrderedDict(),0
        frame, expected, diagnostics = captured[0]
        actual, note = preview._render(frame,document["tracks"],frame.size,DEFAULTS,"sample.jpg",0)
        self.assertEqual(actual.tobytes(),expected.tobytes())
        self.assertNotIn("Remaining overlaps",note)
        self.assertEqual(document,original)

    def test_grouped_renderer_samples_only_simultaneous_overlaps(self):
        from video_audio_translator.visual_render import preflight_render, render_video
        self.create_media(audio_tracks=0)
        document = self.document()
        track = document["tracks"][0]
        track.update(end=4)
        track["style"]["background"] = [255, 0, 0]
        other = copy.deepcopy(track)
        other.update(id="overlapping", start=2, end=3)
        document["tracks"].append(other)
        preflight_render(self.args, self.media, DEFAULTS)
        for mode in ("grouped", "single"):
            self.args.text_background_sampling = mode
            destination = self.root / f"{mode}.mp4"
            render_video(self.args, self.media, destination, document, DEFAULTS)
            with av.open(str(destination)) as container:
                images = [frame.to_ndarray(format="rgb24") for frame in container.decode(video=0)]
            for index in (10, 90):
                self.assertGreater(int(images[index][57, 31, 0]), 220)
                self.assertLess(int(images[index][57, 31, 1]), 30)
            expected = [25, 25, 25] if mode == "grouped" else [255, 0, 0]
            self.assertTrue(np.all(np.abs(images[60][57, 31].astype(int) - expected) < 35))
            report = json.loads(destination.with_suffix(".render.json").read_text())
            self.assertEqual(report["text_background_sampling"], mode)

    def test_render_review_filter_preserves_flags_and_records_policy(self):
        from video_audio_translator.visual_render import preflight_render, render_video
        self.create_media(audio_tracks=0)
        document = self.document()
        document["tracks"][0].update(reviewed=False, review_reasons=["low-confidence"])
        original = copy.deepcopy(document)
        preflight_render(self.args, self.media, DEFAULTS)
        for hide in (False, True):
            self.args.hide_text_for_review = hide
            destination = self.root / f"review-filter-{hide}.mp4"
            render_video(self.args, self.media, destination, document, DEFAULTS)
            report = json.loads(destination.with_suffix(".render.json").read_text())
            self.assertEqual(report["hide_text_for_review"], hide)
            self.assertEqual(report["tracks"][0]["rendered"], not hide)
            self.assertEqual(document, original)

    def test_render_only_does_not_initialize_ocr_or_translation(self):
        self.create_media(audio_tracks=0)
        document = self.document()
        translated = self.root/"visual.en.json"
        save_json(translated, document, True)
        self.args.skip = ["ocr", "translate"]
        self.args.translation_output = translated
        self.args.output = self.root/"render-only.mp4"
        with patch("video_audio_translator.video_translation.ensure_model") as setup:
            run_video_translation(self.args)
            setup.assert_not_called()
        self.assertTrue(self.args.output.is_file())

    def test_pipeline_ocr_checkpoint_resumes_quality_without_overwrite_prompt_or_scan(self):
        from video_audio_translator.checkpoints import file_identity
        from video_audio_translator.visual_ocr_quality import rejection_settings

        self.media.touch()
        path = self.root / "saved-ocr.json"
        document = self.document()
        document.update(stage="ocr", target_language=None)
        document["processing"]["ocr_auto_reject"] = dict(enabled=True, thresholds=rejection_settings({}))
        save_json(path, document, True)
        self.args.ocr_output = path
        self.args.stop_after = "ocr"
        self.args.source_language = "de"
        self.args.overwrite = None
        self.args.ocr_auto_reject = self.args.ocr_auto_correct = True
        self.args._ocr_quality_resume = file_identity(path)
        self.args.pipeline_artifact_complete = Mock()
        with patch("video_audio_translator.video_translation.analyze_video") as scan, \
                patch("video_audio_translator.visual_ocr_quality.process_ocr_quality", return_value=document) as quality, \
                patch("builtins.input", side_effect=AssertionError("unexpected overwrite prompt")):
            self.assertEqual(run_video_translation(self.args), 0)
        scan.assert_not_called()
        self.assertEqual(quality.call_args.args[0]["stage"], "ocr")
        self.assertTrue(quality.call_args.kwargs["rejection_saved"])
        self.args.pipeline_artifact_complete.assert_called_once()

    def test_visual_json_input_translates_without_original_video_and_inherits_saved_range(self):
        self.create_media(audio_tracks=0)
        document = self.document()
        document["source"].update(time_range={"start": 10, "end": 14, "is_partial": True}, media_duration_seconds=100)
        folder = self.root / "reviewed"
        folder.mkdir()
        source = folder / "custom.visual.en.json"
        save_json(source, document, True)
        before = source.read_bytes()
        self.media.unlink()
        self.args.input, self.args.stop_after = source, "translate"
        self.args.target_language = "fr"
        def translate(args, data, *rest):
            self.assertIn("ocr", args.skip)
            self.assertEqual((args.range_from, args.range_to), (10, 14))
            result = copy.deepcopy(data)
            result.update(stage="translated", target_language="fr")
            for track in result["tracks"]:
                track["translated_text"] = "Température"
            return result
        with patch("video_audio_translator.video_translation.translation_plans", return_value={}), \
                patch("video_audio_translator.video_translation.translate_tracks", side_effect=translate), \
                patch("video_audio_translator.video_translation.analyze_video") as ocr, \
                patch("video_audio_translator.video_translation.ensure_packages") as dependencies, \
                patch("video_audio_translator.media.media_duration", side_effect=AssertionError("No video access")):
            self.assertEqual(run_video_translation(self.args), 0)
            ocr.assert_not_called()
            dependencies.assert_not_called()
        self.assertTrue((folder / "source.fr.visuals.10-14.json.gz").is_file())
        self.assertEqual(source.read_bytes(), before)

    def test_visual_json_input_render_only_and_conflicting_source_selector(self):
        self.create_media(audio_tracks=0)
        source = self.root / "visual.en.json"
        save_json(source, self.document(), True)
        self.args.input, self.args.skip = source, ["translate"]
        self.args.output = self.root / "json-render.mp4"
        with patch("video_audio_translator.video_translation.ensure_model") as setup:
            self.assertEqual(run_video_translation(self.args), 0)
            setup.assert_not_called()
        self.assertTrue(self.args.output.is_file())
        self.args.ocr_output = self.root / "other.json"
        with self.assertRaisesRegex(ValueError, "same JSON"):
            run_video_translation(self.args)

    def test_visual_json_input_rejects_nonvisual_json(self):
        source = self.root / "transcript.json"
        source.write_text(json.dumps({"schema_version": "1.0", "segments": []}), encoding="utf-8")
        self.args.input = source
        with self.assertRaisesRegex(ValueError, "visual-text"):
            run_video_translation(self.args)

    def test_retained_outdated_translation_is_rendered_after_source_acceptance(self):
        from video_audio_translator.visual_render import preflight_render, render_video
        self.create_media(audio_tracks=0)
        document = self.document()
        document['tracks'][0]['translation_outdated'] = True
        document['tracks'][0]['translation_status'] = 'needs-translation'
        destination = self.root / 'outdated.mp4'
        preflight_render(self.args, self.media, DEFAULTS)
        from video_audio_translator.visual_render import make_patch
        with patch('video_audio_translator.visual_render.make_patch', wraps=make_patch) as draw:
            render_video(self.args, self.media, destination, document, DEFAULTS)
            draw.assert_called_once()
        report = json.loads(destination.with_suffix('.render.json').read_text(encoding='utf-8'))
        self.assertTrue(report['tracks'][0]['rendered'])
        self.assertTrue(document['tracks'][0]['translation_outdated'])

    def test_overlap_does_not_suppress_video_overlay_during_feature_test(self):
        from video_audio_translator.visual_render import preflight_render, render_video
        self.create_media(audio_tracks=0)
        document = self.document()
        track = document["tracks"][0]
        track["style"]["background"] = [200, 20, 20]
        blocker = copy.deepcopy(track)
        blocker.update(id="later-block", start=1, end=2, enabled=False)
        document["tracks"].append(blocker)
        destination = self.root / "partial-overlap.mp4"
        preflight_render(self.args, self.media, DEFAULTS)
        render_video(self.args, self.media, destination, document, DEFAULTS)
        with av.open(str(destination)) as container:
            images = [frame.to_ndarray(format="rgb24") for frame in container.decode(video=0)]
        for index in (12, 37, 62):
            pixel = images[index][55, 29]
            self.assertGreater(int(pixel[0]), 130)
            self.assertLess(int(pixel[1]), 100)
        report = json.loads(destination.with_suffix(".render.json").read_text())
        rendered = report["tracks"][0]
        self.assertTrue(rendered["rendered"])
        self.assertNotIn("blocked_intervals", rendered)

    def test_review_frame_policies_keep_ocr_and_crops_and_save_selected_parents(self):
        from video_audio_translator.visual_frame_similarity import group_similar_frames
        from video_audio_translator.visual_review_frames import save_parent_review_frames
        self.create_media(audio_tracks=0)
        model = {"backend": "fake", "directory": str(self.root), "files": []}
        class OCR:
            options, dependencies, configuration = {}, {}, {}
            def __init__(self, *args): pass
            @staticmethod
            def validate_model(path): pass
            @staticmethod
            def recognize(image):
                return [{"text": "Temperatur", "confidence": 0.99,
                         "polygon": [[35,65],[205,65],[205,98],[35,98]]}]
        documents = []
        for mode in ("all", "parent", "none"):
            with self.subTest(mode=mode):
                self.args.ocr_save_review_frames = mode
                path = self.root/(mode + ".json")
                with patch("video_audio_translator.video_translation.backend_class", return_value=OCR), \
                     patch("video_audio_translator.video_translation.ensure_model"):
                    doc = analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, {})
                self.assertEqual(doc["processing"]["ocr_save_review_frames"], mode)
                doc = group_similar_frames(doc, lookahead_seconds=2, parent_position=2)
                folder = path.with_suffix(".review")
                self.assertTrue(list(folder.glob("*.png")))
                if mode == "parent":
                    self.assertFalse(list(folder.glob("*.jpg")))
                    save_parent_review_frames(doc, self.media, folder)
                    children = {name for group in doc["processing"]["visual_review"]["similar_frame_groups"]
                                for name in group["child_frames"]}
                    expected = {record["id"] + ".jpg" for record in doc["frame_ocr"]["frames"]} - children
                    self.assertTrue(children)
                    self.assertEqual({file.name for file in folder.glob("*.jpg")}, expected)
                    for record in doc["frame_ocr"]["frames"]:
                        self.assertEqual(bool(record["image"]), record["id"] + ".jpg" in expected)
                    for track in doc["tracks"]:
                        for observation in track["observations"]:
                            if observation["sample_image"]:
                                self.assertEqual(Path(observation["sample_image"]).name, observation["sample_image"])
                                self.assertTrue((folder / observation["sample_image"]).is_file())
                elif mode == "none":
                    self.assertFalse(list(folder.glob("*.jpg")))
                    self.assertTrue(all(record["image"] is None for record in doc["frame_ocr"]["frames"]))
                    self.assertTrue(all(track["review_image"] is None for track in doc["tracks"]))
                else:
                    self.assertTrue(list(folder.glob("*.jpg")))
                documents.append(doc)
        for doc in documents[1:]:
            self.assertEqual([(t["text"], t["start"], t["end"]) for t in doc["tracks"]],
                             [(t["text"], t["start"], t["end"]) for t in documents[0]["tracks"]])

    def test_analyze_static_track_merges_samples_and_stops_at_scene_cut(self):
        self.create_media(audio_tracks=0)
        model = {"backend": "fake", "directory": str(self.root), "files": []}
        class OCR:
            options, dependencies, configuration = {}, {}, {}
            calls = 0
            @classmethod
            def validate_model(cls, path):
                pass
            def __init__(self, *args):
                pass
            def recognize(self, image):
                OCR.calls += 1
                if np.asarray(image).mean() > 100:
                    return []
                return [{"text": "Temperatur", "confidence": 0.99,
                         "polygon": [[35,65],[205,65],[205,98],[35,98]]}]
        path = self.root/"ocr.json"
        with patch("video_audio_translator.video_translation.backend_class", return_value=OCR), \
             patch("video_audio_translator.video_translation.ensure_model"):
            document = analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, {})
            first_calls = OCR.calls
            self.assertEqual(len(document["tracks"]),1)
            self.assertAlmostEqual(document["tracks"][0]["end"], 3.0, delta=0.15)
            self.assertEqual(len(document["tracks"][0]["observations"]),3)
            self.assertLess(first_calls,4)
            analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, {})
            self.assertEqual(OCR.calls, first_calls)
        save_json(path, document, True)
        load_visual(path, self.media, "de")

    def test_translation_reuses_unique_labels_and_does_not_join_across_positions(self):
        self.create_media(audio_tracks=0)
        doc = self.document()
        doc["tracks"].append(copy.deepcopy(doc["tracks"][0]))
        doc["tracks"][1]["id"] = "text-2"
        class Translator:
            name = "fake"
            configuration, dependencies = {}, {}
            options = {}
            calls = []
            def __init__(self, *args, **kwargs):
                self.settings = {"max_input_tokens": 100}
            @classmethod
            def validate_model(cls, path):
                pass
            def token_count(self, text):
                return len(text.split())
            def translate_batch(self, texts):
                self.calls.append(texts)
                return ["&lt; &lt; Temperature &gt; &gt;" for _ in texts]
        model = {"backend": "fake", "files": []}
        with patch("video_audio_translator.video_translation.backend_class", return_value=Translator), \
             patch("video_audio_translator.video_translation.ensure_model"), \
             patch("video_audio_translator.dependencies.ensure_dependencies"):
            model_path = self.root/"model"
            model_path.mkdir()
            out = self.root/"translated.json"
            result = translate_tracks(self.args, doc, out, model, model_path)
            self.assertEqual(Translator.calls, [["Temperatur"]])
            self.assertEqual([t["translated_text"] for t in result["tracks"]], ["« Temperature »"]*2)
            self.assertEqual([t['translation_model_text'] for t in result['tracks']], ['&lt; &lt; Temperature &gt; &gt;']*2)
            translate_tracks(self.args, doc, out, model, model_path)
            self.assertEqual(len(Translator.calls),1)
            config = self.root/'cleanup-config.json'
            config.write_text(json.dumps({'translation-cleanup': {'fixed': [], 'regex': []}}), encoding='utf-8')
            self.args.config_path = config
            raw_again = translate_tracks(self.args, doc, out, model, model_path)
            self.assertEqual(raw_again['tracks'][0]['translated_text'], '&lt; &lt; Temperature &gt; &gt;')
            self.assertEqual(len(Translator.calls), 1)

    def test_split_warnings_identify_regions_and_survive_cached_resume(self):
        from contextlib import redirect_stdout
        from video_audio_translator.backends.marian import MarianBackend
        from video_audio_translator.stage_warnings import warning_stage, attach_warnings
        self.create_media(audio_tracks=0)
        document = self.document()
        document["tracks"][0]["text"] = "First second third fourth"
        document["tracks"].append(dict(copy.deepcopy(document["tracks"][0]), id="text-2"))

        class Translator(MarianBackend):
            configuration, dependencies, options = {}, {}, {}
            calls = 0
            def __init__(self, *args, **kwargs):
                self.settings = {"max_input_tokens": 100, "max_new_tokens": 4}
            @classmethod
            def validate_model(cls, path):
                pass
            def token_count(self, text):
                return len(text.split())
            def _translate_once(self, texts):
                Translator.calls += 1
                return [text.upper() for text in texts], [i for i, text in enumerate(texts) if len(text.split()) > 2]

        output = self.root / "split.json"
        model_path = self.root / "split-model"
        model_path.mkdir()
        @warning_stage("translate-video-text")
        def execute(args):
            result = translate_tracks(args, document, output, {"backend": "fake", "files": []}, model_path)
            save_json(output, attach_warnings(result), True)
            args.result_translation_json = output
            return 0

        with patch("video_audio_translator.video_translation.backend_class", return_value=Translator), \
                patch("video_audio_translator.video_translation.ensure_model"), \
                patch("video_audio_translator.dependencies.ensure_dependencies"):
            for iteration in range(2):
                errors = io.StringIO()
                with redirect_stdout(io.StringIO()), redirect_stderr(errors):
                    self.assertEqual(execute(self.args), 0)
                result = json.loads(output.read_text(encoding="utf-8"))
                records = result["processing"]["warnings"]["translate-video-text"]
                self.assertEqual(len(records), 1)
                record = records[0]
                self.assertEqual(record["code"], "TRANSLATION_SPLIT_FOR_TOKEN_LIMIT")
                self.assertEqual(record["source_text"], "First second third fourth")
                self.assertEqual(record["source_track_ids"], ["text-1", "text-2"])
                self.assertEqual(record["source_chunks"], ["First second", "third fourth"])
                self.assertEqual(record["source_start"], 0)
                self.assertEqual(record["source_end"], 3)
                self.assertIn("regions text-1, text-2", errors.getvalue())
                self.assertLess(errors.getvalue().index("100%"), errors.getvalue().index("WARNING SUMMARY"))
                self.assertNotIn("Warning [TRANSLATION_SPLIT", errors.getvalue())
                self.assertEqual(Translator.calls, 2)  # Cached second run performs no inference.

    def test_reviewed_translated_json_can_be_retranslated_from_source_to_new_target(self):
        from video_audio_translator.visual_review import ReviewSession
        self.create_media(audio_tracks=0)
        doc = self.document()
        original = self.root/"reviewed.en.json"
        # An old English result becomes the authoritative reviewed source.
        disabled = copy.deepcopy(doc["tracks"][0])
        disabled.update(id="rejected", enabled=False, translated_text="old English rejected")
        unclear = copy.deepcopy(doc["tracks"][0])
        unclear.update(id="unclear", reviewed=False, review_reasons=["low-confidence"], translated_text="old English unclear")
        doc["tracks"].extend([disabled, unclear])
        save_json(original, doc, True)
        ReviewSession(original).decide(doc["tracks"][0]["id"], "accepted", "Die Sonne", language="de")
        reviewed_bytes = original.read_bytes()
        self.args.skip = ["ocr"]
        self.args.stop_after = "translate"
        self.args.target_language = "fr"
        self.args.ocr_output = original
        self.args.hide_text_for_review = True
        self.args.translation_output = self.root/"new.fr.json"
        self.args.translate_rejected = True  # This test explicitly retranslates the rejected source too.
        class Translator:
            name = "fake"
            configuration, dependencies, options = {}, {}, {}
            calls = []
            def __init__(self, *args, **kwargs):
                self.settings = {"max_input_tokens": 100}
            @classmethod
            def validate_model(cls, path):
                pass
            def token_count(self, text):
                return len(text.split())
            def translate_batch(self, texts):
                self.calls.append(texts)
                return ["Le Soleil" for _ in texts]
        model_path = self.root/"model"
        model_path.mkdir()
        with patch("video_audio_translator.video_translation.translation_plans", return_value={"de": ({"backend":"fake"}, model_path)}), \
             patch("video_audio_translator.video_translation.backend_class", return_value=Translator), \
             patch("video_audio_translator.video_translation.ensure_model"), \
             patch("video_audio_translator.dependencies.ensure_dependencies"):
            run_video_translation(self.args)
        result = load_visual(self.args.translation_output, self.media, "de", "fr")
        self.assertEqual(Translator.calls, [["Die Sonne", "Temperatur"]])
        self.assertEqual(result["tracks"][0]["translated_text"], "Le Soleil")
        self.assertEqual(result["tracks"][0]["text"], "Die Sonne")
        self.assertEqual(result["tracks"][0]["raw_text"], doc["tracks"][0].get("raw_text", doc["tracks"][0]["text"]))
        self.assertEqual(result["tracks"][1]["translated_text"], "Le Soleil")
        self.assertNotIn("translated_text", result["tracks"][2])
        self.assertEqual(original.read_bytes(), reviewed_bytes)

        self.args.hide_text_for_review = False
        with patch("video_audio_translator.video_translation.translation_plans", return_value={"de": ({"backend":"fake"}, model_path)}), \
             patch("video_audio_translator.video_translation.backend_class", return_value=Translator), \
             patch("video_audio_translator.video_translation.ensure_model"), \
             patch("video_audio_translator.dependencies.ensure_dependencies"):
            run_video_translation(self.args)
        result = load_visual(self.args.translation_output, self.media, "de", "fr")
        self.assertEqual(result["tracks"][1]["translated_text"], "Le Soleil")
        self.assertEqual(result["tracks"][2]["translated_text"], "Le Soleil")
        self.assertFalse(result["tracks"][2]["reviewed"])
        self.assertEqual(result["tracks"][2]["review_reasons"], ["low-confidence"])
        self.assertEqual(original.read_bytes(), reviewed_bytes)

    def test_translation_cache_survives_publication_failure_and_is_removed_after_resume(self):
        self.create_media(audio_tracks=0)
        source = self.root / "source.json"
        save_json(source, self.document(), True)
        self.args.skip, self.args.stop_after = ["ocr"], "translate"
        self.args.target_language, self.args.ocr_output = "fr", source
        self.args.translation_output = self.root / "complete.fr.json"
        cache = self.args.translation_output.with_suffix(".translation-cache.jsonl")
        model_path = self.root / "cleanup-model"
        model_path.mkdir()

        class Translator:
            name = "fake"
            configuration, dependencies, options = {}, {}, {}
            calls = 0
            def __init__(self, *args, **kwargs):
                self.settings = {"max_input_tokens": 100}
            @classmethod
            def validate_model(cls, path):
                pass
            def token_count(self, text):
                return len(text.split())
            def translate_batch(self, texts):
                Translator.calls += 1
                return ["Température" for _ in texts]

        with patch("video_audio_translator.video_translation.translation_plans", return_value={"de": ({"backend": "fake"}, model_path)}), \
                patch("video_audio_translator.video_translation.backend_class", return_value=Translator), \
                patch("video_audio_translator.video_translation.ensure_model"), \
                patch("video_audio_translator.dependencies.ensure_dependencies"):
            with patch("video_audio_translator.video_translation.save_json", side_effect=OSError("Disk full")):
                with self.assertRaisesRegex(OSError, "Disk full"):
                    run_video_translation(self.args)
            self.assertTrue(cache.exists())
            self.assertFalse(self.args.translation_output.exists())
            self.assertEqual(Translator.calls, 1)
            self.assertEqual(run_video_translation(self.args), 0)
            self.assertTrue(self.args.translation_output.exists())
            self.assertFalse(cache.exists())
            self.assertEqual(Translator.calls, 1)

    def test_uncertain_ocr_retries_crop_and_keeps_disagreement_for_review(self):
        self.create_media(audio_tracks=0)
        model = {"backend": "fake", "directory": str(self.root), "files": []}
        class OCR:
            options, dependencies, configuration = {}, {}, {}
            @classmethod
            def validate_model(cls, path):
                pass
            def __init__(self, *args):
                pass
            def recognize(self, image):
                if np.asarray(image).mean() > 100:
                    return []
                retry = image.height < 180
                w, h = image.size
                return [{"text": "Sonne" if retry else "S0nne", "confidence": 0.99 if retry else 0.6,
                         "polygon": [[1,1],[w-1,1],[w-1,h-1],[1,h-1]] if retry else
                                    [[35,65],[205,65],[205,98],[35,98]]}]
        with patch("video_audio_translator.video_translation.backend_class", return_value=OCR), \
             patch("video_audio_translator.video_translation.ensure_model"):
            document = analyze_video(self.args, self.media, self.root/"uncertain.json", model, self.root, DEFAULTS, {})
        track = document["tracks"][0]
        self.assertEqual(track["text"], "S0nne")
        self.assertIn("ocr-ambiguity", track["review_reasons"])
        self.assertTrue(any(v.get("reason") == "crop-retry" for v in track["suggestions"]))
        self.assertEqual(document["processing"]["stats"]["crop_retries"],1)

    def test_moving_text_keeps_box_until_next_sample_and_renders_complex_background(self):
        from video_audio_translator.visual_render import preflight_render, render_video
        self.create_media(audio_tracks=0, moving=True)
        model = {"backend": "fake", "directory": str(self.root), "files": []}
        class OCR:
            options, dependencies, configuration = {}, {}, {}
            calls = 0
            @classmethod
            def validate_model(cls, path):
                pass
            def __init__(self, *args):
                pass
            def recognize(self, image):
                if np.asarray(image).mean() > 100:
                    return []
                x = 35 + OCR.calls*20
                OCR.calls += 1
                return [{"text": "Temperatur", "confidence": 0.99,
                         "polygon": [[x,65],[x+170,65],[x+170,98],[x,98]]}]
        with patch("video_audio_translator.video_translation.backend_class", return_value=OCR), \
             patch("video_audio_translator.video_translation.ensure_model"):
            doc = analyze_video(self.args, self.media, self.root/"moving.json", model, self.root, DEFAULTS, {})
        self.assertEqual(len(doc["tracks"]),3)
        self.assertEqual([track["bbox"][0] for track in doc["tracks"]], [35,55,75])
        for index, track in enumerate(doc["tracks"]):
            self.assertAlmostEqual(track["start"],index,places=3)
            self.assertAlmostEqual(track["end"],index+1,places=3)
            track["translated_text"] = "Temperature"
            track["review_reasons"] = ["moving-text", "complex-background", "low-contrast"]
            track["style"] = {"background": [25,25,25], "foreground": [26,26,26]}
        settings = {**DEFAULTS, "foreground_palette": ["#1a1a1a"]}
        preflight_render(self.args, self.media, settings)
        destination = self.root/"moving.mp4"
        render_video(self.args, self.media, destination, doc, settings)
        report = json.loads(destination.with_suffix(".render.json").read_text())
        self.assertTrue(all(track["rendered"] for track in report["tracks"]))
        self.assertTrue(all(track["contrast"] >= 4.5 for track in report["tracks"]))
        self.assertTrue(all(track["color_fallback"] for track in report["tracks"]))

    def test_moving_texture_is_not_a_scene_cut(self):
        from video_audio_translator.video_translation import scene_changed
        array = np.random.default_rng(10).integers(0,256,(100,200),dtype=np.uint8)
        self.assertFalse(scene_changed(Image.fromarray(array), Image.fromarray(np.roll(array,70,axis=1)), 0.22))

    def test_font_coverage_checked_once_after_selecting_final_size(self):
        from video_audio_translator.visual_render import make_patch, validate_font_characters
        track = {"id": "coverage", "translated_text": "A long translated sentence which needs a smaller font",
                 "bbox": [32, 58, 150, 120], "style": {"background": [25, 25, 25], "foreground": [255, 255, 255]}}
        with patch("video_audio_translator.visual_render.validate_font_characters", wraps=validate_font_characters) as validate:
            make_patch(track, (320, 180), self.font, DEFAULTS)
            validate.assert_called_once()
        track["translated_text"] = "\U0010ffff"
        with self.assertRaisesRegex(ValueError, "Font lacks character"):
            make_patch(track, (320, 180), self.font, DEFAULTS)

    def test_color_changes_reuse_prepared_geometry_and_preserve_pixels(self):
        from video_audio_translator.visual_render import make_patch, _text_resources
        track = {"id": "recipe", "translated_text": "Recipe regression: a long translated diagram label",
                 "bbox": [32, 58, 150, 120], "style": {"background": [25, 25, 25], "foreground": [255, 255, 255]}}
        make_patch(track, (320, 180), self.font, DEFAULTS)
        key, _ = _text_resources.last_recipe
        changed = dict(track, style={"background": [230, 231, 232], "foreground": [0, 0, 0]})
        with patch("video_audio_translator.visual_render.wrap_text", side_effect=AssertionError("Repeated layout search")):
            cached, position, layout = make_patch(changed, (320, 180), self.font, DEFAULTS)
        _text_resources.recipes.pop(key, None)
        getattr(_text_resources, "base_recipes", {}).pop(key, None)
        fresh, fresh_position, fresh_layout = make_patch(changed, (320, 180), self.font, DEFAULTS)
        self.assertEqual(cached.tobytes(), fresh.tobytes())
        self.assertEqual(position, fresh_position)
        self.assertEqual(layout, fresh_layout)

    def test_box_enlargement_uses_minimum_font_and_preserves_original_area(self):
        from video_audio_translator.visual_render import make_patch
        track = {"id": "tiny", "bbox": [150, 80, 170, 90], "line_count": 1,
                 "translated_text": "This translation needs more room than its original label.",
                 "style": {"background": [25,25,25], "foreground": [255,255,255]}}
        original = copy.deepcopy(track)
        _, _, layout = make_patch(track, (320,180), self.font, DEFAULTS)
        self.assertTrue(layout["enlarged"])
        self.assertEqual(layout["font_size"], DEFAULTS["minimum_font_size"])
        self.assertEqual(track, original)
        box, source = layout["fit_bbox"], layout["original_bbox"]
        self.assertLessEqual(box[0], source[0])
        self.assertLessEqual(box[1], source[1])
        self.assertGreaterEqual(box[2], source[2])
        self.assertGreaterEqual(box[3], source[3])
        self.assertAlmostEqual(box[0]+box[2], source[0]+source[2], delta=1)
        self.assertAlmostEqual(box[1]+box[3], source[1]+source[3], delta=1)
        self.assertEqual(source[0]-box[0],source[1]-box[1])
        self.assertEqual(box[2]-source[2],box[3]-source[3])
        self.assertEqual(" ".join(layout["lines"]), track["translated_text"])

    def test_enlargement_at_frame_edges_grows_in_available_direction(self):
        from video_audio_translator.visual_render import make_patch
        for bbox in ([0,0,16,8], [304,0,320,8], [0,172,16,180], [304,172,320,180]):
            with self.subTest(bbox=bbox):
                track = {"id": "edge", "bbox": bbox, "line_count": 1,
                         "translated_text": "Translation requiring additional space around the source.",
                         "style": {"background": [25,25,25], "foreground": [255,255,255]}}
                _, _, layout = make_patch(track, (320,180), self.font, DEFAULTS)
                self.assertTrue(layout["enlarged"])
                self.assertEqual(layout["font_size"],DEFAULTS["minimum_font_size"])
                box = layout["fit_bbox"]
                self.assertTrue(0 <= box[0] < box[2] <= 320 and 0 <= box[1] < box[3] <= 180)
                for axis in (0,1):
                    if bbox[axis] == 0:
                        self.assertEqual(box[axis],0)
                    else:
                        self.assertEqual(box[axis+2],(320,180)[axis])

    def test_enlargement_widens_for_long_word_and_reports_impossible_fit(self):
        from video_audio_translator.visual_render import make_patch
        track = {"id": "word", "bbox": [150,80,160,88], "line_count": 1,
                 "translated_text": "Donaudampfschifffahrtsgesellschaft",
                 "style": {"background": [25,25,25], "foreground": [255,255,255]}}
        _, _, layout = make_patch(track, (320,180), self.font, {**DEFAULTS, "minimum_font_size": 12})
        self.assertTrue(layout["enlarged"])
        self.assertEqual(layout["font_size"],12)
        self.assertEqual(layout["lines"],[track["translated_text"]])
        track["translated_text"] = "W"*1000
        with self.assertRaisesRegex(ValueError,"within the video frame"):
            make_patch(track, (320,180), self.font, DEFAULTS)

    def test_text_that_fits_does_not_enlarge(self):
        from video_audio_translator.visual_render import make_patch
        # The layout helper does not read source media; provide a compact label directly.
        track = {"id": "fits", "bbox": [32,58,210,98], "line_count": 1, "translated_text": "Temperature",
                 "style": {"background": [25,25,25], "foreground": [255,255,255]}}
        _, _, layout = make_patch(track, (320,180), self.font, DEFAULTS)
        self.assertFalse(layout["enlarged"])
        self.assertGreater(layout["font_size"],DEFAULTS["minimum_font_size"])

    def test_min_length_keeps_rejected_short_blocks_and_images_without_retries(self):
        from video_audio_translator.visual_review import ReviewSession, needs_review
        self.create_media(audio_tracks=0)
        model = {"backend":"fake","directory":str(self.root),"files":[]}
        class OCR:
            options,dependencies,configuration = {},{},{}
            calls = 0
            @classmethod
            def validate_model(cls,path):
                pass
            def __init__(self,*args):
                pass
            def recognize(self,image):
                OCR.calls += 1
                if np.asarray(image).mean() > 100:
                    return []
                return [{"text":text,"confidence":0.99,"polygon":[[x,10],[x+60,10],[x+60,40],[x,40]]}
                        for x,text in ((10,"8"),(110,"©"),(210,"Sonne"))]
        path = self.root/"length.json"
        with patch("video_audio_translator.video_translation.backend_class",return_value=OCR), \
             patch("video_audio_translator.video_translation.ensure_model"):
            doc = analyze_video(self.args,self.media,path,model,self.root,DEFAULTS,{"8":"Eight"})
            calls = OCR.calls
            self.assertEqual([t["text"] for t in doc["tracks"]],["8","©","Sonne"])
            self.assertGreater(doc["processing"]["stats"]["discarded_short_blocks"],0)
            self.assertEqual(doc["processing"]["stats"]["crop_retries"],0)
            self.assertEqual(len(list(path.with_suffix(".review").glob("t-*.png"))),3)
            self.assertTrue(list(path.with_suffix(".review").glob("f-*.jpg")))
            self.assertTrue(all(track["id"].startswith("t-") for track in doc["tracks"]))
            for track in doc["tracks"]:
                self.assertEqual(Path(track["review_crop"]).name, track["review_crop"])
                self.assertEqual(Path(track["review_image"]).name, track["review_image"])
                root = Path(doc['processing']['review_directory'])
                self.assertFalse(root.is_absolute())
                directory = path.parent / root
                self.assertTrue((directory / track["review_crop"]).is_file())
                self.assertTrue((directory / track["review_image"]).is_file())
            for track in doc["tracks"][:2]:
                self.assertFalse(track["enabled"])
                self.assertTrue(track["reviewed"])
                self.assertEqual(track["review_status"],"rejected")
                self.assertEqual(track["review_reasons"],[])
                self.assertFalse(needs_review(track))
                self.assertEqual(track["automatic_discard"]["reason"],"below-minimum-length")
            self.assertTrue(doc["tracks"][2]["enabled"])
            save_json(path,doc,True)
            other_folder = self.root / "other"
            other_folder.mkdir()
            copy_path = other_folder / "copy.json"
            save_json(copy_path, doc, True, review_source=path)
            self.assertEqual(ReviewSession(copy_path).review_directory.resolve(), path.with_suffix(".review"))
            session = ReviewSession(path)
            session.decide(doc["tracks"][0]["id"],"accepted","8",language="de")
            restored = ReviewSession(path).track(doc["tracks"][0]["id"])
            self.assertTrue(restored["enabled"] and restored["reviewed"])
            self.assertEqual(restored["review_status"],"accepted")
            self.args.ocr_min_length = 0
            self.args.ocr_include = None  # This test isolates minimum-length filtering.
            doc = analyze_video(self.args,self.media,path,model,self.root,DEFAULTS,{})
            self.assertEqual(OCR.calls,calls)
            self.assertEqual(len(doc["tracks"]),3)
            self.assertTrue(all(t["enabled"] for t in doc["tracks"]))

    def test_automatic_merge_reuses_clean_decoded_frame_without_snapshot_labels(self):
        import hashlib
        from video_audio_translator.video_translation import digest
        from video_audio_translator.visual_merge_cli import auto_merge_document
        self.create_media(audio_tracks=0)
        self.args.ocr_min_length = 0
        self.args.ocr_auto_merge_horizontal_overlap = '1px'
        class OCR:
            options, dependencies, configuration = {}, {}, {}
            merge_keys = {}
            def __init__(self, *args): pass
            @staticmethod
            def validate_model(path): pass
            @staticmethod
            def recognize_crop(image):
                raise AssertionError('A merged region requires multiline detection')
            @staticmethod
            def recognize(image):
                entries = [('First', 10, 90), ('Second', 85, 165)]
                if image.size == (155, 20):
                    entries = [('Merged clean', 0, 150)]
                    pixels = hashlib.sha256(image.tobytes()).hexdigest()
                    OCR.merge_keys[digest({'merge_multiline_crop': 1, 'size': image.size, 'pixels': pixels})] = digest(
                        {'rotation_crop': 1, 'angle': 0, 'size': image.size, 'pixels': pixels})
                return [{'text': text, 'confidence': .99,
                         'polygon': [[x0, 0], [x1, 0], [x1, 15], [x0, 15]]}
                        if image.size == (155, 20) else
                        {'text': text, 'confidence': .99,
                         'polygon': [[x0, 10], [x1, 10], [x1, 30], [x0, 30]]}
                        for text, x0, x1 in entries]
        model = {'backend': 'fake', 'directory': str(self.root), 'files': []}
        results = {}
        path = self.root / 'clean.json'
        glossary = {'First': 'First', 'Second': 'Second'}
        with patch('video_audio_translator.video_translation.backend_class', return_value=OCR), \
                patch('video_audio_translator.video_translation.ensure_model'), \
                patch('PIL.ImageDraw.ImageDraw.text', side_effect=AssertionError('Snapshot labels')), \
                patch('video_audio_translator.visual_transfer_ui.original_frame_image',
                      side_effect=AssertionError('Must reuse frame OCR evidence')):
            doc = analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, glossary,
                                merge_results=results, scan_checkpoint=True)
            restored_results = {}
            with patch('av.open', side_effect=AssertionError('Completed scan decoded the video again')):
                restored = analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, glossary,
                                         merge_results=restored_results, scan_checkpoint=True)
            self.assertEqual(restored['frame_ocr'], doc['frame_ocr'])
            self.assertTrue(restored_results)
            self.assertEqual(restored_results, results)
            merged = auto_merge_document(doc, self.args, merge_results=results)
            journal = path.with_suffix('.ocr-cache.jsonl')
            header, *records = map(json.loads, journal.read_text(encoding='utf-8').splitlines())
            self.assertTrue(OCR.merge_keys)
            for record in records:
                if record['key'] in OCR.merge_keys:
                    record['key'] = OCR.merge_keys[record['key']]
                    for line in record['value']:
                        line['polygon'] = [[x + 200, y + 100] for x, y in line['polygon']]
            journal.write_text(''.join(json.dumps(record) + '\n' for record in [header, *records]), encoding='utf-8')
            resumed = analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, glossary, merge_results={})
            self.assertEqual(resumed['processing']['stats']['ocr_calls'], len(OCR.merge_keys))
            with patch.object(OCR, 'recognize', side_effect=AssertionError('Expected cached OCR')):
                analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, glossary, merge_results={})
        merged_tracks = [track for track in merged['tracks'] if track.get('merged_from')]
        self.assertTrue(merged_tracks)
        self.assertTrue(all(track['text'] == 'Merged clean' for track in merged_tracks))

    def test_include_regex_stage_is_saved_and_can_test_after_merging(self):
        from video_audio_translator.visual_merge_cli import auto_merge_document
        self.create_media(audio_tracks=0)
        self.args.ocr_min_length = 0
        self.args.ocr_auto_merge_horizontal_overlap = "1px"
        class OCR:
            options, dependencies, configuration = {}, {}, {}
            def __init__(self, *args): pass
            @staticmethod
            def validate_model(path): pass
            @staticmethod
            def recognize(image):
                return [{"text": "10000", "confidence": .99, "polygon": [[10, 10], [90, 10], [90, 30], [10, 30]]},
                        {"text": "Sonne", "confidence": .99, "polygon": [[85, 10], [165, 10], [165, 30], [85, 30]]}]
        model = {"backend": "fake", "directory": str(self.root), "files": []}
        path = self.root / "include.json"
        with patch("video_audio_translator.video_translation.backend_class", return_value=OCR), \
             patch("video_audio_translator.video_translation.ensure_model"):
            single = analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, {})
            self.assertEqual(single["processing"]["ocr_include"], "[a-zA-Z]")
            self.assertEqual(single["processing"]["ocr_include_stage"], "single")
            self.assertFalse(next(track for track in single["tracks"] if track["text"] == "10000")["enabled"])
            self.args.ocr_include_stage = "merged"
            merged = analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, {})
            self.assertTrue(all(track["enabled"] for track in merged["tracks"]))
            merged = auto_merge_document(merged, self.args)
            final = [track for track in merged["tracks"] if track.get("enabled") and not track.get("merge_hidden")]
            self.assertTrue(any("Sonne" in track["text"] and "10000" in track["text"] for track in final))
            self.args.ocr_include = None
            disabled = analyze_video(self.args, self.media, path, model, self.root, DEFAULTS, {})
            self.assertIsNone(disabled["processing"]["ocr_include"])
            self.assertTrue(all(track["enabled"] for track in disabled["tracks"]))

    def test_target_language_blocks_pass_without_loading_translation_model(self):
        self.create_media(audio_tracks=0)
        doc = self.document()
        doc["secondary_source_language"] = "en"
        doc["tracks"][0].update(text="The Sun",language="en",review_reasons=[],reviewed=False)
        with patch("video_audio_translator.video_translation.ensure_model") as setup, \
             patch("video_audio_translator.video_translation.backend_class") as adapter:
            result = translate_tracks(self.args,doc,self.root/"en.json",None,None)
            setup.assert_not_called()
            adapter.assert_not_called()
        track = result["tracks"][0]
        self.assertEqual(track["translated_text"],"The Sun")
        self.assertEqual(track["translation_status"],"already-target-language")

    def test_mixed_blocks_translate_only_the_primary_language(self):
        self.create_media(audio_tracks=0)
        doc = self.document()
        doc["secondary_source_language"] = "en"
        doc["tracks"][0]["language"] = "de"
        english = copy.deepcopy(doc["tracks"][0])
        english.update(id="english",text="The Sun",language="en")
        doc["tracks"].append(english)
        class Translator:
            name = "fake"
            configuration,dependencies,options = {},{},{}
            calls = []
            @classmethod
            def validate_model(cls,path):
                pass
            def __init__(self,*args,**kwargs):
                self.settings = {"max_input_tokens":100}
            def token_count(self,text):
                return len(text.split())
            def translate_batch(self,texts):
                Translator.calls.append(texts)
                return ["Temperature" for _ in texts]
        folder = self.root/"model"
        folder.mkdir()
        with patch("video_audio_translator.video_translation.backend_class",return_value=Translator), \
             patch("video_audio_translator.video_translation.ensure_model"), \
             patch("video_audio_translator.dependencies.ensure_dependencies"):
            result = translate_tracks(self.args,doc,self.root/"en.json",{"backend":"fake"},folder)
        self.assertEqual(Translator.calls,[["Temperatur"]])
        self.assertEqual(result["tracks"][1]["translation_status"],"already-target-language")

    def test_real_latin_ocr_with_primary_and_secondary_languages_when_local_models_exist(self):
        from video_audio_translator.models import model_config
        from video_audio_translator.dependencies import missing_packages
        from video_audio_translator.backend_registry import backend_class
        model = model_config("ocr")
        folder = Path(model["directory"]).resolve()
        adapter = backend_class("ocr",model=model)
        if missing_packages(adapter.dependencies) or any(not (folder/f["name"]).is_file() for f in model["files"]):
            self.skipTest("Real OCR smoke test needs already installed packages and local model files")
        with av.open(str(self.media),"w") as out:
            stream = out.add_stream("libx264",rate=25)
            stream.width,stream.height,stream.pix_fmt = 640,360,"yuv420p"
            font = ImageFont.truetype(self.font,40)
            image = Image.new("RGB",(640,360),(25,25,25))
            draw = ImageDraw.Draw(image)
            draw.text((40,50),"Die Sonne",font=font,fill="white")
            draw.text((40,180),"The Sun",font=font,fill="white")
            draw.text((540,20),"8",font=font,fill="white")
            for index in range(50):
                frame = av.VideoFrame.from_image(image)
                frame.pts,frame.time_base = index,Fraction(1,25)
                for packet in stream.encode(frame):
                    out.mux(packet)
            for packet in stream.encode():
                out.mux(packet)
        self.args.secondary_source_language = "en"
        doc = analyze_video(self.args,self.media,self.root/"real.json",model,folder,DEFAULTS,{})
        self.assertTrue(any(t["language"]=="de" and "Sonne" in t["text"] for t in doc["tracks"]))
        self.assertTrue(any(t["language"]=="en" and "Sun" in t["text"] for t in doc["tracks"]))
        self.assertTrue(all(text_character_count(t["text"]) >= 3 for t in doc["tracks"] if t["enabled"]))
        self.assertTrue(all(not t["enabled"] and t["review_status"] == "rejected"
                            for t in doc["tracks"] if text_character_count(t["text"]) < 3))


if __name__ == "__main__":
    unittest.main()
