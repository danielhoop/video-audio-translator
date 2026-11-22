import unittest
from types import SimpleNamespace

from video_audio_translator.video_translation import translate_rejected_track, visual_batch_size


class VisualBatchingTests(unittest.TestCase):
    def test_hidden_excluded_even_when_rejected_enabled(self):
        self.assertFalse(translate_rejected_track(SimpleNamespace(translate_rejected=True),
                                                  {'merge_hidden': True, 'enabled': True}))

    def test_short_codex_labels_increase_batch_size(self):
        short = [('x', 'key', 'short label')] * 50
        long = [('x', 'key', 'x' * 1000)] * 5
        self.assertEqual(visual_batch_size(short, 4, 'codex'), 32)
        self.assertEqual(visual_batch_size(long, 4, 'codex'), 4)
        self.assertEqual(visual_batch_size(short, 4, 'marian'), 4)
