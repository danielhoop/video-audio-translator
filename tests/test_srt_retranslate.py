import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video_audio_translator.cli import build_parser
from video_audio_translator.srt_sync import synchronize, run_sync
from video_audio_translator.srt_retranslate import refresh


def source():
    return {'schema_version': '1.0', 'language': 'de', 'segments': [
        {'id': '1', 'start': 0, 'end': 2, 'text': 'Erster Satz.'},
        {'id': '2', 'start': 3, 'end': 5, 'text': 'Zweiter Satz.'}]}


def translated(document):
    return {'schema_version': '1.0', 'language': 'en', 'source_language': document['language'],
            'original_transcription': copy.deepcopy(document), 'processing': {'task': 'translate'},
            'segments': [dict(item, id=f'en-{item["id"]}', text=f'Translation {item["id"]}',
                              source_text=item['text'], source_segment_ids=[item['id']], synthesis_text='stale')
                         for item in document['segments']]}


class RetranslateTests(unittest.TestCase):
    def test_sync_overwrite_policy_for_in_place_and_distinct_outputs(self):
        cases = ((None, None, True), (None, 'false', False),
                 ('same', None, True), ('other', None, False),
                 ('other', 'true', True), ('other', 'false', False),
                 ('new', None, True))
        for destination, overwrite, allowed in cases:
            with self.subTest(destination=destination, overwrite=overwrite), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                transcript, srt = root / 'movie.de.json', root / 'movie.de.srt'
                transcript.write_text(json.dumps(source()), encoding='utf-8')
                srt.write_text('1\n00:00:00,000 --> 00:00:02,000\nKorrigierter Satz.\n', encoding='utf-8')
                output = transcript if destination in (None, 'same') else root / f'{destination}.json'
                if destination == 'other':
                    output.write_text('existing output', encoding='utf-8')
                before = {path: path.read_bytes() for path in root.iterdir()}
                invocation = ['sync-srt-to-json', '--input', str(srt), '--translate=false']
                if destination is not None:
                    invocation += ['--output', str(output)]
                if overwrite is not None:
                    invocation += [f'--overwrite={overwrite}']
                args = build_parser(use_config_defaults=False).parse_args(invocation)
                with patch('video_audio_translator.dependencies.interactive', return_value=False):
                    if allowed:
                        run_sync(args)
                        saved = json.loads(output.read_text(encoding='utf-8'))
                        self.assertEqual(saved['segments'][0]['text'], 'Korrigierter Satz.')
                        if output != transcript:
                            self.assertEqual(transcript.read_bytes(), before[transcript])
                    else:
                        with self.assertRaisesRegex(ValueError, 'Output already exists'):
                            run_sync(args)
                        self.assertTrue(all(path.read_bytes() == content for path, content in before.items()))

    def test_changed_passage_only_and_source_links(self):
        before = source()
        cues = copy.deepcopy(before['segments'])
        for cue in cues:
            cue.pop('id')
        cues[0]['text'] = 'Korrigierter Satz.'
        mapping = {}
        after, _ = synchronize(before, cues, mapping)
        calls = []
        def translate(text, preceding, following):
            calls.append(text)
            return {'text': 'Corrected.', 'translation_model_text': 'Raw corrected.'}
        result, _ = refresh(before, after, translated(before), mapping, translate)
        self.assertEqual(calls, ['Korrigierter Satz.'])
        self.assertEqual(result['segments'][0]['source_segment_ids'], [after['segments'][0]['id']])
        self.assertNotIn('synthesis_text', result['segments'][0])
        self.assertEqual(result['segments'][1], translated(before)['segments'][1])

    def test_merged_source_does_not_duplicate_translation(self):
        before = source()
        mapping = {}
        after, _ = synchronize(before, [{'start': 0, 'end': 5, 'text': 'Zusammen.'}], mapping)
        result, links = refresh(before, after, translated(before), mapping,
                                lambda *args: {'text': 'Together.', 'translation_model_text': 'Together.'})
        self.assertEqual(len(result['segments']), 1)
        self.assertEqual(links['en-1'], links['en-2'])

    def test_already_synced_source_refreshes_stale_translation(self):
        before = source()
        translation = translated(before)
        before['segments'][0]['text'] = 'Milky way galaxy.'
        # Previous subtitle sync replaced the source ID as well as its text.
        before['segments'][0]['id'] = 'srt-000001'
        calls = []
        def translate(text, *context):
            calls.append(text)
            return {'text': 'New Russian.', 'translation_model_text': 'New Russian.'}
        mapping = {item['id']: [item['id']] for item in before['segments']}
        result, _ = refresh(before, before, translation, mapping, translate)
        self.assertEqual(calls, ['Milky way galaxy.'])
        self.assertEqual(result['segments'][0]['source_segment_ids'], ['srt-000001'])

    def test_whitespace_does_not_count_as_a_subtitle_edit(self):
        before = source()
        cues = [{'start': item['start'], 'end': item['end'], 'text': item['text']} for item in before['segments']]
        from video_audio_translator.srt_sync import plain_text
        cues[0]['text'] = plain_text('Erster  Satz.')
        _, changed = synchronize(before, cues)
        self.assertEqual(changed, 0)

    def test_cascade_and_failure_leave_files_intact(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            root = Path(folder)
            first = source()
            second = translated(first)
            second['processing']['input_transcript'] = str(root / 'movie.de.json')
            third = translated(second)
            third['language'] = 'ru'
            third['processing']['input_transcript'] = str(root / 'movie.en.json')
            for language, document in [('de', first), ('en', second), ('ru', third)]:
                (root / f'movie.{language}.json').write_text(json.dumps(document), encoding='utf-8')
            srt = root / 'movie.de.srt'
            srt.write_text('1\n00:00:00,000 --> 00:00:02,000\nNeu.\n\n2\n00:00:03,000 --> 00:00:05,000\nZweiter Satz.\n', encoding='utf-8')
            invocation = ['sync-srt-to-json', '--input', str(srt), '--overwrite']
            args = build_parser(invocation=invocation).parse_args(invocation)
            initial = {path: path.read_bytes() for path in root.iterdir()}
            with patch('video_audio_translator.speech_review_translation.SentenceTranslator.translate', side_effect=ValueError('model failed')):
                with self.assertRaisesRegex(ValueError, 'model failed'):
                    run_sync(args)
            self.assertTrue(all(path.read_bytes() == content for path, content in initial.items()))
            with patch('video_audio_translator.speech_review_translation.SentenceTranslator.translate',
                       return_value={'text': 'New.', 'translation_model_text': 'New.'}) as engine:
                run_sync(args)
            self.assertEqual(engine.call_count, 2)
            for language in ('en', 'ru'):
                data = json.loads((root / f'movie.{language}.json').read_text(encoding='utf-8'))
                self.assertEqual(data['segments'][0]['text'], 'New.')
                self.assertTrue((root / f'movie.{language}.srt').exists())

    def test_alphanumeric_candidates(self):
        from video_audio_translator.pronunciation import find_pronunciation_candidates
        document = {'language': 'ru', 'segments': [{'id': 1, 'start': 0, 'end': 2,
                     'text': 'M61, 1987A; M61 и Georges Lemaitre, René. 123'}]}
        words = [item['word'] for item in find_pronunciation_candidates(document, {}) if item.get('kind', 'word') == 'word']
        self.assertEqual(words, ['1987A', 'Georges', 'Lemaitre', 'M61', 'René'])
