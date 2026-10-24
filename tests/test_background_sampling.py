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
        settings = {**DEFAULTS, "color_tolerance": 500}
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

    def test_every_border_midpoint_contributes_to_background_evidence(self):
        polygon = [[40, 40], [200, 40], [200, 120], [40, 120]]
        settings = {**DEFAULTS, 'color_tolerance': 500}
        centers = ((120, 25), (215, 80), (120, 135), (25, 80))
        for x, y in centers:
            with self.subTest(border=(x, y)):
                image = Image.new('RGB', (240, 160), (20, 20, 20))
                ImageDraw.Draw(image).rectangle((x-10, y-10, x+10, y+10), fill=(100, 100, 100))
                style = estimate_background(image, polygon, settings)
                self.assertEqual(style['method'], 'outside-border')
                self.assertTrue(style['flat'])
                self.assertGreater(style['spread'], 100)
        # Equal weight for the four corners and four border midpoints.
        image = Image.new('RGB', (240, 160), (20, 20, 20))
        for x, y in centers:
            ImageDraw.Draw(image).rectangle((x-10, y-10, x+10, y+10), fill=(100, 100, 100))
        self.assertEqual(estimate_background(image, polygon, settings)['background'], [60, 60, 60])

    def test_setting_validation(self):
        self.assertEqual(settings_from_config({})["text_background_sampling"], "grouped")
        with self.assertRaisesRegex(ValueError, "single or grouped"):
            settings_from_config({"video-translation": {"text_background_sampling": "bad"}})
