import unittest
import io
import tempfile
from contextlib import redirect_stderr
from pathlib import Path
from datetime import datetime
from unittest.mock import MagicMock, patch

from video_audio_translator.progress import format_progress


class ProgressTests(unittest.TestCase):
    def setUp(self):
        clock = patch('video_audio_translator.progress.datetime')
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.clock.now.return_value = datetime(2026, 10, 26, 22, 3)

    def test_wallclock_is_read_for_each_update_and_uses_24_hour_time(self):
        self.clock.now.side_effect = [datetime(2026, 10, 26, 23, 59), datetime(2026, 10, 27, 0, 0)]
        self.assertEqual(format_progress(89, 3112, 'Rendering visual text', '9089.5/10212.8s | 227235 frames'),
                         ' 89% | 23:59 | elapsed 3112s | ETA  385s, 00:05 | Rendering visual text | 9089.5/10212.8s | 227235 frames')
        self.assertTrue(format_progress(90, 3113, 'Test').startswith(' 90% | 00:00 |'))

    def test_video_progress_suppresses_repeated_percentages_and_completion(self):
        from video_audio_translator.visual_progress import VideoProgress
        output = io.StringIO()
        with redirect_stderr(output):
            progress = VideoProgress('Mux', 307)
            for position in range(308):
                progress.update(position, 'copied packets')
            progress.update(307, 'complete', complete=True)
            progress.update(307, 'complete', complete=True)
        percentages = [int(line.split('%')[0]) for line in output.getvalue().splitlines()]
        self.assertEqual(percentages, list(range(101)))

    def test_download_progress_uses_percentages_or_one_unknown_update(self):
        from video_audio_translator.models import download_model
        for total in (307, None):
            with self.subTest(total=total), tempfile.TemporaryDirectory() as folder:
                response = MagicMock()
                response.__enter__.return_value = response
                response.headers = {'Content-Length': str(total)} if total else {}
                response.read.side_effect = [b'x'] * 307 + [b'']
                output = io.StringIO()
                model = {'directory': folder, 'files': [
                    {'name': 'model.bin', 'url': 'https://example.test/model.bin'}]}
                with redirect_stderr(output), patch('video_audio_translator.models.urlopen', return_value=response):
                    download_model('transcribe', resolved_model=model)
                lines = [line for line in output.getvalue().splitlines() if '% |' in line]
                percentages = [line.split('%')[0].strip() for line in lines]
                self.assertEqual(percentages, list(map(str, range(1, 101))) if total else ['---', '100'])
                self.assertEqual((Path(folder) / 'model.bin').read_bytes(), b'x' * 307)

    def test_column_alignment_at_percentage_and_time_boundaries(self):
        for percent in (0, 9, 10, 99, 100):
            for seconds in (0, 999, 1000, 9999):
                with self.subTest(percent=percent, seconds=seconds):
                    line = format_progress(percent, seconds, "OCR", "17 tracks")
                    parts = line.split(" | ")
                    self.assertEqual(len(parts[0]),4)
                    self.assertEqual(parts[1], "22:03")
                    self.assertEqual(len(parts[2]),13)
                    self.assertEqual(parts[2], f"elapsed {seconds:4d}s")
                    self.assertEqual(parts[4:], ["OCR","17 tracks"])
        self.assertEqual(format_progress(50,999,"Test").index(" | Test"),
                         format_progress(50,1000,"Test").index(" | Test"))

    def test_eta_unknown_complete_and_resume(self):
        self.assertIn("ETA   30s, 22:03", format_progress(25,10,"Test"))
        self.assertIn("ETA ----s, --:--", format_progress(0,10,"Test"))
        self.assertTrue(format_progress(None,10,"Test").startswith("---% | 22:03 | elapsed   10s | ETA ----s, --:--"))
        self.assertIn("ETA    0s, 22:03", format_progress(100,10,"Test"))
        self.assertIn("ETA ----s, --:--", format_progress(80,10,"Test",initial_percent=80))
        self.assertIn("ETA   10s, 22:03", format_progress(90,10,"Test",initial_percent=80))
        self.assertIn("ETA    1s, 22:03", format_progress(99,1,"Test"))

    def test_bounds_and_long_durations_preserve_actual_values(self):
        self.assertTrue(format_progress(110,-1,"Test").startswith("100% | 22:03 | elapsed    0s | ETA    0s"))
        self.assertIn("elapsed 10000s",format_progress(50,10000,"Test"))
        self.assertIn("ETA 10000s",format_progress(50,10000,"Test"))
        self.assertIn("---%",format_progress(float("nan"),0,"Test"))
        self.assertIn("elapsed ----s",format_progress(50,float("inf"),"Test"))
