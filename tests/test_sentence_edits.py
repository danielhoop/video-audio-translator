import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video_audio_translator.sentence_edits import plan_sentence_edits, SentenceEditPlan, apply_local_edit


class SentenceEditTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.document = {'schema_version': '1.0', 'language': 'ru', 'source_language': 'de',
                         'source': {'path': str(self.root / 'film.mp4')}, 'segments': [
                             {'id': 'a', 'start': 1, 'end': 4, 'source_text': 'Hubble sieht Sterne.',
                              'text': 'Hubble видит звезды.', 'synthesis_text': 'stale', 'words': []},
                             {'id': 'b', 'start': 8, 'end': 10, 'source_text': 'Ein weiterer Satz.',
                              'text': 'Другой текст.', 'words': []}]}
        self.input = self.write('film.ru.json', self.document)

    def write(self, name, document):
        path = self.root / name
        path.write_text(json.dumps(document, ensure_ascii=False), encoding='utf-8')
        return path

    def test_language_media_propagation_and_wrapped_subtitle_preservation(self):
        srt = self.input.with_suffix('.srt')
        srt.write_text('1\n00:00:01,000 --> 00:00:04,000\nHubble видит\nзвезды.\n\n'
                       '2\n00:00:08,000 --> 00:00:10,000\n<i>Manual unchanged</i>\n\n', encoding='utf-8')
        other = copy.deepcopy(self.document)
        other.update(language='en')
        other['segments'][0]['text'] = 'Hubble sees stars.'
        english = self.write('film.en.json', other)
        unrelated = copy.deepcopy(self.document)
        unrelated['source']['path'] = str(self.root / 'other.mp4')
        untouched = self.write('other.ru.json', unrelated)
        source = copy.deepcopy(self.document)
        source.update(language='de')
        source['segments'][0]['text'] = 'Hubble sieht Sterne.'
        original = self.write('film.de.json', source)
        source_before = original.read_bytes()
        plan = plan_sentence_edits(self.input, [
            {'language': 'de', 'old': 'Hubble sieht Sterne.', 'new': 'Hubble sieht viele Sterne.'},
            {'language': 'ru', 'old': 'Hubble видит звезды.', 'new': 'Hubble видит много звезд.'}])
        plan.publish()
        corrected = json.loads(self.input.read_text(encoding='utf-8'))
        self.assertEqual(corrected['segments'][0]['text'], 'Hubble видит много звезд.')
        self.assertNotIn('synthesis_text', corrected['segments'][0])
        self.assertNotIn('translation_outdated', corrected['segments'][0])
        en = json.loads(english.read_text(encoding='utf-8'))
        self.assertEqual(en['segments'][0]['text'], 'Hubble sees stars.')
        self.assertEqual(en['segments'][0]['source_text'], 'Hubble sieht viele Sterne.')
        self.assertTrue(en['segments'][0]['translation_outdated'])
        self.assertEqual(json.loads(untouched.read_text(encoding='utf-8')), unrelated)
        subtitles = srt.read_text(encoding='utf-8')
        self.assertIn('Hubble видит много звезд.', subtitles)
        self.assertIn('<i>Manual unchanged</i>', subtitles)
        self.assertNotIn('звезды.', subtitles)
        self.assertTrue(any(p.read_bytes() == source_before for p in (self.root / '.speech-review-backups').glob('film.de.json.*')))

    def test_repeated_and_split_source_preserve_ids_and_timing(self):
        source = {'schema_version': '1.0', 'language': 'de', 'segments': [
            {'id': 'a', 'start': 0, 'end': 2, 'text': 'Hubble sieht'},
            {'id': 'b', 'start': 2, 'end': 4, 'text': 'Sterne.'},
            {'id': 'c', 'start': 6, 'end': 8, 'text': 'Hubble sieht Sterne. Hubble sieht Sterne.'}]}
        path = self.write('source.de.json', source)
        plan = plan_sentence_edits(path, [{'language': 'de', 'old': 'Hubble sieht Sterne.', 'new': 'Hubble erkennt viele Sterne.'}])
        plan.publish()
        updated = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(' '.join(s['text'] for s in updated['segments']),
                         'Hubble erkennt viele Sterne. Hubble erkennt viele Sterne. Hubble erkennt viele Sterne.')
        self.assertEqual([(s['id'], s['start'], s['end']) for s in source['segments']],
                         [(s['id'], s['start'], s['end']) for s in updated['segments']])

    def test_external_change_aborts_and_publish_failure_rolls_back(self):
        edit = [{'language': 'ru', 'old': 'Hubble видит звезды.', 'new': 'Исправлено.'}]
        plan = plan_sentence_edits(self.input, edit)
        self.input.write_text('external', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'outside'):
            plan.publish()
        self.assertEqual(self.input.read_text(), 'external')
        self.write(self.input.name, self.document)
        original = self.input.read_bytes()
        plan = plan_sentence_edits(self.input, edit)
        replace = SentenceEditPlan._replace
        def fail_subtitle(path, data):
            if path.suffix == '.srt':
                raise OSError('disk failure')
            replace(path, data)
        with patch.object(SentenceEditPlan, '_replace', side_effect=fail_subtitle):
            with self.assertRaisesRegex(OSError, 'disk failure'):
                plan.publish()
        self.assertEqual(self.input.read_bytes(), original)
        self.assertFalse(self.input.with_suffix('.srt').exists())

    def test_local_only_sentence_edit_survives_reidentification(self):
        from video_audio_translator.pronunciation import update_pronunciation_candidates, save_pronunciation_candidates
        config = self.root / 'film.language-config.json'
        candidates = update_pronunciation_candidates(self.input, config)
        apply_local_edit(candidates, 'target_sentence', 'Hubble видит звезды.', 'Hubble видит планеты.')
        save_pronunciation_candidates(config, 'ru', candidates)
        fresh = update_pronunciation_candidates(self.input, config)
        self.assertEqual(fresh[0]['contexts'][0]['target_sentence'], 'Hubble видит планеты.')
        self.assertEqual(json.loads(self.input.read_text(encoding='utf-8'))['segments'][0]['text'], 'Hubble видит звезды.')
