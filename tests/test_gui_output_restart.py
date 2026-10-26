"""Output windows restart finished processes without discarding output or logs."""

import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from video_audio_translator.gui import OutputWindow


class OutputRestartTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name)
        self.launcher = SimpleNamespace(root=self.root, closed=False,
                                       selection=tk.StringVar(value=''), runs=[])
        self.history = patch('video_audio_translator.gui_history.history_directory', return_value=self.path)
        self.history.start()

    def tearDown(self):
        for output in list(self.launcher.runs):
            if not output.runner.finished.is_set():
                output.runner.stop()
                output.runner.finished.wait(5)
            output._destroy()
        self.root.destroy()
        self.history.stop()
        self.folder.cleanup()

    def wait_for(self, condition):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            self.root.update()
            if condition():
                return
            time.sleep(0.01)
        self.fail('Output window did not reach the expected state')

    def create(self, script, log=None):
        output = OutputWindow(self.launcher, [sys.executable, '-u', '-c', script, 'test-command'], self.path, log)
        output.window.withdraw()
        self.launcher.runs.append(output)
        return output

    def test_completed_and_failed_commands_restart_in_place_with_preserved_logs(self):
        for code in (0, 7):
            with self.subTest(exit_code=code):
                log = self.path / f'command-{code}.log'
                output = self.create(f"print('run output'); raise SystemExit({code})", log)
                window = output.window
                self.wait_for(lambda: output.stop_button['text'] == 'Start command')
                self.assertIn('Completed successfully' if code == 0 else 'Failed', output.status['text'])
                original = output.text.get('1.0', 'end-1c')
                disk = log.read_bytes()
                occupied = log.with_name(f'{log.stem}.restart-1.log')
                occupied.write_text('preserve this existing file', encoding='utf-8')
                first_runner = output.runner
                output.stop_button.invoke()
                self.assertIs(output.window, window)
                self.assertIsNot(output.runner, first_runner)
                self.assertEqual(output.stop_button['text'], 'Stop command')
                running = output.runner
                output.restart()  # A second restart cannot start a concurrent child.
                self.assertIs(output.runner, running)
                self.wait_for(lambda: output.stop_button['text'] == 'Start command')
                text = output.text.get('1.0', 'end-1c')
                self.assertTrue(text.startswith(original))
                self.assertIn('Restarting command', text)
                self.assertEqual(text.count('\nrun output\n'), 2)
                self.assertEqual(log.read_bytes(), disk)
                self.assertEqual(occupied.read_text(encoding='utf-8'), 'preserve this existing file')
                self.assertIn('run output', log.with_name(f'{log.stem}.restart-2.log').read_text(encoding='utf-8'))
                output.close()

    def test_stopped_command_can_restart_and_stop_again(self):
        output = self.create("import time; print('ready'); time.sleep(30)")
        self.wait_for(lambda: '\nready\n' in output.text.get('1.0', 'end-1c'))
        output.stop_button.invoke()
        self.wait_for(lambda: output.stop_button['text'] == 'Start command')
        self.assertIn('Stopped', output.status['text'])
        output.stop_button.invoke()
        self.wait_for(lambda: output.text.get('1.0', 'end-1c').count('\nready\n') == 2)
        output.stop_button.invoke()
        self.wait_for(lambda: output.stop_button['text'] == 'Start command')
        self.assertIn('Stopped', output.status['text'])


if __name__ == '__main__':
    unittest.main()
