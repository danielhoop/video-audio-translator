import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from video_audio_translator.pipeline import confirm_missing_recorded_outputs
from video_audio_translator.pipeline_state import PipelineState


class MissingOutputsTests(unittest.TestCase):
    def test_approval_removes_stale_record_from_disk(self):
        with tempfile.TemporaryDirectory(dir='.') as directory:
            path = Path(directory) / 'movie.pipeline.json'
            path.write_text(json.dumps({'schema_version': 1, 'artifacts': {
                'translate:en': {'outputs': {'json': {'path': str(Path(directory) / 'missing.json')}}},
                'translate:fr': {'outputs': {}}}}), encoding='utf-8')
            state = PipelineState(path)
            with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', return_value='y'), \
                    patch('sys.stderr', new_callable=io.StringIO):
                confirm_missing_recorded_outputs(state, {'translate'}, 'de', 'en')
            saved = json.loads(path.read_text(encoding='utf-8'))
            self.assertNotIn('translate:en', saved['artifacts'])
            self.assertIn('translate:fr', saved['artifacts'])
            self.assertIn('translate:en', saved['pending_reruns'])
            output = Path(directory) / 'new.json'
            output.write_text('done', encoding='utf-8')
            PipelineState(path).record('translate:en', {}, {'json': output}, {})
            self.assertNotIn('translate:en', json.loads(path.read_text(encoding='utf-8'))['pending_reruns'])

    def test_interactive_decline_cancels_and_explains(self):
        state = SimpleNamespace(path=Path('movie.pipeline.json'), data={'artifacts': {
            'translate:en': {'outputs': {'json': {'path': 'missing-translation.json'}}}}})
        stderr = io.StringIO()
        with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', return_value='n'), \
                patch('sys.stderr', stderr):
            with self.assertRaisesRegex(ValueError, 'cancelled'):
                confirm_missing_recorded_outputs(state, {'translate'}, 'de', 'en')
        self.assertIn('missing-translation.json', stderr.getvalue())
        self.assertIn('manually update', stderr.getvalue())

    def test_noninteractive_does_not_read_input(self):
        state = SimpleNamespace(path=Path('movie.pipeline.json'), data={'artifacts': {
            'translate:en': {'outputs': {'json': {'path': 'missing-translation.json'}}}}})
        with patch('sys.stdin.isatty', return_value=False), patch('builtins.input', side_effect=AssertionError), \
                patch('sys.stderr', new_callable=io.StringIO):
            confirm_missing_recorded_outputs(state, {'translate'}, 'de', 'en')
