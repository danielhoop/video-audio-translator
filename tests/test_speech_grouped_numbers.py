import unittest
from video_audio_translator.pronunciation import prepare_speech_text


class GroupedNumbersTests(unittest.TestCase):
    def test_grouped_numbers_and_original_text(self):
        text = "10 000; 1 000 000; 12\u00a0345; 123\u202f456,78; 10 20; 10000; 10\n000"
        self.assertEqual(prepare_speech_text(text, {}, object(), {}),
                         "10000; 1000000; 12345; 123456,78; 10 20; 10000; 10\n000")
        self.assertIn("10 000", text)
