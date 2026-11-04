"""Declare children prepares off Tk, rebases edits, and queues one atomic save."""

import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_frame_similarity import frame_parent_map
from video_audio_translator.visual_review import ReviewSession, ReviewWindow


class FamilyDeclarationAsyncTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / 'visual.json'
        self.path.write_text(json.dumps(family_document()), encoding='utf-8')
        # Even the GUI's initially synchronous/no-dictionary mode must dispatch
        # this action to a worker rather than fall back to blocking inference.
        self.owner = ReviewWindow(self.root, self.path)
        self.owner.filter_var.set('All')
        self.owner.hide_similar.set(False)
        self.owner.refresh_list(preferred='text-1', force=True)
        self.owner.open_frames(name(1))
        self.browser = self.owner._frame_browser
        self.browser.tree.focus(name(1))
        self.browser.start_family_selection()
        self.browser.tree.selection_set(name(3))

    def pump(self, condition):
        deadline = time.monotonic() + 10
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.005)
        self.assertTrue(condition(), 'Background declaration timed out')

    def tearDown(self):
        self.pump(lambda: not getattr(self.owner, '_pending_transfers', 0))
        for session in self.owner._sessions:
            if session.save_queue:
                session.save_queue.shutdown()
        self.owner._retranslation_executor.shutdown()
        self.root.destroy()
        self.folder.cleanup()

    def test_worker_is_nonblocking_rebases_concurrent_edit_and_commits_on_tk(self):
        entered, release = threading.Event(), threading.Event()
        original = self.owner.session.document
        before = copy.deepcopy(original)
        prepare = ReviewSession.prepare_frame_children
        threads, commits = [], []
        def slow(snapshot, parent, children):
            threads.append(threading.get_ident())
            if len(threads) == 1:
                entered.set()
                if not release.wait(5):
                    raise RuntimeError('test timeout')
            return prepare(snapshot, parent, children)
        session = self.owner.session
        commit = session.commit_family_update
        def record_commit(*args):
            commits.append(threading.get_ident())
            return commit(*args)
        with patch.object(ReviewSession, 'prepare_frame_children', side_effect=slow), \
                patch.object(session, 'commit_family_update', side_effect=record_commit):
            try:
                self.browser.declare_children()
                self.assertTrue(entered.wait(5))
                self.assertTrue(self.browser._copy_busy)
                self.assertTrue(self.browser.declare_children_button.instate(['disabled']))
                self.assertTrue(self.owner._spinning)
                self.assertIs(session.document, original)
                heartbeat = []
                self.root.after(0, lambda: heartbeat.append(True))
                self.pump(lambda: bool(heartbeat))
                self.browser.declare_children()
                self.assertEqual(len(threads), 1)
                session._begin_edit(['text-8'])
                session.track('text-8')['text'] = 'Concurrent correction'
                finished = []
                self.owner.after_pending_saves(lambda: finished.append(True))
                self.root.update()
                self.assertFalse(finished)
            finally:
                release.set()
            self.pump(lambda: not self.browser._copy_busy)
            self.pump(lambda: bool(finished))
        self.assertGreaterEqual(len(threads), 2)
        self.assertTrue(all(thread != threading.get_ident() for thread in threads))
        self.assertEqual(commits, [threading.get_ident()])
        self.assertEqual(original, before)
        self.assertEqual(session.track('text-8')['text'], 'Concurrent correction')
        self.assertEqual(set(frame_parent_map(session.document)[1][name(1)]), {name(i) for i in (2, 3, 4, 5)})
        self.assertEqual(len(session.undo_stack), 1)
        saved = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(saved['tracks'][7]['text'], 'Concurrent correction')
        session.undo()
        self.assertEqual(session.track('text-8')['text'], 'Concurrent correction')
        self.assertEqual(frame_parent_map(session.document)[1][name(1)], [name(2)])

    def test_preparation_failure_retains_selection_and_can_retry(self):
        original = self.owner.session.document
        raw = self.path.read_bytes()
        with patch.object(ReviewSession, 'prepare_frame_children', side_effect=ValueError('matching failed')), \
                patch('tkinter.messagebox.showerror') as error:
            self.browser.declare_children()
            self.pump(lambda: not self.browser._copy_busy)
        error.assert_called_once()
        self.assertIs(self.owner.session.document, original)
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(self.browser.family_parent, (self.owner.session, name(1)))
        self.assertFalse(self.browser.declare_children_button.instate(['disabled']))
        self.assertFalse(self.owner.session.undo_stack)
        self.browser.declare_children()
        self.pump(lambda: not self.browser._copy_busy)
        self.assertEqual(len(self.owner.session.undo_stack), 1)

    def test_commit_failure_restores_document_and_retains_selection(self):
        original = self.owner.session.document
        with patch.object(self.owner.session, '_commit', side_effect=OSError('queue unavailable')), \
                patch('tkinter.messagebox.showerror') as error:
            self.browser.declare_children()
            self.pump(lambda: not self.browser._copy_busy)
        error.assert_called_once()
        self.assertIs(self.owner.session.document, original)
        self.assertFalse(self.owner.session.undo_stack)
        self.assertIsNotNone(self.browser.family_parent)

    def test_text_typed_during_preparation_survives_completion_refresh(self):
        entered, release = threading.Event(), threading.Event()
        prepare = ReviewSession.prepare_frame_children
        def slow(*args):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return prepare(*args)
        with patch.object(ReviewSession, 'prepare_frame_children', side_effect=slow):
            try:
                self.browser.declare_children()
                self.assertTrue(entered.wait(5))
                self.owner.editor.insert('end', ' newer unsaved wording')
                text = self.owner.editor.get('1.0', 'end-1c')
            finally:
                release.set()
            self.pump(lambda: not self.browser._copy_busy)
        self.assertEqual(self.owner.editor.get('1.0', 'end-1c'), text)
        self.assertTrue(self.owner.dirty())
        self.assertTrue(self.owner._family_refresh_pending)
        self.assertTrue(self.owner.save_edits_before_navigation())
        self.assertFalse(self.owner._family_refresh_pending)

    def test_document_load_waits_for_preparation_and_save(self):
        other = self.path.with_name('other.json')
        other.write_bytes(self.path.read_bytes())
        original_session = self.owner.session
        entered, release = threading.Event(), threading.Event()
        prepare = ReviewSession.prepare_frame_children
        def slow(*args):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return prepare(*args)
        with patch.object(ReviewSession, 'prepare_frame_children', side_effect=slow):
            try:
                self.browser.declare_children()
                self.assertTrue(entered.wait(5))
                self.owner.load(other)
                self.assertIs(self.owner.session, original_session)
            finally:
                release.set()
            self.pump(lambda: self.owner.session is not original_session)
        saved = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(set(frame_parent_map(saved)[1][name(1)]), {name(i) for i in (2, 3, 4, 5)})
        self.assertEqual(self.owner.session.path, other)

    def test_closing_frame_browser_does_not_drop_queued_declaration(self):
        entered, release = threading.Event(), threading.Event()
        prepare = ReviewSession.prepare_frame_children
        def slow(*args):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return prepare(*args)
        with patch.object(ReviewSession, 'prepare_frame_children', side_effect=slow):
            try:
                self.browser.declare_children()
                self.assertTrue(entered.wait(5))
                self.browser.window.destroy()
            finally:
                release.set()
            self.pump(lambda: not getattr(self.owner, '_pending_transfers', 0))
        self.assertEqual(len(self.owner.session.undo_stack), 1)

    def test_main_close_waits_for_family_preparation_and_publication(self):
        entered, release = threading.Event(), threading.Event()
        prepare = ReviewSession.prepare_frame_children
        def slow(*args):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return prepare(*args)
        with patch.object(ReviewSession, 'prepare_frame_children', side_effect=slow), \
                patch.object(self.owner, '_finish_close') as finish:
            try:
                self.browser.declare_children()
                self.assertTrue(entered.wait(5))
                self.owner.close()
                self.root.update()
                finish.assert_not_called()
            finally:
                release.set()
            self.pump(lambda: finish.called)
        self.assertFalse(self.owner._pending_transfers)
        self.assertFalse(self.owner.session.save_queue.pending)
