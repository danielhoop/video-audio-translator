import unittest
from fractions import Fraction
from types import SimpleNamespace

from video_audio_translator.render_statistics import motion_frame_statistics
import test_video_translation as samples


class MotionStatisticsTests(unittest.TestCase):
    def statistics(self, intervals, records=None, duration=4, offset=0, rate=25, box=None):
        tracks = {identifier: {"bbox": box or [10, 10, 90, 40]} for _, _, identifier in intervals}
        motion = SimpleNamespace(dimensions=(320, 180), records=records or {})
        return motion_frame_statistics(motion, tracks, intervals, duration, rate, offset)

    def test_overlapping_labels_count_frames_once_and_only_visible_motion_counts(self):
        records = {"a": [(0, 4, 10, 10, 110, 10)], "b": [(1, 3, 10, 10, 10, 10)]}
        stats = self.statistics([(0, 1, "a"), (3, 4, "a"), (0, 4, "b")], records)
        self.assertEqual(stats["text_frames"], 100)
        self.assertEqual(stats["moving_text_frames"], 50)
        self.assertEqual(stats["static_only_text_frames"], 50)
        self.assertEqual(stats["moving_text_percent"], 50)

    def test_stationary_motion_matches_and_empty_render_have_no_moving_frames(self):
        stats = self.statistics([(0, 4, "a")], {"a": [(0, 4, 10, 10, 10, 10)]})
        self.assertEqual(stats["moving_text_frames"], 0)
        self.assertEqual(stats["static_only_text_frames"], 100)
        empty = self.statistics([])
        self.assertEqual(empty["text_frames"], 0)
        self.assertEqual(empty["moving_text_percent"], 0)

    def test_half_open_boundaries_and_non_frame_aligned_range(self):
        stats = self.statistics([(0, .1, "a")], {"a": [(0, .063, 10, 10, 20, 10)]},
                                duration=.1, offset=Fraction(".137"))
        # Original grid in this window: .023 and .063; motion ends at .063.
        self.assertEqual(stats["text_frames"], 2)
        self.assertEqual(stats["moving_text_frames"], 1)

    def test_static_hold_after_moving_interval_is_not_motion(self):
        stats = self.statistics([(0, 4, "a")], {"a": [(0, 1, 10, 10, 20, 10)]})
        self.assertEqual(stats["moving_text_frames"], 25)
        self.assertEqual(stats["static_only_text_frames"], 75)

    def test_clamped_paths_and_full_width_boxes_do_not_falsely_count_movement(self):
        stats = self.statistics([(0, 4, "a")], {"a": [(0, 4, -100, 10, -10, 10)]})
        self.assertEqual(stats["moving_text_frames"], 0)
        stats = self.statistics([(0, 4, "a")], {"a": [(0, 4, -100, 10, 100, 10)]}, box=[0, 10, 320, 40])
        self.assertEqual(stats["moving_text_frames"], 0)

    def test_clipped_movement_and_fractional_rate(self):
        stats = self.statistics([(0, 4, "a")], {"a": [(0, 4, -100, 10, 100, 10)]})
        self.assertEqual(stats["moving_text_frames"], 50)
        stats = self.statistics([(0, 1, "a")], rate=Fraction(30000, 1001))
        self.assertEqual(stats["text_frames"], 30)
        self.assertTrue(stats["estimated"])


@unittest.skipUnless(samples.MEDIA_AVAILABLE, "Media dependencies unavailable")
class MotionStatisticsMediaTests(unittest.TestCase):
    def test_console_before_render_and_report_use_only_rendered_visible_text(self):
        import copy
        import io
        import json
        from contextlib import redirect_stdout, redirect_stderr
        from video_audio_translator.visual_render import render_video
        from video_audio_translator.visual_text import DEFAULTS

        sample = samples.MediaTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.addCleanup(sample.tearDown)
        sample.create_media(audio_tracks=0)
        document = sample.document()
        track = document["tracks"][0]
        track.update(hidden_spans=[{"start": .4, "end": .8}], observations=[
            {"timestamp": stamp, "sample_image": f"f-{index}.jpg", "raw_text": track["raw_text"],
             "bbox": [x, 58, x+178, 98]}
            for index, (stamp, x) in enumerate(((0, 32), (1, 60), (2, 60)))])
        for identifier, extra in (("disabled", {"enabled": False}),
                                   ("unreviewed", {"reviewed": False, "review_reasons": ["low-confidence"]})):
            ignored = copy.deepcopy(track)
            ignored.update(id=identifier, text=identifier, raw_text=identifier, end=4, observations=[],
                           hidden_spans=[], **extra)
            document["tracks"].append(ignored)
        args = sample.args
        args.hide_text_for_review, args.render_threads = True, 2
        destination = sample.root / "statistics.mp4"
        console = io.StringIO()
        with redirect_stdout(console), redirect_stderr(io.StringIO()):
            render_video(args, sample.media, destination, document, DEFAULTS)
        stats = json.loads(destination.with_suffix(".render.json").read_text())["text_motion_statistics"]
        self.assertEqual(stats["text_frames"], 65)
        self.assertEqual(stats["moving_text_frames"], 15)
        self.assertEqual(stats["static_only_text_frames"], 50)
        output = console.getvalue()
        self.assertIn("15/65 frames with rendered text moving (23.1%)", output)
        self.assertLess(output.index("Visual motion prepared"), output.index("Text motion estimate"))
        self.assertLess(output.index("Text motion estimate"), output.index("Initializing independent"))


if __name__ == "__main__":
    unittest.main()
