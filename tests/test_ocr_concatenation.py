"""Dictionary-supported letter joins preserve raw text and numeric boundaries."""

import unittest
from video_audio_translator.visual_text import concatenate_ocr_letters
from video_audio_translator.cli import build_parser


class ConcatenationTests(unittest.TestCase):
    def frequency(self, word, language):
        return {"Ladung":4.02, "dung":2.9, "Strom":4.7, "round":5.14,
                "around":5.77, "am":5.78, "ab":3.0, "abcd":4.5}.get(word, 0)

    def test_leading_trailing_and_both_sides_with_multiple_letters(self):
        for source in ("Ladu n g", "L a dung", "L adu n g"):
            corrected, audit = concatenate_ocr_letters(source, "de", self.frequency)
            self.assertEqual(corrected, "Ladung")
            self.assertEqual(audit[0]["from"], source)
            self.assertEqual(audit[0]["to"], "Ladung")
            self.assertEqual(audit[0]["reason"], "auto-concat")

    def test_digits_punctuation_newlines_symbols_and_valid_words_are_preserved(self):
        for source in ("Strom I", "a round", "I am", "Ladu n 2 g", "Ladu 2n g",
                       "Ladu,n g", "Ladu\nn g", "L a d u n g", "unknown x"):
            corrected, audit = concatenate_ocr_letters(source, "de", self.frequency)
            self.assertEqual(corrected, source)
            self.assertEqual(audit, [])

    def test_one_pass_with_original_offsets_and_multiple_joins(self):
        source = "Ladu n g  42  L a dung"
        corrected, audit = concatenate_ocr_letters(source, "de", self.frequency)
        self.assertEqual(corrected, "Ladung  42  Ladung")
        self.assertEqual(len(audit), 2)
        for item in audit:
            self.assertEqual(source[item["start"]:item["end"]], item["from"])

    def test_surrounding_punctuation_is_preserved_but_not_crossed(self):
        corrected, audit = concatenate_ocr_letters("(Ladu n g), L a dung!", "de", self.frequency)
        self.assertEqual(corrected, "(Ladung), Ladung!")
        self.assertEqual(len(audit), 2)

    def test_cli_boolean(self):
        parser = build_parser()
        command = ["translate-video-text", "--input", "test.mp4"]
        self.assertTrue(parser.parse_args(command).ocr_auto_concat)
        self.assertTrue(parser.parse_args(command+["--ocr-auto-concat"]).ocr_auto_concat)
        self.assertFalse(parser.parse_args(command+["--ocr-auto-concat", "false"]).ocr_auto_concat)


if __name__ == "__main__":
    unittest.main()
