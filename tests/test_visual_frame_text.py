"""Deterministic frame evidence independent of corrected OCR text."""
import unittest
from video_audio_translator.visual_frame_text import summarize_frame_text, current_frame_lengths


class FrameTextTests(unittest.TestCase):
    def test_order_duplicates_and_raw_whitespace(self):
        texts = ["z", "Ladu n g", "Alpha", "Alpha", " beta\nline"]
        first = summarize_frame_text(texts)
        self.assertEqual(first, summarize_frame_text(reversed(texts)))
        self.assertEqual(first["raw_texts"], [" beta\nline", "Alpha", "Alpha", "Ladu n g", "z"])
        self.assertEqual(first["raw_text_length"], len(first["raw_text"]))
        self.assertEqual(texts[0], "z")

    def test_empty_frame_and_unicode_character_count(self):
        self.assertEqual(summarize_frame_text([]), {"raw_texts":[], "raw_text":"", "raw_text_length":0})
        self.assertEqual(summarize_frame_text(["ä", "ё"])["raw_text_length"], 3)

    def test_counts_retained_outdated_translation_but_excludes_pending_and_disabled(self):
        tracks = [dict(text="Quelle", translated_text="Kept target", enabled=True, translation_outdated=True),
                  dict(text="Pending", translated_text="Queued target", enabled=True, _translation_request="request"),
                  dict(text="Disabled", translated_text="Excluded target", enabled=False)]
        self.assertEqual(current_frame_lengths(tracks),
                         {"source_text_length": len("Quelle\nPending"), "translation_text_length": len("Kept target")})
