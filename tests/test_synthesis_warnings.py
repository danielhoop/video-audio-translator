from video_audio_translator import cli as cli_module
import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from video_audio_translator.synthesis_warnings import residual_digit_warnings, save_preparation_log


class ResidualDigitWarningTests(unittest.TestCase):
    def passage(self, text):
        return {'text': 'Original 123.', 'synthesis_text': text, 'start': 1.5, 'end': 4,
                'source_segment_ids': ['s1']}

    def test_checks_final_text_including_embedded_and_unicode_digits(self):
        warnings = residual_digit_warnings([self.passage('Звезда NGC123, значение ٣ и ².')],
                                          {'requires_spoken_numbers': True})
        self.assertEqual(warnings[0]['tokens'], ['NGC123,', '٣', '².'])
        self.assertEqual(warnings[0]['source_segment_ids'], ['s1'])
        self.assertEqual(warnings[0]['source_start'], 1.5)

    def test_verbalized_final_text_and_native_number_frontends_do_not_warn(self):
        self.assertEqual(residual_digit_warnings([self.passage('Сто двадцать три.')],
                                                {'requires_spoken_numbers': True}), [])
        self.assertEqual(residual_digit_warnings([self.passage('123.')], {}), [])

    def test_log_preserves_history_and_marks_clean_rerun(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            path = Path(directory) / 'new-output' / 'narration.warnings.log'
            warnings = residual_digit_warnings([self.passage('Осталось 123.')], {'requires_spoken_numbers': True})
            self.assertIsNone(save_preparation_log(path, Path('input.json'), 'model', 'ru', warnings, checked=True))
            self.assertIsNone(save_preparation_log(path, Path('input.json'), 'model', 'ru', [], checked=True))
            text = path.read_text(encoding='utf-8')
            self.assertIn('UNSPOKEN_DIGITS', text)
            self.assertIn('1.500', text)
            self.assertIn('Final synthesis text: Осталось 123.', text)
            self.assertIn('No remaining digits', text.split('=== Speech preparation check')[-1])

    def test_config_validates_capability_type(self):
        from video_audio_translator.backend_registry import read_config
        from video_audio_translator.synthesis import validate_synthesis_config
        config = copy.deepcopy(read_config())
        config['synthesize']['models']['silero-ru']['languages']['ru']['requires_spoken_numbers'] = 'true'
        with self.assertRaisesRegex(ValueError, 'requires_spoken_numbers must be a boolean'):
            validate_synthesis_config(config)


class SynthesisWarningIntegrationTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        from video_audio_translator import synthesis
        from video_audio_translator.cli import build_parser
        self.synthesis = synthesis
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir=Path.cwd())))
        self.input = self.root / 'input.ru.json'
        self.input.write_text('original input', encoding='utf-8')
        self.document = {'language': 'ru', 'segments': [
            {'id': 's1', 'start': 0, 'end': 2, 'text': 'Исходный текст 123.'}]}
        self.prepared = 'Неизменённое число 123.'
        self.calls = []
        self.constructed = 0
        self.preparation_batches = []
        owner = self
        class Backend:
            sample_rate = 100
            runtime_distributions = []
            configuration = {}
            harmonizes_numbers = True
            @classmethod
            def cache_configuration(cls):
                return {'languages': {'ru': owner.settings}}
            @classmethod
            def prepare_texts(cls, path, texts, settings, **kwargs):
                owner.preparation_batches.append(list(texts))
                return [owner.prepared(text) if callable(owner.prepared) else owner.prepared for text in texts]
            def __init__(self, *args, **kwargs): owner.constructed += 1
            def synthesize(self, text, **kwargs):
                owner.calls.append(text)
                print('Noncritical synth engine output', file=sys.stderr)
                return np.zeros(100, dtype=np.float32)
        class Writer:
            def __init__(self, path, *args, **kwargs): self.path = path
            def __enter__(self): self.path.write_bytes(b'audio'); return self
            def __exit__(self, *args): pass
            def writeframesraw(self, data): pass
        model = {'name': 'fake', 'backend': 'fake', 'directory': str(self.root / 'model')}
        (self.root / 'model').mkdir()
        self.settings = {'voice_ids': ['test'], 'default_voice_ids': ['test'], 'requires_spoken_numbers': True}
        self.stack.enter_context(patch.object(synthesis, 'load_transcript', return_value=self.document))
        self.stack.enter_context(patch.object(synthesis, 'resolve_synthesis', return_value=(model, Backend, 'test', self.settings)))
        self.stack.enter_context(patch.object(synthesis, 'synthesis_options', return_value={}))
        self.stack.enter_context(patch.object(synthesis, 'ensure_model'))
        self.stack.enter_context(patch('video_audio_translator.dependencies.ensure_dependencies'))
        self.stack.enter_context(patch.object(synthesis, 'model_filenames', return_value=[]))
        self.stack.enter_context(patch.object(synthesis, 'AudioWriter', Writer))
        self.stack.enter_context(patch.object(synthesis, 'save_clip', side_effect=lambda p, pcm, rate: p.write_bytes(pcm)))
        self.stack.enter_context(patch.object(synthesis, 'read_clip', side_effect=lambda p, rate: p.read_bytes()))
        self.args = build_parser(use_config_defaults=False).parse_args([
            'synthesize', '--input', str(self.input), '--output', str(self.root / 'narration'),
            '--device', 'cpu', '--overwrite', '--stop-on-prep-error', 'false'])

    def run_synthesis(self):
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            self.assertEqual(self.synthesis.run_synthesis(self.args), 0)
        return json.loads(self.args.result_json.read_text(encoding='utf-8')), errors.getvalue()

    def test_auto_speedup_uses_configured_margin_and_preserves_last_passage_speed(self):
        import numpy as np
        self.prepared = lambda text: text
        self.document['segments'] = [
            {'id': 's1', 'start': 0, 'end': 1, 'text': 'First.', 'speaker_id': 0},
            {'id': 's2', 'start': 1, 'end': 3, 'text': 'Last.', 'speaker_id': 1}]
        self.args.auto_speedup = True
        self.synthesis.resolve_synthesis.return_value[0]['dynamic_speed_increase'] = {
            'fixed_factor': {'enabled': True, 'value': 1.01}}
        speeds = []
        def generate(_self, text, *, speed, **kwargs):
            speeds.append(speed)
            return np.zeros(round(150 / speed), dtype=np.float32)
        backend = self.synthesis.resolve_synthesis.return_value[1]
        with patch.object(backend, 'synthesize', generate):
            report, _ = self.run_synthesis()
        self.assertEqual(len(speeds), 3)
        self.assertAlmostEqual(speeds[1], 1.515)
        self.assertEqual(speeds[0], 1.0)
        self.assertEqual(speeds[2], 1.0)
        self.assertAlmostEqual(report['segments'][0]['speed'], 1.515)
        self.assertEqual(report['auto_speedup_settings']['dynamic_speed_increase']['fixed_factor']['value'], 1.01)
        attempt = report['segments'][0]['auto_speedup_attempts'][0]
        self.assertAlmostEqual(attempt['uncorrected_total_speed'], 1.5)
        self.assertEqual(attempt['correction_factor'], 1.01)

    def test_retry_looks_up_total_speed_instead_of_increment(self):
        import numpy as np
        from video_audio_translator.models import model_config
        self.prepared = lambda text: text
        self.document['segments'] = [
            {'id': 's1', 'start': 0, 'end': 1, 'text': 'First.', 'speaker_id': 0},
            {'id': 's2', 'start': 1, 'end': 3, 'text': 'Last.', 'speaker_id': 1}]
        self.args.auto_speedup = self.args.retry_speedup = True
        self.synthesis.resolve_synthesis.return_value[0]['dynamic_speed_increase'] = model_config(
            'synthesize', synth_model='kokoro')['dynamic_speed_increase']
        speeds = []
        lengths = iter([140, 120, 100, 100])
        def generate(_self, text, *, speed, **kwargs):
            speeds.append(speed)
            return np.zeros(next(lengths), dtype=np.float32)
        backend = self.synthesis.resolve_synthesis.return_value[1]
        with patch.object(backend, 'synthesize', generate):
            report, _ = self.run_synthesis()
        self.assertEqual(len(speeds), 4)
        for actual, expected in zip(speeds, [1.0, 1.4, 1.68, 1.0]):
            self.assertAlmostEqual(actual, expected)
        attempts = report['segments'][0]['auto_speedup_attempts']
        self.assertEqual([a['correction_factor'] for a in attempts], [1.0, 1.0])
        self.assertIsNone(attempts[1]['lookup_value'])

    def test_configured_automatic_limit_stops_retries_and_is_reported(self):
        import numpy as np
        self.prepared = lambda text: text
        self.document['segments'] = [
            {'id': 's1', 'start': 0, 'end': 1, 'text': 'First.', 'speaker_id': 0},
            {'id': 's2', 'start': 1, 'end': 3, 'text': 'Last.', 'speaker_id': 1}]
        self.args.auto_speedup = self.args.retry_speedup = True
        self.args.speedup_max = 1.25
        speeds = []
        def generate(_self, text, *, speed, **kwargs):
            speeds.append(speed)
            return np.zeros(round(140 / speed), dtype=np.float32)
        backend = self.synthesis.resolve_synthesis.return_value[1]
        with patch.object(backend, 'synthesize', generate):
            report, _ = self.run_synthesis()
        self.assertEqual(speeds, [1, 1.25, 1])
        self.assertEqual(report['auto_speedup_settings']['maximum_speed'], 1.25)
        self.assertEqual(report['segments'][0]['auto_speedup_stop_reason'], 'maximum_speed')
        self.assertTrue(report['segments'][0]['auto_speedup_attempts'][0]['speed_capped'])

    def test_speed_recommendations_saved_below_overlap_warning_threshold(self):
        import numpy as np
        self.prepared = lambda text: text
        self.document['segments'] = [
            {'id': 's1', 'start': 0, 'end': 1, 'text': 'First.', 'speaker_id': 0},
            {'id': 's2', 'start': 1, 'end': 3, 'text': 'Last.', 'speaker_id': 1}]
        lengths = iter([101, 100])
        def generate(_self, text, **kwargs):
            return np.zeros(next(lengths), dtype=np.float32)
        backend = self.synthesis.resolve_synthesis.return_value[1]
        with patch.object(backend, 'synthesize', generate):
            report, errors = self.run_synthesis()
        self.assertFalse(report['overlap_diagnostics']['threshold_exceeded'])
        self.assertIn('To reduce overruns, try --speed 1.01', errors)
        self.assertNotIn('Initial overruns:', errors)
        self.assertNotIn('Final overruns:', errors)
        self.assertNotIn('Estimated faster setting:', errors)
        log = self.args.result_audio.with_suffix('.warnings.log').read_text(encoding='utf-8')
        self.assertIn('SYNTHESIS_SPEED_RECOMMENDATION', log)
        self.assertIn('The median estimate suggests --speed 1.01', log)
        self.assertEqual(report['window_overrun_diagnostics']['recommendations']['passage_count'], 1)
        self.assertTrue(any(w['code'] == 'SYNTHESIS_SPEED_RECOMMENDATION'
                            for w in report['processing']['warnings']['synthesize']))

    def test_discovered_dictionary_is_applied_and_false_disables_it(self):
        from video_audio_translator.language_config import default_language_config_path
        self.document['source'] = {'path': str(self.root / 'film.mp4')}
        self.document['segments'][0]['text'] = 'М61'
        path = default_language_config_path(self.root / 'film.mp4')
        path.parent.mkdir()
        path.write_text(json.dumps({'schema_version': '1.0',
                                    'languages': {'ru': {'М61': 'эм шестьдесят один'}}}), encoding='utf-8')
        self.prepared = lambda text: text
        self.args.stop_on_prep_error = True
        self.run_synthesis()
        self.assertEqual(self.calls, ['эм шестьдесят один'])
        self.args.pronunciation_map = Path('false')
        with self.assertRaisesRegex(ValueError, 'UNSPOKEN_DIGITS'), redirect_stderr(io.StringIO()):
            self.synthesis.run_synthesis(self.args)
        self.assertEqual(len(self.calls), 1)

    def test_cleanup_reaches_engine_without_changing_input_and_updates_cache(self):
        from video_audio_translator.translation_cleanup import TranslationCleanup
        original = 'Пример / „текст'
        self.document['segments'][0]['text'] = original
        self.prepared = lambda text: text
        for separator in (',', ';'):
            rules = TranslationCleanup({'fixed': [
                {'search': '/', 'replace': separator, 'language': 'ru'},
                {'search': '„', 'replace': ''},
                {'search': 'текст', 'replace': 'WRONG LANGUAGE', 'language': 'uk'}]})
            with patch('video_audio_translator.translation_cleanup.TranslationCleanup.from_config', return_value=rules):
                self.run_synthesis()
            self.assertEqual(self.calls[-1], f'Пример {separator} текст')
            self.assertEqual(self.document['segments'][0]['text'], original)
            self.assertEqual(self.input.read_text(), 'original input')
        self.assertEqual(len(self.calls), 2)

    def test_warning_uses_actual_prepared_text_is_last_and_persists_on_cache_reuse(self):
        self.document['segments'][0]['synthesis_text'] = 'Подготовленный текст 456.'
        report, output = self.run_synthesis()
        self.assertEqual(self.calls, [self.prepared])
        warning = report['processing']['warnings']['synthesize'][0]
        self.assertEqual(warning['synthesis_text'], self.prepared)
        self.assertEqual(warning['tokens'], ['123.'])
        self.assertGreater(output.rfind('WARNING [UNSPOKEN_DIGITS]'), output.index('Noncritical synth engine output'))
        self.assertGreater(output.rfind('WARNING [UNSPOKEN_DIGITS]'), output.index('100%'))
        log = Path(report['speech_preparation_warning_log'])
        self.assertIn(self.prepared, log.read_text(encoding='utf-8'))
        report, output = self.run_synthesis()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(report['segments'][0]['reused'])
        self.assertIn('WARNING [UNSPOKEN_DIGITS]', output)
        self.assertEqual(self.input.read_text(encoding='utf-8'), 'original input')

    def test_numbers_removed_during_backend_preparation_do_not_warn(self):
        self.prepared = 'Сто двадцать три.'
        report, output = self.run_synthesis()
        self.assertEqual(report.get('processing', {}).get('warnings', {}).get('synthesize', []), [])
        self.assertNotIn('UNSPOKEN_DIGITS', output)
        self.assertIn('No remaining digits', (self.root / 'narration.warnings.log').read_text(encoding='utf-8'))

    def test_real_synthesis_report_inherits_upstream_and_replaces_own_old_warnings(self):
        from video_audio_translator.stage_warnings import warning_record
        upstream = warning_record('transcribe', 'LOW_CONFIDENCE', 'Review segment.', source_segment_ids=['s1'])
        self.document['processing'] = {'warnings': {'transcribe': [upstream], 'synthesize': [
            warning_record('synthesize', 'UNSPOKEN_DIGITS', 'Old resolved finding.')]}}
        self.prepared = 'Чистый текст.'
        report, output = self.run_synthesis()
        self.assertEqual(report['processing']['warnings']['transcribe'], [upstream])
        self.assertEqual(report['processing']['warnings']['synthesize'], [])
        self.assertNotIn('speech_preparation_warnings', report)
        self.assertIn('LOW_CONFIDENCE', output)

    def test_native_number_frontend_does_not_warn(self):
        self.settings['requires_spoken_numbers'] = False
        report, output = self.run_synthesis()
        self.assertEqual(report.get('processing', {}).get('warnings', {}).get('synthesize', []), [])
        self.assertNotIn('UNSPOKEN_DIGITS', output)
        self.assertFalse((self.root / 'narration.warnings.log').exists())

    def test_diagnostic_capability_change_does_not_invalidate_cached_audio(self):
        self.run_synthesis()
        self.settings['requires_spoken_numbers'] = False
        report, output = self.run_synthesis()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(report['segments'][0]['reused'])
        self.assertEqual(report.get('processing', {}).get('warnings', {}).get('synthesize', []), [])
        self.assertIn('not applicable', (self.root / 'narration.warnings.log').read_text(encoding='utf-8').split('=== Speech preparation check')[-1])

    def test_warning_log_failure_is_visible_after_success_and_report_keeps_details(self):
        with patch('video_audio_translator.synthesis_warnings.save_preparation_log', return_value='disk full'):
            report, output = self.run_synthesis()
        self.assertTrue(report['processing']['warnings']['synthesize'])
        self.assertIn('PREPARATION_LOG_WRITE_FAILED', output)
        self.assertIn('disk full', output)
        self.assertTrue(self.args.result_audio.exists())

    def whole_movie_with_late_error(self):
        self.document['segments'] = [
            {'id': f's{index}', 'start': 10 * index, 'end': 10 * index + 2,
             'text': 'Последний текст 123.' if index == 3 else 'Чистый текст.'}
            for index in range(1, 4)]
        self.prepared = lambda text: text

    def test_default_stop_blocks_whole_movie_before_engine_or_audio_creation(self):
        self.whole_movie_with_late_error()
        self.args.stop_on_prep_error = True
        with patch.object(self.synthesis, 'AudioWriter') as writer, redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(ValueError, r'Synthesis was not started'):
                self.synthesis.run_synthesis(self.args)
        writer.assert_not_called()
        self.assertEqual(self.constructed, 0)
        self.assertEqual(self.calls, [])
        self.assertEqual(len(self.preparation_batches), 1)
        self.assertEqual(len(self.preparation_batches[0]), 3)
        self.assertFalse((self.root / 'narration.m4a').exists())
        self.assertFalse((self.root / 'narration.clips').exists())
        log = (self.root / 'narration.warnings.log').read_text(encoding='utf-8')
        self.assertIn('ERROR [UNSPOKEN_DIGITS]', log)
        self.assertIn('s3', log)
        self.assertIn('Synthesis blocked', log)

    def test_preview_still_checks_later_unrendered_movie_text(self):
        self.whole_movie_with_late_error()
        self.args.max_segments = 1
        self.args.stop_on_prep_error = True
        with redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(ValueError, r'First affected passage: 3'):
                self.synthesis.run_synthesis(self.args)
        self.assertEqual(self.constructed, 0)
        self.assertEqual(len(self.preparation_batches[0]), 3)

    def test_false_allows_preview_after_whole_movie_preparation_and_logs_late_error(self):
        self.whole_movie_with_late_error()
        self.args.max_segments = 1
        report, output = self.run_synthesis()
        self.assertEqual(self.calls, ['Чистый текст.'])
        self.assertEqual(len(self.preparation_batches[0]), 3)
        self.assertEqual(report['processing']['warnings']['synthesize'][0]['source_segment_ids'], ['s3'])
        self.assertEqual(report['speech_preparation_check'], {'scope': 'complete_selected_input',
                         'prepared_passages': 3, 'rendered_passages': 1, 'stop_on_prep_error': False})

    def test_cached_audio_is_not_even_read_when_preparation_gate_fails(self):
        self.run_synthesis()
        original_audio = self.args.result_audio.read_bytes()
        original_report = self.args.result_json.read_bytes()
        self.args.stop_on_prep_error = True
        with patch.object(self.synthesis, 'read_clip') as read, redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(ValueError, 'Speech preparation failed'):
                self.synthesis.run_synthesis(self.args)
        read.assert_not_called()
        self.assertEqual(self.constructed, 1)
        self.assertEqual(self.args.result_audio.read_bytes(), original_audio)
        self.assertEqual(self.args.result_json.read_bytes(), original_report)

    def test_stop_flag_does_not_change_cache_identity_for_clean_text(self):
        self.prepared = 'Чистый текст.'
        self.run_synthesis()
        self.args.stop_on_prep_error = True
        report, output = self.run_synthesis()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(report['segments'][0]['reused'])

    def test_invalid_backend_preparation_always_stops_and_logs_before_inference(self):
        self.whole_movie_with_late_error()
        def prepare(text):
            if '123' in text:
                raise ValueError('Unsupported symbols in the last passage.')
            return text
        self.prepared = prepare
        with redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(ValueError, 'Unsupported symbols in the last passage'):
                self.synthesis.run_synthesis(self.args)
        self.assertEqual(self.constructed, 0)
        self.assertEqual(self.calls, [])
        log = (self.root / 'narration.warnings.log').read_text(encoding='utf-8')
        self.assertIn('ERROR [PREPARATION_ERROR]', log)
        self.assertIn('Synthesis was not started', log)


class PreparationFlagTests(unittest.TestCase):
    def test_default_bare_and_explicit_false_for_standalone_and_run(self):
        from video_audio_translator.cli import build_parser
        parser = build_parser(use_config_defaults=False)
        for command in ('synthesize', 'run'):
            invocation = [command, '--input', 'input.json'] + (['--target-language', 'en'] if command == 'run' else [])
            self.assertTrue(parser.parse_args(invocation).stop_on_prep_error)
            self.assertTrue(parser.parse_args([*invocation, '--stop-on-prep-error']).stop_on_prep_error)
            self.assertFalse(parser.parse_args([*invocation, '--stop-on-prep-error=false']).stop_on_prep_error)

    def test_project_default_inheritance_explicit_override_and_gui_page(self):
        from video_audio_translator.cli import build_parser
        from video_audio_translator.backend_registry import set_config_sources, reset_config_sources
        from video_audio_translator.cli_defaults import command_parsers
        from video_audio_translator.gui_commands import pipeline_page
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            project = Path(directory) / 'project.json'
            project.write_text(json.dumps({'defaults': {'synthesize': {'stop-on-prep-error': False}}}), encoding='utf-8')
            token = set_config_sources(None, project, ('arguments', 'metadata', 'project', 'global'))
            try:
                invocation = ['run', '--input', 'input.json', '--target-language', 'en', '--project-config', str(project)]
                parser = build_parser(invocation=invocation)
                self.assertFalse(parser.parse_args(['synthesize']).stop_on_prep_error)
                self.assertFalse(parser.parse_args(invocation).stop_on_prep_error)
                self.assertTrue(parser.parse_args([*invocation, '--stop-on-prep-error']).stop_on_prep_error)
                action = next(action for action in command_parsers(parser)['run']._actions if action.dest == 'stop_on_prep_error')
                self.assertEqual(pipeline_page(action), 'synthesize')
            finally:
                reset_config_sources(token)


class PreparedSileroTests(unittest.TestCase):
    def test_prepared_path_does_not_repeat_number_preparation(self):
        import numpy as np
        from contextlib import nullcontext
        from types import SimpleNamespace
        from unittest.mock import Mock
        from video_audio_translator.backends.silero import SileroBackend
        backend = SileroBackend.__new__(SileroBackend)
        backend.voice, backend.catalog, backend.speed = 'eugene', ['eugene'], 1.0
        backend.limit, backend.settings, backend.configuration = 800, {}, {}
        backend.torch = SimpleNamespace(inference_mode=nullcontext)
        samples = np.zeros(10, dtype=np.float32)
        audio = Mock()
        audio.detach.return_value.cpu.return_value.numpy.return_value = samples
        backend.engine = SimpleNamespace(speakers=['eugene'], apply_tts=Mock(return_value=audio))
        with patch.object(SileroBackend, 'prepare_text', side_effect=AssertionError('prepared twice')), \
                patch('video_audio_translator.backends.silero.native_call', side_effect=lambda config, op, values, settings: values), \
                patch('video_audio_translator.backends.silero.change_tempo', side_effect=lambda values, rate, speed: values):
            result = backend.synthesize_prepared('Сто двадцать три.')
        self.assertEqual(len(result), len(samples))
        self.assertEqual(backend.engine.apply_tts.call_args.kwargs['text'], 'Сто двадцать три.')


class PipelineWarningSummaryTests(unittest.TestCase):
    def test_pipeline_repeats_synthesis_warning_after_final_completion(self):
        from video_audio_translator.cli import build_parser
        from video_audio_translator.pipeline import run_pipeline
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            translated = root / 'film.en.json'
            translated.write_text(json.dumps({'schema_version': '1.0', 'language': 'en', 'segments': [
                {'id': 's1', 'start': 0, 'end': 2, 'text': 'Test.'}]}), encoding='utf-8')
            invocation = ['run', '--input', str(root / 'film.mp4'), '--output', str(translated),
                          '--target-language', 'en', '--device', 'cpu', '--skip', 'validate-config',
                          '--skip', 'transcribe', '--skip', 'translate', '--skip', 'mux']
            parser = build_parser(use_config_defaults=False)
            args = parser.parse_args(invocation)
            args.invocation = invocation
            from video_audio_translator.stage_warnings import warning_record
            warning = warning_record('synthesize', 'UNSPOKEN_DIGITS', 'test summary with log path.')
            def run(stage, parser):
                self.assertEqual(stage.command, 'synthesize')
                self.assertTrue(stage.stop_on_prep_error)
                stage.result_audio = root / 'narration.m4a'
                stage.result_warnings = {'synthesize': [warning]}
                print('Synth engine output', file=sys.stderr)
                return 0
            errors = io.StringIO()
            with patch('video_audio_translator.pipeline.run_stage_in_worker', side_effect=lambda *args: cli_module.run(*args)), patch('video_audio_translator.cli.run', side_effect=run), \
                    patch('video_audio_translator.pipeline_state.PipelineState.record'), \
                    patch('video_audio_translator.pipeline.ensure_dependencies'), \
                    redirect_stdout(io.StringIO()), redirect_stderr(errors):
                self.assertEqual(run_pipeline(args, parser), 0)
            self.assertIn('UNSPOKEN_DIGITS', errors.getvalue())
            self.assertGreater(errors.getvalue().rfind('UNSPOKEN_DIGITS'), errors.getvalue().index('Complete'))
