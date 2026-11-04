"""Grouping launched without a terminal keeps overwrite approval and useful errors."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from video_audio_translator.cli import _main_impl, build_parser
from video_audio_translator.gui import CommandForm


class GroupCallbackTests(unittest.TestCase):
    def test_group_error_returns_failure_without_secondary_exception(self):
        with patch("video_audio_translator.cli.run", side_effect=ValueError("Output already exists")), \
             patch("video_audio_translator.dependencies.pause_on_error") as pause:
            self.assertEqual(_main_impl(["group-similar-frames", "--input=visual.json",
                                         "--pause-on-error=never"], None), 1)
            pause.assert_called_once_with("never")

