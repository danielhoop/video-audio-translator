"""Containment after merging/harmonization preserves surrounding visibility."""

import copy
import unittest
from unittest.mock import patch
from test_visual_transfer import fixture
from video_audio_translator.visual_containment import hide_regions_inside_merges
from video_audio_translator.visual_timeline import display_spans


class MergeContainmentTests(unittest.TestCase):
    def document(self):
        doc = fixture()
        small = doc['tracks'][0]
        small.update(start=0, end=3, bbox=[10, 10, 30, 30], hidden_spans=[{'start': 0, 'end': .25}])
        merged = copy.deepcopy(small)
        merged.update(id='me-000001', merged_from=['other-child'], start=1, end=2,
                      bbox=[0, 0, 100, 100])
        merged.pop('hidden_spans', None)
        doc['tracks'] = [small, merged]
        return doc

    def test_harmonized_duplicate_hidden_only_during_merge(self):
        doc = self.document()
        result = hide_regions_inside_merges(doc)
        self.assertEqual(display_spans(result['tracks'][0]), [(.25, 1), (2, 3)])
        self.assertTrue(result['tracks'][0]['enabled'])
        self.assertEqual(display_spans(doc['tracks'][0]), [(.25, 3)])
        self.assertEqual(hide_regions_inside_merges(result), result)

    def test_excluded_merge_and_partial_containment_do_not_hide(self):
        doc = self.document()
        doc['tracks'][1]['enabled'] = False
        self.assertEqual(hide_regions_inside_merges(doc), doc)
        doc['tracks'][1]['enabled'] = True
        doc['tracks'][0]['bbox'] = [90, 10, 120, 30]
        self.assertEqual(hide_regions_inside_merges(doc), doc)

    def test_explicit_show_and_merge_hidden_intervals_are_respected(self):
        doc = self.document()
        doc['tracks'][0]['review_history'] = [{'action': 'show-in-frame', 'start': 1.25, 'end': 1.5}]
        doc['tracks'][1]['hidden_spans'] = [{'start': 1.75, 'end': 2}]
        result = hide_regions_inside_merges(doc)
        self.assertEqual(display_spans(result['tracks'][0]), [(.25, 1), (1.25, 1.5), (1.75, 3)])

    def test_final_containment_only_compares_pairs_visible_together(self):
        from video_audio_translator.visual_merge import contains_box

        doc = self.document()
        inner, merged = doc['tracks']
        inner.pop('hidden_spans')
        doc['tracks'] = [dict(track, id=f'{track["id"]}-{t}', start=t, end=t+1)
                         for t in range(20) for track in (inner, merged)]
        doc['source']['duration'] = 20
        with patch('video_audio_translator.visual_merge.contains_box', wraps=contains_box) as compare:
            result = hide_regions_inside_merges(doc)
        self.assertEqual(compare.call_count, 20)
        self.assertTrue(all(not display_spans(track) for track in result['tracks'][::2]))
