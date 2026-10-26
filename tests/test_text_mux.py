"""Assemble saved visual text and narration without invoking inference."""

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import test_video_translation as samples
from video_audio_translator.cli import build_parser
from video_audio_translator.dependencies import ensure_dependencies
from video_audio_translator.muxing import run_mux
from video_audio_translator.text_mux import select_visual_range
from video_audio_translator.video_translation import save_json


class TextMuxOptionsTests(unittest.TestCase):
    def test_both_entry_points_accept_their_independent_arguments(self):
        parser = build_parser()
        mux = parser.parse_args(["mux", "--input", "movie.mp4", "--audio", "speech.m4a",
                                 "--with-text", "visual.en.json", "--font", "font.ttf", "--render-threads", "4"])
        self.assertEqual(mux.with_text, Path("visual.en.json"))
        self.assertEqual(mux.font, "font.ttf")
        self.assertEqual(mux.render_threads, 4)
        visual = parser.parse_args(["translate-video-text", "--input", "movie.mp4",
                                    "--translated-audio", "speech.m4a"])
        self.assertEqual(visual.translated_audio, Path("speech.m4a"))

    def test_only_text_mux_adds_rendering_dependencies(self):
        parser = build_parser()
        for with_text in (False, True):
            args = parser.parse_args(["mux", "--input", "movie.mp4", "--audio", "speech.m4a"] +
                                     (["--with-text", "visual.json"] if with_text else []))
            with patch("video_audio_translator.dependencies.missing_packages", return_value=[]) as packages:
                ensure_dependencies(args)
            self.assertEqual(set(packages.call_args.args[0]), {"av", "Pillow"} if with_text else {"av"})

    def test_dependency_repair_command_includes_rendering_packages(self):
        from video_audio_translator.cli import main
        with patch("video_audio_translator.dependencies.ensure_dependencies"), \
             patch("video_audio_translator.cli.run", side_effect=ImportError("Pillow unavailable")), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as stderr:
            status = main(["mux", "--input", "movie.mp4", "--audio", "speech.m4a",
                           "--with-text", "visual.json", "--pause-on-error", "never"])
        self.assertEqual(status, 1)
        self.assertIn("Pillow>=11,<13", stderr.getvalue())

    def test_selection_clips_tracks_and_preserves_review_decisions_and_input(self):
        document = {"source": {"time_origin": 3, "duration": 4, "time_range": {"start": 1}},
                    "tracks": [{"id": "one", "start": 0, "end": 2, "enabled": False},
                               {"id": "two", "start": 3, "end": 4, "reviewed": True}]}
        original = copy.deepcopy(document)
        args = build_parser().parse_args(["mux", "--input", "movie.mp4", "--audio", "speech.m4a",
                                         "--from", "1,234", "--to", "4,567"])
        selected = select_visual_range(document, args, 8)
        self.assertEqual(document, original)
        self.assertAlmostEqual(selected["source"]["time_origin"], 3.234)
        self.assertEqual(selected["tracks"][0]["start"], 0)
        self.assertAlmostEqual(selected["tracks"][0]["end"], 1.766)
        self.assertFalse(selected["tracks"][0]["enabled"])
        self.assertTrue(selected["tracks"][1]["reviewed"])
        args.range_from, args.range_to = 0, None
        with self.assertRaisesRegex(ValueError, "does not cover"):
            select_visual_range(document, args, 8)


@unittest.skipUnless(samples.MEDIA_AVAILABLE, "Media/rendering dependencies unavailable")
class TextMuxMediaTests(unittest.TestCase):
    def setUp(self):
        self.sample = samples.MediaTests()
        self.sample.setUp()
        self.addCleanup(self.sample.doCleanups)
        self.addCleanup(self.sample.tearDown)
        self.sample.create_media()
        self.text = self.sample.root / "prepared.render.json"
        self.document = self.sample.document()
        save_json(self.text, self.document, True)
        self.output = self.sample.root / "final.mp4"
        self.args = build_parser().parse_args([
            "mux", "--input", str(self.sample.media), "--audio", str(self.sample.audio),
            "--with-text", str(self.text), "--output", str(self.output),
            "--font", self.sample.font, "--auto-install", "false", "--overwrite"])

    def test_real_text_and_audio_assembly_preserves_other_track_and_inputs(self):
        import av
        text_before, video_before = self.text.read_bytes(), self.sample.media.read_bytes()
        audio_before = self.sample.audio.read_bytes()
        with patch("video_audio_translator.video_translation.analyze_video") as ocr, \
             patch("video_audio_translator.video_translation.translate_tracks") as translate, \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run_mux(self.args)
        ocr.assert_not_called()
        translate.assert_not_called()
        with av.open(str(self.output)) as result:
            self.assertEqual(len(result.streams.audio), 2)
            self.assertEqual(result.streams.audio[0].metadata["language"], "eng")
            self.assertEqual(result.streams.audio[1].metadata["handler_name"], "original-1")
            frames = list(result.decode(video=0))
            self.assertEqual(len(frames), 100)
            self.assertAlmostEqual(float(frames[0].time), 2, places=3)
        report = json.loads(self.output.with_suffix(".render.json").read_text(encoding="utf-8"))
        self.assertTrue(report["tracks"][0]["rendered"])
        self.assertEqual(report["translated_audio"], str(self.sample.audio))
        self.assertEqual(self.text.read_bytes(), text_before)
        self.assertEqual(self.sample.media.read_bytes(), video_before)
        self.assertEqual(self.sample.audio.read_bytes(), audio_before)
        self.assertEqual(self.args.result_video, self.output)

    def test_real_assembly_combines_audio_and_visual_warning_metadata(self):
        from video_audio_translator.stage_warnings import warning_record
        shared = warning_record('transcribe', 'LOW_CONFIDENCE', 'Review source.', source_segment_ids=['s1'])
        visual = warning_record('translate-video-text', 'VISUAL_REVIEW', 'Review overlay.')
        speech = warning_record('synthesize', 'UNSPOKEN_DIGITS', 'Review a number.')
        self.document.setdefault('processing', {})['warnings'] = {
            'transcribe': [shared], 'translate-video-text': [visual]}
        save_json(self.text, self.document, True)
        self.sample.audio.with_suffix('.json').write_text(json.dumps({
            'task': 'synthesize', 'source': {'path': str(self.sample.media), 'audio_stream': 0},
            'processing': {'warnings': {'transcribe': [shared], 'synthesize': [speech]}}}), encoding='utf-8')
        original = self.text.read_bytes()
        errors = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(errors):
            self.assertEqual(run_mux(self.args), 0)
        report = json.loads(self.output.with_suffix('.render.json').read_text(encoding='utf-8'))
        self.assertEqual(len(report['processing']['warnings']['transcribe']), 1)
        self.assertEqual(report['processing']['warnings']['synthesize'], [speech])
        self.assertEqual(report['processing']['warnings']['translate-video-text'], [visual])
        self.assertIn('UNSPOKEN_DIGITS', errors.getvalue())
        self.assertEqual(self.text.read_bytes(), original)

    def test_plain_mux_displays_inherited_warnings_without_creating_result_json(self):
        from video_audio_translator.stage_warnings import warning_record
        self.args.with_text = None
        finding = warning_record('synthesize', 'SPEECH_OVERLAP', 'Review narration timing.')
        self.sample.audio.with_suffix('.json').write_text(json.dumps({
            'task': 'synthesize', 'source': {'path': str(self.sample.media), 'audio_stream': 0},
            'processing': {'warnings': {'synthesize': [finding]}}}), encoding='utf-8')
        errors = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(errors):
            self.assertEqual(run_mux(self.args), 0)
        self.assertTrue(self.output.is_file())
        self.assertIn('SPEECH_OVERLAP', errors.getvalue())
        self.assertEqual(self.args.result_warnings['synthesize'], [finding])
        self.assertFalse(self.output.with_suffix('.json').exists())
        self.assertFalse(self.output.with_suffix('.render.json').exists())
        self.assertTrue(self.output.with_suffix('.warnings.log').is_file())

    def test_range_from_full_visual_json_accepts_cropped_narration(self):
        import av
        from video_audio_translator.media_cut import cut_media
        cropped = self.sample.root / "cropped.m4a"
        cut_media(self.sample.audio, cropped, 1.201, 2.803, audio_only=True)
        self.sample.audio = self.args.audio = cropped
        self.sample.audio.with_suffix(".json").write_text(json.dumps({"task": "synthesize", "source": {
            "path": str(self.sample.media), "audio_stream": 0, "time_range": {"start": 1.201, "end": 2.803}}}), encoding="utf-8")
        self.args.range_from, self.args.sequence_length = 1.201, 1.602
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run_mux(self.args)
        with av.open(str(self.output)) as result:
            frames = list(result.decode(video=0))
            self.assertEqual(len(frames), 40)
            self.assertTrue(0 <= float(frames[0].time) < 0.04)
            self.assertLess(float(frames[-1].time), 1.602)
        report = json.loads(self.output.with_suffix(".render.json").read_text(encoding="utf-8"))
        self.assertEqual(report["source"]["time_range"], {"start": 1.201, "end": 2.803, "duration": 1.602})

    def test_invalid_media_language_or_untranslated_json_fails_before_render(self):
        for key, value in (("target_language", "fr"), ("stage", "ocr"), ("source", {**self.document["source"], "size": -1})):
            document = copy.deepcopy(self.document)
            document[key] = value
            save_json(self.text, document, True)
            with self.subTest(key=key), patch("video_audio_translator.visual_render.render_video") as render:
                with self.assertRaises(ValueError):
                    run_mux(self.args)
                render.assert_not_called()
                self.assertFalse(self.output.exists())

    def test_partial_json_requires_a_covered_range(self):
        document = copy.deepcopy(self.document)
        document["source"].update(time_origin=3, duration=2, time_range={"start": 1, "end": 3})
        document["tracks"][0]["end"] = 2
        save_json(self.text, document, True)
        with self.assertRaisesRegex(ValueError, "does not cover"):
            run_mux(self.args)
        self.assertFalse(self.output.exists())

    def test_render_report_is_protected_and_has_its_own_overwrite_check(self):
        self.args.output = self.sample.root / "prepared.mp4"
        before = self.text.read_bytes()
        with self.assertRaisesRegex(ValueError, "must not replace"):
            run_mux(self.args)
        self.assertEqual(self.text.read_bytes(), before)
        self.args.output, self.args.overwrite = self.output, False
        report = self.output.with_suffix(".render.json")
        report.write_text("existing report", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Output already exists"):
            run_mux(self.args)
        self.assertEqual(report.read_text(encoding="utf-8"), "existing report")
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
