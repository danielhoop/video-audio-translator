"""Forward-only scoped auto merging and real Tk controls/preview behavior."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from test_visual_transfer import fixture as base_fixture
from video_audio_translator.visual_auto_merge import AutoMergePlan
from video_audio_translator.visual_review import ReviewWindow


def fixture():
    data = base_fixture()
    data['processing']['visual_review'] = {'merge_overlap': {
        'horizontal': {'value': 20, 'unit': 'px'}, 'vertical': {'value': -5, 'unit': 'px'}}}
    for index, left in ((1, 60), (3, 70)):
        data['tracks'][index].update(bbox=[left, 55, left + 80, 85],
                                     polygon=[[left, 55], [left + 80, 55], [left + 80, 85], [left, 85]])
    return data


class PlanTests(unittest.TestCase):
    def test_auto_detection_rounds_pixel_decimals(self):
        data = fixture()
        data['processing']['visual_review'] = {'merge_overlap': {
            'horizontal': {'value': 30.4, 'unit': 'px'}, 'vertical': {'value': -5.4, 'unit': 'px'}}}
        self.assertEqual(AutoMergePlan(data, ['s1', 's2']).next_group(data), ['s1', 's2'])
        data['processing']['visual_review']['merge_overlap']['horizontal']['value'] = 30.6
        self.assertFalse(AutoMergePlan(data, ['s1', 's2']).next_group(data))

    def test_visible_scope_list_order_frame_boundary_and_nonadjacent_skips(self):
        data = fixture()
        plan = AutoMergePlan(data, ['t2', 's1', 't1', 's2'])
        self.assertEqual(plan.next_group(data), ['t2', 't1'])
        self.assertEqual(plan.frame, 'sample-000002.jpg')
        plan.advance(['t2', 't1'])
        self.assertEqual(plan.next_group(data), ['s1', 's2'])
        plan.advance(['s1', 's2'])
        self.assertFalse(plan.next_group(data))
        scoped = AutoMergePlan(data, ['s1', 't1'])
        self.assertFalse(scoped.next_group(data))

    def test_live_threshold_recheck_does_not_revisit_rows_above_cursor(self):
        data = fixture()
        plan = AutoMergePlan(data, ['s1', 's2', 't1', 't2'])
        self.assertEqual(plan.next_group(data), ['s1', 's2'])
        plan.advance(plan.group)
        self.assertEqual(plan.next_group(data), ['t1', 't2'])
        data['processing']['visual_review'] = {'merge_overlap': {
            'horizontal': {'value': 31, 'unit': 'px'}, 'vertical': {'value': -5, 'unit': 'px'}}}
        self.assertFalse(plan.next_group(data))
        data['processing']['visual_review']['merge_overlap']['horizontal'] = {'value': -100, 'unit': 'px'}
        self.assertFalse(plan.next_group(data))
        self.assertEqual(plan.cursor, 4)

    def test_single_frame_connected_group_includes_transitive_candidates(self):
        data = fixture()
        third = copy.deepcopy(data['tracks'][0])
        third.update(id='third', bbox=[40, 90, 120, 120],
                     polygon=[[40, 90], [120, 90], [120, 120], [40, 120]])
        data['tracks'].append(third)
        plan = AutoMergePlan(data, ['s1', 's2', 'third', 't1'])
        self.assertEqual(plan.next_group(data), ['s1', 's2', 'third'])
        self.assertNotIn('t1', plan.group)


class AutoMergeDesktopTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        completion_notice = patch('tkinter.messagebox.showinfo')
        self.completion_notice = completion_notice.start()
        self.addCleanup(completion_notice.stop)
        self.root = tk.Tk()
        self.root.withdraw()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(self.root.destroy)
        self.path = Path(self.folder.name) / 'visual.json'
        self.path.write_text(json.dumps(fixture()), encoding='utf-8')
        self.owner = ReviewWindow(self.root, self.path)
        self.owner.filter_var.set('All')
        self.owner.refresh_list(force=True)
        # Exercise normal persistence synchronously; queued saves have separate tests.
        self.owner.ensure_save_worker = Mock()

    def start(self):
        with patch('tkinter.messagebox.askokcancel', return_value=True) as notice:
            self.owner.auto_merge.start()
        self.assertEqual(notice.call_args.args[1],
                         'Merge detection applies only to text elements visible in the filtered list. '
                         'The search starts at the selected element and proceeds downwards.')
        self.assertTrue(self.owner.auto_merge.active)

    def test_start_from_selected_element_does_not_visit_earlier_candidates(self):
        self.owner.tree.selection_set('t1')
        before = self.path.read_bytes()
        self.start()
        self.assertEqual(self.owner.auto_merge.plan.cursor, 2)
        self.assertEqual(self.owner.tree.selection(), ('t1', 't2'))
        self.owner.auto_merge.skip()
        self.assertFalse(self.owner.auto_merge.active)
        self.assertEqual(self.path.read_bytes(), before)
        self.completion_notice.assert_called_once_with('Auto merge', 'Auto merge complete', parent=self.root)

    def test_completion_notice_only_after_last_candidate(self):
        self.start()
        self.completion_notice.assert_not_called()
        self.owner.auto_merge.skip()
        self.completion_notice.assert_not_called()
        self.owner.auto_merge.skip()
        self.completion_notice.assert_called_once_with('Auto merge', 'Auto merge complete', parent=self.root)
        self.owner.auto_merge.seek()
        self.completion_notice.assert_called_once()

    def test_multiple_selections_start_at_uppermost_in_visible_order(self):
        self.owner.tree.selection_set(['t2', 't1'])
        self.owner.tree.focus('t2')
        self.start()
        self.assertEqual(self.owner.auto_merge.plan.cursor, 2)
        self.assertEqual(self.owner.tree.selection(), ('t1', 't2'))

    def test_no_selection_starts_at_top(self):
        self.owner.tree.selection_remove(*self.owner.tree.selection())
        self.start()
        self.assertEqual(self.owner.auto_merge.plan.cursor, 0)
        self.assertEqual(self.owner.tree.selection(), ('s1', 's2'))

    def test_accept_saves_current_candidate_without_advancing_selection(self):
        self.start()
        owner, auto = self.owner, self.owner.auto_merge
        selection = owner.tree.selection()
        owner.editor.insert('end', ' corrected')
        owner.accept_button.invoke()
        self.root.update()
        self.assertEqual(owner.session.track('s1')['text'], 'Alpha corrected')
        self.assertEqual(owner.identifier, 's1')
        self.assertEqual(owner.tree.focus(), 's1')
        self.assertEqual(owner.tree.selection(), selection)
        self.assertEqual(auto.plan.cursor, 0)
        self.assertEqual(auto.plan.group, ['s1', 's2'])

    def test_accept_during_merge_edit_stays_on_merged_element(self):
        self.start()
        owner, auto = self.owner, self.owner.auto_merge
        auto.merge(edit=True)
        identifier = auto.plan.edit_id
        owner.editor.insert('end', ' corrected')
        owner.accept_button.invoke()
        self.root.update()
        self.assertTrue(auto.editing)
        self.assertEqual(owner.session.track(identifier)['text'], 'Alpha Beta corrected')
        self.assertEqual(owner.identifier, identifier)
        self.assertEqual(owner.tree.focus(), identifier)
        self.assertEqual(owner.tree.selection(), (identifier,))

    def test_accept_outside_auto_merge_still_advances(self):
        self.owner.tree.selection_set('s1')
        self.owner.tree.focus('s1')
        self.owner.select()
        self.owner.accept_button.invoke()
        self.assertEqual(self.owner.identifier, 's2')

    def test_last_selected_element_does_not_merge_with_rows_above_it(self):
        self.owner.tree.selection_set('t2')
        before = self.path.read_bytes()
        with patch('tkinter.messagebox.askokcancel', return_value=True):
            self.owner.auto_merge.start()
        self.assertFalse(self.owner.auto_merge.active)
        self.assertEqual(self.path.read_bytes(), before)

    def test_start_scope_skip_exhaustion_does_not_change_json(self):
        self.owner.search.set('sample-000002')
        self.owner.refresh_list(force=True)
        before = self.path.read_bytes()
        self.start()
        self.assertEqual(self.owner.tree.selection(), ('t1', 't2'))
        self.assertEqual(set(self.owner.tree.get_children()), {'t1', 't2'})
        self.owner.auto_merge.skip()
        self.assertFalse(self.owner.auto_merge.active)
        self.assertEqual(self.path.read_bytes(), before)

    def test_select_overlay_redraws_and_never_changes_source_image(self):
        self.start()
        auto = self.owner.auto_merge
        image = Image.new('RGB', (500, 200), 'white')
        result = auto.annotate(image)
        self.assertEqual(result.getpixel((10, 20)), (160, 32, 240))
        self.assertEqual(result.getpixel((140, 85)), (160, 32, 240))
        self.assertEqual(image.getpixel((10, 20)), (255, 255, 255))
        self.owner.tree.selection_set('s1')
        self.owner.tree.focus('s1')
        self.owner.select()
        self.assertEqual(auto.annotate(image).tobytes(), image.tobytes())
        self.assertEqual(str(self.owner.auto_merge_edit_button.cget('state')), 'disabled')
        self.owner.tree.selection_set(['s1', 't1'])
        auto.selection_changed()
        self.assertIsNone(auto.plan.frame)
        auto.merge()
        self.assertEqual(len(self.owner.session.document['tracks']), 4)

    def test_return_to_candidates_after_selecting_other_elements(self):
        self.start()
        owner, auto = self.owner, self.owner.auto_merge
        self.assertEqual(owner.auto_merge_return_button.winfo_manager(), '')
        owner.tree.selection_set('t2')
        owner.tree.focus('t2')
        owner.select()
        self.assertEqual(owner.auto_merge_return_button.winfo_manager(), 'grid')
        self.assertGreater(int(owner.auto_merge_return_button.grid_info()['row']),
                           int(owner.auto_merge_continue_button.grid_info()['row']))
        with patch.object(owner.tree, 'see', wraps=owner.tree.see) as see:
            owner.auto_merge_return_button.invoke()
        self.assertEqual(owner.tree.selection(), ('s1', 's2'))
        self.assertEqual(owner.tree.focus(), 's1')
        self.assertEqual(owner.identifier, 's1')
        self.assertEqual(see.call_args.args, ('s1',))
        self.assertEqual(auto.plan.frame, 'sample-000001.jpg')
        self.assertEqual(owner.auto_merge_return_button.winfo_manager(), '')
        self.assertEqual(auto.plan.cursor, 0)

    def test_return_button_after_empty_selection_and_next_group(self):
        self.start()
        owner, auto = self.owner, self.owner.auto_merge
        owner.tree.selection_set('s2')
        owner.tree.focus('s2')
        owner.select()
        self.assertEqual(owner.auto_merge_return_button.winfo_manager(), '')
        owner.tree.selection_remove(*owner.tree.selection())
        owner.select()
        self.assertEqual(owner.auto_merge_return_button.winfo_manager(), 'grid')
        owner.auto_merge_return_button.invoke()
        self.assertEqual(owner.tree.selection(), ('s1', 's2'))
        auto.skip()
        owner.tree.selection_set('s1')
        owner.tree.focus('s1')
        owner.select()
        owner.auto_merge_return_button.invoke()
        self.assertEqual(owner.tree.selection(), ('t1', 't2'))
        self.assertEqual(owner.identifier, 't1')
        auto.finish()
        self.assertEqual(owner.auto_merge_return_button.winfo_manager(), '')

    def test_merge_edit_discard_continue_and_no_repeat(self):
        self.start()
        auto = self.owner.auto_merge
        auto.merge(edit=True)
        self.assertTrue(auto.editing)
        identifier = auto.plan.edit_id
        self.root.update()  # Selection events must settle without retriggering themselves.
        self.assertEqual(self.owner.continue_merge_button.winfo_manager(), 'grid')
        self.assertEqual(self.owner.auto_merge_edit_button.winfo_manager(), '')
        self.assertEqual(self.owner.auto_merge_continue_button.winfo_manager(), '')
        self.assertEqual(self.owner.auto_merge_skip_button.winfo_manager(), '')
        self.owner.editor.insert('end', ' discarded')
        self.owner.show_current()
        self.assertEqual(self.owner.editor.get('1.0', 'end-1c'), 'Alpha Beta')
        self.owner.editor.insert('end', ' edited')
        auto.continue_edit()
        self.assertFalse(auto.editing)
        self.assertEqual(self.owner.session.track(identifier)['text'], 'Alpha Beta edited')
        self.assertEqual(self.owner.tree.selection(), ('t1', 't2'))
        auto.merge()
        self.assertFalse(auto.active)
        self.assertEqual(len(self.owner.session.document['tracks']), 6)

    def test_edit_settings_keep_editor_draft_and_automatic_translation_is_dual_language_only(self):
        from video_audio_translator.visual_review_settings_ui import ThresholdDialog
        self.owner.session.document.update(stage='translated', target_language='en')
        self.start()
        auto = self.owner.auto_merge
        with patch('tkinter.messagebox.askyesno') as prompt, patch.object(
                self.owner.session, 'request_translation') as translate:
            auto.merge(edit=True)
            identifier = auto.plan.edit_id
            translate.assert_called_once_with(identifier, 'Alpha Beta', 'de')
            prompt.assert_not_called()
        self.owner.editor.insert('end', ' draft')
        dialog = ThresholdDialog(self.owner)
        dialog.merge_overlap_values['vertical'].set('-10')
        dialog.merge_overlap_units['vertical'].set('px')
        dialog.apply()
        self.root.update()
        self.assertEqual(auto.plan.edit_id, identifier)
        self.assertEqual(self.owner.editor.get('1.0', 'end-1c'), 'Alpha Beta draft')
        self.assertEqual(self.owner.tree.selection(), (identifier,))

    def test_disabled_auto_translation_skips_request_without_prompt(self):
        self.owner.session.document.update(stage='translated', target_language='en')
        self.owner.session.document['processing'].setdefault('visual_review', {})['auto_translate_after_merge'] = False
        self.start()
        with patch('tkinter.messagebox.askyesno') as prompt, patch.object(self.owner.session, 'request_translation') as translate:
            self.owner.auto_merge.merge(edit=True)
            self.assertTrue(self.owner.auto_merge.editing)
            prompt.assert_not_called()
            translate.assert_not_called()

    def test_cancel_confirmation_and_mode_only_context_menu(self):
        self.start()
        auto = self.owner.auto_merge
        event = SimpleNamespace(y=0, x_root=0, y_root=0)
        with patch.object(self.owner.tree, 'identify_row', return_value='s1'), patch('tkinter.Menu.tk_popup'):
            self.owner.context_menu(event)
        labels = [auto.menu.entrycget(index, 'label') for index in range(auto.menu.index('end') + 1)]
        self.assertEqual(labels, ['Merge & edit', 'Merge & continue', "Don't merge", 'Cancel merge'])
        with patch('tkinter.messagebox.askyesno', return_value=False):
            auto.cancel()
        self.assertTrue(auto.active)
        with patch('tkinter.messagebox.askyesno', return_value=True):
            auto.cancel()
        self.assertFalse(auto.active)
        self.completion_notice.assert_not_called()
        self.assertEqual(self.owner.auto_merge_edit_button.winfo_manager(), '')
        self.assertEqual(str(self.owner.filter_box.cget('state')), 'readonly')

    def test_setting_changes_continue_from_current_group_downwards(self):
        from video_audio_translator.visual_review_settings_ui import ThresholdDialog
        self.start()
        auto = self.owner.auto_merge
        auto.skip()
        self.assertEqual(self.owner.tree.selection(), ('t1', 't2'))
        dialog = ThresholdDialog(self.owner)
        dialog.merge_overlap_values['vertical'].set('-10')
        dialog.merge_overlap_units['vertical'].set('px')
        dialog.apply()
        self.assertTrue(auto.active)
        self.assertEqual(self.owner.tree.selection(), ('t1', 't2'))
        self.assertEqual(auto.plan.cursor, 2)
        self.assertFalse(auto.plan.processed.isdisjoint({'s1', 's2'}))
        auto.merge()
        self.assertFalse(auto.active)
        self.assertFalse(self.owner.session.track('s1').get('merge_hidden'))


if __name__ == '__main__':
    unittest.main()
