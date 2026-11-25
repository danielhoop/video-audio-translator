import tempfile
import unittest
from pathlib import Path

from video_audio_translator.checkpoints import TranslationCheckpoint


class TranslationCheckpointBatchTests(unittest.TestCase):
    def test_variable_batches_are_saved_and_resumed(self):
        units = [{'source_text': text} for text in ('one', 'two', 'three', 'four')]
        signature = {'batch_size': 8}
        def segment(index):
            return {'id': f'translation-{index + 1:06d}', **units[index], 'text': 'translated', 'words': []}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'translation.jsonl'
            checkpoint = TranslationCheckpoint(path, signature, units, resume=False)
            checkpoint.add_batch([segment(0)])
            checkpoint.add_batch([segment(1), segment(2)])
            checkpoint.finish()
            restored = TranslationCheckpoint(path, signature, units, resume=True)
            self.assertEqual(len(restored.segments), 3)
            with self.assertRaisesRegex(ValueError, 'unit ID'):
                restored.add_batch([segment(0)])
            restored.add_batch([segment(3)])
            restored.finish()
