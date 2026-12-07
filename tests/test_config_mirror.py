"""Configuration mirroring changes preferences, preserving all movie content."""

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.backend_registry import read_config
from video_audio_translator.cli import build_parser, main
from video_audio_translator.config_mirror import mirror_settings, run_mirror_config
from video_audio_translator.visual_review import ReviewSession


class TransliterationMirrorTests(unittest.TestCase):
    def test_transliteration_maps_mirror_both_directions(self):
        movie = {"schema_version": "1.0", "languages": {}, "transliteration_maps": [
            {"source": ["de"], "target": ["ru"], "map": {"H": "h"}}]}
        app = read_config()
        app["transliteration_maps"] = [
            {"source": ["de"], "target": ["ru"], "map": {"H": "Х"}}]
        result, paths = mirror_settings(movie, app)
        self.assertEqual(result["transliteration_maps"][0]["map"]["H"], "h")
        result, paths = mirror_settings(app, movie)
        self.assertEqual(result["transliteration_maps"][0]["map"]["H"], "Х")


class ConfigMirrorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / 'visual.en.json'
        self.output = self.root / 'config.json'
        self.document = fixture()
        self.document['processing']['visual_review'] = {
            'auto_merge': False,
            'merge_overlap': {'horizontal': {'value': 12.5, 'unit': '%'}, 'vertical': {'value': -8, 'unit': 'px'}},
            'merge_text': {'remove_hyphen': False, 'dictionary_check_after_removal': False},
            'auto_translate_after_merge': False,
            'thresholds': {'ocr_confidence_percent': 72, 'source_coverage_percent': 60,
                           'translation_coverage_percent': 65, 'numeric_skip_percent': 90}}
        self.source.write_text(json.dumps(self.document), encoding='utf-8')
        self.output.write_text(json.dumps(read_config()), encoding='utf-8')

    def args(self):
        return SimpleNamespace(input=self.source, output=self.output, overwrite=True)

    def test_visual_settings_become_effective_system_cli_defaults(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['mirror-config', '--input', str(self.source), '--output', str(self.output),
                                   '--overwrite', '--pause-on-error', 'never']), 0)
        config = read_config(self.output)
        args = build_parser(self.output).parse_args(['translate-visual-text', '--input', 'next.mp4'])
        self.assertFalse(args.auto_merge)
        self.assertEqual(args.ocr_auto_merge_horizontal_overlap, {'value': 12.5, 'unit': '%'})
        self.assertEqual(args.ocr_auto_merge_vertical_overlap, {'value': -8, 'unit': 'px'})
        self.assertFalse(args.merge_remove_hyphen)
        self.assertFalse(args.merge_dictionary_check)
        self.assertEqual(config['visual-review']['thresholds']['ocr_confidence_percent'], 72)
        fresh = self.root / 'new.visual.json'
        fresh.write_text(json.dumps(fixture()), encoding='utf-8')
        session = ReviewSession(fresh, config_path=self.output)
        self.assertEqual(session.document['processing']['visual_review']['thresholds']['source_coverage_percent'], 60)

    def test_dictionary_and_translation_settings_mirror_to_application_config(self):
        self.document['processing']['settings'] = {'ocr_review_confidence': 0.84}
        self.document['processing']['dictionary_review'] = {
            'enabled': False, 'minimum_coverage_percent': 73,
            'numeric_skip_percent': 68, 'maximum_word_length': 55}
        self.source.write_text(json.dumps(self.document), encoding='utf-8')
        with redirect_stdout(io.StringIO()):
            self.assertEqual(run_mirror_config(self.args()), 0)
        config = read_config(self.output)
        self.assertEqual(config['video-translation']['ocr_review_confidence'], 0.84)
        self.assertFalse(config['dictionary-review']['enabled'])
        self.assertEqual(config['dictionary-review']['minimum_coverage_percent'], 73)
        self.assertEqual(config['dictionary-review']['numeric_skip_percent'], 68)
        self.assertEqual(config['dictionary-review']['maximum_word_length'], 55)

    def test_visual_to_visual_preserves_text_languages_flags_and_frame_groups(self):
        destination = fixture()
        destination.update(stage='translated', target_language='fr')
        destination['tracks'][0].update(text='My source', translated_text='Mon texte')
        destination['processing']['visual_review'] = {'render_language': 'fr', 'similar_frame_groups': [
            {'parent_frame': 'sample-000001.jpg', 'child_frames': ['sample-000002.jpg']}]}
        self.document['processing']['visual_review']['render_language'] = 'en'
        self.document['processing']['visual_review']['similar_frame_groups'] = [{'movie-specific': 'ignored'}]
        before = copy.deepcopy(destination)
        result, paths = mirror_settings(self.document, destination)
        self.assertTrue(paths)
        self.assertEqual(destination, before)
        self.assertEqual(result['tracks'], before['tracks'])
        self.assertEqual(result['target_language'], 'fr')
        review = result['processing']['visual_review']
        self.assertEqual(review['render_language'], 'fr')
        self.assertEqual(review['similar_frame_groups'], before['processing']['visual_review']['similar_frame_groups'])
        self.assertEqual(review['merge_overlap'], self.document['processing']['visual_review']['merge_overlap'])

    def test_system_defaults_can_be_mirrored_into_older_visual_json(self):
        config = read_config()
        config['defaults']['translate-video-text']['ocr-auto-merge-vertical-overlap'] = -15
        destination = fixture()
        result, _ = mirror_settings(config, destination)
        self.assertEqual(result['processing']['visual_review']['merge_overlap']['vertical']['value'], -15)
        self.assertEqual(result['tracks'], destination['tracks'])

    def test_visual_output_stays_compact_and_preserves_content(self):
        destination = fixture()
        self.output.write_text(json.dumps(destination, separators=(',', ':')), encoding='utf-8')
        expected, paths = mirror_settings(self.document, destination)
        self.assertTrue(paths)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(run_mirror_config(self.args()), 0)
        raw = self.output.read_bytes()
        self.assertEqual(raw, (json.dumps(expected, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8'))
        self.assertEqual(json.loads(raw)['tracks'], destination['tracks'])

    def test_generic_settings_intersection_preserves_unknown_keys_and_contents(self):
        source = {'settings': {'shared': {'value': 5, 'source_only': 1}}, 'text': 'source'}
        destination = {'settings': {'shared': {'value': 2, 'destination_only': 3}}, 'text': 'destination'}
        result, paths = mirror_settings(source, destination)
        self.assertEqual(paths, ['settings.shared.value'])
        self.assertEqual(result, {'settings': {'shared': {'value': 5, 'destination_only': 3}}, 'text': 'destination'})

    def test_atomic_external_edit_is_preserved(self):
        external = self.output.read_bytes() + b'\n'
        def changed(*_args):
            self.output.write_bytes(external)
            return True
        with patch('video_audio_translator.output.confirm_overwrite', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'changed during mirroring'):
                run_mirror_config(self.args())
        self.assertEqual(self.output.read_bytes(), external)

    def test_invalid_settings_do_not_replace_destination(self):
        self.document['processing']['visual_review']['merge_overlap']['vertical']['value'] = 'invalid'
        self.source.write_text(json.dumps(self.document), encoding='utf-8')
        before = self.output.read_bytes()
        with self.assertRaises(ValueError):
            run_mirror_config(self.args())
        self.assertEqual(self.output.read_bytes(), before)

    def test_no_shared_settings_leaves_destination_untouched(self):
        self.source.write_text('{"text":"not configuration"}', encoding='utf-8')
        before = self.output.read_bytes()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(run_mirror_config(self.args()), 0)
        self.assertEqual(self.output.read_bytes(), before)

    def test_gui_exposes_mirroring_command(self):
        from video_audio_translator.gui import MAIN_WORKFLOW
        from video_audio_translator.gui_commands import parsers, validate_arguments
        self.assertIn('mirror-config', MAIN_WORKFLOW)
        self.assertIn('mirror-config', parsers())
        args = validate_arguments(['mirror-config', '--input', str(self.source), '--output', str(self.output)])
        self.assertEqual(args.command, 'mirror-config')
