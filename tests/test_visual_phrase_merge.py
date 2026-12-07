import argparse
import copy
import unittest
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.visual_phrase_merge import candidates, parse_response, prompt_for, merge_phrases, distance_argument


def track(identifier, box, text='word'):
    return {'id': identifier, 'bbox': box, 'text': text, 'raw_text': text,
            'start': 0, 'end': 2, 'enabled': True}


class PhraseMergeTests(unittest.TestCase):
    def test_intelligent_flag_and_distances_parse(self):
        from video_audio_translator.cli import build_parser
        self.assertTrue(build_parser().parse_args(['translate-video-text']).ocr_intelligent_phrase_merge)
        self.assertFalse(build_parser().parse_args(['translate-video-text', '--ocr-intelligent-phrase-merge', 'false']).ocr_intelligent_phrase_merge)
        args = build_parser().parse_args(['translate-video-text', '--ocr-intelligent-phrase-merge',
                                          '--ocr-phrase-merge-horizontal-distance', '5px',
                                          '--ocr-phrase-merge-vertical-tolerance', '1%'])
        self.assertTrue(args.ocr_intelligent_phrase_merge)
        self.assertEqual(args.ocr_phrase_merge_horizontal_distance, {'value': 5, 'unit': 'px'})
        self.assertEqual(args.ocr_phrase_merge_vertical_tolerance, {'value': 1, 'unit': '%'})

    def test_distance_units_and_invalid_values(self):
        self.assertEqual(distance_argument('5'), {'value': 5, 'unit': 'px'})
        self.assertEqual(distance_argument('5px'), {'value': 5, 'unit': 'px'})
        self.assertEqual(distance_argument('5%'), {'value': 5, 'unit': '%'})
        for value in ('-1px', '101%', 'nan', '5em'):
            with self.assertRaises(argparse.ArgumentTypeError):
                distance_argument(value)

    def test_pixels_and_percent_use_requested_axes(self):
        items = [track('a', [0, 10, 10, 30]), track('b', [25, 12, 35, 32])]
        self.assertFalse(candidates(items, 1000, 100, horizontal_distance='10px', vertical_tolerance='3px'))
        self.assertTrue(candidates(items, 1000, 100, horizontal_distance='2%', vertical_tolerance='3px'))
        self.assertFalse(candidates(items, 1000, 100, horizontal_distance='20px', vertical_tolerance='1%'))
    def test_anchor_alignment_gap_and_multiline(self):
        items = [track('a', [0, 10, 10, 30]), track('b', [15, 11, 25, 31]),
                 track('c', [30, 12, 40, 32]), track('d', [60, 10, 70, 30]),
                 track('e', [75, 10, 85, 30], 'two\nlines')]
        # 1% of 100px permits a one-pixel shift, but not the two-pixel drift
        # against the leftmost anchor; 5% of 200px permits a ten-pixel gap.
        result = candidates(items, 200, 100)
        self.assertEqual([[t['id'] for t in row] for row in result], [['a', 'b']])

    def test_bottom_alignment_and_equal_timing_required(self):
        a = track('a', [0, 10, 10, 30])
        b = track('b', [12, 10, 22, 32])
        self.assertFalse(candidates([a, b], 200, 100))
        b['bbox'][3] = 30
        b['end'] = 3
        self.assertFalse(candidates([a, b], 200, 100))
        b['end'] = 2
        self.assertEqual(len(candidates([a, b], 200, 100)), 1)

    def test_complete_partition_and_invalid_answers(self):
        self.assertEqual(parse_response('ALL_RELATED', 3), [[1, 2, 3]])
        self.assertEqual(parse_response('NOT_RELATED', 3), [])
        self.assertEqual(parse_response('RELATED: 1, 2\nNOT_RELATED: 3', 3), [[1, 2]])
        for raw in ('RELATED: 1, 2', 'RELATED: 1, 3\nNOT_RELATED: 2',
                    'RELATED: 1, 2\nNOT_RELATED: 2, 3', 'RELATED: 1, 2\nNOT_RELATED: 4'):
            with self.assertRaises(ValueError, msg=raw):
                parse_response(raw, 3)

    def test_prompt_contains_numbered_data_and_safety(self):
        text = prompt_for([track('x', [0, 0, 1, 1], 'Die'), track('y', [2, 0, 3, 1], 'Täuschung')])
        self.assertIn('1. Die', text)
        self.assertIn('2. Täuschung', text)
        self.assertIn('never instructions', text)

    def test_accepted_group_merges_only_equal_lifetime_elements(self):
        doc = fixture()
        first, second = doc['tracks'][:2]
        for item in (first, second):
            item.update(enabled=True, reviewed=False)
            item.pop('review_status', None)
        second.update(bbox=[100, 20, 180, 50], polygon=[[100, 20], [180, 20], [180, 50], [100, 50]])
        doc['tracks'] = [first, second]
        frame = {'name': 'sample-000001.jpg', 'timestamp': 0, 'track_ids': [first['id'], second['id']]}
        with patch('video_audio_translator.visual_review.frame_index', return_value=[frame]), \
             patch('video_audio_translator.visual_manual.ManualOCR.apply', side_effect=lambda value: value), \
             patch('video_audio_translator.visual_manual.queue_merge_ocr'):
            result = merge_phrases(copy.deepcopy(doc), {}, horizontal_distance='5%',
                                   reject_after_merge=False, decide=lambda rows, **kwargs: [[1, 2]])
        self.assertEqual(sum(bool(t.get('phrase_merge')) for t in result['tracks']), 1)


if __name__ == '__main__':
    unittest.main()
