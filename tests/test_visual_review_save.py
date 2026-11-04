"""Queued saves preserve ordering, failed edits and immutable prior snapshots."""

import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_visual_review import document
from video_audio_translator.backend_registry import read_config
from video_audio_translator.visual_dictionary import DictionaryReview
from video_audio_translator.visual_review import ReviewSession, ReviewWindow


def assessor():
    result = DictionaryReview(read_config(), auto_install=False)
    for language, words in (("de", {"Sonne", "Haus"}), ("en", {"Sun", "house"})):
        dictionary = Mock()
        dictionary.accepts.side_effect = lambda word, valid=words: word in valid
        result.loaded[language] = dictionary
    return result


class BackgroundSaveTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'visual.en.json'
        self.data = document()
        self.data.update(stage='translated', target_language='en')
        self.data['tracks'][0]['translated_text'] = 'Sun'
        self.path.write_text(json.dumps(self.data), encoding='utf-8')
        self.session = ReviewSession(self.path)
        self.session.enable_background_saves(assessor())
        self.addCleanup(lambda: self.session.save_queue.shutdown())

    def finish(self):
        saver = self.session.save_queue
        saver.executor.submit(lambda: None).result(timeout=10)
        while not saver.events.empty():
            kind, _, value = saver.events.get_nowait()
            if kind == 'saved':
                self.session.merge_dictionary_results(value)
        return saver

    def test_slow_save_keeps_prior_snapshot_and_writes_latest_then_undo(self):
        from video_audio_translator.video_translation import stage_json
        entered, release = threading.Event(), threading.Event()
        snapshots = []
        def slow_stage(path, data, **kwargs):
            if path != self.path:
                return stage_json(path, data, **kwargs)
            snapshots.append(copy.deepcopy(data))
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return stage_json(path, data, **kwargs)
        with patch('video_audio_translator.video_translation.stage_json', side_effect=slow_stage):
            self.session.decide('text-000001', 'accepted', 'Sonne', language='de')
            self.assertTrue(entered.wait(5))
            self.session.decide('text-000001', 'accepted', 'Haus', language='de')
            self.assertEqual(self.session.track('text-000001')['text'], 'Haus')
            self.assertEqual(snapshots[0]['tracks'][0]['text'], 'Sonne')
            release.set()
            self.finish()
        saved = json.loads(self.path.read_text(encoding='utf-8'))['tracks'][0]
        self.assertEqual(saved['text'], 'Haus')
        self.assertEqual(saved['dictionary_review']['coverage_percent'], 100)
        self.assertEqual(saved['translation_dictionary_review']['coverage_percent'], 100)
        self.assertTrue(saved['translation_outdated'])
        self.assertEqual(json.loads(self.session.backup_path.read_text(encoding='utf-8')), self.data)
        self.session.undo()
        self.finish()
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['tracks'][0]['text'], 'Sonne')

    def test_failure_retains_all_edits_and_retry_saves_latest(self):
        with patch('video_audio_translator.video_translation.stage_json', side_effect=OSError('disk full')):
            self.session.decide('text-000001', 'accepted', 'Sonne', language='de')
            self.finish()
        self.assertIsNotNone(self.session.save_queue.error)
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')), self.data)
        self.session.decide('text-000001', 'accepted', 'Haus', language='de')
        self.finish()
        self.assertEqual(self.session.track('text-000001')['text'], 'Haus')
        self.session.save_queue.submit(self.session.document, retry=True)
        self.finish()
        self.assertIsNone(self.session.save_queue.error)
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['tracks'][0]['text'], 'Haus')

    def test_external_edit_is_preserved_and_old_results_never_replace_new_text(self):
        external = dict(self.data, external='keep')
        self.path.write_text(json.dumps(external), encoding='utf-8')
        self.session.decide('text-000001', 'accepted', 'Sonne', language='de')
        self.finish()
        self.assertIn('outside', str(self.session.save_queue.error))
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')), external)
        saved = self.session.save_queue.assessor.assess_document(self.session.document)
        self.session.decide('text-000001', 'accepted', 'Haus', language='de')
        self.finish()
        self.session.merge_dictionary_results(saved)
        self.assertEqual(self.session.track('text-000001')['text'], 'Haus')
        self.assertNotIn('dictionary_review', self.session.track('text-000001'))

    def test_external_change_during_staging_is_preserved_and_temporary_is_removed(self):
        from video_audio_translator.video_translation import stage_json
        external = dict(self.data, external='changed while saving')
        def change_during_stage(path, data, **kwargs):
            temporary = stage_json(path, data, **kwargs)
            if path == self.path:
                self.path.write_text(json.dumps(external), encoding='utf-8')
            return temporary
        with patch('video_audio_translator.video_translation.stage_json', side_effect=change_during_stage):
            self.session.decide('text-000001', 'accepted', 'Sonne', language='de')
            saver = self.finish()
        self.assertIn('outside', str(saver.error))
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')), external)
        self.assertEqual(self.session.track('text-000001')['text'], 'Sonne')
        self.assertEqual(list(self.path.parent.glob('*.tmp')), [])

    def test_reassessment_preserves_decisions_and_distinguishes_source_target(self):
        data = copy.deepcopy(self.data)
        data['tracks'][0].update(text='Sonne', reviewed=True, review_status='accepted', review_reasons=[])
        data['tracks'][1].update(text='Haus', translated_text='n0nsense', enabled=False,
                                 reviewed=True, review_status='rejected', review_reasons=[])
        result = assessor().assess_document(data)
        self.assertEqual(result['tracks'][0]['dictionary_review']['coverage_percent'], 100)
        self.assertEqual(result['tracks'][0]['translation_dictionary_review']['coverage_percent'], 100)
        self.assertEqual(result['tracks'][1]['translation_dictionary_review']['coverage_percent'], 0)
        self.assertFalse(result['tracks'][1]['enabled'])
        self.assertTrue(all(track['reviewed'] and not track['review_reasons'] for track in result['tracks']))
        pending = dict(data['tracks'][1], reviewed=False, enabled=True)
        self.assertIn('low-translation-dictionary-coverage', assessor().assess_track(pending, 'de', 'en')['review_reasons'])

    def test_metrics_are_calculated_in_worker_thread(self):
        threads = []
        review = self.session.save_queue.assessor
        original = review.assess_document
        def record(data):
            threads.append(threading.get_ident())
            return original(data)
        with patch.object(review, 'assess_document', side_effect=record):
            self.session._commit()
            self.finish()
        self.assertTrue(threads)
        self.assertNotIn(threading.get_ident(), threads)

    def test_rejected_submission_does_not_leave_a_phantom_pending_save(self):
        saver = self.session.save_queue
        with patch.object(saver.executor, 'submit', side_effect=RuntimeError('worker stopped')):
            with self.assertRaisesRegex(RuntimeError, 'worker stopped'):
                saver.submit(self.session.document)
        self.assertEqual(saver.pending, 0)

    def test_unchanged_evidence_merge_preserves_track_identity(self):
        self.session._commit()
        self.finish()
        tracks = list(self.session.document['tracks'])
        self.assertEqual(self.session.merge_dictionary_results(copy.deepcopy(self.session.document)), set())
        for previous, current in zip(tracks, self.session.document['tracks']):
            self.assertIs(previous, current)


class CoverageDesktopTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(self.root.destroy)
        self.path = Path(self.folder.name) / 'review.en.json'
        data = document()
        data.update(stage='translated', target_language='en')
        data['tracks'][0].update(text='Sonne', translated_text='bad@text')
        data['tracks'][1].update(text='unknown@word', translated_text='house')
        data = assessor().assess_document(data)
        self.path.write_text(json.dumps(data), encoding='utf-8')

    def test_columns_filters_sorting_and_missing_metric(self):
        window = ReviewWindow(self.root, self.path)
        window.filter_var.set('Low source coverage')
        window.refresh_list(force=True)
        self.assertEqual(window.tree.get_children(), ('text-000002',))
        window.filter_var.set('Low translation coverage')
        window.refresh_list(force=True)
        self.assertEqual(window.tree.get_children(), ('text-000001',))
        window.filter_var.set('Low coverage in either')
        window.refresh_list(force=True)
        self.assertEqual(len(window.tree.get_children()), 2)
        window.sort_by('source_dict')
        self.assertEqual(window.tree.get_children()[0], 'text-000002')
        self.assertIn('!', window.tree.set('text-000001', 'target_dict'))
        self.assertEqual(window.coverage_cell({}, 'dictionary_review'), '—')
        window.identifier = 'text-000001'
        window.show_current()
        self.assertIn('unknown: bad@text', window.coverage_labels['translation_dictionary_review'][0].cget('text'))

    def test_gui_remains_responsive_and_close_waits_for_pending_save(self):
        from video_audio_translator.video_translation import stage_json
        entered, release = threading.Event(), threading.Event()
        def slow(path, data, **kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return stage_json(path, data, **kwargs)
        window = ReviewWindow(self.root, self.path, async_saves=True)
        self.addCleanup(lambda: window.session.save_queue.shutdown())
        with patch('video_audio_translator.video_translation.stage_json', side_effect=slow):
            window.accept()
            self.assertTrue(entered.wait(5))
            heartbeat = []
            self.root.after(0, lambda: heartbeat.append(True))
            self.root.update()
            self.assertTrue(heartbeat)
            with patch.object(window, '_finish_close') as close:
                window.close()
                self.assertFalse(close.called)
                release.set()
                window.session.save_queue.executor.submit(lambda: None).result(timeout=10)
                if window._save_poll is not None:
                    self.root.after_cancel(window._save_poll)
                    window._save_poll = None
                window.poll_saves()
                # Closing also queues workspace persistence after the first save.
                window.session.save_queue.executor.submit(lambda: None).result(timeout=10)
                window.poll_saves()
                close.assert_called_once()

    def test_opening_reassesses_existing_json_and_edit_reassesses_translation(self):
        with patch('video_audio_translator.visual_dictionary.DictionaryReview', return_value=assessor()):
            window = ReviewWindow(self.root, self.path, dictionary_check=True)
        self.addCleanup(lambda: window.session.save_queue.shutdown())
        saver = window.session.save_queue
        saver.executor.submit(lambda: None).result(timeout=10)
        self.root.after_cancel(window._save_poll)
        window._save_poll = None
        window.poll_saves()
        self.assertFalse(window._opening_check)
        window.identifier = 'text-000001'
        window.show_current()
        window.translation_editor.delete('1.0', 'end')
        window.translation_editor.insert('1.0', 'Sun')
        window.accept()
        saver.executor.submit(lambda: None).result(timeout=10)
        self.root.after_cancel(window._save_poll)
        window._save_poll = None
        window.poll_saves()
        saved = json.loads(self.path.read_text(encoding='utf-8'))['tracks'][0]
        self.assertEqual(saved['translation_dictionary_review']['coverage_percent'], 100)
        self.assertTrue(saved['reviewed'])
        self.assertEqual(saved['raw_text'], 'S0nne')

    def test_external_conflict_can_save_copy_without_overwriting_external_file(self):
        window = ReviewWindow(self.root, self.path, async_saves=True)
        self.addCleanup(lambda: window.session.save_queue.shutdown())
        external = json.loads(self.path.read_text(encoding='utf-8'))
        external['external'] = 'preserve'
        self.path.write_text(json.dumps(external), encoding='utf-8')
        window.accept()
        window.session.save_queue.executor.submit(lambda: None).result(timeout=10)
        self.root.after_cancel(window._save_poll)
        with patch('tkinter.messagebox.showerror'):
            window.poll_saves()
        copy_path = self.path.with_name('copy.json')
        with patch('tkinter.filedialog.asksaveasfilename', return_value=str(copy_path)):
            window.save_copy()
        window.session.save_queue.executor.submit(lambda: None).result(timeout=10)
        self.assertIsNone(window.session.save_queue.error)
        self.assertTrue(json.loads(copy_path.read_text(encoding='utf-8'))['tracks'][0]['reviewed'])
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')), external)
