import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

import test_video_translation as samples
from video_audio_translator.cli import build_parser
from video_audio_translator.backend_registry import read_config
from video_audio_translator.config_validation import validate_defaults
from video_audio_translator.visual_motion import TextMotion
from video_audio_translator.visual_text import DEFAULTS


class RenderTextMotionOptionsTests(unittest.TestCase):
    def test_default_true_bare_and_explicit_boolean_on_all_render_commands(self):
        parser = build_parser(use_config_defaults=False)
        for command, arguments in (("translate-video-text", ["--input", "movie.mp4"]),
                                   ("mux", ["--input", "movie.mp4", "--audio", "speech.m4a"]),
                                   ("run", ["--input", "movie.mp4", "--target-language", "en"])):
            for flags, expected in (([], True), (["--render-text-motion"], True),
                                    (["--render-text-motion", "true"], True),
                                    (["--render-text-motion", "false"], False)):
                with self.subTest(command=command, flags=flags):
                    self.assertEqual(parser.parse_args([command, *arguments, *flags]).render_text_motion, expected)

    def test_configured_defaults_inherit_and_explicit_true_wins(self):
        config = read_config()
        config["defaults"]["translate-video-text"]["render-text-motion"] = False
        config["defaults"]["mux"]["render-text-motion"] = False
        validate_defaults(config)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            parser = build_parser(path)
            for command, arguments in (("translate-video-text", ["--input", "movie.mp4"]),
                                       ("mux", ["--input", "movie.mp4", "--audio", "speech.m4a"]),
                                       ("run", ["--input", "movie.mp4", "--target-language", "en"])):
                self.assertFalse(parser.parse_args([command, *arguments]).render_text_motion)
                self.assertTrue(parser.parse_args([command, *arguments, "--render-text-motion"]).render_text_motion)
            config["defaults"]["mux"]["render-text-motion"] = "false"
            with self.assertRaisesRegex(ValueError, "render-text-motion"):
                validate_defaults(config)

    def test_disabled_motion_does_not_build_or_adjust_timeline(self):
        from test_static_frame_reuse import StaticFrameReuseTests
        document = StaticFrameReuseTests().motion_document()
        before = copy.deepcopy(document)
        with patch("video_audio_translator.visual_review.frame_index", side_effect=AssertionError("Motion matching was not disabled")):
            motion = TextMotion(document, enabled=False)
        self.assertEqual(motion.records, {})
        for track in document["tracks"]:
            self.assertIs(motion.timeline(track), track)
            self.assertIs(motion.move(track, 1.5), track)
        self.assertEqual(document, before)


@unittest.skipUnless(samples.MEDIA_AVAILABLE, "Media dependencies unavailable")
class RenderTextMotionMediaTests(unittest.TestCase):
    def test_chunk_export_only_draws_target_original_while_covered(self):
        from video_audio_translator.visual_render import render_video
        sample = samples.MediaTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.addCleanup(sample.tearDown)
        sample.create_media()
        document = sample.document()
        original = document['tracks'][0]
        original.update(start=0, end=4, translation_status='already-target-language',
                        translated_text='Original title')
        overlay = copy.deepcopy(original)
        overlay.update(id='overlay', start=1, end=2, translation_status='translated',
                       translated_text='New overlay')
        document['tracks'].append(overlay)
        before = copy.deepcopy(document)
        args = sample.args
        args.translated_audio, args.audio_stream = sample.audio, 0
        args.render_text_motion, args.render_threads = False, 2
        destination = sample.root / 'conditional-target.mp4'
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            render_video(args, sample.media, destination, document, DEFAULTS)
        report = json.loads(destination.with_suffix('.render.json').read_text())
        layouts = report['overlap_layouts']
        self.assertTrue(any(item['start'] < 1 and item['placements'] == []
                            and item['preserved_ids'] == [original['id']] for item in layouts))
        self.assertTrue(any(1 <= item['start'] < 2 and
                            {p['id'] for p in item['placements']} == {original['id'], 'overlay'}
                            and not item['remaining_overlaps'] for item in layouts))
        self.assertTrue(any(item['start'] >= 2 and item['placements'] == []
                            and item['preserved_ids'] == [original['id']] for item in layouts))
        self.assertEqual(document, before)

    def test_disabled_chunk_render_matches_saved_static_positions_and_preserves_audio_and_visibility(self):
        import av
        from video_audio_translator.visual_render import render_video
        sample = samples.MediaTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.addCleanup(sample.tearDown)
        sample.create_media()
        document = sample.document()
        track = document["tracks"][0]
        track.update(end=4, hidden_spans=[{"start": .4, "end": .8}], observations=[
            {"timestamp": stamp, "sample_image": f"f-{index}.jpg", "raw_text": track["raw_text"],
             "bbox": [x, 58, x+178, 98]}
            for index, (stamp, x) in enumerate(((0, 32), (1, 60), (3, 100)))])
        before = copy.deepcopy(document)
        static = copy.deepcopy(document)
        static["tracks"][0].pop("observations")
        args = sample.args
        args.translated_audio, args.audio_stream = sample.audio, 0
        results = []
        for enabled, workers, data in ((False, 2, document), (True, 1, static)):
            args.render_text_motion, args.render_threads = enabled, workers
            destination = sample.root / f"motion-{enabled}.mp4"
            console = io.StringIO()
            with redirect_stdout(console), redirect_stderr(io.StringIO()):
                if not enabled:
                    with patch("video_audio_translator.motion_colors.prepare_motion_colors", side_effect=AssertionError("Sampled disabled motion")):
                        render_video(args, sample.media, destination, data, {**DEFAULTS, "crf": 0})
                else:
                    render_video(args, sample.media, destination, data, {**DEFAULTS, "crf": 0})
            with av.open(str(destination)) as video:
                frames = [(frame.pts*frame.time_base, frame.to_image().tobytes()) for frame in video.decode(video=0)]
            with av.open(str(destination)) as audio:
                packets = [(packet.stream.index, packet.pts*packet.time_base, bytes(packet))
                           for packet in audio.demux(audio.streams.audio) if packet.size]
            results.append((frames, packets))
            if not enabled:
                report = json.loads(destination.with_suffix(".render.json").read_text())
                self.assertFalse(report["render_text_motion"])
                self.assertEqual(report["text_motion"], [])
                self.assertEqual(report["text_motion_statistics"]["moving_text_frames"], 0)
                self.assertEqual(report["text_motion_statistics"]["text_frames"], 90)
                self.assertEqual(report["motion_color_anchor_frames"], 0)
                self.assertIn("Text motion disabled", console.getvalue())
                self.assertNotIn("Preparing background colors", console.getvalue())
        self.assertEqual(results[0], results[1])
        self.assertEqual(document, before)


if __name__ == "__main__":
    unittest.main()
