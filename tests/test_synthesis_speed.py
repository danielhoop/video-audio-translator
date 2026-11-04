import copy
import json
import tempfile
import unittest
from pathlib import Path

from video_audio_translator.models import model_config
from video_audio_translator.synthesis import (validate_synthesis_config, overlap_summary,
                                             window_overrun_summary, speed_recommendation_message)
from video_audio_translator.backend_registry import read_config
from video_audio_translator.synthesis_speed import next_speed, speed_settings
from video_audio_translator.synthesis_warnings import without_diagnostic_settings


class DynamicSpeedTests(unittest.TestCase):
    def setUp(self):
        self.model = model_config('synthesize', synth_model='kokoro')
        self.settings = speed_settings(self.model)

    def test_exact_interpolation_and_no_downward_correction(self):
        cases = [(1.2, 1.09), (1.21, 1.095), (1.3, 1.12),
                 (1.33, 1.035), (1.35, 1), (1.46, 1), (1.56, 1), (.9, 1)]
        for candidate, factor in cases:
            with self.subTest(candidate=candidate):
                result = next_speed(1, candidate, 1, self.settings)
                self.assertAlmostEqual(result['correction_factor'], factor)
                self.assertAlmostEqual(result['speed'], candidate * factor)

    def test_total_speed_and_cap(self):
        result = next_speed(1.2, 1.3, 1, self.settings)
        self.assertAlmostEqual(result['speed'], 1.56)
        self.assertEqual(result['correction_factor'], 1)
        self.assertIsNone(result['lookup_value'])
        result = next_speed(1.8, 1.5, 1, self.settings)
        self.assertEqual(result['speed'], 2)
        self.assertTrue(result['speed_capped'])
        result = next_speed(1, 1.3, 1, self.settings, maximum=1.25)
        self.assertEqual(result['speed'], 1.25)
        self.assertTrue(result['speed_capped'])

    def test_cli_defaults_inherit_and_allow_override(self):
        from video_audio_translator.cli import build_parser
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / 'config.json'
            config.write_text(json.dumps({'defaults': {'synthesize': {'speedup-max': 1.25}}}))
            for command in ('synthesize', 'run'):
                parser = build_parser(config)
                flags = [command, '--input', 'sample.json']
                if command == 'run':
                    flags += ['--target-language', 'en']
                self.assertEqual(parser.parse_args(flags).speedup_max, 1.25)
                self.assertEqual(parser.parse_args(flags + ['--speedup-max', '1.4']).speedup_max, 1.4)

    def test_speedup_max_validation(self):
        from video_audio_translator.cli import build_parser
        from video_audio_translator.synthesis import validate_synthesis_parameters
        args = build_parser(use_config_defaults=False).parse_args([
            'synthesize', '--input', 'sample.json', '--auto-speedup'])
        for value in (.4, 2.1, float('nan'), float('inf')):
            args.speedup_max = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'speedup-max'):
                validate_synthesis_parameters(args)
        args.speedup_max = .9
        with self.assertRaisesRegex(ValueError, 'at least --speed'):
            validate_synthesis_parameters(args)

    def test_warning_recommendation_corrects_total_estimate(self):
        # Two ten-second clips, with two seconds of own overlap: fraction 0.1.
        records = [{'start': 0, 'end': 10, 'source_start': 0},
                   {'start': 10, 'end': 20, 'source_start': 8}]
        result = overlap_summary(records, 1.1, .05, self.settings)
        self.assertAlmostEqual(result['suggested_speed'], 1.21 * 1.095)
        self.assertTrue(result['suggested_speed_supported'])
        correction = result['suggested_speed_correction']
        self.assertAlmostEqual(correction['uncorrected_total_speed'], 1.21)
        self.assertAlmostEqual(correction['correction_factor'], 1.095)
        # Above the table, retain the original estimate without correction.
        self.assertAlmostEqual(overlap_summary(records, 1.5, .05, self.settings)[
            'suggested_speed'], 1.65)
        fixed = speed_settings(model_config('synthesize', synth_model='silero-ru'))
        self.assertAlmostEqual(overlap_summary(records, 1, .05, fixed)[
            'suggested_speed'], 1.111)
        result = overlap_summary(records, 1.9, .05, fixed)
        self.assertFalse(result['suggested_speed_supported'])
        self.assertGreater(result['suggested_speed'], 2)
        self.assertEqual(result['suggested_speed_correction']['speed'], 2)

    def test_mean_median_recommendations_correct_each_total_speed(self):
        records = [dict(id='a', source_segment_ids=['a'], source_start=0, source_end=10,
                        start=0, end=12, initial_audio_duration_seconds=12, speed=1),
                   dict(id='b', source_segment_ids=['b'], source_start=10, source_end=20,
                        start=12, end=25, initial_audio_duration_seconds=13, speed=1)]
        summary = window_overrun_summary(records, 1, self.settings)
        expected = (1.2 * 1.09 + 1.3 * 1.12) / 2
        self.assertAlmostEqual(summary['recommendations']['mean_speed'], expected)
        self.assertAlmostEqual(summary['recommendations']['median_speed'], expected)
        message = speed_recommendation_message(summary)
        self.assertIn('To reduce overruns, try --speed', message)
        self.assertIn('The median estimate suggests --speed', message)
        self.assertIn('speed correction', message)
        self.assertIn('enable --auto-speedup', message)
        self.assertIn('--retry-speedup', message)
        self.assertIsNone(speed_recommendation_message(window_overrun_summary([])))

    def test_recommendation_uses_selected_speed_and_excludes_zero_windows(self):
        record = dict(id='a', source_segment_ids=['a'], source_start=0, source_end=10,
                      start=20, end=32, initial_audio_duration_seconds=14, speed=1.3)
        summary = window_overrun_summary([record], 1, self.settings)
        self.assertAlmostEqual(summary['recommendations']['mean_speed'], 1.56)
        record['source_end'] = 0
        summary = window_overrun_summary([record], 1, self.settings)
        self.assertEqual(summary['recommendations']['passage_count'], 0)

    def test_silero_and_absent_or_disabled_correction(self):
        settings = speed_settings(model_config('synthesize', synth_model='silero-ru'))
        self.assertAlmostEqual(next_speed(1.2, 1.1, 1, settings)['speed'], 1.3332)
        self.assertAlmostEqual(next_speed(1, 1.2, 1, speed_settings({}))['speed'], 1.2)
        settings = copy.deepcopy(self.settings)
        settings['lookup_table']['enabled'] = False
        self.assertEqual(next_speed(1, 1.2, 1, settings)['correction_factor'], 1)

    def test_validation(self):
        cases = [None, [], {'other': {}},
                 {'fixed_factor': {'enabled': 1}},
                 {'fixed_factor': {'value': .99}},
                 {'fixed_factor': {'value': float('inf')}},
                 {'lookup_table': {'enabled': True}},
                 {'lookup_table': {'value': {'nan': 1.1}}},
                 {'lookup_table': {'value': {'1': 1.1, '1.0': 1.2}}},
                 {'lookup_table': {'value': {'1': True}}},
                 {'lookup_table': {'value': {'1': 0}}},
                 {'lookup_table': {'value': {'1': float('nan')}}},
                 {'fixed_factor': {'enabled': True},
                  'lookup_table': {'enabled': True, 'value': {'1': 1.1}}}]
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ValueError):
                speed_settings({'dynamic_speed_increase': value})
        config = read_config()
        config['synthesize']['models']['kokoro']['dynamic_speed_increase'] = None
        with self.assertRaises(ValueError):
            validate_synthesis_config(config)

    def test_correction_changes_preserve_clip_identity(self):
        with_settings = {'language': 'ru', 'dynamic_speed_increase': self.settings}
        self.assertEqual(without_diagnostic_settings(with_settings), {'language': 'ru'})


if __name__ == '__main__':
    unittest.main()
