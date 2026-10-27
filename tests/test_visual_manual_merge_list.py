"""Manual merges retain their list position until explicit review."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_visual_transfer import fixture
from video_audio_translator.visual_review import ReviewWindow


class ManualMergeListTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name) / 'visual.json'
        data = fixture()
        data['tracks'][1]['text'] = 'Azeta'
        data['processing']['visual_review'] = {'merge_overlap': {
            'horizontal': {'value': -60, 'unit': 'px'}, 'vertical': {'value': -5, 'unit': 'px'}}}
        path.write_text(json.dumps(data), encoding='utf-8')
        self.owner = ReviewWindow(self.root, path)
        # Synchronous saves keep these list tests independent of worker timing.
        self.owner.ensure_save_worker = Mock()
        self.owner.sort_column, self.owner.sort_reverse = 'text', True

    def merge(self):
        owner = self.owner
        owner.tree.selection_set(['s1', 's2'])
        before = owner.tree.get_children()
        self.assertEqual(before, ('t2', 't1', 's2', 's1'))
        owner.merge_selected()
        merged = owner.identifier
        self.assertEqual(owner.tree.get_children(), ('t2', 't1', merged))
        self.assertEqual(owner.tree.selection(), (merged,))
        self.assertNotIn('s1', owner.tree.get_children())
        self.assertNotIn('s2', owner.tree.get_children())
        return merged

    def test_candidate_filter_retains_merged_row_through_background_updates_until_accept(self):
        owner = self.owner
        owner.filter_var.set('Merge candidates (horizontal)')
        owner.refresh_list(force=True)
        merged = self.merge()
        self.assertEqual(owner.filter_var.get(), 'Merge candidates (horizontal)')
        # Both ordinary refreshes and the save-completion path retain the row.
        owner.refresh_list(force=True)
        owner.refresh_after_decision([merged], preferred=merged)
        self.assertEqual(owner.tree.get_children(), ('t2', 't1', merged))
        owner.accept()
        self.assertEqual(owner.filter_var.get(), 'Merge candidates (horizontal)')
        self.assertEqual(owner.tree.get_children(), ('t2', 't1'))
        self.assertNotIn(merged, owner._manual_merge_ids)

    def test_search_filter_and_automatic_navigation_save_do_not_release_row(self):
        owner = self.owner
        owner.filter_var.set('All')
        owner.search_regex.set(True)
        owner.search.set('^[st][12]$')
        owner.refresh_list(force=True)
        merged = self.merge()
        self.assertEqual(owner.search.get(), '^[st][12]$')
        owner.editor.insert('end', ' corrected')
        self.assertTrue(owner.save_edits_before_navigation())
        owner.refresh_list(preferred=merged, force=True)
        self.assertEqual(owner.tree.get_children(), ('t2', 't1', merged))
        owner.decide('accepted', advance=False)
        self.assertEqual(owner.tree.get_children(), ('t2', 't1'))

    def test_undo_drops_temporary_visibility_and_restores_original_rows(self):
        owner = self.owner
        owner.filter_var.set('All')
        owner.refresh_list(force=True)
        merged = self.merge()
        owner.undo()
        self.assertEqual(owner.tree.get_children(), ('t2', 't1', 's2', 's1'))
        self.assertNotIn(merged, owner._manual_merge_ids)

    def test_automatic_translation_queues_before_one_table_refresh(self):
        owner = self.owner
        owner.session.document.update(stage='translated', target_language='en')
        owner.filter_var.set('All')
        owner.refresh_list(force=True)
        owner.tree.selection_set(['s1', 's2'])
        with patch('video_audio_translator.visual_review_settings.auto_translate_after_merge', return_value=True), \
                patch.object(owner.session, 'request_translation') as translate, \
                patch.object(owner, 'refresh_list', wraps=owner.refresh_list) as refresh:
            owner.merge_selected()
        translate.assert_called_once()
        refresh.assert_called_once()
        self.assertEqual(translate.call_args.args[0], owner.identifier)
        self.assertEqual(owner.tree.selection(), (owner.identifier,))
