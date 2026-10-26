"""Narration metadata controls automatic mux names and stream language tags."""

import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

import test_video_translation as samples
from video_audio_translator.cli import build_parser
from video_audio_translator.muxing import narration_language, replacement_track, run_mux


class NarrationLanguageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.audio = Path(self.temporary.name) / "film.ru.voices.m4a"

    def report(self, **values):
        self.audio.with_suffix(".json").write_text(json.dumps({
            "task": "synthesize", "language": "ru", "audio_path": str(self.audio), **values}), encoding="utf-8")

    def test_omitted_language_uses_report_and_explicit_override_wins(self):
        self.report()
        args = build_parser().parse_args(["mux", "--input", "film.mp4", "--audio", str(self.audio)])
        self.assertIsNone(args.language)
        self.assertEqual(narration_language(args, self.audio), "ru")
        args.language = "DE"
        self.assertEqual(narration_language(args, self.audio), "de")

    def test_missing_legacy_language_or_report_retains_english_fallback(self):
        args = SimpleNamespace(language=None)
        self.assertEqual(narration_language(args, self.audio), "en")
        self.report(language=None)
        self.assertEqual(narration_language(args, self.audio), "en")

    def test_invalid_or_unrelated_report_cannot_silently_label_audio(self):
        for values in ({"task": "translate"}, {"language": 123}, {"language": "not a language"},
                       {"audio_path": str(self.audio.with_name("other.m4a"))}):
            with self.subTest(values=values):
                self.report(**values)
                with self.assertRaises(ValueError):
                    narration_language(SimpleNamespace(language=None), self.audio)

    def test_derived_video_still_requires_explicit_replacement_track(self):
        original = self.audio.parent / "original.mp4"
        rendered = self.audio.parent / "rendered.mp4"
        self.report(source={"path": str(original), "audio_stream": 1})
        args = SimpleNamespace(audio_stream=None)
        with self.assertRaisesRegex(ValueError, "paths do not match"):
            replacement_track(args, rendered, self.audio)
        args.audio_stream = 0
        self.assertEqual(replacement_track(args, rendered, self.audio), 0)
        self.assertEqual(narration_language(SimpleNamespace(language=None), self.audio), "ru")

    def test_explicit_track_also_allows_language_from_moved_audio_report(self):
        self.report(audio_path=str(self.audio.with_name("old-name.m4a")))
        self.assertEqual(narration_language(SimpleNamespace(language=None, audio_stream=0), self.audio), "ru")


@unittest.skipUnless(samples.MEDIA_AVAILABLE, "Media dependencies unavailable")
class MuxLanguageMediaTests(unittest.TestCase):
    def test_report_language_controls_default_mp4_name_and_actual_track_tag(self):
        import av
        sample = samples.MediaTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.addCleanup(sample.tearDown)
        sample.create_media()
        sample.audio.with_suffix(".json").write_text(json.dumps({
            "task": "synthesize", "language": "ru", "audio_path": str(sample.audio),
            "source": {"path": str(sample.media), "audio_stream": 1}}), encoding="utf-8")
        for selection in ([], ["--from", "0.5", "--to", "1.5"]):
            args = build_parser().parse_args(["mux", "--input", str(sample.media),
                                             "--audio", str(sample.audio), *selection])
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                run_mux(args)
            self.assertEqual(args.language, "ru")
            self.assertTrue(args.result_video.name.startswith("source.ru.video"))
            with av.open(str(args.result_video)) as result:
                self.assertEqual(len(result.streams.audio), 2)
                self.assertEqual(result.streams.audio[1].metadata["language"], "rus")
                self.assertNotEqual(result.streams.audio[0].metadata.get("language"), "rus")


@unittest.skipUnless(samples.MEDIA_AVAILABLE, "Media dependencies unavailable")
class MuxOverwriteSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.video, self.audio = self.root / "film.visual.ru.2026-10-24.mp4", self.root / "film.ru.voices.m4a"
        self.video.write_bytes(b"original video")
        self.audio.write_bytes(b"narration")
        self.audio.with_suffix(".json").write_text(json.dumps({
            "task": "synthesize", "language": "ru", "audio_path": str(self.audio),
            "source": {"path": str(self.root / "original.mp4"), "audio_stream": 0}}), encoding="utf-8")

    def args(self, *extra):
        return build_parser().parse_args(["mux", "--input", str(self.video), "--audio", str(self.audio),
                                          "--audio-stream=0", "--pause-on-error=never", *extra])

    def test_existing_automatic_and_explicit_outputs_are_protected_noninteractively(self):
        for explicit in (False, True):
            for overwrite in (None, False):
                with self.subTest(explicit=explicit, overwrite=overwrite):
                    output = self.root / ("explicit.mp4" if explicit else self.video.stem + ".ru.video.mp4")
                    output.write_bytes(b"existing output")
                    args = self.args(*(["--output", str(output)] if explicit else []))
                    args.overwrite = overwrite
                    with patch("video_audio_translator.dependencies.interactive", return_value=False), \
                            patch("builtins.input") as prompt, patch("av.open") as decode:
                        with self.assertRaisesRegex(ValueError, "Output already exists"):
                            run_mux(args)
                        prompt.assert_not_called()
                        decode.assert_not_called()
                    self.assertEqual(output.read_bytes(), b"existing output")
                    self.assertEqual(self.video.read_bytes(), b"original video")

    def test_declining_interactive_overwrite_preserves_both_output_forms(self):
        from video_audio_translator.output import OperationCancelled
        for explicit in (False, True):
            output = self.root / ("explicit.mp4" if explicit else self.video.stem + ".ru.video.mp4")
            output.write_bytes(b"existing output")
            args = self.args(*(["--output", str(output)] if explicit else []))
            with patch("video_audio_translator.dependencies.interactive", return_value=True), \
                    patch("builtins.input", return_value="") as prompt, patch("av.open") as decode, \
                    redirect_stderr(io.StringIO()):
                with self.assertRaises(OperationCancelled):
                    run_mux(args)
                prompt.assert_called_once()
                decode.assert_not_called()
            self.assertEqual(output.read_bytes(), b"existing output")

    def test_cli_entry_point_preserves_existing_output_with_omitted_overwrite(self):
        from video_audio_translator.cli import main
        for explicit in (False, True):
            output = self.root / ("explicit.mp4" if explicit else self.video.stem + ".ru.video.mp4")
            output.write_bytes(b"existing output")
            invocation = ["mux", "--input=" + str(self.video), "--audio=" + str(self.audio),
                          "--audio-stream=0", "--pause-on-error=never"]
            if explicit:
                invocation.append("--output=" + str(output))
            with patch("video_audio_translator.dependencies.ensure_dependencies"), \
                    patch("video_audio_translator.dependencies.interactive", return_value=False), \
                    patch("builtins.input") as prompt, patch("av.open") as decode, \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(main(invocation), 1)
                self.assertIn("Output already exists", errors.getvalue())
                self.assertIn(str(output), errors.getvalue())
                prompt.assert_not_called()
                decode.assert_not_called()
            self.assertEqual(output.read_bytes(), b"existing output")
            self.assertEqual(self.video.read_bytes(), b"original video")

    def test_input_video_cannot_be_replaced_even_with_overwrite_true(self):
        with patch("av.open") as decode:
            with self.assertRaisesRegex(ValueError, "must not replace an input"):
                run_mux(self.args("--output", str(self.video), "--overwrite"))
            decode.assert_not_called()
        self.assertEqual(self.video.read_bytes(), b"original video")

    def test_publication_cannot_replace_a_file_created_after_preflight(self):
        from video_audio_translator.synthesis import publish
        staged, output = self.root / "staged.tmp", self.root / "result.mp4"
        staged.write_bytes(b"new output")
        output.write_bytes(b"appeared during mux")
        with self.assertRaises(FileExistsError):
            publish(staged, output, None)
        self.assertEqual(output.read_bytes(), b"appeared during mux")
