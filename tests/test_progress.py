import unittest

from video_audio_translator.progress import format_progress


class ProgressTests(unittest.TestCase):
    def test_column_alignment_at_percentage_and_time_boundaries(self):
        for percent in (0, 9, 10, 99, 100):
            for seconds in (0, 999, 1000, 9999):
                with self.subTest(percent=percent, seconds=seconds):
                    line = format_progress(percent, seconds, "OCR", "17 tracks")
                    parts = line.split(" | ")
                    self.assertEqual(len(parts[0]),4)
                    self.assertEqual(len(parts[1]),13)
                    self.assertEqual(parts[1], f"elapsed {seconds:4d}s")
                    self.assertEqual(parts[3:], ["OCR","17 tracks"])
        self.assertEqual(format_progress(50,999,"Test").index(" | Test"),
                         format_progress(50,1000,"Test").index(" | Test"))

    def test_eta_unknown_complete_and_resume(self):
        self.assertIn("ETA   30s", format_progress(25,10,"Test"))
        self.assertIn("ETA ----s", format_progress(0,10,"Test"))
        self.assertTrue(format_progress(None,10,"Test").startswith("---% | elapsed   10s | ETA ----s"))
        self.assertIn("ETA    0s", format_progress(100,10,"Test"))
        self.assertIn("ETA ----s", format_progress(80,10,"Test",initial_percent=80))
        self.assertIn("ETA   10s", format_progress(90,10,"Test",initial_percent=80))
        self.assertIn("ETA    1s", format_progress(99,1,"Test"))

    def test_bounds_and_long_durations_preserve_actual_values(self):
        self.assertTrue(format_progress(110,-1,"Test").startswith("100% | elapsed    0s | ETA    0s"))
        self.assertIn("elapsed 10000s",format_progress(50,10000,"Test"))
        self.assertIn("ETA 10000s",format_progress(50,10000,"Test"))
        self.assertIn("---%",format_progress(float("nan"),0,"Test"))
        self.assertIn("elapsed ----s",format_progress(50,float("inf"),"Test"))
