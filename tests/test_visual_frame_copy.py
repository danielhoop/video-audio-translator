"""Explicit selection copy keeps a frozen source and uses undoable frame transfers."""

import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.visual_review import ReviewWindow


class FrameCopyTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / 'review.json'
        self.data = fixture()
        self.data.update(stage='translated', target_language='en')
        for track in self.data['tracks']:
            track['translated_text'] = 'English ' + track['text']
        for track in copy.deepcopy(self.data['tracks'][2:]):
            track.update(id=track['id'] + '-third', start=2, end=3,
                         review_image='sample-000003.jpg',
                         review_frame={'image': 'sample-000003.jpg', 'timestamp': 2},
                         observations=[dict(track['observations'][0], timestamp=2,
                                            sample_image='sample-000003.jpg')])
            self.data['tracks'].append(track)
        self.path.write_text(json.dumps(self.data), encoding='utf-8')
        self.owner = ReviewWindow(self.root, self.path)
        self.owner.open_frames()
        self.browser = self.owner._frame_browser
        self.names = self.browser.tree.get_children()
        self.browser.tree.focus(self.names[0])

    def tearDown(self):
        if self.owner.session.save_queue:
            self.owner.session.save_queue.shutdown()
        self.root.destroy()
        self.folder.cleanup()

    def enter_mode(self):
        self.browser.frame_menu.invoke(2)
        self.assertEqual(self.browser.frame_menu.entrycget(2, 'label'), 'Frame -> selected frame(s)')
        self.assertEqual(self.browser.copy_notice.winfo_manager(), 'grid')
        self.assertEqual(self.browser.copy_notice.cget('foreground'), 'black')
        self.assertEqual(self.browser.copy_font.actual('weight'), 'bold')
        self.assertIn('Copy mode: select frames and click "Copy to selected frames."',
                      self.browser.copy_notice.cget('text'))
        buttons = self.browser.transfer_button.master.pack_slaves()
        self.assertEqual(buttons.index(self.browser.copy_button), buttons.index(self.browser.transfer_button) + 1)

    def test_copy_selected_only_translations_layout_and_undo(self):
        self.assertFalse(self.browser.copy_button.winfo_manager())
        self.enter_mode()
        self.browser.tree.selection_set(self.names[:2])
        self.browser.tree.focus(self.names[1])
        with patch('tkinter.messagebox.askyesno') as confirm:
            self.browser.copy_button.invoke()
            confirm.assert_not_called()
        tracks = self.owner.session.document['tracks']
        self.assertEqual(tracks[2]['text'], 'Alpha')
        self.assertEqual(tracks[2]['translated_text'], 'English Alpha')
        self.assertEqual(tracks[2]['bbox'], tracks[0]['bbox'])
        self.assertFalse(tracks[3]['enabled'])
        self.assertEqual(tracks[:2], self.data['tracks'][:2])
        self.assertEqual(tracks[4:], self.data['tracks'][4:])
        self.assertEqual(len(self.owner.session.undo_stack), 1)
        self.assertIsNone(self.browser.copy_source)
        self.assertFalse(self.browser.copy_button.winfo_manager())
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['tracks'], tracks)
        self.owner.undo()
        self.assertEqual(self.owner.session.document, self.data)

    def test_cancel_and_source_only_selection_do_not_modify_document(self):
        self.enter_mode()
        self.browser.tree.selection_set(self.names[0])
        self.browser.copy_button.invoke()
        self.assertIsNotNone(self.browser.copy_source)
        self.assertEqual(self.owner.session.document, self.data)
        self.browser.cancel_copy_button.invoke()
        self.assertIsNone(self.browser.copy_source)
        self.assertFalse(self.browser.copy_notice.winfo_manager())
        self.assertEqual(self.owner.session.undo_stack, [])

    def test_bottom_button_enters_copy_mode_and_follows_info_icon(self):
        button = self.browser.selected_transfer_button
        self.assertEqual(button.cget('text'), 'Frame -> selected frame(s)')
        buttons = button.master.pack_slaves()
        self.assertEqual(buttons[buttons.index(button) - 1].cget('text'), 'ⓘ')
        button.invoke()
        self.assertIsNotNone(self.browser.copy_source)
        self.assertEqual(self.browser.copy_button.cget('text'), 'Copy to selected frames')
        self.assertEqual(self.browser.copy_notice.winfo_manager(), 'grid')

    def test_accepted_frame_highlight_and_copy_source_marker_follow_mode(self):
        # Fixture frames contain one accepted and one rejected text each.
        self.assertFalse(self.browser.tree.item(self.names[0], 'tags'))
        session = self.owner.session
        session.decide_many(['s1', 's2'], 'accepted', 'text')
        self.owner.refresh_list(force=True)
        self.assertEqual(self.browser.tree.item(self.names[0], 'tags'), ('accepted',))
        self.assertEqual(self.browser.tree.tag_configure('accepted')['background'], '#90ee90')
        self.assertEqual(self.browser.tree.tag_configure('accepted')['foreground'], '#000000')
        self.browser.tree.focus(self.names[0])
        self.enter_mode()
        self.browser.tree.selection_set(self.names[1])
        self.browser.tree.focus(self.names[1])
        self.browser.refresh()
        self.assertEqual(self.browser.tree.item(self.names[0], 'tags'), ('copy-source',))
        self.assertIn('[COPY SOURCE]', self.browser.tree.set(self.names[0], 'name'))
        self.assertEqual(self.browser.tree.tag_configure('copy-source')['background'], '#ffd966')
        self.browser.cancel_copy_mode()
        self.assertEqual(self.browser.tree.item(self.names[0], 'tags'), ('accepted',))
        self.assertNotIn('[COPY SOURCE]', self.browser.tree.set(self.names[0], 'name'))
        session.decide('s2', 'rejected')
        self.owner.refresh_list(force=True)
        self.assertFalse(self.browser.tree.item(self.names[0], 'tags'))

    def test_failure_retains_copy_mode_and_selection_for_retry(self):
        self.enter_mode()
        self.browser.tree.selection_set(self.names[1:])
        with patch.object(self.owner.session, 'transfer_frames', side_effect=ValueError('copy failed')), \
                patch('tkinter.messagebox.showerror') as error:
            self.browser.copy_button.invoke()
        error.assert_called_once()
        self.assertIsNotNone(self.browser.copy_source)
        self.assertEqual(self.browser.tree.selection(), self.names[1:])
        self.assertEqual(str(self.browser.copy_button.cget('state')), 'normal')
        self.assertEqual(self.owner.session.document, self.data)

    def test_background_copy_to_multiple_selected_frames(self):
        self.owner.ensure_save_worker()
        self.enter_mode()
        self.browser.tree.selection_set(self.names[1:])
        self.browser.copy_button.invoke()
        self.assertTrue(self.browser._copy_busy)
        deadline = time.monotonic() + 10
        while self.browser._copy_busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.005)
        self.assertFalse(self.browser._copy_busy)
        self.owner.session.save_queue.executor.submit(lambda: None).result(timeout=10)
        saved = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual([track['text'] for track in saved['tracks']], ['Alpha', 'Beta'] * 3)
        self.assertEqual(len(self.owner.session.undo_stack), 1)
