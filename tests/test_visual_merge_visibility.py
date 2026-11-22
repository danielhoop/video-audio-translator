"""Explicit review merges remain visible on the frame where they were requested."""

import unittest
from test_visual_transfer import fixture
from video_audio_translator.visual_merge import merge_regions
from video_audio_translator.visual_timeline import display_spans, active_at


class MergeVisibilityTests(unittest.TestCase):
    def test_selected_frame_is_restored_without_unhiding_children(self):
        doc = fixture()
        for t in doc['tracks'][:2]:
            t.update(start=0, end=3, enabled=True,
                     hidden_spans=[{'start': 1, 'end': 2}])
        result, previous, identifier = merge_regions(doc, ['s1', 's2'], reveal_span=(1, 1.5))
        merged = next(t for t in result['tracks'] if t['id'] == identifier)
        self.assertEqual(display_spans(merged), [(0, 1.5), (2, 3)])
        self.assertTrue(active_at(merged, 1))
        for t in result['tracks']:
            if t['id'] in ('s1', 's2'):
                self.assertTrue(t['merge_hidden'])
                self.assertEqual(t['hidden_spans'], [{'start': 1, 'end': 2}])
        self.assertTrue(previous[identifier]['merge_hidden'])

    def test_new_merge_does_not_inherit_one_childs_hiding(self):
        doc = fixture()
        doc['tracks'][0]['hidden_spans'] = [{'start': 0, 'end': .5}]
        result, _, identifier = merge_regions(doc, ['s1', 's2'])
        merged = next(t for t in result['tracks'] if t['id'] == identifier)
        self.assertTrue(active_at(merged, .25))
        self.assertNotIn('hidden_spans', merged)
