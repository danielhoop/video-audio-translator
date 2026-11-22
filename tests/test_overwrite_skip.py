import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video_audio_translator.output import OperationCancelled, confirm_overwrite


class OverwriteSkipTests(unittest.TestCase):
    def test_skip_requires_complete_output_set(self):
        with tempfile.TemporaryDirectory() as folder:
            first, second = Path(folder) / 'a.json', Path(folder) / 'a.srt'
            first.write_text('{}', encoding='utf-8')
            with patch('video_audio_translator.dependencies.interactive', return_value=True), \
                    patch('video_audio_translator.output.read_input', return_value='s'):
                with self.assertRaisesRegex(ValueError, 'complete output set'):
                    confirm_overwrite((first, second), None, allow_skip=True)
                second.write_text('', encoding='utf-8')
                self.assertEqual(confirm_overwrite((first, second), None, allow_skip=True), 'skip')
                with self.assertRaises(OperationCancelled):
                    confirm_overwrite((first, second), None)
