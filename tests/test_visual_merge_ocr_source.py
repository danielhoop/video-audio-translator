"""Merged OCR uses clean pixels and retains evidence rather than frame images."""

import copy
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from test_visual_auto_merge import fixture
from video_audio_translator.visual_manual import ManualOCR
from video_audio_translator.visual_merge_cli import recognize_frame_merges
from video_audio_translator.visual_text import DEFAULTS


class MergeOCRSourceTests(unittest.TestCase):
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
        recognize_frame_merges(image, tracks, frame, SimpleNamespace(), engine, DEFAULTS, results)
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
