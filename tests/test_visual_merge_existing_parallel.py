import copy
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_visual_auto_merge import fixture
from video_audio_translator.visual_merge import merge_regions, split_region
from video_audio_translator.visual_merge_cli import auto_merge_document


class ExistingParallelMergeTests(unittest.TestCase):
    def test_existing_work_matches_across_worker_counts(self):
        document = fixture()
        for track in document['tracks']:
            track.update(enabled=True, reviewed=False)
            track.pop('review_status', None)
        args = SimpleNamespace(auto_merge=True, config_path=None, ocr_merge_workers=1,
                               ocr_auto_merge_horizontal_overlap='20px',
                               ocr_auto_merge_vertical_overlap='-5px', merge_dictionary_check=False)
        serial = auto_merge_document(copy.deepcopy(document), args)
        args.ocr_merge_workers = 4
        parallel = auto_merge_document(copy.deepcopy(document), args)
        def summaries(value):
            return [(t['id'], t['merged_from'], t['text'], t['bbox']) for t in value['tracks']
                    if t.get('automatic_merge')]
        self.assertTrue(summaries(serial))
        self.assertEqual(summaries(serial), summaries(parallel))

    def test_existing_merge_can_be_partitioned_like_other_candidates(self):
        from video_audio_translator.visual_merge_timing import partition_merge_timing
        document = fixture()
        document['tracks'] = document['tracks'][:2]
        for track in document['tracks']:
            track.update(enabled=True, reviewed=False)
            track.pop('review_status', None)
        document, _, old_id = merge_regions(document, ['s1', 's2'])
        third = copy.deepcopy(document['tracks'][0])
        third.update(id='s3', start=0, end=.5, bbox=[70, 60, 140, 90], merge_hidden=False)
        third.pop('merged_into', None)
        document['tracks'].append(third)
        document['frame_ocr'] = {'frames': [{'id': 'first', 'timestamp': 0}, {'id': 'second', 'timestamp': .5}]}
        result = partition_merge_timing(document)
        parent = next(t for t in result['tracks'] if t['id'] == old_id)
        fragments = [t for t in result['tracks'] if t.get('merge_timing_source') == old_id]
        self.assertTrue(parent['merge_hidden'])
        self.assertEqual([(t['start'], t['end']) for t in fragments], [(0, .5), (.5, 1)])
        self.assertTrue(all('merged_from' not in t for t in fragments))
        self.assertEqual(parent['merged_from'], ['s1', 's2'])

    def test_existing_merge_is_a_single_candidate_and_remains_reversible(self):
        document = fixture()
        document['tracks'] = document['tracks'][:2]
        for track in document['tracks']:
            track.update(enabled=True, reviewed=False)
            track.pop('review_status', None)
        document, _, old_id = merge_regions(document, ['s1', 's2'])
        third = copy.deepcopy(document['tracks'][0])
        third.update(id='s3', text='Third', raw_text='Third', bbox=[70, 60, 140, 90],
                     polygon=[[70, 60], [140, 60], [140, 90], [70, 90]], merge_hidden=False)
        third.pop('merged_into', None)
        document['tracks'].append(third)
        args = SimpleNamespace(auto_merge=True, config_path=None, ocr_merge_workers=1,
                               ocr_auto_merge_horizontal_overlap='20px',
                               ocr_auto_merge_vertical_overlap='-5px', merge_dictionary_check=False)
        with patch('video_audio_translator.visual_manual.ManualOCR.recognize',
                   return_value={'text': 'Fresh OCR', 'raw_text': 'Fresh OCR', 'confidence': .99}), \
             patch('video_audio_translator.visual_manual.ManualOCR.select_language',
                   side_effect=lambda document, result: result):
            result = auto_merge_document(document, args)
        new = next(t for t in result['tracks'] if set(t.get('merged_from', [])) == {old_id, 's3'})
        self.assertEqual(new['text'], 'Fresh OCR')
        result, _, children = split_region(result, new['id'])
        self.assertEqual(set(children), {old_id, 's3'})
        restored = next(t for t in result['tracks'] if t['id'] == old_id)
        self.assertFalse(restored['merge_hidden'])
        result, _, originals = split_region(result, old_id)
        self.assertEqual(set(originals), {'s1', 's2'})

    def test_reviewed_text_is_preserved_after_crop_ocr(self):
        document = fixture()
        document['tracks'] = document['tracks'][:2]
        for track in document['tracks']:
            track.update(enabled=True, reviewed=True, review_status='accepted')
        args = SimpleNamespace(auto_merge=True, config_path=None, ocr_merge_workers=1,
                               ocr_auto_merge_horizontal_overlap='20px',
                               ocr_auto_merge_vertical_overlap='-5px', merge_dictionary_check=False)
        with patch('video_audio_translator.visual_manual.ManualOCR.recognize',
                   return_value={'text': 'Different OCR', 'raw_text': 'Different OCR', 'confidence': .99}), \
             patch('video_audio_translator.visual_manual.ManualOCR.select_language',
                   side_effect=lambda document, result: result):
            result = auto_merge_document(document, args)
        merged = next(t for t in result['tracks'] if t.get('merged_from'))
        self.assertEqual(merged['text'], 'Alpha Beta')
        self.assertEqual(merged['merge_ocr_candidate']['text'], 'Different OCR')


if __name__ == '__main__':
    unittest.main()
