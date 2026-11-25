from video_audio_translator import cli as cli_module
import argparse
import copy
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

from video_audio_translator.cli import build_parser
from video_audio_translator.time_range import requested_range, selected_range, select_document, time_argument


class RangeTests(unittest.TestCase):
    def test_time_syntax_and_invalid_values(self):
        self.assertEqual(time_argument("01:23:23"), 5003)
        self.assertEqual(time_argument("00:00:01.25"), 1.25)
        self.assertEqual(time_argument("83.5"), 83.5)
        self.assertEqual(time_argument("01:23:32.432"), 5012.432)
        self.assertEqual(time_argument("01:23:53,456"), 5033.456)
        self.assertEqual(time_argument("234,342"), 234.342)
        self.assertEqual(time_argument("234.932"), 234.932)
        for value in ("nan", "inf", "-1", "00:60:00", "01:00", "abc"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                time_argument(value)

    def test_all_commands_accept_and_validate_range(self):
        parser = build_parser(use_config_defaults=False)
        for command in ("run", "transcribe", "translate", "synthesize", "mux", "translate-video-text"):
            extra = ["--input", "movie.mp4"]
            if command in ("run", "translate"):
                extra += ["--target-language", "en"]
            if command == "mux":
                extra += ["--audio", "voice.m4a"]
            args = parser.parse_args([command, *extra, "--from", "01:23:23", "--sequence-length", "00:00:12"])
            self.assertEqual(requested_range(args), (5003, 5015))
            self.assertEqual(selected_range(args, 5010), (5003, 5010))
            with self.assertRaises(ValueError):
                selected_range(args, 5000)
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parser.parse_args([command, *extra, "--to", "5", "--sequence-length", "4"])
        for start, end, length in ((5, 4, None), (0, None, 0), (0, 5, 2)):
            with self.assertRaises(ValueError):
                requested_range(argparse.Namespace(range_from=start, range_to=end, sequence_length=length))

    def test_selection_is_rebased_nonmutating_and_composes_offsets(self):
        source = {"source": {"duration_seconds": 20, "time_range": {"start": 100}}, "segments": [
            {"id": "a", "start": 0, "end": 4, "text": "before"},
            {"id": "b", "start": 4, "end": 9, "text": "boundary sentence", "words": []},
            {"id": "c", "start": 10, "end": 14, "text": "inside"},
            {"id": "d", "start": 16, "end": 20, "text": "after"}]}
        original = copy.deepcopy(source)
        args = argparse.Namespace(range_from=5, range_to=12, sequence_length=None)
        selected = select_document(source, args)
        self.assertEqual(source, original)
        self.assertEqual([s["id"] for s in selected["segments"]], ["b", "c"])
        self.assertEqual([(s["start"], s["end"]) for s in selected["segments"]], [(0, 4), (5, 7)])
        self.assertEqual(selected["segments"][0]["text"], "boundary sentence")
        self.assertEqual(selected["source"]["time_range"], {"start": 105, "end": 112, "duration": 7})
        source["segments"][1]["words"] = [{"start": 4, "end": 5, "word": "boundary"}]
        complete = select_document(source, argparse.Namespace(range_from=4, range_to=9, sequence_length=None))
        self.assertEqual(complete["segments"][0]["words"][0]["start"], 0)
        self.assertEqual(complete["segments"][0]["words"][0]["end"], 1)

    def test_pipeline_reuses_rendered_video_and_recorded_audio_track(self):
        from video_audio_translator.pipeline import run_pipeline
        from video_audio_translator.checkpoints import file_identity

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            media, audio = root / "movie.mp4", root / "speech.m4a"
            media.write_bytes(b"original")
            audio.write_bytes(b"narration")
            audio.with_suffix(".json").write_text(json.dumps({"task": "synthesize", "source": {
                "path": str(media), "audio_stream": 1, "time_range": {"start": 10, "end": 20}}}), encoding="utf-8")
            visual = root / "movie_generated" / "movie.en.visuals.10-20.mp4"
            visual.parent.mkdir()
            visual.write_bytes(b"rendered")
            visual.with_suffix(".render.json").write_text(json.dumps({"kind": "visual-render", "target_language": "en",
                "source": {**file_identity(media), "duration": 10, "media_duration_seconds": 100,
                           "time_range": {"start": 10, "end": 20}}}), encoding="utf-8")
            parser = build_parser(use_config_defaults=False)
            invocation = ["run", "--input", str(media), "--source-language", "de", "--target-language", "en",
                          "--speech-output", str(audio), "--from", "10", "--to", "20",
                          "--translate-visual-text", "extract-and-integrate"]
            for name in ("validate-config", "transcribe", "translate", "synthesize", "translate-video-text"):
                invocation += ["--skip", name]
            args = parser.parse_args(invocation)
            args.invocation = invocation

            def mux(stage, parser):
                self.assertEqual(stage.command, "mux")
                self.assertEqual(stage.input, visual)
                self.assertEqual(stage.audio_stream, 1)
                self.assertTrue(stage.preselected_video)
                stage.result_video = stage.output
                return 0

            with patch('video_audio_translator.pipeline.run_stage_in_worker', side_effect=lambda *args: cli_module.run(*args)), patch("video_audio_translator.cli.run", side_effect=mux), \
                 patch("video_audio_translator.pipeline_state.PipelineState.record"), \
                 patch("video_audio_translator.pipeline.ensure_dependencies"), \
                 patch("video_audio_translator.media.inspect_media", return_value={"has_video": True, "audio_tracks": [{}, {}]}), \
                 redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                run_pipeline(args, parser)
                args.range_to = 21
                with self.assertRaisesRegex(ValueError, "video range differs|requires an existing file"):
                    run_pipeline(args, parser)

    def test_config_supports_clock_times_and_rejects_conflicting_defaults(self):
        from video_audio_translator.backend_registry import read_config
        from video_audio_translator.config_validation import validate_defaults
        config = copy.deepcopy(read_config())
        config["defaults"]["transcribe"].update({"from": "01:23:23", "to": "02:00:00"})
        config["defaults"]["translate-video-text"]["video-translation-interval"] = "0,125"
        validate_defaults(config)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            args = build_parser(path).parse_args(["transcribe"])
            self.assertEqual(requested_range(args), (5003, 7200))
            visual = build_parser(path).parse_args(["translate-video-text", "--input", "movie.mp4"])
            self.assertEqual(visual.video_translation_interval, 0.125)
        config["defaults"]["transcribe"]["sequence-length"] = 1
        with self.assertRaisesRegex(ValueError, "either --to"):
            validate_defaults(config)

    def test_millisecond_range_and_sampling_cli(self):
        parser = build_parser()
        args = parser.parse_args(["translate-video-text", "--input", "movie.mp4",
                                  "--from", "01:23:32.432", "--to", "01:23:53,456",
                                  "--video-translation-interval", "0,125"])
        self.assertEqual(requested_range(args), (5012.432, 5033.456))
        self.assertEqual(args.video_translation_interval, 0.125)
        for duration in ("234,342", "234.932"):
            args = parser.parse_args(["transcribe", "--from", "0,001", "--sequence-length", duration])
            self.assertEqual(requested_range(args), (0.001, round(0.001 + float(duration.replace(",", ".")), 3)))

    def test_all_artifact_json_writers_keep_milliseconds_and_legacy_integers(self):
        from video_audio_translator.output import write_json_output, write_outputs
        from video_audio_translator.video_translation import save_json
        from video_audio_translator.translation import load_transcript
        document = {"schema_version": "1.0", "language": "de", "source": {"duration_seconds": 5.678912},
                    "segments": [{"id": "one", "text": "test", "start": 1, "end": 2.345678,
                                  "words": [{"text": "test", "start": 1, "end": 2.345678, "probability": 0.123456789}]}],
                    "observations": [{"timestamp": 1.234567, "pts": 123456789}],
                    "processing": {"backend_options": {"custom_seconds": 0.123456789}}}
        original = copy.deepcopy(document)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, writer in enumerate((write_json_output, lambda doc, path, overwrite: save_json(path, doc, overwrite),
                                           lambda doc, path, overwrite: write_outputs(doc, (path, path.with_suffix(".srt")), overwrite))):
                path = root / f"out-{index}.json"
                writer(document, path, True)
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(saved["segments"][0]["start"], 1)
                self.assertEqual(saved["segments"][0]["end"], 2.346)
                self.assertEqual(saved["source"]["duration_seconds"], 5.679)
                self.assertEqual(saved["observations"][0]["timestamp"], 1.235)
                self.assertEqual(saved["observations"][0]["pts"], 123456789)
                self.assertEqual(saved["segments"][0]["words"][0]["probability"], 0.123456789)
                self.assertEqual(saved["processing"]["backend_options"]["custom_seconds"], 0.123456789)
                self.assertEqual(load_transcript(path)["segments"][0]["start"], 1)
            self.assertEqual(document, original)

    def test_pipeline_visual_modes_and_range_handoff(self):
        from video_audio_translator.pipeline import run_pipeline
        for mode, skip_mux in ((mode, skip) for mode in ("no", "extract", "extract-and-integrate")
                               for skip in (False, True)):
            with self.subTest(mode=mode, skip_mux=skip_mux), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                media = root / "movie.mp4"
                media.write_bytes(b"original")
                parser = build_parser(use_config_defaults=False)
                from video_audio_translator.cli_defaults import command_parsers
                for name in ("translate", "synthesize"):
                    command_parsers(parser)[name].set_defaults(range_from=1, range_to=2)
                invocation = ["run", "--input", str(media), "--source-language", "de", "--target-language", "en",
                              "--from", "10", "--to", "20", "--translate-visual-text", mode,
                              "--hide-text-for-review", str(mode == "extract").lower(),
                              "--skip", "validate-config", "--device", "cpu", "--render-threads", "4",
                              "--render-text-motion", "false"]
                if skip_mux:
                    invocation += ["--skip", "mux"]
                args = parser.parse_args(invocation)
                args.invocation = invocation
                calls = []

                def execute(stage, parser):
                    calls.append(stage.command)
                    if stage.command in ("transcribe", "mux", "translate-video-text"):
                        self.assertEqual(requested_range(stage), (10, 20))
                    else:
                        self.assertEqual(requested_range(stage), (0, None))
                    if stage.command in ("transcribe", "translate"):
                        from video_audio_translator.artifact_naming import requested_source
                        from video_audio_translator.output import default_transcription_output

                        metadata = requested_source(args, media, 100)
                        path = stage.output or default_transcription_output(media, "de", metadata)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(json.dumps({"schema_version": "1.0", "source": metadata,
                                                   "language": "de" if stage.command == "transcribe" else "en",
                                                   "segments": [{"id": "one", "start": 0, "end": 10, "text": "test"}]}), encoding="utf-8")
                        stage.result_json = path
                    elif stage.command == "synthesize":
                        stage.result_audio = stage.output
                    elif stage.command == "translate-video-text":
                        self.assertEqual(stage.render_threads, 4)
                        self.assertFalse(stage.render_text_motion)
                        self.assertEqual(stage.hide_text_for_review, mode == "extract")
                        self.assertEqual(stage.stop_after, "render" if mode == "extract-and-integrate" and skip_mux else "translate")
                        if mode == "extract-and-integrate":
                            stage.result_video = root / "visual.mp4"
                    elif stage.command == "mux":
                        self.assertEqual(stage.render_threads, 4)
                        self.assertFalse(stage.render_text_motion)
                        self.assertEqual(stage.hide_text_for_review, mode == "extract")
                        self.assertEqual(stage.input, media)
                        if mode == "extract-and-integrate":
                            self.assertTrue(str(stage.with_text).endswith('.json'))
                            self.assertIn('.visuals', stage.output.name)
                            self.assertFalse(stage.default_output)
                        stage.result_video = stage.output
                    return 0

                with patch('video_audio_translator.pipeline.run_stage_in_worker', side_effect=lambda *args: cli_module.run(*args)), patch("video_audio_translator.cli.run", side_effect=execute), \
                     patch("video_audio_translator.pipeline_state.PipelineState.record"), \
                     patch("video_audio_translator.pipeline.ensure_dependencies"), \
                     patch("video_audio_translator.media.inspect_media", return_value={"has_video": True, "audio_tracks": [{}]}), \
                     redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as stderr:
                    run_pipeline(args, parser)
                expected = ["transcribe", "translate", "synthesize"]
                if mode != "no":
                    expected.append("translate-video-text")
                self.assertEqual(calls, expected + ([] if skip_mux else ["mux"]))
                notice = ("Mux skipped: the rendered video retains original audio; "
                          "translated narration has not been attached.")
                self.assertEqual(notice in stderr.getvalue(), mode == "extract-and-integrate" and skip_mux)
                startup_notice = ("Mux is disabled: the video will receive translated visual text and retain original audio. "
                                  "Translated narration will not be attached.")
                self.assertEqual(startup_notice in stderr.getvalue(), mode == "extract-and-integrate" and skip_mux)
                if mode == "extract-and-integrate" and skip_mux:
                    self.assertLess(stderr.getvalue().index(startup_notice), stderr.getvalue().index("Step 1/"))


@unittest.skipUnless(importlib.util.find_spec("av") and importlib.util.find_spec("numpy"), "PyAV/numpy unavailable")
class MediaRangeTests(unittest.TestCase):
    def create_media(self, path):
        import av
        import numpy as np
        with av.open(str(path), "w", format="mp4") as out:
            video = out.add_stream("libx264", rate=25)
            video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
            audio = out.add_stream("aac", rate=24000)
            audio.layout = "mono"
            packets = []
            for index in range(75):
                frame = av.VideoFrame.from_ndarray(np.full((48, 64, 3), index * 3, dtype="uint8"), format="rgb24")
                frame.pts, frame.time_base = index + 50, Fraction(1, 25)
                packets.extend(video.encode(frame))
            packets.extend(video.encode())
            for index in range(0, 72000, 1024):
                frame = av.AudioFrame.from_ndarray(np.zeros((1, min(1024, 72000 - index)), dtype="float32"), format="fltp", layout="mono")
                frame.sample_rate, frame.pts, frame.time_base = 24000, index + 48000, Fraction(1, 24000)
                packets.extend(audio.encode(frame))
            packets.extend(audio.encode())
            for packet in sorted(packets, key=lambda p: p.dts * p.time_base):
                out.mux(packet)

    def test_cut_decodes_from_non_keyframe_and_rebases_audio_and_video(self):
        import av
        from video_audio_translator.media_cut import cut_media
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory) / "in.mp4", Path(directory) / "out.mp4"
            self.create_media(source)
            cut_media(source, output, 0.6, 1.8, origin=2)
            with av.open(str(output)) as container:
                frames = list(container.decode(video=0))
                self.assertEqual(len(frames), 30)
                self.assertAlmostEqual(float(frames[0].time), 0, places=2)
                self.assertAlmostEqual(float(frames[-1].time), 1.16, places=2)
            with av.open(str(output)) as container:
                stream = container.streams.audio[0]
                self.assertAlmostEqual(float(stream.duration * stream.time_base), 1.2, delta=0.05)
                self.assertTrue(list(container.decode(audio=0)))
            fractional = Path(directory) / "milliseconds.m4a"
            cut_media(source, fractional, 0.601, 1.803, origin=2, audio_only=True)
            with av.open(str(fractional)) as container:
                stream = container.streams.audio[0]
                self.assertAlmostEqual(float(stream.duration * stream.time_base), 1.202, delta=0.001)

    @unittest.skipUnless(importlib.util.find_spec("PIL") and importlib.util.find_spec("wordfreq"), "OCR support unavailable")
    def test_visual_extraction_selects_and_reuses_a_nonzero_range(self):
        from types import SimpleNamespace
        from video_audio_translator.video_translation import analyze_video
        from video_audio_translator.visual_text import DEFAULTS

        class OCR:
            dependencies, options, configuration, runtime_distributions = {}, {}, {}, []
            calls = 0

            def __init__(self, *args):
                pass

            @staticmethod
            def validate_model(path):
                pass

            @staticmethod
            def recognize(image):
                OCR.calls += 1
                return []

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            media, path = root / "in.mp4", root / "ocr.json"
            self.create_media(media)
            args = build_parser().parse_args(["translate-video-text", "--input", str(media), "--target-language", "en",
                                              "--from", "0.6", "--sequence-length", "1.2",
                                              "--video-translation-interval", "0,125"])
            args.invocation = ["translate-video-text"]
            model = {"backend": "fake", "directory": str(root), "files": []}
            dictionary = SimpleNamespace(settings={}, assess=lambda *args: None)
            with patch("video_audio_translator.video_translation.backend_class", return_value=OCR), \
                 patch("video_audio_translator.video_translation.ensure_model"), \
                 patch("video_audio_translator.visual_dictionary.DictionaryReview", return_value=dictionary), \
                 redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                document = analyze_video(args, media, path, model, root, DEFAULTS, {})
                calls = OCR.calls
                repeated = analyze_video(args, media, path, model, root, DEFAULTS, {})
            self.assertEqual(OCR.calls, calls)
            self.assertGreater(calls, 0)
            self.assertAlmostEqual(document["source"]["time_origin"], 2.6)
            self.assertAlmostEqual(document["source"]["duration"], 1.2)
            frames = repeated["frame_ocr"]["frames"]
            self.assertTrue(frames)
            self.assertGreaterEqual(len(frames), 8)
            self.assertTrue(all(0 <= f["timestamp"] < 1.2 for f in frames))

    def test_mux_uses_original_offset_from_cropped_narration(self):
        import av
        from video_audio_translator.media_cut import cut_media
        from video_audio_translator.muxing import run_mux
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, audio, output = root / "in.mp4", root / "speech.m4a", root / "out.mp4"
            self.create_media(source)
            cut_media(source, audio, 0.6, 1.8, origin=2, audio_only=True)
            audio.with_suffix(".json").write_text(json.dumps({"task": "synthesize", "source": {
                "path": str(source), "audio_stream": 0, "time_range": {"start": 0.6, "end": 1.8}}}), encoding="utf-8")
            args = build_parser().parse_args(["mux", "--input", str(source), "--audio", str(audio), "--output", str(output),
                                               "--from", "0.6", "--to", "1.8", "--overwrite"])
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                run_mux(args)
            with av.open(str(output)) as container:
                self.assertEqual(len(list(container.decode(video=0))), 30)
            with av.open(str(output)) as container:
                self.assertAlmostEqual(float(container.duration / av.time_base), 1.2, delta=0.1)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow unavailable")
    def test_visual_render_then_mux_does_not_crop_the_picture_twice(self):
        import av
        from video_audio_translator.media_cut import cut_media
        from video_audio_translator.muxing import run_mux
        from video_audio_translator.visual_render import preflight_render, render_video
        from video_audio_translator.visual_text import DEFAULTS
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, audio = root / "original.mp4", root / "speech.m4a"
            rendered, final = root / "visual.mp4", root / "final.mp4"
            self.create_media(source)
            cut_media(source, audio, 0.6, 1.8, origin=2, audio_only=True)
            audio.with_suffix(".json").write_text(json.dumps({"task": "synthesize", "source": {
                "path": str(source), "audio_stream": 0, "time_range": {"start": 0.6, "end": 1.8}}}), encoding="utf-8")
            visual = build_parser().parse_args(["translate-video-text", "--input", str(source), "--target-language", "en",
                                                "--from", "0.6", "--to", "1.8", "--overwrite", "--render-threads", "4"])
            document = {"source": {"width": 64, "height": 48, "time_origin": 2.6, "duration": 1.2,
                                   "time_range": {"start": 0.6, "end": 1.8}}, "tracks": []}
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                preflight_render(visual, source, DEFAULTS)
                render_video(visual, source, rendered, document, DEFAULTS)
                args = build_parser().parse_args(["mux", "--input", str(rendered), "--audio", str(audio),
                                                  "--audio-stream", "0", "--output", str(final),
                                                  "--from", "0.6", "--to", "1.8", "--overwrite"])
                args.preselected_video = True
                run_mux(args)
            for path in (rendered, final):
                with av.open(str(path)) as container:
                    self.assertEqual(len(list(container.decode(video=0))), 30)
                with av.open(str(path)) as container:
                    self.assertAlmostEqual(float(container.duration / av.time_base), 1.2, delta=0.1)


if __name__ == "__main__":
    unittest.main()
