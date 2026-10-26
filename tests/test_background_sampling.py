"""Frame-local background grouping and shared RGB border medians."""

import copy
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from video_audio_translator.visual_render import frame_sampled_tracks
from video_audio_translator.visual_text import DEFAULTS, settings_from_config, estimate_background


def region(identifier, box, **extra):
    x0, y0, x1, y1 = box
    return dict(id=identifier, bbox=box,
                polygon=[[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
                style={"background": [255, 0, 0], "foreground": [255, 255, 255]}, **extra)


class BackgroundSamplingTests(unittest.TestCase):
    def test_transitive_groups_resample_each_frame_without_mutating_tracks(self):
        tracks = [region("a", [20, 20, 60, 60]), region("c", [90, 20, 130, 60]),
                  region("b", [50, 20, 100, 60]), region("isolated", [160, 20, 190, 60])]
        original = copy.deepcopy(tracks)
        for color in ((25, 30, 35), (220, 225, 230)):
            image = Image.new("RGB", (220, 100), color)
            result = frame_sampled_tracks(tracks, image, image.size, DEFAULTS)
            for identifier in ("a", "b", "c"):
                self.assertEqual(result[identifier]["style"]["background"], list(color))
            self.assertIs(result["isolated"], tracks[-1])
        self.assertEqual(tracks, original)

    def test_single_keeps_independent_sampling(self):
        tracks = [region("a", [20, 20, 80, 60], sample_background=True),
                  region("b", [60, 20, 120, 60], sample_background=True)]
        image = Image.new("RGB", (160, 100), (20, 30, 40))
        ImageDraw.Draw(image).rectangle((90, 0, 159, 99), fill=(200, 210, 220))
        settings = DEFAULTS
        single = frame_sampled_tracks(tracks, image, image.size,
                                      {**settings, "text_background_sampling": "single"})
        self.assertNotEqual(single["a"]["style"]["background"], single["b"]["style"]["background"])
        grouped = frame_sampled_tracks(tracks, image, image.size, settings)
        self.assertEqual(grouped["a"]["style"], grouped["b"]["style"])
        # Most corner and border-midpoint patches are dark: median stays dark.
        self.assertEqual(grouped["a"]["style"]["background"], [20, 30, 40])

    def test_scaled_preview_samples_every_group_polygon_once(self):
        tracks = [region("a", [20, 20, 80, 60]), region("b", [60, 20, 120, 60])]
        image = Image.new("RGB", (80, 50), "white")
        from video_audio_translator.visual_text import estimate_background
        with patch("video_audio_translator.visual_text.estimate_background", wraps=estimate_background) as sample:
            frame_sampled_tracks(tracks, image, (160, 100), DEFAULTS)
        sample.assert_called_once()
        polygons = sample.call_args.kwargs["polygons"]
        self.assertEqual(len(polygons), 2)
        self.assertEqual(polygons[0][0], [30, 10])

    def test_corners_and_midpoints_have_equal_weight_without_consistency_checks(self):
        polygon = [[40, 40], [200, 40], [200, 120], [40, 120]]
        settings = DEFAULTS
        centers = ((120, 25), (215, 80), (120, 135), (25, 80))
        for x, y in centers:
            with self.subTest(border=(x, y)):
                image = Image.new('RGB', (240, 160), (20, 20, 20))
                ImageDraw.Draw(image).rectangle((x-10, y-10, x+10, y+10), fill=(100, 100, 100))
                style = estimate_background(image, polygon, settings)
                self.assertEqual(style['method'], 'outside-border-median-3x3')
                self.assertEqual(style['background'], [20, 20, 20])
                self.assertNotIn('flat', style)
                self.assertNotIn('spread', style)
        # Equal weight for the four corners and four border midpoints.
        image = Image.new('RGB', (240, 160), (20, 20, 20))
        for x, y in centers:
            ImageDraw.Draw(image).rectangle((x-10, y-10, x+10, y+10), fill=(100, 100, 100))
        self.assertEqual(estimate_background(image, polygon, settings)['background'], [60, 60, 60])

    def test_median_uses_all_72_pixels_without_per_patch_modes(self):
        image = Image.new("RGB", (240, 160), "white")
        polygon = [[40, 40], [200, 40], [200, 120], [40, 120]]
        with patch.object(image, "crop", wraps=image.crop) as crop:
            estimate_background(image, polygon, DEFAULTS)
        boxes = [call.args[0] for call in crop.call_args_list]
        self.assertEqual(len(boxes), 8)
        for index, (x0, y0, x1, y1) in enumerate(boxes):
            self.assertEqual((x1-x0, y1-y0), (3, 3))
            for pixel, (x, y) in enumerate((x, y) for y in range(y0, y1) for x in range(x0, x1)):
                value = 100 if index >= 3 and pixel < 5 else 0
                image.putpixel((x, y), (value, value, value))
        # 47 black and 25 gray pixels. Taking a median of the eight patch
        # medians would instead return gray because five patches have gray modes.
        style = estimate_background(image, polygon, DEFAULTS)
        self.assertEqual(style["background"], [0, 0, 0])

    def test_frame_edges_translate_whole_patches_instead_of_clipping(self):
        image = Image.new("RGB", (16, 12), (20, 30, 40))
        polygon = [[0, 0], [16, 0], [16, 12], [0, 12]]
        with patch.object(image, "crop", wraps=image.crop) as crop, \
                patch.object(image, "convert", side_effect=AssertionError("Full-frame conversion is unnecessary")):
            style = estimate_background(image, polygon, DEFAULTS)
        self.assertEqual(style["background"], [20, 30, 40])
        boxes = [call.args[0] for call in crop.call_args_list]
        self.assertEqual(len(boxes), 8)
        for x0, y0, x1, y1 in boxes:
            self.assertEqual((x1-x0, y1-y0), (3, 3))
            self.assertTrue(0 <= x0 < x1 <= 16 and 0 <= y0 < y1 <= 12)
        for box in ((0, 0, 3, 3), (13, 0, 16, 3), (13, 9, 16, 12), (0, 9, 3, 12)):
            self.assertIn(box, boxes)

    def test_array_and_crop_sampling_agree_and_tiny_frames_remain_supported(self):
        import numpy as np
        for width, height in ((16, 12), (2, 1), (1, 1)):
            with self.subTest(size=(width, height)):
                pixels = np.random.default_rng(4).integers(0, 100, (height, width, 3), dtype=np.uint8)
                image = Image.fromarray(pixels)
                polygon = [[0, 0], [width, 0], [width, height], [0, height]]
                self.assertEqual(estimate_background(image, polygon, DEFAULTS),
                                 estimate_background(image, polygon, DEFAULTS, pixels=pixels))

    def test_group_sampling_does_not_copy_the_full_rgb_frame(self):
        tracks = [region("a", [20, 20, 80, 60]), region("b", [60, 20, 120, 60])]
        image = Image.new("RGB", (160, 100), (20, 30, 40))
        with patch.object(image, "convert", side_effect=AssertionError("Unnecessary full-frame copy")):
            result = frame_sampled_tracks(tracks, image, image.size, DEFAULTS)
        self.assertEqual(result["a"]["style"]["background"], [20, 30, 40])

    def test_setting_validation(self):
        self.assertEqual(settings_from_config({})["text_background_sampling"], "grouped")
        with self.assertRaisesRegex(ValueError, "single or grouped"):
            settings_from_config({"video-translation": {"text_background_sampling": "bad"}})
