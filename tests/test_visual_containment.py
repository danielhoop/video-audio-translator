import copy
import unittest
from test_visual_transfer import fixture
from video_audio_translator.visual_containment import exclude_contained_regions


class ContainmentTests(unittest.TestCase):
    def test_contained_track_is_excluded_only_during_overlap(self):
        document = fixture()
        big, small = document['tracks'][:2]
        big.update(bbox=[0, 0, 100, 100], start=0, end=1)
        small.update(bbox=[10, 10, 30, 30], start=0, end=2)
        for track in (big, small):
            track.pop('display_spans', None)
            track['observations'] = []
            track['enabled'] = True
            track['reviewed'] = False
        document['tracks'] = [big, small]
        # Both sides of the overlap boundary have a recorded sample. A tail
        # without a sample is intentionally discarded during timing partitioning.
        document['frame_ocr'] = {'frames': [{'id': f'sample-{t+1:06d}', 'timestamp': t} for t in (0, 1)]}
        result = exclude_contained_regions(document)
        fragments = [t for t in result['tracks'] if t.get('merge_timing_source') == small['id']]
        self.assertTrue(any(not t['enabled'] and t['start'] == 0 for t in fragments))
        self.assertTrue(any(t['enabled'] and t['end'] == 2 for t in fragments))
        self.assertTrue(next(t for t in result['tracks'] if t['id'] == small['id'])['merge_hidden'])

    def test_threshold_does_not_exclude_partial_overlap(self):
        document = fixture()
        big, small = document['tracks'][:2]
        big.update(bbox=[0, 0, 100, 100], start=0, end=1)
        small.update(bbox=[90, 10, 110, 30], start=0, end=1)
        for track in (big, small):
            track.pop('display_spans', None)
            track['observations'] = []
            track['enabled'] = True
        document['tracks'] = [big, small]
        self.assertEqual(exclude_contained_regions(document), document)
