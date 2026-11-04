"""Rasterized text must retain every glyph row after centering/cropping."""

import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from video_audio_translator.visual_render import make_patch, render_font, _text_resources
from video_audio_translator.visual_text import DEFAULTS


class GlyphClippingTests(unittest.TestCase):
    def test_centered_labels_match_unclipped_integer_origin_reference(self):
        font = Path('C:/Windows/Fonts/times.ttf')
        if not font.exists():
            self.skipTest('Times New Roman regression font unavailable')
        for text, box in [('квазар', [610, 231, 709, 265]),
                          ('галактика типа «ребёнок»', [126, 183, 214, 228]),
                          ('галактики типа «ребёнок»', [1064, 564, 1157, 613]),
                          ('Égj Åй', [100, 100, 199, 134])]:
            with self.subTest(text=text):
                track = dict(id='test', bbox=box, translated_text=text,
                             style=dict(background=[0, 0, 0], foreground=[255, 255, 255]))
                patch, _, _ = make_patch(track, (1280, 720), str(font), DEFAULTS)
                key, recipe = _text_resources.last_recipe
                _, _, wrapped, size, spacing, alignment, *_ = recipe
                reference = Image.new('L', (500, 500))
                ImageDraw.Draw(reference).multiline_text(
                    (50, 50), wrapped, font=render_font(str(font), size, key[0]),
                    spacing=spacing, align=alignment, fill=255)
                actual = patch.convert('L')
                # Compare all ink, independent of centering and vertical compaction.
                actual = actual.crop(actual.getbbox())
                reference = reference.crop(reference.getbbox())
                self.assertEqual(actual.size, reference.size)
                self.assertEqual(actual.tobytes(), reference.tobytes())
                cached, _, _ = make_patch(track, (1280, 720), str(font), DEFAULTS)
                self.assertEqual(cached.tobytes(), patch.tobytes())
