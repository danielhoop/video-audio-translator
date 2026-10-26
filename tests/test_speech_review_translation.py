import json
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from video_audio_translator.speech_review_translation import SentenceTranslator
from video_audio_translator.pronunciation_review import PronunciationReviewWindow


class SentenceTranslatorTests(unittest.TestCase):
    def test_cached_sentence_translation_and_optional_context_adapter(self):
        defaults = SimpleNamespace(backend='marian', config_path=None, model_path=None, device='cuda',
                                   backend_option=[], auto_install=False, command='translate')
        engine = SimpleNamespace(settings={'max_input_tokens': 100}, token_count=lambda text: len(text.split()),
                                 translate_batch=Mock(return_value=['Перевод.']))
        adapter = Mock(return_value=engine)
        adapter.options = {}
        translator = SentenceTranslator()
        with ExitStack() as stack:
            stack.enter_context(patch('video_audio_translator.models.model_config', return_value={'directory': '.', 'files': []}))
            stack.enter_context(patch('video_audio_translator.backend_registry.backend_class', return_value=adapter))
            stack.enter_context(patch('video_audio_translator.dependencies.operation_packages', return_value=[]))
            dependencies = stack.enter_context(patch('video_audio_translator.dependencies.ensure_dependencies'))
            stack.enter_context(patch('video_audio_translator.speech_review_preview.ensure_packages'))
            stack.enter_context(patch('video_audio_translator.models.ensure_model'))
            for _ in range(2):
                result = translator.translate(defaults, {'processing': {'device': 'cuda'}}, 'Ein Satz.', 'de', 'ru', 'Davor.', 'Danach.',
                                              Mock(), Mock(), threading.Event())
            self.assertEqual(adapter.call_count, 1)
            self.assertEqual(adapter.call_args.kwargs['device'], 'cpu')
            self.assertEqual(dependencies.call_args.args[0].device, 'cpu')
            self.assertEqual(dependencies.call_count, 1)
            self.assertEqual(result['text'], 'Перевод.')
            self.assertEqual(result['translation_model_text'], 'Перевод.')
            self.assertFalse(result['context_used'])
            engine.translate_batch.assert_called_with(['Ein Satz.'])
            engine.translate_with_context = Mock(return_value='С контекстом.')
            result = translator.translate(defaults, {}, 'Ein Satz.', 'de', 'ru', 'Davor.', 'Danach.',
                                          Mock(), Mock(), threading.Event())
            engine.translate_with_context.assert_called_once_with('Ein Satz.', before='Davor.', after='Danach.')
            self.assertTrue(result['context_used'])
            translator.close()
            self.assertIsNone(translator.engine)


class SentenceReviewSaveTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.path = root / 'film.ru.json'
        self.document = {'schema_version': '1.0', 'language': 'ru', 'source_language': 'de', 'segments': [
            {'id': 's1', 'start': 1, 'end': 4, 'source_text': 'Ein Hubble Satz.', 'text': 'Hubble текст.'}]}
        self.path.write_text(json.dumps(self.document), encoding='utf-8')
        context = {'segment_id': 's1', 'start': 1, 'end': 4, 'source_sentence': 'Ein Hubble Satz.',
                   'target_sentence': 'Hubble текст.', 'character_start': 0, 'character_end': 6}
        window = self.window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
        window.args = SimpleNamespace(input=self.path)
        window.root = Mock()
        window.movie_config_path = root / 'film.language-config.json'
        window.source_language, window.target_language = 'de', 'ru'
        window.document = self.document
        window.candidates = [{'word': 'Hubble', 'first_start': 1, 'pronunciation': None,
                              'transliteration_status': 'pending', 'contexts': [context]}]
        window.active_context, window.editor_index = context, 0
        window.loaded_sentence_values = {'source_sentence': context['source_sentence'], 'target_sentence': context['target_sentence']}
        window.pending_sentence_edits = {}
        window.messagebox, window.status, window.save_status = Mock(), Mock(), Mock()
        window.commit_editor_without_refresh = Mock()
        window.display_context, window.update_review_in_place = Mock(), Mock()
        window.cancel_autosave = Mock()
        window.saved = True
        class Text:
            def __init__(self, text): self.text = text
            def get(self, *args): return self.text
            def delete(self, *args): self.text = ''
            def insert(self, where, text): self.text = text
            def edit_modified(self, *args): pass
        window.source_sentence_text = Text(context['source_sentence'])
        window.target_sentence_text = Text(context['target_sentence'])
        window.selected_context = Mock(return_value=context)

    def test_apply_translated_result_propagates_immediately_without_second_prompt(self):
        window = self.window
        result = {'source': 'Ein Hubble Satz.', 'context': dict(window.active_context)}
        self.assertTrue(window.apply_translation_result(result, 'Hubble исправленный текст.'))
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'Hubble исправленный текст.')
        self.assertIn('Hubble исправленный текст.', self.path.with_suffix('.srt').read_text(encoding='utf-8'))
        window.messagebox.askyesnocancel.assert_not_called()
        self.assertTrue(window.saved)

    def test_manual_sentence_save_confirms_yes_default_no_stays_local_cancel_retains(self):
        window = self.window
        window.target_sentence_text.text = 'Hubble исправленный текст.'
        window.commit_sentence_edits()
        window.messagebox.askyesnocancel.return_value = None
        self.assertFalse(window.persist_changes())
        self.assertTrue(window.pending_sentence_edits)
        self.assertEqual(window.messagebox.askyesnocancel.call_args.kwargs['default'], 'yes')
        window.messagebox.askyesnocancel.return_value = False
        self.assertTrue(window.persist_changes())
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'Hubble текст.')
        self.assertEqual(window.candidates[0]['contexts'][0]['target_sentence'], 'Hubble исправленный текст.')
        window.target_sentence_text.text = 'Hubble новая версия.'
        window.commit_sentence_edits()
        window.messagebox.askyesnocancel.return_value = True
        self.assertTrue(window.persist_changes())
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'Hubble новая версия.')

    def test_stale_translation_result_does_not_write(self):
        self.assertFalse(self.window.apply_translation_result({'source': 'Old source.', 'context': {'segment_id': 's1'}}, 'Новый текст.'))
        self.assertFalse(self.path.with_suffix('.srt').exists())

    def test_apply_publishes_identical_previously_local_only_translation(self):
        window = self.window
        window.target_sentence_text.text = 'Hubble исправленный текст.'
        window.commit_sentence_edits()
        window.messagebox.askyesnocancel.return_value = False
        self.assertTrue(window.persist_changes())
        window.messagebox.reset_mock()
        result = {'source': 'Ein Hubble Satz.', 'context': dict(window.active_context)}
        self.assertTrue(window.apply_translation_result(result, 'Hubble исправленный текст.'))
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'Hubble исправленный текст.')
        window.messagebox.askyesnocancel.assert_not_called()

    def test_failed_review_save_rolls_back_transcript_pair(self):
        window = self.window
        window.target_sentence_text.text = 'Hubble исправленный текст.'
        window.commit_sentence_edits()
        window.messagebox.askyesnocancel.return_value = True
        original = self.path.read_bytes()
        with patch('video_audio_translator.pronunciation.save_pronunciation_candidates', side_effect=OSError('disk full')):
            self.assertFalse(window.persist_changes())
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(self.path.with_suffix('.srt').exists())
        self.assertTrue(window.pending_sentence_edits)

    def test_saved_target_correction_removes_last_occurrence_and_saved_row(self):
        window = self.window
        window.target_sentence_text.text = 'Исправленный текст.'
        window.commit_sentence_edits()
        window.messagebox.askyesnocancel.return_value = True
        self.assertTrue(window.persist_changes())
        self.assertEqual(window.candidates, [])
        self.assertIsNone(window.editor_index)
        saved = json.loads(window.movie_config_path.read_text(encoding='utf-8'))
        self.assertEqual(saved['pronunciation_candidates'], [])
        # The original Latin name in the source sentence must not retain a
        # candidate whose occurrences in the target text have all disappeared.
        self.assertIn('Hubble', window.document['segments'][0]['source_text'])

    def test_translate_again_apply_can_remove_the_final_candidate(self):
        result = {'source': 'Ein Hubble Satz.', 'context': dict(self.window.active_context)}
        self.assertTrue(self.window.apply_translation_result(result, 'Исправленный текст.'))
        self.assertEqual(self.window.candidates, [])
        self.assertIsNone(self.window.editor_index)

    def test_translate_again_apply_preserves_original_model_output(self):
        raw = '&lt; &lt; Hubble текст &gt; &gt;.'
        result = {'source': 'Ein Hubble Satz.', 'context': dict(self.window.active_context),
                  'translation_model_text': raw, 'translation_cleanup': {'fixed': [], 'regex': []}}
        self.assertTrue(self.window.apply_translation_result(result, '« Hubble текст ».'))
        saved = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(saved['segments'][0]['translation_model_text'], raw)
        self.assertEqual(saved['segments'][0]['text'], '« Hubble текст ».')
        self.assertEqual(saved['processing']['sentence_corrections'][-1]['edits'][0]['translation_model_text'], raw)

    def test_identical_cleaned_translation_still_saves_new_raw_backup(self):
        result = {'source': 'Ein Hubble Satz.', 'context': dict(self.window.active_context),
                  'translation_model_text': 'Raw model output.'}
        self.assertTrue(self.window.apply_translation_result(result, 'Hubble текст.'))
        saved = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(saved['segments'][0]['translation_model_text'], 'Raw model output.')

    def test_source_only_correction_keeps_unresolved_target_occurrence(self):
        window = self.window
        window.source_sentence_text.text = 'Ein korrigierter Satz.'
        window.commit_sentence_edits()
        window.messagebox.askyesnocancel.return_value = True
        self.assertTrue(window.persist_changes())
        self.assertEqual([item['word'] for item in window.candidates], ['Hubble'])
        self.assertEqual(window.candidates[0]['contexts'][0]['source_sentence'], 'Ein korrigierter Satz.')

    def test_declined_propagation_keeps_candidate_and_its_local_only_correction(self):
        window = self.window
        window.target_sentence_text.text = 'Исправленный текст.'
        window.commit_sentence_edits()
        window.messagebox.askyesnocancel.return_value = False
        self.assertTrue(window.persist_changes())
        self.assertEqual([item['word'] for item in window.candidates], ['Hubble'])
        self.assertIn('local_sentence_edits', window.candidates[0]['contexts'][0])

    def test_failed_save_does_not_remove_candidate_or_its_pending_sentence(self):
        window = self.window
        window.target_sentence_text.text = 'Исправленный текст.'
        window.commit_sentence_edits()
        window.messagebox.askyesnocancel.return_value = True
        with patch('video_audio_translator.pronunciation.save_pronunciation_candidates', side_effect=OSError('disk full')):
            self.assertFalse(window.persist_changes())
        self.assertEqual([item['word'] for item in window.candidates], ['Hubble'])
        self.assertTrue(window.pending_sentence_edits)

    def test_save_moves_to_surviving_next_row_when_current_and_next_are_both_removed(self):
        from video_audio_translator.pronunciation import find_pronunciation_candidates
        from video_audio_translator.sentence_edits import apply_local_edit
        window = self.window
        window.document['segments'][0]['text'] = 'Alpha Beta.'
        window.document['segments'].append({'id': 's2', 'start': 8, 'end': 10,
                                            'source_text': 'Gamma source.', 'text': 'Gamma.'})
        self.path.write_text(json.dumps(window.document), encoding='utf-8')
        window.candidates = find_pronunciation_candidates(window.document, {})
        apply_local_edit(window.candidates, 'target_sentence', 'Alpha Beta.', 'Исправлено.')
        window.pending_sentence_edits = {('ru', 'Alpha Beta.'): {
            'language': 'ru', 'old': 'Alpha Beta.', 'new': 'Исправлено.'}}
        window.word_label, window.latin_value, window.cyrillic_value, window.ignore_button = Mock(), Mock(), Mock(), Mock()
        class Tree:
            def __init__(self): self.rows, self.selected = ['0', '1', '2'], ('0',)
            def get_children(self): return tuple(self.rows)
            def selection(self): return self.selected
            def selection_set(self, iid): self.selected = (iid,)
            def insert(self, parent, position, *, iid, values): self.rows.append(iid)
            def delete(self, iid):
                self.rows.remove(iid)
                if self.selected == (iid,): self.selected = ()
            def focus(self, iid): pass
            def see(self, iid): pass
        window.tree = Tree()
        window.messagebox.askyesnocancel.return_value = True
        self.assertTrue(window.save())
        self.assertEqual([item['word'] for item in window.candidates], ['Gamma'])
        self.assertEqual(window.editor_index, 0)
        self.assertEqual(window.tree.selection(), ('0',))
        window.word_label.set.assert_called_with('Gamma')
