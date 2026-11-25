import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video_audio_translator import cli
from video_audio_translator.backend_registry import read_config, resolve_project_config


class ProjectConfigDefaultTests(unittest.TestCase):
    def test_ocr_merge_worker_count_uses_local_default_over_global(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / 'project.json'
            project.write_text('{"defaults":{"translate-video-text":{"ocr-merge-workers":2}}}')
            global_path = Path(directory) / 'global.json'
            global_path.write_text('{"defaults":{"translate-video-text":{"ocr-merge-workers":6}}}')

            def inspect(invocation, selected_global):
                parser = cli.build_parser(selected_global, invocation=invocation)
                self.assertEqual(parser.parse_args(['translate-video-text']).ocr_merge_workers, 2)
                self.assertEqual(parser.parse_args(['translate-video-text', '--ocr-merge-workers', '1']).ocr_merge_workers, 1)
                return 0

            with patch.object(cli, '_main_impl', side_effect=inspect):
                self.assertEqual(cli.main(['run', '--global-config', str(global_path),
                                           '--project-config', str(project)]), 0)

    def test_cli_loads_default_project_and_inherits_global(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / 'project.json'
            project.write_text(json.dumps({'defaults': {'translate': {'backend': 'codex'}}}))
            global_path = root / 'global.json'
            global_path.write_text(json.dumps({
                'config': {'project_default': str(project)},
                'defaults': {'translate': {'target-language': 'en'}},
            }))

            def inspect(invocation, selected_global):
                parser = cli.build_parser(selected_global, invocation=invocation)
                args = parser.parse_args(invocation)
                self.assertEqual(args.backend, 'codex')
                self.assertEqual(args.target_language, 'en')
                self.assertEqual(args.project_config_path, project)
                self.assertIn('codex', read_config(selected_global)['backends']['translate'])
                return 0

            with patch.object(cli, '_main_impl', side_effect=inspect):
                self.assertEqual(cli.main(['translate', '--global-config', str(global_path)]), 0)

    def test_explicit_path_wins_even_if_missing(self):
        self.assertEqual(resolve_project_config(None, Path('missing-explicit.json')),
                         Path('missing-explicit.json'))

    def test_missing_default_and_disabled_default(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / 'global.json'
            for value in (str(Path(directory) / 'missing.json'), None):
                config.write_text(json.dumps({'config': {'project_default': value}}))
                self.assertIsNone(resolve_project_config(config))

    def test_relative_default_resolves_against_cwd(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            project = Path(directory) / 'project.json'
            project.write_text('{}')
            relative = project.relative_to(Path.cwd())
            config = Path(directory) / 'global.json'
            config.write_text(json.dumps({'config': {'project_default': str(relative)}}))
            self.assertEqual(resolve_project_config(config), relative)

    def test_invalid_default_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / 'global.json'
            config.write_text('{"config": {"project_default": 123}}')
            with self.assertRaisesRegex(ValueError, 'project_default'):
                resolve_project_config(config)
