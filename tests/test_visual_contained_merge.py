"""Containment triggers crop recognition, including rejected inner regions."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch
from test_visual_transfer import fixture
from video_audio_translator.visual_merge_cli import auto_merge_document
from video_audio_translator.visual_merge import nonredundant_merge_tracks


class ContainedMergeTests(unittest.TestCase):
    def document(self):
        doc = fixture()
        outer, inner = doc['tracks'][:2]
        doc['tracks'] = [outer, inner]
        for track, box, text in ((outer, [0, 0, 100, 100], 'First last'),
                                  (inner, [10, 30, 40, 50], 'middle')):
            x, y, r, b = box
            track.update(bbox=box, polygon=[[x, y], [r, y], [r, b], [x, b]], text=text, raw_text=text)
        outer.update(reviewed=False)
        outer.pop('review_status', None)
        inner.update(enabled=False, reviewed=True, review_status='rejected',
                     review_history=[{'action': 'rejected', 'field': 'text'}])
        return doc

    def test_rejected_inner_triggers_merge_and_fresh_ocr(self):
        doc = self.document()
        with patch('video_audio_translator.visual_manual.ManualOCR.recognize',
                   return_value={'text': 'First middle last', 'raw_text': 'First middle last', 'confidence': .99}) as recognize:
            result = auto_merge_document(doc, SimpleNamespace(auto_merge=True))
        recognize.assert_called_once()
        merged = next(t for t in result['tracks'] if t.get('merged_from'))
        self.assertTrue(merged['enabled'])
        self.assertEqual(set(merged['merged_from']), {'s1', 's2'})
        self.assertEqual(merged['text'], 'First middle last')
        self.assertFalse(doc['tracks'][1]['enabled'])
        self.assertTrue(all(t.get('merge_hidden') for t in result['tracks'][:2]))

    def test_ocr_failure_uses_fallback_without_duplicate_contained_text(self):
        doc = self.document()
        doc['tracks'][0]['text'] = 'First middle last'
        with patch('video_audio_translator.visual_manual.ManualOCR.recognize', side_effect=RuntimeError('OCR unavailable')):
            result = auto_merge_document(doc, SimpleNamespace(auto_merge=True))
        merged = next(t for t in result['tracks'] if t.get('merged_from'))
        self.assertEqual(merged['text'], 'First middle last')
        self.assertIn('OCR unavailable', merged['manual_ocr_error'])

    def test_equal_boxes_keep_one_copy_of_identical_text(self):
        tracks = [{'id': 'a', 'bbox': [0, 0, 20, 20], 'text': 'same'},
                  {'id': 'b', 'bbox': [0, 0, 20, 20], 'text': 'same'}]
        self.assertEqual(nonredundant_merge_tracks(tracks, 'text'), tracks[:1])
