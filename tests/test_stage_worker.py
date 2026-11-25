"""Inference worker IPC, failure handling and fresh-process execution."""
import argparse
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from video_audio_translator.stage_worker import encode, decode, main, run_stage_in_worker, StageWorkerError


class StageWorkerTests(unittest.TestCase):
    def test_setup_restart_reenters_worker_instead_of_entire_pipeline(self):
        from video_audio_translator.dependencies import restart_with_gpu_libraries
        with patch.dict(os.environ, {'VIDEO_AUDIO_TRANSLATOR_STAGE_REQUEST': 'request.json',
                                    'VIDEO_AUDIO_TRANSLATOR_STAGE_RESULT': 'result.json'}), \
                patch('video_audio_translator.dependencies.subprocess.run', return_value=argparse.Namespace(returncode=0)) as execute:
            with self.assertRaises(SystemExit) as stopped:
                restart_with_gpu_libraries(['run', '--input', 'video.mp4'], setup_key='WORKER_TEST_SETUP')
        self.assertEqual(stopped.exception.code, 0)
        self.assertEqual(execute.call_args.args[0][1:],
                         ['-m', 'video_audio_translator.stage_worker', 'request.json', 'result.json'])

    def test_interrupt_waits_for_worker_exit_before_removing_ipc_files(self):
        process = Mock()
        process.wait.side_effect = [KeyboardInterrupt(), 0]
        process.poll.return_value = None
        with patch('video_audio_translator.stage_worker.subprocess.Popen', return_value=process):
            with self.assertRaises(KeyboardInterrupt):
                run_stage_in_worker(argparse.Namespace(command='synthesize'))
        process.terminate.assert_called_once()
        self.assertEqual(process.wait.call_count, 2)

    def test_typed_settings_round_trip_without_reserved_key_collisions(self):
        settings = {'path': Path('media/video.mp4'), 'flags': {'--device'}, 'sources': (None, Path('config.json')),
                    'model': {'kind': 'path', 'value': 'ordinary model text'}, 'enabled': False,
                    'vad_parameters': {'max_speech_duration_s': float('inf')}}
        self.assertEqual(decode(json.loads(json.dumps(encode(settings), allow_nan=False))), settings)

    def test_worker_restores_config_and_returns_results_with_restart_routing(self):
        from video_audio_translator.backend_registry import config_precedence, _CONFIG_SOURCES
        with tempfile.TemporaryDirectory() as folder:
            request, result = Path(folder)/'request.json', Path(folder)/'result.json'
            request.write_text(json.dumps(encode({'stage': {'command': 'synthesize', 'config_path': None},
                'config_sources': (None, None, ('metadata', 'arguments', 'project', 'global'))})), encoding='utf-8')
            def run(stage, parser):
                self.assertEqual(config_precedence()[0], 'metadata')
                self.assertEqual(os.environ['VIDEO_AUDIO_TRANSLATOR_STAGE_REQUEST'], str(request.resolve()))
                stage.result_audio = Path(folder)/'speech.m4a'
                stage.result_warnings = {'synthesize': []}
                return 0
            token = _CONFIG_SOURCES.set(None)
            try:
                with patch.dict(os.environ), patch('sys.argv', ['worker', str(request), str(result)]), \
                        patch('video_audio_translator.cli.run', side_effect=run):
                    self.assertEqual(main(), 0)
                response = decode(json.loads(result.read_text(encoding='utf-8')))
                self.assertEqual(response['results']['result_audio'], Path(folder)/'speech.m4a')
            finally:
                _CONFIG_SOURCES.reset(token)

    def test_fresh_worker_reports_failure_without_model_loading_or_parent_runtime(self):
        stage = argparse.Namespace(command='translate', config_path=None, input=None,
                                   target_language=None, list_backend_options=False, verbose=False)
        with self.assertRaises(StageWorkerError):
            run_stage_in_worker(stage)
        self.assertFalse(hasattr(stage, 'result_json'))
