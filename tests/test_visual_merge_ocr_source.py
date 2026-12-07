"""Merged OCR uses clean pixels and retains evidence rather than frame images."""

import copy
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from test_visual_auto_merge import fixture
from video_audio_translator.visual_manual import ManualOCR, queue_merge_ocr
from video_audio_translator.visual_merge_cli import recognize_frame_merges
from video_audio_translator.visual_merge import merge_regions
from video_audio_translator.visual_merge_text import source_reading_rows
from video_audio_translator.visual_text import DEFAULTS


class MergeOCRSourceTests(unittest.TestCase):
    def test_empty_crop_ocr_uses_each_multiline_fragment_in_its_own_row(self):
        data = fixture()

        def polygon(box):
            x0, y0, x1, y1 = box
            return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]

        top, bottom, multiline = data['tracks'][:3]
        data['tracks'] = [top, bottom, multiline]
        for track, box, text in ((top, [10, 10, 70, 30], 'von'),
                                 (bottom, [0, 35, 80, 55], 'des deutschen'),
                                 (multiline, [80, 10, 150, 55], 'der Göttin\nHeidentums')):
            track.update(text=text, raw_text=text, bbox=box, polygon=polygon(box))
        multiline['lines'] = [
            {'text': 'der Göttin', 'polygon': polygon([80, 10, 140, 30])},
            {'text': 'Heidentums', 'polygon': polygon([85, 35, 150, 55])},
        ]
        data, _, identifier = merge_regions(data, [multiline['id'], bottom['id'], top['id']], finalize=False)
        queue_merge_ocr(data, identifier, frame={'name': 'sample.jpg', 'timestamp': 0})
        with patch.object(ManualOCR, 'recognize', return_value={'text': ''}):
            merged = ManualOCR().apply(data)['tracks'][-1]
        self.assertEqual(merged['text'], 'von der Göttin des deutschen Heidentums')
        self.assertEqual(multiline['text'], 'der Göttin\nHeidentums')

    def test_overlapping_fragments_cannot_chain_distinct_rows_together(self):
        fragments = [
            {'id': 'top', 'bbox': [20, 10, 30, 30], 'text': 'First'},
            {'id': 'middle', 'bbox': [30, 20, 40, 40], 'text': 'Second'},
            {'id': 'bottom', 'bbox': [0, 30, 10, 50], 'text': 'Third'},
        ]
        rows, _ = source_reading_rows(fragments, 'text')
        self.assertEqual([[item['id'] for item in row] for row in rows], [['top', 'middle'], ['bottom']])

    def test_low_confidence_short_merge_reading_preserves_constituent_text(self):
        data = fixture()
        track = copy.deepcopy(data['tracks'][0])
        track.update(text='', _manual_ocr_request='request',
                     _merge_ocr_fallback='First readable line\nSecond readable line')
        data['tracks'] = [track]
        with patch.object(ManualOCR, 'recognize', return_value={
                'text': 'Weem nd eh', 'confidence': .36}), \
             patch.object(ManualOCR, 'select_language', side_effect=lambda document, result: result):
            saved = ManualOCR().apply(data)['tracks'][0]
        self.assertEqual(saved['text'], 'First readable line\nSecond readable line')
        self.assertIn('manual-ocr-error', saved['review_reasons'])
        self.assertIn('low-confidence', saved['manual_ocr_error'])

    def test_good_merge_reading_replaces_constituent_text(self):
        data = fixture()
        track = copy.deepcopy(data['tracks'][0])
        track.update(text='', _manual_ocr_request='request', _merge_ocr_fallback='Original line')
        data['tracks'] = [track]
        with patch.object(ManualOCR, 'recognize', return_value={
                'text': 'Corrected line', 'confidence': .95}), \
             patch.object(ManualOCR, 'select_language', side_effect=lambda document, result: result):
            saved = ManualOCR().apply(data)['tracks'][0]
        self.assertEqual(saved['text'], 'Corrected line')

    def test_in_memory_merge_reads_native_union_crop_and_reuses_evidence(self):
        data = fixture()
        tracks = copy.deepcopy(data['tracks'][:2])
        for track in tracks:
            track['enabled'] = True
        frame = {'name': 'sample-000001.jpg', 'timestamp': 0, 'pts': 0, 'time_base': '1/25'}
        image = Image.new('RGB', (500, 200), 'green')
        engine = Mock()
        engine.recognize.return_value = [{'text': 'Clean merged text', 'confidence': .99,
            'polygon': [[0, 0], [10, 0], [10, 10], [0, 10]]}]
        results = {}
        recognize_frame_merges(image, tracks, frame, SimpleNamespace(
            ocr_auto_merge_horizontal_overlap='20px', ocr_auto_merge_vertical_overlap='-5px'), engine, DEFAULTS, results)
        self.assertEqual(len(results), 1)
        key, result = next(iter(results.items()))
        crop = engine.recognize.call_args.args[0]
        box = key[-1]
        self.assertEqual(crop.size, (box[2]-box[0], box[3]-box[1]))
        self.assertEqual(crop.getpixel((0, 0)), (0, 128, 0))
        self.assertEqual(image.size, (500, 200))
        with patch('video_audio_translator.visual_transfer_ui.original_frame_image',
                   side_effect=AssertionError('Already read during frame OCR')):
            returned = ManualOCR(merge_results=results).recognize(data, {'bbox': box, 'review_frame': frame})
        self.assertEqual(returned['text'], 'Clean merged text')
        returned['lines'].clear()
        self.assertTrue(result['lines'])

    def test_later_ocr_decodes_original_without_reading_review_snapshot(self):
        data = fixture()
        data['processing']['ocr_identity'] = {'model': {'name': 'test', 'model': {}},
                                             'files': [{'path': 'model/model.bin'}]}
        track = copy.deepcopy(data['tracks'][0])
        engine = Mock()
        engine.dependencies = {}
        # backend_class supplies a class, not a factory.
        class Adapter:
            dependencies = {}
            validate_model = staticmethod(lambda path: None)
            def __new__(cls, path, options):
                return engine
        image = Image.new('RGB', (500, 200), 'blue')
        with patch('video_audio_translator.backend_registry.backend_class', return_value=Adapter), \
                patch('video_audio_translator.visual_transfer_ui.original_frame_image', return_value=image) as decode, \
                patch('video_audio_translator.visual_transfer_ui.frame_image', side_effect=AssertionError('Annotated snapshot')), \
                patch('video_audio_translator.visual_manual.recognize_region', return_value={'text': 'original'}) as recognize:
            self.assertEqual(ManualOCR().recognize(data, track), {'text': 'original'})
        decode.assert_called_once_with(data, track['review_frame'])
        self.assertIs(recognize.call_args.args[0], image)
