"""Family transactions detach changes while retaining unrelated immutable tracks."""

import copy
import unittest

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewSession
from video_audio_translator.visual_review import frame_index
from video_audio_translator.visual_timeline import prepare_hard_copy
from video_audio_translator.visual_transfer import frames_for_transfer, frame_regions, transfer_plan


class UnrelatedHistory(list):
    def __deepcopy__(self, memo):
        raise AssertionError('Unrelated track history must not be copied')


class FamilyTransactionTests(unittest.TestCase):
    def setUp(self):
        self.document = family_document()
        self.frames = {frame['name']: frame for frame in frames_for_transfer(self.document)}
        self.sources = frame_regions(self.document, self.frames[name(1)])

    def test_hard_copy_keeps_unrelated_objects_and_detaches_changes_and_undo(self):
        unrelated = self.document['tracks'][5]
        unrelated['review_history'] = UnrelatedHistory([{'action': 'unrelated review'}])
        source = self.document['tracks'][0]
        original_source = copy.deepcopy(source)
        destination = self.document['tracks'][1]
        working, previous = prepare_hard_copy(self.document, self.sources, [self.frames[name(2)]],
                                              complete_review=True)
        by_id = {track['id']: track for track in working['tracks']}
        self.assertIs(by_id[unrelated['id']], unrelated)
        self.assertIsNot(by_id[source['id']], source)
        self.assertIsNot(by_id[destination['id']], destination)
        self.assertTrue(by_id[destination['id']]['copy_backup'])
        self.assertNotIn('copy_backup', destination)
        self.assertNotIn('display_spans', source)
        saved = copy.deepcopy(previous)
        by_id[source['id']]['review_history'].append({'action': 'newer edit'})
        self.assertEqual(previous, saved)
        self.assertEqual(self.document['tracks'][0], original_source)

    def test_repeated_identical_hard_copy_does_not_detach_unchanged_tracks(self):
        working, _ = prepare_hard_copy(self.document, self.sources, [self.frames[name(2)]], complete_review=True)
        sources = frame_regions(working, self.frames[name(1)])
        again, previous = prepare_hard_copy(working, sources, [self.frames[name(2)]], complete_review=True)
        self.assertEqual(previous, {})
        for before, after in zip(working['tracks'], again['tracks']):
            self.assertIs(before, after)

    def test_read_only_matching_views_preserve_raw_sample_and_do_not_copy_history(self):
        track = self.document['tracks'][0]
        track['review_history'] = UnrelatedHistory([{'action': 'old review'}])
        views = frame_regions(self.document, self.frames[name(1)], detached=False)
        self.assertIs(views[0]['review_history'], track['review_history'])
        self.assertEqual(views[0]['match_raw_text'], track['observations'][0]['raw_text'])
        self.assertNotIn('match_raw_text', track)
        before_box = list(track['bbox'])
        plan = transfer_plan(views, views, 'matched_keep',
                             {'exact_text': False, 'position': True, 'operator': 'And', 'position_percent': 0},
                             [self.document['source']['width'], self.document['source']['height']])
        self.assertEqual(plan['pairs'], [(0, 0)])
        self.assertEqual(track['bbox'], before_box)

    def test_default_regions_remain_detached_for_queued_transfers(self):
        regions = frame_regions(self.document, self.frames[name(1)])
        regions[0]['bbox'][0] += 1
        self.assertNotEqual(regions[0]['bbox'], self.document['tracks'][0]['bbox'])

    def test_named_frame_preparation_matches_full_inventory_and_keeps_order(self):
        selected = {name(1), name(3), name(5)}
        expected = [frame for frame in frames_for_transfer(self.document) if frame['name'] in selected]
        self.assertEqual(frames_for_transfer(self.document, names=iter(selected)), expected)
        self.assertEqual(frames_for_transfer(self.document, names=[]), [])

    def test_cached_frame_inventory_is_not_mutated_when_preparing_geometry(self):
        inventory = frame_index(self.document)
        original = copy.deepcopy(inventory)
        expected = [frame for frame in frames_for_transfer(self.document) if frame['name'] == name(1)]
        self.assertEqual(frames_for_transfer(self.document, names={name(1)}, inventory=inventory), expected)
        self.assertEqual(inventory, original)

    def test_parent_propagation_keeps_original_snapshot_and_child_style(self):
        original = copy.deepcopy(self.document)
        session = ReviewSession.__new__(ReviewSession)
        session.document = self.document
        previous = session.propagate_parent_edits({'text-1'})
        self.assertTrue(previous)
        self.assertEqual(self.document, original)
        child = next(track for track in session.document['tracks'] if track['id'] == 'text-2')
        self.assertEqual(child['style'], original['tracks'][1]['style'])
        original_track = self.document['tracks'][5]
        self.assertIs(session.document['tracks'][5], original_track)
        self.assertEqual(original_track, original['tracks'][5])
