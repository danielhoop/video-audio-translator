"""Launcher input works across commands and inherited setup restart pipes."""
import json
import queue
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from video_audio_translator.gui_process import CommandProcess
from video_audio_translator.interaction import GUI_INPUT_ENV, PROMPT_PREFIX, read_input


class GuiInputTests(unittest.TestCase):
    def run_child(self, code, answers):
        runner = CommandProcess([sys.executable, "-u", "-c", code], Path.cwd(), interactive=True)
        runner.start()
        prompts, output = [], []
        try:
            while True:
                kind, value = runner.events.get(timeout=15)
                if kind == "prompt":
                    prompts.append(value)
                    runner.respond(answers[len(prompts) - 1])
                elif kind == "output":
                    output.append(value)
                else:
                    self.assertEqual((kind, value), ("exit", 0), ''.join(output))
                    break
        finally:
            if not runner.finished.wait(2):
                runner.stop()
                runner.finished.wait(5)
        return prompts, ''.join(output)

    def test_overwrite_approval_decline_cancel_and_explicit_setting(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "existing.json"
            source.write_text("original", encoding="utf-8")
            code = ("from pathlib import Path; from video_audio_translator.output import confirm_overwrite, OperationCancelled; "
                    f"p = Path({str(source)!r})\n"
                    "try:\n print('APPROVED', confirm_overwrite((p,), None))\n"
                    "except OperationCancelled:\n print('DECLINED')\n")
            for answer in ("y", "n", None):
                prompts, output = self.run_child(code, [answer])
                self.assertEqual(len(prompts), 1)
                self.assertIn(str(source), output)
                self.assertIn("APPROVED True" if answer == "y" else "DECLINED", output)
                self.assertEqual(source.read_text(encoding="utf-8"), "original")
            prompts, output = self.run_child(code.replace('None)', 'True)'), [])
            self.assertEqual(prompts, [])

    def test_multiple_prompts_unicode_and_restart_child(self):
        child = "from video_audio_translator.interaction import read_input; print('CHILD', read_input('Choice: '))"
        code = ("import subprocess, sys; from video_audio_translator.interaction import read_input; "
                "print('FIRST', read_input('Download? [y/N] ')); "
                f"sys.exit(subprocess.run([sys.executable, '-u', '-c', {child!r}]).returncode)")
        prompts, output = self.run_child(code, ['yes', 'Grüezi'])
        self.assertEqual(prompts, ['Download? [y/N] ', 'Choice: '])
        self.assertIn('FIRST yes', output)
        self.assertIn('CHILD Grüezi', output)
        self.assertNotIn(PROMPT_PREFIX, output)

    def test_fragmented_prompt_transport(self):
        runner = CommandProcess([], Path.cwd(), interactive=True)
        data = 'context\n' + PROMPT_PREFIX + json.dumps('Question?') + '\n'
        for char in data:
            runner._emit_output(char)
        self.assertEqual(runner.events.get_nowait(), ('output', 'context\n'))
        self.assertEqual(runner.events.get_nowait(), ('prompt', 'Question?'))

    def test_dependency_setup_asks_without_installing_on_decline(self):
        code = ("from video_audio_translator.dependencies import install_packages, DependencyError\n"
                "try:\n install_packages(['example-package'], None)\n"
                "except DependencyError:\n print('SETUP DECLINED')\n")
        prompts, output = self.run_child(code, ['n'])
        self.assertIn('Install these dependencies', prompts[0])
        self.assertIn('SETUP DECLINED', output)

    def test_stop_while_waiting_for_answer(self):
        runner = CommandProcess([sys.executable, '-u', '-c',
                                 "from video_audio_translator.interaction import read_input; read_input('Wait?')"],
                                Path.cwd(), interactive=True)
        runner.start()
        try:
            while runner.events.get(timeout=15)[0] != 'prompt':
                pass
        finally:
            runner.stop()
        self.assertTrue(runner.finished.wait(10))

    def test_terminal_input_and_gui_error_pause(self):
        with patch.dict('os.environ', {GUI_INPUT_ENV: ''}), patch('builtins.input', return_value='answer') as terminal:
            self.assertEqual(read_input('Question'), 'answer')
            terminal.assert_called_once_with('Question')
        from video_audio_translator.dependencies import pause_on_error
        with patch.dict('os.environ', {GUI_INPUT_ENV: '1'}), patch('builtins.input') as terminal:
            pause_on_error('auto')
            terminal.assert_not_called()

    def test_gui_routes_answer_and_cancellation(self):
        from video_audio_translator.gui import OutputWindow
        for answer in ('y', None):
            window = OutputWindow.__new__(OutputWindow)
            window.text, window.runner, window.status, window.window, window.append = [Mock() for _ in range(5)]
            window.text.get.return_value = 'Existing output: example.json'
            with patch('tkinter.simpledialog.askstring', return_value=answer) as dialog:
                window.answer_prompt('Replace?')
            self.assertIn('example.json', dialog.call_args.args[1])
            window.runner.respond.assert_called_once_with(answer)
