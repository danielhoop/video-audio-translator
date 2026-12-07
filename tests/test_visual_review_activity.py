"""Live review activity stays distinct from saving and immutable raw similarity."""

import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_review import document
from video_audio_translator.visual_frame_text import (summarize_frame_text, current_frame_lengths,
                                                     update_frame_text_lengths)
from video_audio_translator.visual_review import ReviewSession, ReviewWindow


def framed_document():
    data = document()
    data.update(stage='translated', target_language='en')
    frames = []
    for index, track in enumerate(data['tracks']):
        track.update(observations=[{'timestamp': index, 'raw_text': track['raw_text']}],
                     translated_text='Sun' if index == 0 else 'Eight')
        frames.append(dict(id=f'sample-{index+1:06d}', timestamp=index, image=None,
                           **summarize_frame_text([track['raw_text']])))
    data['frame_ocr'] = {'version': 1, 'frames': frames}
    return data


class CurrentFrameLengthsTests(unittest.TestCase):
    def test_duplicates_rejections_and_outdated_translations(self):
        tracks = [{'text': 'Alpha', 'translated_text': 'A', 'enabled': True},
                  {'text': 'Alpha', 'translated_text': 'A', 'enabled': True},
                  {'text': 'ignored', 'translated_text': 'ignored', 'enabled': False}]
        self.assertEqual(current_frame_lengths(tracks), {'source_text_length': 11, 'translation_text_length': 3})
        tracks[0]['translation_outdated'] = True
        self.assertEqual(current_frame_lengths(tracks)['translation_text_length'], 3)
        tracks[1]['_translation_request'] = 'pending'
        self.assertEqual(current_frame_lengths(tracks)['translation_text_length'], 1)

    def test_edit_updates_current_lengths_without_changing_raw_similarity_evidence(self):
        data = framed_document()
        original = copy.deepcopy(data)
        data['tracks'][0].update(text='Corrected source', translated_text='New translation')
        result = update_frame_text_lengths(data)
        current = result['frame_text_lengths']['frames']['sample-000001.jpg']
        self.assertEqual(current['source_text_length'], len('Corrected source'))
        self.assertEqual(current['translation_text_length'], len('New translation'))
        self.assertEqual(result['frame_ocr'], original['frame_ocr'])
        self.assertNotIn('frame_text_lengths', data)

    def test_auto_translation_save_and_rejection_refresh_per_frame_lengths(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'review.en.json'
            data = framed_document()
            path.write_text(json.dumps(data), encoding='utf-8')
            session = ReviewSession(path)
            session.enable_background_saves()
            def finish():
                session.save_queue.executor.submit(lambda: None).result(timeout=10)
                while not session.save_queue.events.empty():
                    kind, _, result = session.save_queue.events.get_nowait()
                    if kind == 'saved':
                        session.merge_dictionary_results(result)
            try:
                with patch('video_audio_translator.visual_retranslation.translate_again', return_value=('house', {})):
                    session.decide('text-000001', 'accepted', 'Haus', language='de', auto_translate=True)
                    finish()
                saved = json.loads(path.read_text(encoding='utf-8'))
                self.assertEqual(saved['frame_text_lengths']['frames']['sample-000001.jpg'],
                                 {'source_text_length': 4, 'translation_text_length': 5})
                self.assertEqual(session.document['frame_text_lengths'], saved['frame_text_lengths'])
                self.assertEqual(saved['frame_ocr'], data['frame_ocr'])
                session.decide('text-000001', 'rejected')
                finish()
                self.assertEqual(session.document['frame_text_lengths']['frames']['sample-000001.jpg'],
                                 {'source_text_length': 0, 'translation_text_length': 0})
                session.undo()
                finish()
                self.assertEqual(session.document['frame_text_lengths']['frames']['sample-000001.jpg']['translation_text_length'], 5)
            finally:
                session.save_queue.shutdown()


class ActivityDesktopTests(unittest.TestCase):
    def test_translate_again_replaces_editor_and_saved_text_without_confirmation(self):
        window = ReviewWindow(self.root, self.path)
        try:
            with patch('video_audio_translator.visual_retranslation.translate_again', return_value=('Fresh sun', {})), \
                    patch('tkinter.messagebox.askyesno') as confirm:
                window.retranslate()
                window._retranslation_future.result(timeout=10)
                self.finish_retranslation(window)
                confirm.assert_not_called()
            self.assertEqual(window.translation_editor.get('1.0', 'end-1c'), 'Fresh sun')
            self.assertEqual(window._editor_values[1], 'Sun')
            self.assertTrue(window.dirty())
            self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['tracks'][0]['translated_text'], 'Sun')
            window.decide('accepted', advance=False)
            self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['tracks'][0]['translated_text'], 'Fresh sun')
        finally:
            window._retranslation_executor.shutdown()

    def test_translate_again_manual_edit_confirmation_and_session_reset(self):
        window = ReviewWindow(self.root, self.path)
        window.translation_editor.insert('end', ' manually edited')
        self.root.update()
        # Remember manual editing even if the user restores the original wording.
        window.translation_editor.delete('1.0', 'end')
        window.translation_editor.insert('1.0', 'Sun')
        self.root.update()
        with patch('tkinter.messagebox.askyesno', return_value=False) as confirm:
            window.retranslate()
        self.assertEqual(confirm.call_args.args[1],
                         'You edited the translation manually. Overwrite your manual edit?')
        self.assertIsNone(window.session.save_queue)
        self.assertEqual(window.translation_editor.get('1.0', 'end-1c'), 'Sun')
        window.translation_editor.insert('end', ' manual wording')
        with patch('tkinter.messagebox.askyesno', return_value=False):
            window.retranslate()
        self.assertEqual(window.translation_editor.get('1.0', 'end-1c'), 'Sun manual wording')
        try:
            with patch('video_audio_translator.visual_retranslation.translate_again', return_value=('Fresh sun', {})), \
                    patch('tkinter.messagebox.askyesno', return_value=True) as confirm:
                window.retranslate()
                window._retranslation_future.result(timeout=10)
                self.finish_retranslation(window)
                confirm.assert_called_once()
            self.assertEqual(window.translation_editor.get('1.0', 'end-1c'), 'Fresh sun')
            window.translation_editor.insert('end', ' another edit')
            self.root.update()
            window.identifier = 'text-000002'
            window.show_current()
            window.identifier = 'text-000001'
            window.show_current()
            self.assertFalse(window._translation_manually_edited)
        finally:
            window._retranslation_executor.shutdown()

    def test_translation_completion_preserves_source_and_new_manual_target_edits(self):
        window = ReviewWindow(self.root, self.path)
        entered, release = threading.Event(), threading.Event()
        def translate(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return 'Fresh sun', {}
        try:
            with patch('video_audio_translator.visual_retranslation.translate_again', side_effect=translate):
                window.retranslate()
                self.assertTrue(entered.wait(5))
                window.editor.insert('end', ' source edit')
                release.set()
                window._retranslation_future.result(timeout=10)
                self.finish_retranslation(window)
            self.assertEqual(window.translation_editor.get('1.0', 'end-1c'), 'Sun')
            self.assertEqual(window.editor.get('1.0', 'end-1c'), 'S0nne source edit')
            window.translation_editor.insert('end', ' manual target edit')
            window.session.track(window.identifier)['translated_text'] = 'Later result'
            window.sync_translation_editor()
            self.assertEqual(window.translation_editor.get('1.0', 'end-1c'), 'Sun manual target edit')
        finally:
            release.set()
            window._retranslation_executor.shutdown()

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
        self.path.write_text(json.dumps(framed_document()), encoding='utf-8')

    def finish_retranslation(self, window):
        if window._translation_job is not None:
            self.root.after_cancel(window._translation_job)
        window.poll_retranslation()

    def commit_pending(self, window):
        self.assertTrue(window.save_edits_before_navigation())
        window.session.save_queue.executor.submit(lambda: None).result(timeout=10)
        self.poll_now(window)
        window.refresh_list(preferred=window.identifier, force=True)

    def poll_now(self, window):
        if window._save_poll is not None:
            self.root.after_cancel(window._save_poll)
        window.poll_saves()

    def test_startup_reads_json_off_ui_thread_with_activity_indicator(self):
        entered, release = threading.Event(), threading.Event()
        real = ReviewSession
        def slow_load(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return real(*args, **kwargs)
        window = None
        try:
            with patch('video_audio_translator.visual_review.ReviewSession', side_effect=slow_load):
                window = ReviewWindow(self.root, self.path, async_saves=True, async_loading=True)
                self.assertTrue(entered.wait(5))
                self.assertIsNone(window.session)
                self.assertTrue(window._spinning)
                self.assertIn('Opening and validating', window.activity_text.get())
                heartbeat = []
                self.root.after(0, lambda: heartbeat.append(True))
                self.root.update()
                self.assertTrue(heartbeat)
                release.set()
                self.root.after(200, self.root.quit)
                self.root.mainloop()
                self.assertIsNotNone(window.session)
                self.assertFalse(window._spinning)
        finally:
            release.set()
            if window and window.session and window.session.save_queue:
                window.session.save_queue.shutdown()

    def test_translation_spins_but_regular_save_does_not(self):
        window = ReviewWindow(self.root, self.path, async_saves=True)
        entered, release = threading.Event(), threading.Event()
        def translate(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return 'Sun', {}
        try:
            window.editor.delete('1.0', 'end')
            window.editor.insert('1.0', 'Sonne')
            with patch('video_audio_translator.visual_retranslation.translate_again', side_effect=translate), \
                    patch('tkinter.messagebox.askyesno', return_value=True):
                window.accept()
                self.assertTrue(entered.wait(5))
                self.poll_now(window)
                self.assertTrue(window._spinning)
                self.assertIn('translation backend', window.activity_text.get())
                release.set()
                window.session.save_queue.executor.submit(lambda: None).result(timeout=10)
                self.poll_now(window)
                self.assertFalse(window._spinning)
            from video_audio_translator.video_translation import stage_json
            saving, finish_save = threading.Event(), threading.Event()
            def slow_save(path, data, **kwargs):
                saving.set()
                if not finish_save.wait(5):
                    raise RuntimeError('test timeout')
                return stage_json(path, data, **kwargs)
            try:
                with patch('video_audio_translator.video_translation.stage_json', side_effect=slow_save):
                    window.session.decide('text-000001', 'accepted', 'Reviewed Sun', field='translated_text')
                    self.assertTrue(saving.wait(5))
                    self.poll_now(window)
                    self.assertFalse(window._spinning)
                    finish_save.set()
                    window.session.save_queue.executor.submit(lambda: None).result(timeout=10)
            finally:
                finish_save.set()
        finally:
            release.set()
            window.session.save_queue.shutdown()

    def test_pending_rows_black_and_accepted_rows_light_green_background(self):
        window = ReviewWindow(self.root, self.path)
        window.filter_var.set('All')
        window.refresh_list(force=True)
        self.assertEqual(window.tree.item('text-000001', 'tags'), ('needs-review',))
        self.assertEqual(window.tree.tag_configure('needs-review')['foreground'], '#000000')
        window.session.decide('text-000001', 'accepted', 'Sun', field='translated_text')
        window.refresh_list(force=True)
        self.assertEqual(window.tree.item('text-000001', 'tags'), ('okay',))
        self.assertEqual(window.tree.tag_configure('okay')['foreground'], '#000000')
        self.assertEqual(window.tree.tag_configure('okay')['background'], '#90ee90')

    def test_short_excluded_digit_is_visible_and_checkbox_overrides_inclusion(self):
        data = framed_document()
        data['processing']['ocr_min_length'] = 3
        data['tracks'][1].update(confidence=.99, enabled=False, reviewed=True, review_status='rejected',
                                 review_reasons=[], automatic_discard={'reason': 'below-minimum-length',
                                   'character_count': 1, 'minimum_characters': 3})
        self.path.write_text(json.dumps(data), encoding='utf-8')
        window = ReviewWindow(self.root, self.path)
        window.filter_var.set('All')
        window.refresh_list(preferred='text-000002', force=True)
        self.assertEqual(window.tree.set('text-000002', 'short'), 'Yes')
        self.assertEqual(window.tree.set('text-000002', 'included'), 'No')
        self.assertFalse(window.included_var.get())
        self.assertIn('minimum 3', window.metadata.cget('text'))
        self.assertIn('Initially discarded', window.metadata.cget('text'))
        window.included_box.invoke()
        self.assertFalse(window.session.track('text-000002')['enabled'])
        self.commit_pending(window)
        self.assertTrue(window.session.track('text-000002')['enabled'])
        self.assertEqual(window.tree.set('text-000002', 'short'), 'Yes')
        self.assertEqual(window.tree.set('text-000002', 'included'), 'Yes')
        self.assertEqual(window.tree.item('text-000002', 'tags'), ('okay',))
        saved = json.loads(self.path.read_text(encoding='utf-8'))['tracks'][1]
        self.assertTrue(saved['enabled'])
        self.assertEqual(saved['raw_text'], '8')
        window.included_box.invoke()
        self.commit_pending(window)
        self.assertFalse(window.session.track('text-000002')['enabled'])
        self.assertEqual(window.tree.set('text-000002', 'included'), 'No')

    def test_inclusion_toggle_keeps_unsaved_editor_and_short_uses_saved_minimum(self):
        data = framed_document()
        data['processing']['ocr_min_length'] = 6
        self.path.write_text(json.dumps(data), encoding='utf-8')
        window = ReviewWindow(self.root, self.path)
        window.filter_var.set('All')
        window.refresh_list(preferred='text-000001', force=True)
        self.assertEqual(window.tree.set('text-000001', 'short'), 'Yes')
        window.editor.delete('1.0', 'end')
        window.editor.insert('1.0', 'Unsaved wording')
        window.included_box.invoke()
        self.assertEqual(window.editor.get('1.0', 'end-1c'), 'Unsaved wording')
        self.assertTrue(window.dirty())
        self.assertEqual(window._pending_inclusion, ('text-000001', False))
        self.assertEqual(window.tree.set('text-000001', 'included'), 'Yes')
        self.assertEqual(window.session.track('text-000001')['text'], 'S0nne')
