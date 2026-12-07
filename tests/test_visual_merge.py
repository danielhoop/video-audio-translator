"""Reversible merging, hidden history, candidate axes and translation consent."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_visual_transfer import fixture
from video_audio_translator.visual_merge import merge_regions, split_region, merge_candidate_ids, axis_overlap_matches
from video_audio_translator.visual_review import ReviewSession, ReviewWindow, frame_index
from video_audio_translator.visual_render import track_render_reason
from video_audio_translator.visual_timeline import active_at
from video_audio_translator.visual_transfer import frames_for_transfer


class MergeTests(unittest.TestCase):
    def test_split_translates_missing_text_and_preserves_existing_user_translation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "visual.json"
            data = fixture()
            data.update(stage="translated", target_language="en")
            data["tracks"][0]["translated_text"] = "User's own translation"
            merged, _, identifier = merge_regions(data, ["s1", "s2"])
            path.write_text(json.dumps(merged), encoding="utf-8")
            session = ReviewSession(path)
            session.enable_background_saves()
            with patch("video_audio_translator.visual_retranslation.translate_again", return_value=("Beta translated", {})) as translate:
                session.split_element(identifier)
                session.save_queue.executor.shutdown(wait=True)
            self.assertIsNone(session.save_queue.error)
            translate.assert_called_once()
            self.assertEqual(translate.call_args.args[1], "Beta")
            restored = ReviewSession(path)
            self.assertEqual(restored.track("s1")["translated_text"], "User's own translation")
            self.assertEqual(restored.track("s2")["translated_text"], "Beta translated")

    def test_split_copies_already_target_language_without_inference(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "visual.json"
            data = fixture()
            data.update(stage="translated", target_language="en", secondary_source_language="en")
            data["tracks"][0]["translated_text"] = "Existing translation"
            data["tracks"][1].update(text="Sun", language="en")
            merged, _, identifier = merge_regions(data, ["s1", "s2"])
            path.write_text(json.dumps(merged), encoding="utf-8")
            session = ReviewSession(path)
            session.split_element(identifier)
            self.assertEqual(session.track("s2")["translated_text"], "Sun")
            self.assertNotIn("_translation_request", session.track("s2"))

    def test_late_manual_ocr_cannot_resurrect_a_merged_constituent(self):
        from video_audio_translator.visual_timeline import display_spans
        data = fixture()
        data["tracks"][0].update(text="", raw_text="", manual_created=True, _manual_ocr_request="pending-ocr")
        completed = copy.deepcopy(data)
        completed["tracks"][0].update(text="Alpha", raw_text="Alpha", last_manual_ocr_request="pending-ocr")
        completed["tracks"][0].pop("_manual_ocr_request")
        working, _, identifier = merge_regions(data, ["s1", "s2"], word_checker=lambda *args: False)
        session = ReviewSession.__new__(ReviewSession)
        session.document = working
        merged_before = copy.deepcopy(session.track(identifier))
        self.assertNotIn("_manual_ocr_request", merged_before)
        session.merge_dictionary_results(completed)
        constituent = session.track("s1")
        self.assertEqual(constituent["text"], "Alpha")
        self.assertTrue(constituent["merge_hidden"])
        self.assertEqual(constituent["merged_into"], identifier)
        self.assertFalse(display_spans(constituent))
        self.assertEqual(session.track(identifier), merged_before)
        self.assertNotIn("s1", [item for frame in frame_index(session.document) for item in frame["track_ids"]])

    def test_merging_pending_or_mixed_review_states_produces_valid_status(self):
        from video_audio_translator.video_translation import validate_visual
        cases = ((False, False, True, True, None), (True, False, True, True, None),
                 (True, True, True, True, 'accepted'), (True, True, False, False, 'rejected'))
        for first_reviewed, second_reviewed, first_enabled, second_enabled, expected in cases:
            with self.subTest(reviewed=(first_reviewed, second_reviewed), enabled=(first_enabled, second_enabled)):
                data = fixture()
                for track, reviewed, enabled in zip(data['tracks'][:2],
                        (first_reviewed, second_reviewed), (first_enabled, second_enabled)):
                    track.update(reviewed=reviewed, enabled=enabled)
                    track.pop('review_status', None)
                    if reviewed:
                        track['review_status'] = 'accepted' if enabled else 'rejected'
                before = copy.deepcopy(data)
                merged, _, identifier = merge_regions(data, ['s1', 's2'])
                track = next(track for track in merged['tracks'] if track['id'] == identifier)
                self.assertEqual(track.get('review_status'), expected)
                if expected is None:
                    self.assertNotIn('review_status', track)
                    self.assertFalse(track['reviewed'])
                validate_visual(merged)
                self.assertEqual(data, before)

    def test_pending_merge_can_save_split_reactivate_and_undo(self):
        from video_audio_translator.video_translation import validate_visual
        data = fixture()
        for track in data['tracks'][:2]:
            track.update(enabled=True, reviewed=False)
            track.pop('review_status', None)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'visual.json'
            path.write_text(json.dumps(data), encoding='utf-8')
            session = ReviewSession(path)
            identifier = session.merge_selected(['s1', 's2'])
            validate_visual(ReviewSession(path).document)
            session.split_element(identifier)
            validate_visual(ReviewSession(path).document)
            self.assertEqual(session.merge_selected(['s1', 's2']), identifier)
            validate_visual(ReviewSession(path).document)
            session.undo()
            restored = ReviewSession(path)
            self.assertTrue(restored.track(identifier)['merge_hidden'])
            self.assertNotIn('review_status', restored.track(identifier))
            self.assertFalse(restored.track('s1')['merge_hidden'])

    def test_manual_merge_reading_order_is_independent_of_selection_order(self):
        layouts = {
            'vertical': [[100, 10, 300, 30], [10, 35, 210, 55], [40, 60, 240, 80]],
            'horizontal': [[10, 100, 30, 300], [35, 10, 55, 210], [60, 40, 80, 240]],
        }
        for axis, boxes in layouts.items():
            for identifiers in (['t1', 's2', 's1'], ['s2', 's1', 't1']):
                with self.subTest(axis=axis, selection=identifiers):
                    data = fixture()
                    data['source']['height'] = 400
                    for track, box, source, target in zip(data['tracks'], boxes,
                                                          ['First', 'Second', 'Third'], ['One', 'Two', 'Three']):
                        x0, y0, x1, y1 = box
                        track.update(bbox=box, polygon=[[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
                                     text=source, translated_text=target)
                    data.update(stage='translated', target_language='en')
                    merged, _, identifier = merge_regions(data, identifiers)
                    track = next(track for track in merged['tracks'] if track['id'] == identifier)
                    self.assertEqual(track['text'], 'First Second Third')
                    self.assertEqual(track['translated_text'], 'One Two Three')
                    self.assertEqual(track['merged_from'], ['s1', 's2', 't1'])

    def test_spatial_order_applies_before_hyphen_dictionary_check(self):
        data = fixture()
        data['tracks'][0]['text'] = 'exam-'
        data['tracks'][1]['text'] = 'ple'
        checker = Mock(return_value=True)
        merged, _, _ = merge_regions(data, ['s2', 's1'], word_checker=checker)
        self.assertEqual(merged['tracks'][-1]['text'], 'example')
        checker.assert_called_once_with('de', 'example')

    def test_row_overlap_boundary_and_member_chaining(self):
        from video_audio_translator.visual_merge import merge_reading_order
        left = {'id': 'left', 'bbox': [0, 150, 10, 250]}
        right = {'id': 'right', 'bbox': [20, 100, 30, 200]}
        self.assertEqual([t['id'] for t in merge_reading_order([right, left])], ['left', 'right'])
        left['bbox'] = [0, 151, 10, 251]
        self.assertEqual([t['id'] for t in merge_reading_order([left, right])], ['right', 'left'])
        # A row can connect through successive members without a common overlap.
        tracks = [{'id': 'a', 'bbox': [20, 100, 30, 200]},
                  {'id': 'b', 'bbox': [10, 150, 20, 250]},
                  {'id': 'c', 'bbox': [0, 200, 10, 300]}]
        self.assertEqual([t['id'] for t in merge_reading_order(tracks)], ['c', 'b', 'a'])

    def test_row_top_tolerance_preserves_five_percent_boundary(self):
        from video_audio_translator.visual_merge import merge_reading_order
        tracks = [{'id': 'right', 'bbox': [20, 100, 30, 102]},
                  {'id': 'left', 'bbox': [0, 105, 10, 107]}]
        self.assertEqual([t['id'] for t in merge_reading_order(tracks)], ['left', 'right'])
        tracks[1]['bbox'] = [0, 105.1, 10, 107.1]
        self.assertEqual([t['id'] for t in merge_reading_order(tracks)], ['right', 'left'])

    def test_equal_overlap_uses_top_to_bottom_then_left_to_right(self):
        from video_audio_translator.visual_merge import merge_reading_order
        tracks = [{'id': 'right', 'bbox': [20, 20, 60, 60]},
                  {'id': 'top', 'bbox': [10, 10, 50, 50]}]
        self.assertEqual([track['id'] for track in merge_reading_order(tracks)], ['top', 'right'])

    def test_numbered_ids_start_at_one_and_include_hidden_merges_in_maximum(self):
        merged, _, first = merge_regions(fixture(), ['s1', 's2'])
        self.assertEqual(first, 'me-000001')
        split, _, _ = split_region(merged, first)
        merged, _, second = merge_regions(split, ['t1', 't2'])
        self.assertEqual(second, 'me-000002')
        reactivated, _, reused = merge_regions(merged, ['s2', 's1'])
        self.assertEqual(reused, first)
        self.assertEqual(len(reactivated['tracks']), 6)
        data = fixture()
        hidden = copy.deepcopy(data['tracks'][0])
        hidden.update(id='me-000042', merged_from=['s1', 's2'], merge_hidden=True)
        data['tracks'].append(hidden)
        _, _, third = merge_regions(data, ['t1', 't2'])
        self.assertEqual(third, 'me-000043')

    def test_overlap_units_minimums_and_negative_maximum_gaps(self):
        data = fixture()
        review = data['processing'].setdefault('visual_review', {})
        def matches(axis, value, unit):
            return axis_overlap_matches(data['tracks'][0]['bbox'], data['tracks'][1]['bbox'], axis,
                                        {'value': value, 'unit': unit})
        # One pixel of vertical overlap, on a 30-pixel smaller height.
        data['tracks'][1]['bbox'] = [150, 49, 230, 79]
        self.assertTrue(matches('vertical', 1, '%'))
        self.assertFalse(matches('vertical', 4, '%'))
        self.assertTrue(matches('vertical', 1, 'px'))
        self.assertFalse(matches('vertical', 2, 'px'))
        data['tracks'][1]['bbox'] = [150, 55, 230, 85]
        self.assertTrue(matches('vertical', -5, 'px'))
        self.assertFalse(matches('vertical', -4, 'px'))
        self.assertTrue(matches('vertical', -20, '%'))
        self.assertFalse(matches('vertical', -10, '%'))
        # Horizontal percentage distance uses width, rather than frame dimensions.
        data['tracks'][1]['bbox'] = [98, 20, 178, 50]
        self.assertTrue(matches('horizontal', -10, '%'))
        self.assertFalse(matches('horizontal', -9, '%'))
        data['tracks'][1]['bbox'] = [90, 20, 170, 50]
        self.assertFalse(matches('horizontal', 0, 'px'))
        self.assertTrue(matches('horizontal', -1, 'px'))

    def test_overlap_default_validation_and_saved_json_configuration(self):
        from video_audio_translator.visual_review_settings import merge_overlap, validate_merge_overlap
        defaults = {'horizontal': {'value': -1.2, 'unit': '%'}, 'vertical': {'value': -1.2, 'unit': '%'}}
        self.assertEqual(merge_overlap(fixture()), defaults)
        legacy = fixture()
        legacy['processing']['visual_review'] = {'merge_overlap': {'value': 1, 'unit': '%'}}
        self.assertEqual(merge_overlap(legacy), defaults)
        for invalid in ({'value': float('nan'), 'unit': '%'}, {'value': float('inf'), 'unit': 'px'}, {'value': True, 'unit': 'px'},
                        {'value': 1, 'unit': 'cm'}, {'value': '1', 'unit': '%'}):
            with self.assertRaisesRegex(ValueError, 'finite number'):
                validate_merge_overlap({'horizontal': invalid, 'vertical': defaults['vertical']})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'visual.json'
            path.write_text(json.dumps(fixture()), encoding='utf-8')
            session = ReviewSession(path)
            settings = {'horizontal': {'value': 20, 'unit': '%'}, 'vertical': {'value': -8, 'unit': 'px'}}
            session.save_review_thresholds({}, merge_overlap=settings)
            self.assertEqual(merge_overlap(ReviewSession(path).document), settings)
            before = copy.deepcopy(session.document)
            with self.assertRaises(ValueError):
                session.save_review_thresholds({}, merge_overlap={'horizontal': {'value': float('inf'), 'unit': '%'},
                                                                 'vertical': defaults['vertical']})
            self.assertEqual(session.document, before)

    def test_decimal_thresholds_round_only_pixels_in_detached_detection_settings(self):
        from video_audio_translator.visual_review_settings import merge_detection_overlap, merge_overlap
        data = fixture()
        settings = {'horizontal': {'value': 20.4, 'unit': 'px'}, 'vertical': {'value': -5.4, 'unit': 'px'}}
        data['processing']['visual_review'] = {'merge_overlap': settings}
        data['tracks'][1]['bbox'] = [70, 55.2, 150, 85.2]
        self.assertEqual(merge_detection_overlap(data)['horizontal']['value'], 20)
        self.assertIs(type(merge_detection_overlap(data)['horizontal']['value']), int)
        self.assertEqual(merge_overlap(data), settings)
        self.assertFalse(merge_candidate_ids(data, 'horizontal'))  # -5.4px rounds to -5px, gap is 5.2px.
        settings['vertical']['value'] = -5.6
        self.assertEqual(merge_candidate_ids(data, 'horizontal'), {'s1', 's2'})
        settings['horizontal'] = {'value': 25.5, 'unit': '%'}
        self.assertEqual(merge_detection_overlap(data)['horizontal'], {'value': 128, 'unit': 'px'})
        self.assertFalse(merge_candidate_ids(data, 'horizontal'))  # 25.5% of the 500px frame width.

    def test_default_frame_relative_gap_connects_both_documentary_layouts(self):
        from video_audio_translator.visual_review_settings import merge_detection_overlap
        from video_audio_translator.visual_merge import rectangle_overlap_matches
        settings = merge_detection_overlap({'source': {'width': 1920, 'height': 1080}})
        self.assertEqual(settings, {'horizontal': {'value': -23, 'unit': 'px'},
                                    'vertical': {'value': -13, 'unit': 'px'}})
        male = [308, 38, 663, 107]
        for lower in ([392, 116, 839, 182], [389, 111, 1163, 187], [394, 118, 819, 181]):
            self.assertTrue(rectangle_overlap_matches(male, lower, settings))
        self.assertFalse(rectangle_overlap_matches(male, [392, 121, 839, 182], settings))

    def test_union_text_history_frame_lengths_and_raw_evidence(self):
        original = fixture()
        original['tracks'][0].update(text='  First  line\n', translated_text=' First  target ')
        original['tracks'][1].update(text=' second   line ', translated_text=' second target ', enabled=True)
        before = copy.deepcopy(original)
        raw = [frame['raw_text'] for frame in frames_for_transfer(original)]
        merged, _, identifier = merge_regions(original, ['s1', 's2'])
        track = next(t for t in merged['tracks'] if t['id'] == identifier)
        self.assertEqual(track['bbox'], [10, 20, 230, 50])
        self.assertEqual(track['polygon'], [[10, 20], [230, 20], [230, 50], [10, 50]])
        self.assertEqual(track['text'], 'First line second line')
        self.assertEqual(track['translated_text'], 'First target second target')
        self.assertEqual(track['merged_from'], ['s1', 's2'])
        self.assertEqual(len(merged['tracks']), 5)
        for old in merged['tracks'][:2]:
            self.assertTrue(old['merge_hidden'])
            self.assertTrue(old['enabled'])
            self.assertIsNotNone(track_render_reason(old))
            self.assertFalse(active_at(old, 0))
        self.assertEqual(frame_index(merged)[0]['track_ids'], [identifier])
        self.assertEqual([frame['raw_text'] for frame in frames_for_transfer(merged)], raw)
        lengths = merged['frame_text_lengths']['frames']['sample-000001.jpg']
        self.assertEqual(lengths['source_text_length'], len(track['text']))
        self.assertEqual(original, before)

    def test_split_remerge_preserves_edits_and_reuses_id_regardless_of_selection_order(self):
        merged, _, identifier = merge_regions(fixture(), ['s1', 's2'])
        next(t for t in merged['tracks'] if t['id'] == identifier)['text'] = 'Edited merge'
        split, _, originals = split_region(merged, identifier)
        self.assertEqual(originals, ['s1', 's2'])
        self.assertTrue(split['tracks'][-1]['merge_hidden'])
        self.assertEqual(frame_index(split)[0]['track_ids'], ['s1', 's2'])
        self.assertFalse(split['tracks'][1]['enabled'])
        remerged, _, reused = merge_regions(split, ['s2', 's1'])
        self.assertEqual(reused, identifier)
        self.assertEqual(len(remerged['tracks']), 5)
        self.assertEqual(remerged['tracks'][-1]['text'], 'Edited merge')
        self.assertFalse(remerged['tracks'][-1]['merge_hidden'])

    def test_merging_a_merge_restores_originals_and_keeps_timeline_gaps(self):
        data = fixture()
        data['source']['duration'] = 5
        data['tracks'][2].update(start=3, end=4)
        merged, _, first = merge_regions(data, ['s1', 's2'])
        next(t for t in merged['tracks'] if t['id'] == first)['text'] = 'Do not reuse this merged text'
        snapshot = copy.deepcopy(merged)
        nested, previous, second = merge_regions(merged, [first, 't1'])
        track = nested['tracks'][-1]
        self.assertEqual(set(track['merged_from']), {'s1', 's2', 't1'})
        self.assertNotIn('Do not reuse', track['text'])
        self.assertEqual(merged, snapshot)
        for original in merged['tracks']:
            self.assertEqual(previous.get(original['id'], original), original)
        self.assertEqual(track['display_spans'], [{'start': 0, 'end': 1}, {'start': 3, 'end': 4}])
        self.assertFalse(active_at(track, 2))
        split, _, _ = split_region(nested, second)
        self.assertTrue(next(t for t in split['tracks'] if t['id'] == first)['merge_hidden'])
        self.assertFalse(split['tracks'][0]['merge_hidden'])
        self.assertFalse(split['tracks'][1]['merge_hidden'])

    def test_merging_two_merges_uses_all_originals(self):
        data, _, first = merge_regions(fixture(), ['s1', 's2'])
        data, _, second = merge_regions(data, ['t1', 't2'])
        snapshot = copy.deepcopy(data)
        result, previous, identifier = merge_regions(data, [first, second])
        track = next(t for t in result['tracks'] if t['id'] == identifier)
        self.assertEqual(set(track['merged_from']), {'s1', 's2', 't1', 't2'})
        for old in snapshot['tracks']:
            self.assertEqual(previous.get(old['id'], old), old)
        split, _, originals = split_region(result, identifier)
        self.assertEqual(set(originals), {'s1', 's2', 't1', 't2'})
        self.assertTrue(all(not t.get('merge_hidden') for t in split['tracks'] if t['id'] in originals))

    def test_candidates_require_both_axes_and_simultaneous_display(self):
        data = fixture()
        data['processing']['visual_review'] = {'merge_overlap': {
            'horizontal': {'value': 20, 'unit': 'px'}, 'vertical': {'value': -5, 'unit': 'px'}}}
        self.assertEqual(merge_candidate_ids(data, 'vertical'), set())
        self.assertEqual(merge_candidate_ids(data, 'horizontal'), set())
        data['tracks'][1].update(bbox=[10, 50, 90, 80], polygon=[[10, 50], [90, 50], [90, 80], [10, 80]])
        self.assertEqual(merge_candidate_ids(data, 'horizontal'), {'s1', 's2'})
        self.assertEqual(merge_candidate_ids(data, 'vertical'), {'s1', 's2'})
        data['tracks'][1]['bbox'] = [10, 56, 90, 86]
        self.assertFalse(merge_candidate_ids(data, 'vertical'))
        data['tracks'][1]['bbox'] = [10, 55, 90, 85]
        self.assertEqual(merge_candidate_ids(data, 'horizontal'), {'s1', 's2'})
        data['tracks'][1]['bbox'] = [71, 55, 151, 85]
        self.assertFalse(merge_candidate_ids(data, 'horizontal'))  # Only 19px horizontal overlap.
        data['tracks'][1]['bbox'] = [70, 55, 150, 85]
        data['tracks'][1]['polygon'] = [[70, 55], [150, 55], [150, 85], [70, 85]]
        self.assertEqual(merge_candidate_ids(data, 'horizontal'), {'s1', 's2'})
        merged, _, identifier = merge_regions(data, ['s1', 's2'])
        self.assertFalse(merge_candidate_ids(merged, 'horizontal'))
        self.assertNotIn('s1', merge_candidate_ids(merged, 'vertical'))

    def test_save_reload_undo_split_and_undo_merge_retain_records(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'visual.json'
            path.write_text(json.dumps(fixture()), encoding='utf-8')
            session = ReviewSession(path)
            identifier = session.merge_selected(['s1', 's2'])
            self.assertTrue(ReviewSession(path).track('s1')['merge_hidden'])
            session.split_element(identifier)
            self.assertTrue(ReviewSession(path).track(identifier)['merge_hidden'])
            session.undo()
            self.assertFalse(session.track(identifier)['merge_hidden'])
            session.undo()
            self.assertTrue(session.track(identifier)['merge_hidden'])
            self.assertNotIn('merge_hidden', session.track('s1'))
            self.assertEqual(len(session.document['tracks']), 5)
            self.assertEqual(session.merge_selected(['s2', 's1']), identifier)

    def test_queued_merge_translation_and_split_preserve_snapshots(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'visual.json'
            data = fixture()
            data.update(stage='translated', target_language='en')
            path.write_text(json.dumps(data), encoding='utf-8')
            session = ReviewSession(path)
            session.enable_background_saves()
            self.addCleanup(session.save_queue.shutdown)
            # Isolate translation snapshots from the preceding merge-OCR stage.
            # Keep the real ordered background save/translation worker running.
            with patch('video_audio_translator.visual_manual.queue_merge_ocr') as queue_ocr, \
                    patch('video_audio_translator.visual_retranslation.translate_again', return_value=('Fresh target', {})) as translate:
                identifier = session.merge_selected(['s1', 's2'])
                queue_ocr.assert_called_once()
                merge_snapshot = session.document
                merge_request = merge_snapshot['tracks'][-1]['_translation_request']
                session.request_translation(identifier, 'Alpha Beta', 'de')
                request_snapshot = session.document
                session.split_element(identifier)
                self.assertFalse(merge_snapshot['tracks'][-1]['merge_hidden'])
                self.assertEqual(merge_snapshot['tracks'][-1]['_translation_request'], merge_request)
                self.assertFalse(request_snapshot['tracks'][-1]['merge_hidden'])
                self.assertTrue(request_snapshot['tracks'][-1].get('_translation_request'))
                self.assertNotEqual(request_snapshot['tracks'][-1]['_translation_request'], merge_request)
                session.save_queue.executor.shutdown(wait=True)
                self.assertIsNone(session.save_queue.error)
                # Automatic merge translation, explicit retranslation, and both restored originals.
                self.assertEqual(translate.call_count, 4)
            reopened = ReviewSession(path)
            self.assertTrue(reopened.track(identifier)['merge_hidden'])
            self.assertFalse(reopened.track('s1')['merge_hidden'])
            self.assertFalse(reopened.track('s2')['merge_hidden'])

    def test_gui_menu_visibility_and_automatic_translation_only_for_dual_language_json(self):
        import tkinter as tk
        from tkinter import ttk
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'visual.json'
            path.write_text(json.dumps(fixture()), encoding='utf-8')
            owner = ReviewWindow.__new__(ReviewWindow)
            owner.root, owner.session = root, ReviewSession(path)
            owner._opening_check, owner.identifier, owner._context_track_id = False, 's1', 's1'
            owner.tree = ttk.Treeview(root)
            for track in fixture()['tracks']:
                owner.tree.insert('', 'end', iid=track['id'])
            owner.menu = tk.Menu(root, tearoff=False)
            owner.menu.add_command(label='Copy -> selected')
            owner.tree.selection_set('s1')
            owner.update_merge_menu()
            self.assertEqual(owner.menu.index('end'), 0)
            owner.tree.selection_set(['s1', 's2'])
            owner.update_merge_menu()
            self.assertEqual(owner.menu.entrycget(1, 'label'), 'Merge selected')
            owner.save_edits_before_navigation = Mock(return_value=True)
            owner.selected_frame_name = Mock(return_value=None)
            owner.ensure_save_worker, owner.refresh_list = Mock(), Mock()
            owner.status = tk.StringVar()
            owner.filter_var = tk.StringVar(value='All')
            with patch('tkinter.messagebox.askyesno') as prompt:
                owner.merge_selected()
                prompt.assert_not_called()
            self.assertEqual(owner.filter_var.get(), 'All')
            identifier = owner.session.document['tracks'][-1]['id']
            owner.tree.insert('', 'end', iid=identifier)
            owner.identifier = owner._context_track_id = identifier
            owner.tree.selection_set(identifier)
            owner.update_merge_menu()
            self.assertEqual(owner.menu.index('end'), 1)
            self.assertEqual(owner.menu.entrycget(1, 'label'), 'Split element')
            owner.session.split_element(identifier)
            owner.session.document.update(stage='translated', target_language='en')
            owner.session.document['processing'].setdefault('visual_review', {})['auto_translate_after_merge'] = False
            owner.tree.selection_set(['s1', 's2'])
            with patch('tkinter.messagebox.askyesno') as prompt, patch.object(owner.session, 'request_translation') as translate:
                owner.merge_selected()
                prompt.assert_not_called()
                translate.assert_not_called()
            owner.session.split_element(identifier)
            del owner.session.document['processing']['visual_review']['auto_translate_after_merge']
            with patch('tkinter.messagebox.askyesno') as prompt, patch.object(owner.session, 'request_translation') as translate:
                owner.merge_selected()
                prompt.assert_not_called()
                translate.assert_called_once_with(identifier, 'Alpha Beta', 'de')

    def test_gui_filters_hide_history_and_show_both_candidate_axes(self):
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'visual.json'
            path.write_text(json.dumps(fixture()), encoding='utf-8')
            owner = ReviewWindow(root, path)
            owner.filter_var.set('Merge candidates (vertical)')
            owner.refresh_list(force=True)
            self.assertFalse(owner.tree.get_children())
            owner.session.save_review_thresholds({}, merge_overlap={
                'horizontal': {'value': -60, 'unit': 'px'}, 'vertical': {'value': -5, 'unit': 'px'}})
            owner.filter_var.set('Merge candidates (horizontal)')
            owner.refresh_list(force=True)
            self.assertEqual(set(owner.tree.get_children()), {'s1', 's2', 't1', 't2'})
            identifier = owner.session.merge_selected(['s1', 's2'])
            owner.filter_var.set('Merged')
            owner.refresh_list(force=True)
            self.assertEqual(owner.tree.get_children(), (identifier,))
            owner.filter_var.set('All')
            owner.refresh_list(force=True)
            self.assertEqual(set(owner.tree.get_children()), {identifier, 't1', 't2'})
            owner.session.split_element(identifier)
            owner.refresh_list(force=True)
            self.assertEqual(set(owner.tree.get_children()), {'s1', 's2', 't1', 't2'})

    def test_configuration_dialog_applies_overlap_and_restores_saved_units(self):
        import tkinter as tk
        from video_audio_translator.visual_review_settings_ui import ThresholdDialog
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'visual.json'
            path.write_text(json.dumps(fixture()), encoding='utf-8')
            owner = ReviewWindow(root, path)
            owner.ensure_save_worker = Mock()
            owner.filter_var.set('Merge candidates (horizontal)')
            owner.refresh_list(force=True)
            self.assertFalse(owner.tree.get_children())
            dialog = ThresholdDialog(owner)
            self.assertEqual(dialog.merge_overlap_values['horizontal'].get(), '-1.2')
            self.assertEqual(dialog.merge_overlap_values['vertical'].get(), '-1.2')
            self.assertEqual(dialog.merge_overlap_units['horizontal'].get(), '%')
            self.assertEqual(dialog.merge_overlap_units['vertical'].get(), '%')
            dialog.merge_overlap_values['horizontal'].set('-60')
            dialog.merge_overlap_units['horizontal'].set('px')
            dialog.merge_overlap_values['vertical'].set('-5')
            dialog.merge_overlap_units['vertical'].set('px')
            dialog.apply()
            self.assertEqual(set(owner.tree.get_children()), {'s1', 's2', 't1', 't2'})
            reopened = ThresholdDialog(owner)
            self.assertEqual(reopened.merge_overlap_values['horizontal'].get(), '-60')
            self.assertEqual(reopened.merge_overlap_units['horizontal'].get(), 'px')
            self.assertEqual(reopened.merge_overlap_values['vertical'].get(), '-5')
            reopened.merge_overlap_values['horizontal'].set('-60.4')
            reopened.merge_overlap_values['vertical'].set('12,5')
            reopened.merge_overlap_units['vertical'].set('%')
            reopened.apply()
            saved = json.loads(path.read_text(encoding='utf-8'))['processing']['visual_review']['merge_overlap']
            self.assertEqual(saved, {'horizontal': {'value': -60.4, 'unit': 'px'},
                                     'vertical': {'value': 12.5, 'unit': '%'}})


if __name__ == '__main__':
    unittest.main()
