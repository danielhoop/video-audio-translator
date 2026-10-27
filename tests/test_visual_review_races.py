"""Editable translation results must never overwrite a newer editor or session."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_review import document
from video_audio_translator.visual_review import ReviewWindow, ReviewSession


class EditableTranslationTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(self.root.destroy)
        self.path = Path(self.folder.name) / 'visual.en.json'
        data = document()
        data.update(stage='translated', target_language='en')
        data['tracks'][0]['translated_text'] = 'Old English'
        self.path.write_text(json.dumps(data), encoding='utf-8')
        self.owner = ReviewWindow(self.root, self.path)
        self.addCleanup(self.owner._retranslation_executor.shutdown)
        self.owner.filter_var.set('All')
        self.owner.refresh_list(preferred='text-000001', force=True)

    def finish(self):
        self.owner._retranslation_future.result(timeout=10)
        if self.owner._translation_job is not None:
            self.root.after_cancel(self.owner._translation_job)
        self.owner.poll_retranslation()

    def translate_with_edit(self, edit):
        entered, release = threading.Event(), threading.Event()
        def translate(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return 'Fresh English', {'translation_model_text': 'Fresh model English'}
        with patch('video_audio_translator.visual_retranslation.translate_again', side_effect=translate):
            try:
                self.owner.retranslate()
                self.assertTrue(entered.wait(5))
                edit()
            finally:
                release.set()
            self.finish()

    def test_unchanged_editor_receives_editable_result_without_saving(self):
        original = self.path.read_bytes()
        self.translate_with_edit(lambda: None)
        self.assertEqual(self.owner.translation_editor.get('1.0', 'end-1c'), 'Fresh English')
        self.assertTrue(self.owner.dirty())
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.owner.current_translation_provenance(
            self.owner.identifier, self.owner.editor.get('1.0', 'end-1c'), self.owner.language_var.get()),
            {'translation_provenance': {'translation_model_text': 'Fresh model English'}})
        self.assertFalse(self.owner._translation_busy)
        self.assertFalse(self.owner._spinning)

    def test_new_target_edit_is_kept(self):
        self.translate_with_edit(lambda: self.owner.translation_editor.insert('end', ' manual correction'))
        self.assertEqual(self.owner.translation_editor.get('1.0', 'end-1c'), 'Old English manual correction')
        self.assertIn('current edits were kept', self.owner.status.get())

    def test_new_source_edit_is_kept_without_applying_stale_target(self):
        self.translate_with_edit(lambda: self.owner.editor.insert('end', ' source correction'))
        self.assertEqual(self.owner.editor.get('1.0', 'end-1c'), 'S0nne source correction')
        self.assertEqual(self.owner.translation_editor.get('1.0', 'end-1c'), 'Old English')

    def test_switching_element_keeps_destination_editor(self):
        def switch():
            self.owner.identifier = 'text-000002'
            self.owner.show_current()
        self.translate_with_edit(switch)
        self.assertEqual(self.owner.identifier, 'text-000002')
        self.assertEqual(self.owner.translation_editor.get('1.0', 'end-1c'), '')

    def test_switching_document_with_same_track_ids_keeps_new_session(self):
        path = self.path.with_name('other.json')
        path.write_bytes(self.path.read_bytes())
        def switch():
            self.owner.install_session(ReviewSession(path))
        self.translate_with_edit(switch)
        self.assertEqual(self.owner.session.path, path)
        self.assertEqual(self.owner.translation_editor.get('1.0', 'end-1c'), 'Old English')

    def test_save_completion_keeps_direct_translation_busy_and_prevents_duplicate(self):
        owner = self.owner
        owner.ensure_save_worker()
        self.addCleanup(owner.session.save_queue.shutdown)
        def poll_save():
            self.assertTrue(owner._spinning)
            owner.session.save_queue.events.put(('saved', 1, owner.session.document))
            if owner._save_poll is not None:
                self.root.after_cancel(owner._save_poll)
            owner.poll_saves()
            self.assertTrue(owner._translation_busy)
            future = owner._retranslation_future
            owner.retranslate()
            self.assertIs(owner._retranslation_future, future)
        self.translate_with_edit(poll_save)
