import unittest

from video_audio_translator.translation_batching import translation_batches


class AdaptiveBatchTests(unittest.TestCase):
    def test_codex_sizes_each_batch_and_preserves_units(self):
        texts = ['a' * 20] * 32 + ['b' * 600] * 4 + ['c' * 20] * 32
        batches = list(translation_batches(texts, 0, 8, 'codex', lambda text: text))
        self.assertEqual([len(batch) for _, batch in batches], [32, 1, 1, 1, 22, 11])
        self.assertEqual([text for _, batch in batches for text in batch], texts)

    def test_other_backends_keep_configured_size_and_resume(self):
        batches = list(translation_batches(list('abcdefgh'), 2, 3, 'marian', lambda text: text))
        self.assertEqual(batches, [(2, list('cde')), (5, list('fgh'))])

    def test_context_leaves_room_for_previous_sentence(self):
        batches = list(translation_batches(['x'] * 32, 0, 8, 'codex', lambda text: text, context=True))
        self.assertEqual([len(batch) for _, batch in batches], [31, 1])
