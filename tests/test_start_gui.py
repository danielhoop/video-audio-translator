"""One-click launcher's setup and offline repeat-start behavior, without downloads."""

import importlib.util
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("launcher_bootstrap", Path(__file__).resolve().parents[1] / "start_gui.py")
bootstrap = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bootstrap)


class LauncherTests(unittest.TestCase):
    def test_complete_environment_opens_gui_without_pip_or_network(self):
        with patch.object(bootstrap.sys, "prefix", str(bootstrap.VENV)), \
             patch.object(bootstrap, "check_tk"), \
             patch.object(bootstrap, "missing_requirements", return_value=[]), \
             patch.object(bootstrap, "project_is_installed", return_value=True), \
             patch.object(bootstrap.subprocess, "call", return_value=0) as call:
            self.assertEqual(bootstrap.main(["media/movie.mp4"]), 0)
            call.assert_called_once_with([bootstrap.sys.executable, "-m", "video_audio_translator.gui", "media/movie.mp4"], cwd=bootstrap.ROOT)

    def test_missing_libraries_installed_before_gui_in_same_environment(self):
        with patch.object(bootstrap.sys, "prefix", str(bootstrap.VENV)), \
             patch.object(bootstrap, "check_tk"), \
             patch.object(bootstrap, "missing_requirements", side_effect=[["Pillow>=11,<13"], []]), \
             patch.object(bootstrap, "project_is_installed", return_value=True), \
             patch.object(bootstrap.subprocess, "call", return_value=0), \
             patch.object(bootstrap.subprocess, "check_call") as install:
            self.assertEqual(bootstrap.main([]), 0)
            self.assertEqual(install.call_args_list[0].args[0], [bootstrap.sys.executable, "-m", "pip", "install", "Pillow>=11,<13"])
            self.assertIn("--no-deps", install.call_args_list[1].args[0])

    def test_install_failure_does_not_launch_gui(self):
        with patch.object(bootstrap.sys, "prefix", str(bootstrap.VENV)), \
             patch.object(bootstrap, "check_tk"), \
             patch.object(bootstrap, "missing_requirements", return_value=["Pillow"]), \
             patch.object(bootstrap.subprocess, "call", return_value=0) as call, \
             patch.object(bootstrap.subprocess, "check_call", side_effect=subprocess.CalledProcessError(1, "pip")):
            self.assertEqual(bootstrap.main([]), 1)
            self.assertNotIn("video_audio_translator.gui", str(call.call_args_list))

    def test_project_requirements_include_optional_engines_and_build_tools(self):
        extras, requirements = bootstrap.project_requirements()
        self.assertNotIn("gpu", extras)
        self.assertIn("translation", extras)
        self.assertIn("video-text", extras)
        self.assertIn("piper", extras)
        self.assertIn("wheel", requirements)
        self.assertIn("setuptools>=68", requirements)

    def test_existing_environment_is_reused_from_another_interpreter(self):
        with patch.object(bootstrap.sys, "prefix", str(bootstrap.ROOT)), \
             patch.object(bootstrap.subprocess, "call", return_value=0) as call:
            self.assertEqual(bootstrap.main(["--global-config", "custom.json"]), 0)
            argv = call.call_args.args[0]
            self.assertIn(".venv", argv[0])
            self.assertEqual(argv[-2:], ["--global-config", "custom.json"])


if __name__ == "__main__":
    unittest.main()
