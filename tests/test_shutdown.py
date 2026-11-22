import unittest
import argparse
from unittest.mock import patch

from video_audio_translator.cli import build_parser, _main_impl
from video_audio_translator.shutdown import shutdown_delay


class ShutdownTests(unittest.TestCase):
    def test_values_and_bare_flag(self):
        parser = build_parser(use_config_defaults=False)
        for value, expected in [('true', 300), ('false', None), ('0', 0), ('300', 300)]:
            self.assertEqual(parser.parse_args(['validate-config', '--shutdown-on-success', value]).shutdown_on_success, expected)
        self.assertEqual(parser.parse_args(['validate-config', '--shutdown-on-success']).shutdown_on_success, 300)
        with self.assertRaises(argparse.ArgumentTypeError):
            shutdown_delay('-1')

    def test_only_success_schedules_once(self):
        with patch('video_audio_translator.cli.run', return_value=0), \
             patch('video_audio_translator.shutdown.schedule_shutdown') as shutdown:
            self.assertEqual(_main_impl(['validate-config', '--shutdown-on-success', '0'], None), 0)
            shutdown.assert_called_once_with(0)
        with patch('video_audio_translator.cli.run', return_value=1), \
             patch('video_audio_translator.shutdown.schedule_shutdown') as shutdown:
            self.assertEqual(_main_impl(['validate-config', '--shutdown-on-success'], None), 1)
            shutdown.assert_not_called()

    def test_windows_command(self):
        from video_audio_translator.shutdown import schedule_shutdown
        with patch('video_audio_translator.shutdown.os.name', 'nt'), \
             patch('video_audio_translator.shutdown.subprocess.run') as run:
            schedule_shutdown(300)
            run.assert_called_once_with(['shutdown', '/s', '/t', '300'], check=True)
