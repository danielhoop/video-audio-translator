"""Headless merging, command defaults and translation of retained constituents."""

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from test_visual_auto_merge import fixture
from video_audio_translator.backend_registry import read_config
from video_audio_translator.cli import build_parser, main
from video_audio_translator.visual_merge_cli import auto_merge_document, merge_parameters
from video_audio_translator.video_translation import run_video_translation, translate_tracks


class MergeCliTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name).resolve()
        self.path = self.root / 'visual.json'
        self.document = fixture()
        for track in self.document['tracks']:
            track['enabled'] = True
        self.path.write_text(json.dumps(self.document), encoding='utf-8')

    def args(self, *flags):
        return build_parser().parse_args(['translate-visual-text', '--merge-existing', str(self.path),
                                          '--ocr-intelligent-phrase-merge', 'false', *flags])

    def test_defaults_and_whole_file_pass_are_reversible_and_repeatable(self):
        args = self.args('--overwrite')
        overlap, text = merge_parameters(args)
        self.assertEqual(overlap, {'horizontal': {'value': -1.2, 'unit': '%'}, 'vertical': {'value': -1.2, 'unit': '%'}})
        self.assertEqual(text, {'remove_hyphen': True, 'dictionary_check_after_removal': True})
        args = self.args('--overwrite', '--ocr-auto-merge-horizontal-overlap', '20px', '--ocr-auto-merge-vertical-overlap=-5px')
        before = copy.deepcopy(self.document)
        merged = auto_merge_document(self.document, args)
        self.assertEqual(self.document, before)
        self.assertEqual([t['id'] for t in merged['tracks'] if t.get('merged_from')], ['me-000001', 'me-000002'])
        self.assertTrue(all(t['merge_hidden'] for t in merged['tracks'][:4]))
        self.assertEqual(auto_merge_document(merged, args)['tracks'], merged['tracks'])

    def test_merge_existing_runs_without_input_video_or_model_setup(self):
        with (patch('video_audio_translator.video_translation.ensure_model', side_effect=AssertionError('model setup')),
              redirect_stdout(io.StringIO())):
            self.assertEqual(main(['translate-visual-text', '--merge-existing', str(self.path),
                                   '--overwrite', '--pause-on-error', 'never', '--ocr-intelligent-phrase-merge', 'false', '--ocr-auto-merge-horizontal-overlap', '20px',
                                   '--ocr-auto-merge-vertical-overlap=-5px']), 0)
        result = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(len(result['tracks']), 6)

    def test_pipeline_merges_immediately_after_ocr_before_frame_grouping(self):
        video = self.root / 'movie.mp4'
        video.write_bytes(b'video')
        output = self.root / 'ocr.json'
        args = build_parser().parse_args(['translate-video-text', '--input', str(video), '--stop-after', 'ocr',
                                         '--ocr-output', str(output), '--overwrite', '--ocr-intelligent-phrase-merge', 'false', '--ocr-auto-merge-horizontal-overlap', '20px',
                                         '--ocr-auto-merge-vertical-overlap=-5px'])
        data = copy.deepcopy(self.document)
        data['source']['path'] = str(video)
        received = []
        def group(document, **_settings):
            received.append(document)
            return document
        with (patch('video_audio_translator.video_translation.model_config',
                    return_value={'backend': 'fake', 'directory': str(self.root / 'model'), 'languages': ['de']}),
              patch('video_audio_translator.video_translation.analyze_video', return_value=data),
              patch('video_audio_translator.visual_frame_similarity.group_similar_frames', side_effect=group),
              redirect_stdout(io.StringIO())):
            self.assertEqual(run_video_translation(args), 0)
        self.assertEqual(len(received[0]['tracks']), 6)
        self.assertEqual(len(json.loads(output.read_text(encoding='utf-8'))['tracks']), 6)

    def test_existing_output_and_configured_thresholds(self):
        output = self.root / 'merged.json'
        args = self.args('--output', str(output), '--ocr-auto-merge-horizontal-overlap', '30.6',
                         '--ocr-auto-merge-vertical-overlap', '-5.4', '--merge-remove-hyphen', 'false')
        with redirect_stdout(io.StringIO()):
            self.assertEqual(run_video_translation(args), 0)
        result = json.loads(output.read_text(encoding='utf-8'))
        self.assertFalse(any(t.get('merged_from') for t in result['tracks']))
        self.assertEqual(result['processing']['visual_review']['merge_overlap']['horizontal']['value'], 30.6)
        self.assertFalse(result['processing']['visual_review']['merge_text']['remove_hyphen'])
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')), self.document)

    def test_ocr_auto_merge_flag(self):
        self.assertTrue(self.args().auto_merge)
        self.assertTrue(self.args('--ocr-auto-merge').auto_merge)
        self.assertTrue(self.args('--ocr-auto-merge', 'true').auto_merge)
        args = self.args('--ocr-auto-merge', 'false')
        self.assertFalse(args.auto_merge)
        self.assertEqual(auto_merge_document(self.document, args)['tracks'], self.document['tracks'])

    def test_gui_auto_translate_setting_is_saved_even_when_merging_disabled(self):
        args = self.args('--ocr-auto-merge', 'false', '--merge-auto-translate', 'false')
        result = auto_merge_document(self.document, args)
        self.assertFalse(result['processing']['visual_review']['auto_translate_after_merge'])
        self.assertTrue(self.args().merge_auto_translate)

    def test_overlap_units_are_embedded_in_values(self):
        overlap, _ = merge_parameters(self.args('--ocr-auto-merge-horizontal-overlap', '20%',
                                                '--ocr-auto-merge-vertical-overlap=-5.4px'))
        self.assertEqual(overlap['horizontal'], {'value': 20, 'unit': '%'})
        self.assertEqual(overlap['vertical'], {'value': -5.4, 'unit': 'px'})
        for invalid in ('nan', 'inf', '20em', 'px', '20%%'):
            with self.subTest(value=invalid), self.assertRaises(SystemExit):
                self.args('--ocr-auto-merge-horizontal-overlap', invalid)
        with self.assertRaises(SystemExit):
            self.args('--merge-horizontal-unit', '%')

    def test_disable_and_invalid_thresholds(self):
        self.assertEqual(auto_merge_document(self.document, self.args('--auto-merge', 'false'))['tracks'], self.document['tracks'])
        with self.assertRaises(SystemExit):
            merge_parameters(self.args('--ocr-auto-merge-horizontal-overlap', 'nan'))

    def test_configured_merge_options_are_applied(self):
        config = read_config()
        config['defaults']['translate-video-text'].update({'ocr-auto-merge-horizontal-overlap': '12.5%', 'ocr-auto-merge': False})
        path = self.root / 'config.json'
        path.write_text(json.dumps(config), encoding='utf-8')
        args = build_parser(path).parse_args(['translate-visual-text', '--merge-existing', str(self.path)])
        self.assertFalse(args.auto_merge)
        self.assertEqual(merge_parameters(args)[0]['horizontal'], {'value': 12.5, 'unit': '%'})

    @unittest.skip('Superseded: merge_hidden constituents are intentionally not translated.')
    def test_translation_includes_hidden_constituents_and_excluded_text(self):
        args = self.args('--translate-rejected')
        data = auto_merge_document(self.document, args)
        data['tracks'][0]['enabled'] = False
        args.source_language, args.target_language = 'de', 'en'
        args.invocation = []
        seen = []
        class Translator:
            name = 'fake'
            configuration, dependencies, options = {}, {}, {}
            @staticmethod
            def validate_model(path): pass
            def __init__(self, *args, **kwargs): self.settings = {'max_input_tokens': 100}
            def token_count(self, text): return len(text.split())
            def translate_batch(self, texts):
                seen.extend(texts)
                return ['Translated ' + text for text in texts]
        with (patch('video_audio_translator.video_translation.backend_class', return_value=Translator),
              patch('video_audio_translator.video_translation.ensure_model'),
              patch('video_audio_translator.dependencies.ensure_dependencies')):
            result = translate_tracks(args, data, self.root / 'en.json', {'backend': 'fake'}, self.root)
        self.assertEqual(set(seen), {t['text'] for t in data['tracks']})
        self.assertTrue(all(t.get('translated_text') for t in result['tracks']))
        self.assertTrue(result['tracks'][0]['merge_hidden'])
