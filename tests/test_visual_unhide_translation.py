"""Restoring visibility translates missing targets through the ordered worker."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.visual_review import ReviewSession


class UnhideTranslationTests(unittest.TestCase):
    def session(self, *, translated=None, language='de'):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'visual.json'
        data = fixture()
        data.update(stage='translated', target_language='en', secondary_source_language='en')
        track = data['tracks'][0]
        track.update(hidden_spans=[{'start': 0, 'end': 1}], language=language)
        if translated:
            track['translated_text'] = translated
        path.write_text(json.dumps(data), encoding='utf-8')
        session = ReviewSession(path)
        session.enable_background_saves()
        self.addCleanup(session.save_queue.shutdown)
        return session, path

    def test_single_unhide_translates_once_and_keeps_undo(self):
        session, path = self.session()
        with patch('video_audio_translator.visual_retranslation.translate_again', return_value=('Translated', {})) as translate:
            session.set_hidden_in_frame('s1', 'sample-000001.jpg', False)
            session.save_queue.executor.shutdown(wait=True)
        self.assertIsNone(session.save_queue.error)
        translate.assert_called_once()
        saved = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(saved['tracks'][0]['translated_text'], 'Translated')
        self.assertTrue(session.undo_stack[-1][0][1]['hidden_spans'])

    def test_bulk_unhide_preserves_existing_translation(self):
        session, path = self.session(translated='User wording')
        with patch('video_audio_translator.visual_retranslation.translate_again') as translate:
            session.unhide_in_frames(['s1'], ['sample-000001.jpg'])
            session.save_queue.executor.shutdown(wait=True)
        self.assertIsNone(session.save_queue.error)
        translate.assert_not_called()
        self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['tracks'][0]['translated_text'], 'User wording')

    def test_bulk_unhide_same_language_copies_source(self):
        session, path = self.session(language='en')
        with patch('video_audio_translator.visual_retranslation.translate_again') as translate:
            session.unhide_in_frames(['s1'], ['sample-000001.jpg'])
            session.save_queue.executor.shutdown(wait=True)
        self.assertIsNone(session.save_queue.error)
        translate.assert_not_called()
        self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['tracks'][0]['translated_text'], 'Alpha')
