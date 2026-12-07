from video_audio_translator import cli as cli_module
import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

import test_video_translation as samples
from video_audio_translator.artifact_naming import range_stem, requested_source, seconds_label
from video_audio_translator.cli import build_parser, run
from video_audio_translator.muxing import video_output_path
from video_audio_translator.output import default_transcription_output
from video_audio_translator.synthesis import synthesis_paths
from video_audio_translator.time_range import requested_range, select_document, segment_preview
from video_audio_translator.translation import default_output
from video_audio_translator.video_translation import visual_output_paths


class NamingTests(unittest.TestCase):
    def setUp(self):
        self.media = Path("documentary.mp4").resolve()
        self.args = build_parser().parse_args(["transcribe", "--from", "00:01:40.123", "--to", "00:02:00"])
        self.source = requested_source(self.args, self.media, 200)

    def test_language_then_purpose_then_range_is_used_throughout_pipeline(self):
        transcript = default_transcription_output(self.media, "de", self.source)
        self.assertEqual(transcript.name, "documentary.de.transcript.100,123-120.json")
        translated = default_output(transcript, "de", "en", self.source)
        self.assertEqual(translated.name, "documentary.en.translation.100,123-120.json")
        audio, report = synthesis_paths(translated, None, "model", "voice", False, self.source)
        self.assertEqual(audio.name, "documentary.en.voices.100,123-120.m4a")
        self.assertEqual(report.name, "documentary.en.voices.100,123-120.json")
        self.assertEqual(video_output_path(self.media, transcript.parent, "en", source=self.source).name,
                         "documentary.en.video.100,123-120.mp4")

    def test_translation_accepts_legacy_and_new_names_without_stacking_labels(self):
        for name in ("documentary.de.json", "documentary.de.transcript.json",
                     "documentary.de.translation.json", "documentary.100,123-120.de.json"):
            with self.subTest(name=name):
                self.assertEqual(default_output(Path(name), "de", "ru", self.source).name,
                                 "documentary.ru.translation.100,123-120.json")

    def test_full_names_and_original_dots_are_preserved(self):
        media = Path("PlasmaVersum - Der Film.v2.mp4")
        source = {"path": str(media)}
        transcript = default_transcription_output(media, "en", source)
        self.assertEqual(transcript.name, "PlasmaVersum - Der Film.v2.en.transcript.json")
        translation = default_output(transcript, "en", "ru", source)
        self.assertEqual(translation.name, "PlasmaVersum - Der Film.v2.ru.translation.json")
        self.assertEqual(synthesis_paths(translation, None, "m", "v", True, source)[0].name,
                         "PlasmaVersum - Der Film.v2.ru.voices.preview.m4a")

    def test_legacy_and_new_source_transcripts_are_discovered(self):
        # Reuse the pipeline integration check with both naming generations.
        def legacy(media, language, source):
            return media.parent / f"{media.stem}_generated" / f"{range_stem(media.stem, source)}.{language}.json"

        with patch("test_artifact_naming.default_transcription_output", side_effect=legacy):
            self.test_pipeline_discovers_a_capped_source_range_when_transcription_is_skipped()

    def test_whole_seconds_and_milliseconds_have_unambiguous_comma_labels(self):
        for value, expected in ((0, "0"), (120, "120"), (100.123, "100,123"), (100.01, "100,010"), (2.0, "2")):
            self.assertEqual(seconds_label(value), expected)

    def test_oversized_end_or_length_uses_actual_end_and_full_processing_has_no_range(self):
        for flags in (["--to", "999"], ["--sequence-length", "999"]):
            args = build_parser().parse_args(["transcribe", "--from", "100.123", *flags])
            self.assertEqual(range_stem("documentary", requested_source(args, self.media, 200)), "documentary.100,123-200")
            args.range_from = 0
            self.assertEqual(range_stem("documentary", requested_source(args, self.media, 200)), "documentary")
        args = build_parser().parse_args(["transcribe", "--from", "100"])
        self.assertEqual(range_stem("documentary", requested_source(args, self.media, 200)), "documentary.100-200")

    def test_subsequent_selection_composes_offsets_and_replaces_old_range(self):
        document = {"source": {**self.source, "duration_seconds": 19.877}, "segments": [
            {"id": "one", "start": 0, "end": 19.877, "text": "sentence"}]}
        selected = select_document(document, argparse.Namespace(range_from=2, range_to=8, sequence_length=None))
        name = default_output(Path("documentary.en.translation.100,123-120.json"), "en", "fr", selected["source"])
        self.assertEqual(name.name, "documentary.fr.translation.102,123-108,123.json")
        preview = segment_preview(document, 1)
        self.assertEqual(range_stem("documentary.en", preview["source"]), "documentary.100,123-120.en")

    def test_visual_outputs_and_explicit_outputs(self):
        args = build_parser().parse_args(["translate-video-text", "--input", str(self.media), "--target-language", "en",
                                          "--from", "100.123", "--to", "120"])
        args.range_naming_source = self.source
        paths = visual_output_paths(args, self.media)
        self.assertEqual([p.name for p in paths], ["documentary.de.visuals.100,123-120.json.gz",
                         "documentary.en.visuals.100,123-120.json.gz", "documentary.en.visuals.100,123-120.mp4"])
        args.ocr_output, args.translation_output, args.output = map(Path, ("custom.ocr.json", "custom.text.json", "custom.mp4"))
        self.assertEqual([p.name for p in visual_output_paths(args, self.media)], ["custom.ocr.json", "custom.text.json", "custom.mp4"])
        self.assertEqual(synthesis_paths(Path("documentary.en.json"), Path("custom.m4a"), "m", "v", False, self.source)[0].name,
                         "custom.m4a")
        self.assertEqual(video_output_path(self.media, self.media.parent, "en", Path("custom.mp4"), self.source).name, "custom.mp4")

    def test_media_basename_with_dots_or_range_like_text_is_preserved(self):
        source = {**self.source, "path": str(self.media.with_name("documentary.10-20.v2.mp4"))}
        self.assertEqual(range_stem("documentary.10-20.v2.en", source), "documentary.10-20.v2.100,123-120.en")
        self.assertEqual(range_stem("custom.edited.en", self.source), "custom.edited.100,123-120.en")

    def test_validation_rejects_equal_reversed_end_and_nonpositive_length(self):
        for start, end, length in ((1.123, 1.123, None), (1.123, 1, None), (0, None, 0), (0, None, -1)):
            with self.assertRaises(ValueError):
                requested_range(argparse.Namespace(range_from=start, range_to=end, sequence_length=length))

    def test_pipeline_discovers_a_capped_source_range_when_transcription_is_skipped(self):
        from video_audio_translator.pipeline import run_pipeline
        for language in ("auto", "de"):
            with self.subTest(language=language), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                media = root / "documentary.mp4"
                media.write_bytes(b"media")
                args = build_parser().parse_args(["transcribe", "--from", "100.123", "--to", "999"])
                source = requested_source(args, media, 120)
                transcript = default_transcription_output(media, "de", source)
                transcript.parent.mkdir()
                transcript.write_text(json.dumps({"schema_version": "1.0", "language": "de",
                    "source": {**source, "duration_seconds": 19.877}, "segments": [
                        {"id": "one", "start": 0, "end": 19.877, "text": "source"}]}), encoding="utf-8")
                parser = build_parser()
                invocation = ["run", "--input", str(media), "--source-language", language, "--target-language", "en",
                              "--from", "100.123", "--to", "999", "--skip", "transcribe", "--skip", "synthesize",
                              "--skip", "mux", "--skip", "validate-config"]
                args = parser.parse_args(invocation)
                args.invocation = invocation

                def translate(stage, parser):
                    self.assertEqual(stage.input, transcript)
                    self.assertEqual(stage.output.name, "documentary.en.translation.100,123-120.json")
                    stage.result_json = stage.output
                    return 0

                with patch("video_audio_translator.pipeline.ensure_dependencies"), \
                     patch("video_audio_translator.pipeline_state.PipelineState.record"), \
                     patch('video_audio_translator.pipeline.run_stage_in_worker', side_effect=lambda *args: cli_module.run(*args)), patch("video_audio_translator.cli.run", side_effect=translate) as execute, \
                     redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    run_pipeline(args, parser)
                self.assertEqual(execute.call_count, 1)


@unittest.skipUnless(samples.MEDIA_AVAILABLE, "Media dependencies unavailable")
class TranscriptionNamingTests(unittest.TestCase):
    def test_mux_default_name_uses_the_effective_partial_range(self):
        from video_audio_translator.muxing import run_mux

        sample = samples.MediaTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.addCleanup(sample.tearDown)
        sample.create_media()
        args = build_parser().parse_args(["mux", "--input", str(sample.media), "--audio", str(sample.audio),
                                          "--from", "1.123", "--to", "2"])
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run_mux(args)
        self.assertEqual(args.result_video.name, "source.en.video.1,123-2.mp4")
        self.assertTrue(args.result_video.is_file())

    def test_auto_language_recovery_and_final_names_share_the_actual_range(self):
        sample = samples.MediaTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.addCleanup(sample.tearDown)
        sample.create_media()
        model = sample.root / "model"
        model.mkdir()
        parser = build_parser(use_config_defaults=False)
        args = parser.parse_args(["transcribe", "--input", str(sample.media), "--model-path", str(model), "--device", "cpu",
                                  "--from", "1.123", "--to", "2"])
        args.resolved_model, args.invocation = {"files": []}, ["transcribe"]
        fail = [True]

        class Backend:
            name, device, compute_type = "fake", "cpu", "int8"
            options, configuration, runtime_distributions = {}, {}, ()

            def configure(self, *args): pass
            def validate(self, *args): pass
            def transcribe(self, *args, **kwargs):
                if fail.pop() if fail else False:
                    raise RuntimeError("interrupted")
                info = {"language": "en"}
                kwargs["on_info"](info)
                return [{"id": "segment-000001", "start": 0, "end": 0.5, "text": "hello", "words": []}], info

        with patch("video_audio_translator.backend_registry.backend_class", return_value=Backend), \
             patch("video_audio_translator.models.ensure_model"), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                run(args, parser)
            journal = sample.root / "source_generated" / "source.auto.transcript.1,123-2.partial.jsonl"
            self.assertTrue(journal.is_file())
            run(args, parser)
            partial = args.result_json
            args.range_from, args.range_to = 0, 999
            run(args, parser)
            self.assertEqual(args.result_json.name, "source.en.transcript.json")
            args.overwrite, args.range_to, args.sequence_length = True, None, 999
            run(args, parser)
            self.assertEqual(args.result_json.name, "source.en.transcript.json")
            args.range_from, args.sequence_length = 1.123, None
            run(args, parser)
            tail = json.loads(args.result_json.read_text(encoding="utf-8"))
            end = seconds_label(tail["source"]["media_duration_seconds"])
            self.assertEqual(args.result_json.name, f"source.en.transcript.1,123-{end}.json")
        self.assertEqual(partial.name, "source.en.transcript.1,123-2.json")
        self.assertTrue(partial.with_suffix(".srt").is_file())
        self.assertFalse(journal.exists())
        document = json.loads(partial.read_text(encoding="utf-8"))
        self.assertEqual(document["source"]["time_range"]["start"], 1.123)
        self.assertEqual(document["source"]["time_range"]["end"], 2)
        self.assertTrue(document["source"]["time_range"]["is_partial"])
        self.assertGreater(document["source"]["media_duration_seconds"], 2)


if __name__ == "__main__":
    unittest.main()
