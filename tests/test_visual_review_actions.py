"""Automatic translation, per-document thresholds and translated frame transfers."""

import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_review import document
from test_visual_review_save import assessor
from test_visual_transfer import fixture
from video_audio_translator.visual_review import ReviewSession, ReviewWindow
from video_audio_translator.visual_review_settings import review_thresholds, validate_thresholds


class QueuedTranslationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'visual.en.json'
        self.original = document()
        self.original.update(stage='translated', target_language='en')
        self.original['tracks'][0]['translated_text'] = 'Old translation'
        self.path.write_text(json.dumps(self.original), encoding='utf-8')
        self.session = ReviewSession(self.path)
        self.session.enable_background_saves(assessor())
        self.addCleanup(lambda: self.session.save_queue.shutdown())

    def finish(self):
        saver = self.session.save_queue
        saver.executor.submit(lambda: None).result(timeout=10)
        events = []
        while not saver.events.empty():
            kind, _, value = saver.events.get_nowait()
            events.append((kind, value))
            if kind == 'saved':
                self.session.merge_dictionary_results(value)
        self.assertIsNone(saver.error)
        return events

    def test_source_accept_translates_in_worker_and_undo_restores_one_action(self):
        thread_ids = []
        def translate(doc, source, language, *args, **kwargs):
            thread_ids.append(threading.get_ident())
            self.assertEqual((source, language, doc['target_language']), ('Sonne', 'de', 'en'))
            return 'Sun', {'backend': 'recorded'}
        with patch('video_audio_translator.visual_retranslation.translate_again', side_effect=translate):
            self.session.decide('text-000001', 'accepted', 'Sonne', language='de', auto_translate=True)
            self.finish()
        self.assertNotIn(threading.get_ident(), thread_ids)
        track = self.session.track('text-000001')
        self.assertEqual(track['translated_text'], 'Sun')
        self.assertTrue(track['reviewed'])
        self.assertEqual(track['translation_dictionary_review']['coverage_percent'], 100)
        self.assertNotIn('translation_outdated', track)
        self.assertNotIn('_translation_request', track)
        self.assertEqual(len(self.session.undo_stack), 1)
        self.session.undo()
        self.finish()
        saved = json.loads(self.path.read_text(encoding='utf-8'))['tracks'][0]
        self.assertEqual(saved['text'], 'S0nne')
        self.assertEqual(saved['translated_text'], 'Old translation')

    def test_both_editor_edits_save_user_translation_without_inference_and_undo_together(self):
        with patch('video_audio_translator.visual_retranslation.translate_again') as translate:
            self.session.decide_editors('text-000001', 'accepted', 'Sonne', 'My sun', 'de',
                                        auto_translate=True)
            self.finish()
            translate.assert_not_called()
        saved = json.loads(self.path.read_text(encoding='utf-8'))['tracks'][0]
        self.assertEqual((saved['text'], saved['translated_text']), ('Sonne', 'My sun'))
        self.assertEqual(saved['translation_status'], 'reviewed')
        self.assertNotIn('translation_outdated', saved)
        self.assertEqual(len(self.session.undo_stack), 1)
        self.session.undo()
        self.finish()
        self.assertEqual(self.session.track('text-000001')['text'], 'S0nne')
        self.assertEqual(self.session.track('text-000001')['translated_text'], 'Old translation')

    def test_source_only_editor_edit_queues_fresh_translation(self):
        with patch('video_audio_translator.visual_retranslation.translate_again', return_value=('Sun', {})) as translate:
            self.session.decide_editors('text-000001', 'accepted', 'Sonne', 'Old translation', 'de',
                                        auto_translate=True)
            self.finish()
            translate.assert_called_once()
        self.assertEqual(self.session.track('text-000001')['translated_text'], 'Sun')

    def test_untouched_translation_editor_does_not_overwrite_new_background_result(self):
        self.session.track('text-000001')['translated_text'] = 'New background result'
        self.session.decide_editors('text-000001', 'accepted', 'S0nne', 'Old translation', 'de',
                                    translation_edited=False)
        self.finish()
        self.assertEqual(self.session.track('text-000001')['translated_text'], 'New background result')

    def test_queued_metadata_save_reuses_translation_request_once(self):
        entered, release = threading.Event(), threading.Event()
        def translate(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return 'Sun', {}
        with patch('video_audio_translator.visual_retranslation.translate_again', side_effect=translate) as backend:
            self.session.decide('text-000001', 'accepted', 'Sonne', language='de', auto_translate=True)
            self.assertTrue(entered.wait(5))
            self.session.save_review_thresholds({'ocr_confidence_percent': 70})
            release.set()
            self.finish()
            self.assertEqual(backend.call_count, 1)
        saved = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(saved['tracks'][0]['translated_text'], 'Sun')
        self.assertEqual(saved['tracks'][0]['review_history'], self.session.track('text-000001')['review_history'])

    def test_font_configuration_is_persisted_without_changing_text_or_decisions(self):
        from types import SimpleNamespace
        from video_audio_translator.visual_render import resolve_font
        from video_audio_translator.visual_text import DEFAULTS
        font = str(Path(resolve_font(SimpleNamespace(font=None), DEFAULTS)).resolve())
        previous = copy.deepcopy(self.session.document['tracks'])
        self.session.save_review_thresholds({}, target_font=font)
        self.finish()
        saved = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(saved['processing']['visual_review']['target_font'], font)
        for old, current in zip(previous, saved['tracks']):
            for key in ('id', 'text', 'translated_text', 'enabled', 'reviewed', 'review_status'):
                self.assertEqual(current.get(key), old.get(key))
        self.assertEqual(resolve_font(SimpleNamespace(font=None), DEFAULTS, saved), font)
        with self.assertRaisesRegex(ValueError, 'Font file not found'):
            self.session.save_review_thresholds({}, target_font=str(self.path.parent / 'missing.ttf'))
        self.assertEqual(self.session.document['processing']['visual_review']['target_font'], font)
        self.session.save_review_thresholds({}, target_font='')
        self.finish()
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['processing']['visual_review']['target_font'], '')

    def test_new_source_edit_wins_over_older_inflight_translation(self):
        entered, release = threading.Event(), threading.Event()
        def translate(doc, source, *args, **kwargs):
            if source == 'Sonne':
                entered.set()
                if not release.wait(5):
                    raise RuntimeError('test timeout')
            return ('Sun' if source == 'Sonne' else 'house'), {}
        with patch('video_audio_translator.visual_retranslation.translate_again', side_effect=translate):
            self.session.decide('text-000001', 'accepted', 'Sonne', language='de', auto_translate=True)
            self.assertTrue(entered.wait(5))
            self.session.decide('text-000001', 'accepted', 'Haus', language='de', auto_translate=True)
            release.set()
            self.finish()
        self.assertEqual(self.session.track('text-000001')['text'], 'Haus')
        self.assertEqual(self.session.track('text-000001')['translated_text'], 'house')
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['tracks'][0]['translated_text'], 'house')

    def test_translation_failure_still_saves_source_and_can_retry(self):
        with patch('video_audio_translator.visual_retranslation.translate_again', side_effect=RuntimeError('backend unavailable')):
            self.session.decide('text-000001', 'accepted', 'Sonne', language='de', auto_translate=True)
            events = self.finish()
        saved = json.loads(self.path.read_text(encoding='utf-8'))['tracks'][0]
        self.assertEqual(saved['text'], 'Sonne')
        self.assertEqual(saved['translated_text'], 'Old translation')
        self.assertTrue(saved['translation_outdated'])
        self.assertIn('backend unavailable', saved['review_translation_error'])
        self.assertTrue(any(kind == 'translation-error' for kind, _ in events))
        with patch('video_audio_translator.visual_retranslation.translate_again', return_value=('Sun', {})):
            self.session.request_translation('text-000001', 'Sonne', 'de')
            self.finish()
        self.assertNotIn('review_translation_error', self.session.track('text-000001'))

    def test_model_text_survives_completion_and_a_following_metadata_save(self):
        self.session.document['tracks'][0]['translation_model_text'] = 'Obsolete model output'
        with patch('video_audio_translator.visual_retranslation.translate_again',
                   return_value=('Sun', {'translation_model_text': 'Original model Sun'})):
            self.session.request_translation('text-000001', 'Sonne', 'de')
            self.finish()
        self.assertEqual(self.session.track('text-000001')['translation_model_text'], 'Original model Sun')
        self.session.save_view_settings(show_final_text=False, hide_children=False)
        self.finish()
        saved = json.loads(self.path.read_text(encoding='utf-8'))['tracks'][0]
        self.assertEqual(saved['translation_model_text'], 'Original model Sun')
        with patch('video_audio_translator.visual_retranslation.translate_again', return_value=('house', {})):
            self.session.request_translation('text-000001', 'Haus', 'de')
            self.finish()
        self.assertNotIn('translation_model_text', self.session.track('text-000001'))

    def test_translation_edit_and_already_target_source_do_not_invoke_backend(self):
        with patch('video_audio_translator.visual_retranslation.translate_again') as backend:
            self.session.decide('text-000001', 'accepted', 'Sun', field='translated_text', auto_translate=True)
            self.finish()
            self.session.document = dict(self.session.document, secondary_source_language='en')
            self.session.decide('text-000001', 'accepted', 'Sun', language='en', auto_translate=True)
            self.finish()
            backend.assert_not_called()
        self.assertEqual(self.session.track('text-000001')['translation_status'], 'already-target-language')

    def test_frame_transfer_copies_translation_without_requesting_another(self):
        from video_audio_translator.visual_transfer import apply_transfer, frame_regions, frames_for_transfer
        data = fixture()
        data.update(stage='translated', target_language='en')
        data['tracks'][0].update(translated_text='English Alpha', translation_status='translated')
        data['tracks'][2]['_translation_request'] = 'obsolete'
        frames = frames_for_transfer(data)
        apply_transfer(data, frame_regions(data, frames[0]), frames[1], 'replace_layout')
        target = next(track for track in data['tracks'] if track['id'] == 't1')
        self.assertEqual(target['translated_text'], 'English Alpha')
        self.assertNotIn('_translation_request', target)


class ThresholdTests(unittest.TestCase):
    def test_per_json_source_target_and_numeric_thresholds_preserve_decisions(self):
        review = assessor()
        data = document()
        data.update(stage='translated', target_language='en')
        data['tracks'][0].update(text='Haus', translated_text='Sun unknown', confidence=.7)
        data['tracks'][1].update(text='123a', confidence=.2, reviewed=True, review_status='accepted', review_reasons=[])
        values = {'ocr_confidence_percent': 65, 'source_coverage_percent': 90,
                  'translation_coverage_percent': 40, 'numeric_skip_percent': 70}
        data['processing']['visual_review'] = {'thresholds': values}
        result = review.assess_document(data)
        self.assertEqual(result['tracks'][0]['translation_dictionary_review']['minimum_coverage_percent'], 40)
        self.assertNotIn('low-translation-dictionary-coverage', result['tracks'][0]['review_reasons'])
        self.assertEqual(result['tracks'][1]['dictionary_review']['status'], 'numeric-text')
        self.assertTrue(result['tracks'][1]['reviewed'])
        self.assertEqual(result['tracks'][1]['review_reasons'], [])
        self.assertEqual(review_thresholds(result), values)
        for value in (-1, 101, float('nan'), True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_thresholds({'ocr_confidence_percent': value})

    def test_gear_saves_thresholds_for_json_and_low_ocr_filter_uses_them(self):
        import tkinter as tk
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'review.json'
            path.write_text(json.dumps(document()), encoding='utf-8')
            with patch('video_audio_translator.visual_dictionary.DictionaryReview', return_value=assessor()):
                window = ReviewWindow(root, path, dictionary_check=True)
            try:
                saver = window.session.save_queue
                saver.executor.submit(lambda: None).result(timeout=10)
                root.after_cancel(window._save_poll)
                window.poll_saves()
                original_config = copy.deepcopy(window.review_config)
                window.open_thresholds()
                window.threshold_dialog.values['ocr_confidence_percent'].set('55,5')
                window.threshold_dialog.apply()
                saver.executor.submit(lambda: None).result(timeout=10)
                root.after_cancel(window._save_poll)
                window.poll_saves()
                window.filter_var.set('Low OCR score')
                window.refresh_list(force=True)
                self.assertFalse(window.tree.get_children())
                self.assertEqual(window.current_thresholds()['ocr_confidence_percent'], 55.5)
                self.assertEqual(window.review_config, original_config)
                self.assertNotIn('Dictionary warnings', window.filter_box.cget('values'))
                reopened = ReviewSession(path)
                self.assertEqual(review_thresholds(reopened.document)['ocr_confidence_percent'], 55.5)
            finally:
                window.session.save_queue.shutdown()
