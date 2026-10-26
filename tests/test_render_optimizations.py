import copy
import unittest
from collections import OrderedDict
from fractions import Fraction
from unittest.mock import patch

from PIL import Image, ImageDraw

import test_video_translation as samples
from video_audio_translator.motion_colors import MotionColors, prepare_motion_colors, anchor_pictures
from video_audio_translator.visual_overlap import compose_patches
from video_audio_translator.visual_render import make_patch, compact_text_patch, render_font, _text_resources, frame_sampled_tracks
from video_audio_translator.visual_text import DEFAULTS
from video_audio_translator.visual_motion import TextMotion


class RenderOptimizationTests(unittest.TestCase):
    def test_in_place_composition_matches_copy_mode_and_retains_cached_patches(self):
        image = Image.new("RGB", (120, 100), (10, 20, 30))
        entries = [{"id": "a", "patch": Image.new("RGB", (50, 30), "white"),
                    "layout": {"bbox": [10, 10, 60, 40], "font_size": 12,
                               "erase_bbox": [8, 8, 65, 45], "background": [10, 20, 30]}}]
        before, patch_before = image.tobytes(), entries[0]["patch"].tobytes()
        copied, expected_plan = compose_patches(image, entries, image.size, 10)
        self.assertEqual(image.tobytes(), before)
        result, plan = compose_patches(image, entries, image.size, 10, in_place=True)
        self.assertIs(result, image)
        self.assertEqual(result.tobytes(), copied.tobytes())
        self.assertEqual(plan, expected_plan)
        self.assertEqual(entries[0]["patch"].tobytes(), patch_before)

    def test_rgb_interpolation_uses_anchor_times_not_call_order(self):
        colors = MotionColors({"a": [(1, 3, [20, 40, 60], [180, 160, 140])]})
        self.assertEqual(colors.styles_at(2, ["a"], DEFAULTS)["a"]["background"], [100, 100, 100])
        self.assertEqual(colors.styles_at(1, ["a"], DEFAULTS)["a"]["background"], [20, 40, 60])
        self.assertEqual(colors.styles_at(.9, ["a"], DEFAULTS), {})
        self.assertEqual(colors.styles_at(3, ["a"], DEFAULTS), {})

    def test_moving_group_uses_shared_interpolated_color_without_reading_pixels(self):
        from test_background_sampling import region
        tracks = [region("a", [20, 20, 80, 60]), region("b", [60, 20, 120, 60])]
        style = MotionColors({"a": [(0, 1, [20, 20, 20], [180, 180, 180])]}).styles_at(.5, ["a"], DEFAULTS)
        with patch("video_audio_translator.visual_text.estimate_background", side_effect=AssertionError("Resampled motion frame")):
            sampled = frame_sampled_tracks(tracks, Image.new("RGB", (160, 100), "white"),
                                           (160, 100), DEFAULTS, style_overrides=style)
        self.assertEqual(sampled["a"]["style"], sampled["b"]["style"])
        self.assertEqual(sampled["a"]["style"]["background"], [100, 100, 100])


@unittest.skipUnless(samples.MEDIA_AVAILABLE, "Media dependencies unavailable")
class RenderOptimizationMediaTests(unittest.TestCase):
    def setUp(self):
        self.sample = samples.MediaTests()
        self.sample.setUp()
        self.addCleanup(self.sample.doCleanups)
        self.addCleanup(self.sample.tearDown)
        self.sample.create_media()

    def moving_document(self):
        document = self.sample.document()
        track = document["tracks"][0]
        track.update(end=4, observations=[
            {"timestamp": stamp, "sample_image": f"f-{index}.jpg", "raw_text": track["raw_text"],
             "bbox": [x, 58, x+178, 98]}
            for index, (stamp, x) in enumerate(((0, 32), (1, 40), (3, 60)))])
        return document

    def test_color_reuse_never_rasterizes_glyphs_again_and_matches_direct_rgb_drawing(self):
        track = self.sample.document()["tracks"][0]
        track["translated_text"] = "Cached letters\nwith accents: éö"
        make_patch(track, (320, 180), self.sample.font, DEFAULTS)
        key, recipe = _text_resources.last_recipe
        canvas, xy, wrapped, size, spacing, alignment, layout, th, pad, _ = recipe
        for background, foreground in (([240, 235, 230], [0, 0, 0]), ([20, 30, 40], [255, 255, 255])):
            changed = dict(track, style={"background": background, "foreground": foreground})
            with patch.object(ImageDraw.ImageDraw, "multiline_text", side_effect=AssertionError("Repeated glyph rasterization")):
                actual, _, actual_layout = make_patch(changed, (320, 180), self.sample.font, DEFAULTS)
            expected = Image.new("RGB", canvas, tuple(actual_layout["background"]))
            ImageDraw.Draw(expected).multiline_text(xy, wrapped, font=render_font(self.sample.font, size, key[0]),
                fill=tuple(actual_layout["foreground"]), spacing=spacing, align=alignment)
            expected, _, _ = compact_text_patch(expected, copy.deepcopy(layout), th, pad)
            self.assertEqual(actual.tobytes(), expected.tobytes())

    def test_only_three_anchor_pictures_supply_two_motion_intervals_and_range_reuses_them(self):
        document = self.moving_document()
        track = document["tracks"][0]
        motion = TextMotion(document)
        colors, metrics = prepare_motion_colors(self.sample.media, Fraction(2), motion,
            {track["id"]: track}, [(0, 4, track["id"])], DEFAULTS)
        self.assertEqual(metrics, {"motion_color_anchor_frames": 3, "motion_color_intervals": 2})
        left = colors.styles_at(1, [track["id"]], DEFAULTS)[track["id"]]["background"]
        right = colors.records[track["id"]][-1][3]
        middle = colors.styles_at(2, [track["id"]], DEFAULTS)[track["id"]]["background"]
        self.assertEqual(middle, [round((a+b)/2) for a, b in zip(left, right)])
        selected, _ = prepare_motion_colors(self.sample.media, Fraction("3.4"), motion.rebased(1.4),
            {track["id"]: track}, [(0, 1, track["id"])], DEFAULTS)
        self.assertEqual(selected.styles_at(.6, [track["id"]], DEFAULTS)[track["id"]]["background"], middle)
        final = list(anchor_pictures(self.sample.media, Fraction(2), [4]))[0][1]
        import av
        with av.open(str(self.sample.media)) as video:
            expected = list(video.decode(video=0))[-1].to_image()
        self.assertEqual(final.tobytes(), expected.tobytes())

    def test_preview_uses_the_same_interpolated_color_as_export_and_does_not_mutate_input(self):
        from video_audio_translator.visual_render import FramePainter
        from video_audio_translator.visual_review_render import FinalTextPreview
        document = self.moving_document()
        track = document["tracks"][0]
        motion = TextMotion(document)
        colors, _ = prepare_motion_colors(self.sample.media, Fraction(2), motion,
            {track["id"]: track}, [(0, 4, track["id"])], DEFAULTS)
        patch_image, position, layout = make_patch(track, (320, 180), self.sample.font, DEFAULTS)
        painter = FramePainter({track["id"]: track}, {track["id"]: layout},
            {track["id"]: (patch_image, position)}, (320, 180), DEFAULTS, self.sample.font, motion, 1,
            motion_colors=colors, in_place=True)
        image = list(anchor_pictures(self.sample.media, Fraction(2), [2]))[0][1]
        expected, _ = painter.paint(image.copy(), 2, [track["id"]])
        preview = FinalTextPreview.__new__(FinalTextPreview)
        preview.cache, preview.cache_bytes = OrderedDict(), 0
        before = image.tobytes()
        actual, _ = preview._render_request(image, document["tracks"], (320, 180), DEFAULTS, None, 2, document)
        self.assertEqual(actual.tobytes(), expected.tobytes())
        self.assertEqual(image.tobytes(), before)


if __name__ == "__main__":
    unittest.main()
