"""Quarter-turn OCR selection, grouping and overlay coordinate checks."""

import unittest
from pathlib import Path

from video_audio_translator.visual_orientation import rotation_angles, rotate_box, upright_vertical_lines
from video_audio_translator.visual_text import group_lines, DEFAULTS


def line(text, box, confidence=0.9, **extra):
    x0, y0, x1, y1 = box
    return dict(text=text, confidence=confidence,
                polygon=[[x0,y0],[x1,y0],[x1,y1],[x0,y1]], **extra)


class OrientationTests(unittest.TestCase):
    def test_angles_and_disable(self):
        self.assertEqual(rotation_angles("90,-90"), (90,270))
        self.assertEqual(rotation_angles("90,270,90"), (90,270))
        self.assertEqual(rotation_angles("none"), ())
        for value in ("", "45", "90,", "180", "450", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                rotation_angles(value)

    def test_mixed_diagram_lines_do_not_merge_even_without_rotation_passes(self):
        groups = group_lines([line("Dunkel-", [351,212,446,239]),
                              line("strom", [364,242,432,268]),
                              line("FunpeT", [267,300,306,409])])
        self.assertEqual([group["raw_text"] for group in groups], ["Dunkel-\nstrom", "FunpeT"])

    def test_selective_recognition_keeps_coordinates_and_direction_evidence(self):
        from PIL import Image
        image = Image.new("RGB", (200,200))
        lines = [line("unpeT", [5,20,30,150]), line("horizontal", [50,20,150,40])]
        calls = []
        def recognize(crop, angle):
            calls.append(angle)
            return [line("u npe" if angle == 90 else "Ladu n g", [0,0,*crop.size],
                         confidence=0.81 if angle == 90 else 0.90)]
        def frequency(word, language):
            return {"Ladung":4.2, "npe":1.6}.get(word, 0)
        result = upright_vertical_lines(image, lines, (90,270), recognize, frequency, ["de"])
        self.assertEqual(calls, [90,270])
        self.assertEqual(result[0]["rotation"], 270)
        self.assertEqual(result[0]["text"], "Ladu n g")
        self.assertEqual(result[0]["polygon"], lines[0]["polygon"])
        self.assertNotIn("rotation", lines[0])
        self.assertEqual(result[1], lines[1])
        self.assertEqual(upright_vertical_lines(image, lines, (), recognize, frequency, ["de"]), lines)
        self.assertEqual(calls, [90,270])

    def test_overlay_is_inverse_rotation_of_upright_render_including_bounds(self):
        from video_audio_translator.visual_render import make_patch
        font = next((str(path) for path in (Path("C:/Windows/Fonts/arial.ttf"),
                    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")) if path.exists()), None)
        if not font:
            self.skipTest("No test font")
        dimensions = (320,240)
        for angle in (90,270):
            for text in ("Charge", "A much longer translated diagram label"):
                track = dict(id="vertical", bbox=[10,40,35,180], rotation=angle,
                             translated_text=text, line_count=1,
                             style={"background":[0,0,0], "foreground":[255,255,255]})
                upright = dict(track, rotation=0, bbox=rotate_box(track["bbox"], dimensions, angle))
                expected, _, expected_layout = make_patch(upright, dimensions[::-1], font, DEFAULTS)
                patch, position, layout = make_patch(track, dimensions, font, DEFAULTS)
                self.assertEqual(patch.tobytes(), expected.rotate(-angle, expand=True).tobytes())
                self.assertEqual(layout["bbox"], rotate_box(expected_layout["bbox"], dimensions[::-1], 360-angle))
                self.assertEqual(position, tuple(layout["bbox"][:2]))
                self.assertEqual(patch.size, (layout["bbox"][2]-position[0], layout["bbox"][3]-position[1]))
                self.assertTrue(0 <= position[0] < layout["bbox"][2] <= dimensions[0])
                self.assertTrue(0 <= position[1] < layout["bbox"][3] <= dimensions[1])


if __name__ == "__main__":
    unittest.main()
