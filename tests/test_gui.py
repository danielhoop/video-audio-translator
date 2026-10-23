"""Separate desktop launcher's command fidelity, discovery and process boundaries."""

import json
import queue
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from video_audio_translator.gui_commands import (PIPELINE_STEPS, actions, command_arguments,
    display_command, parsers, pipeline_page, process_command, validate_arguments, values_from_arguments)
from video_audio_translator.gui_discovery import classify, discover, suggestions
from video_audio_translator.gui_history import history_directory, read_history, record_call
from video_audio_translator.gui_process import CommandProcess


class CommandTests(unittest.TestCase):
    def test_literal_repeated_values_boolean_aliases_and_unicode(self):
        parser = parsers()["transcribe"]
        values = {"input": "C:/O'Brien/My video & text.mp4", "language": "de", "vad": "false",
                  "backend_option": 'initial_prompt=Grüezi Welt\nbeam_size=3', "overwrite": "false",
                  "initial_prompt": "--literal text"}
        arguments = command_arguments("transcribe", values, parser)
        ns = validate_arguments(arguments)
        self.assertEqual(str(ns.input).replace("\\", "/"), values["input"])
        self.assertEqual(ns.language, "de")
        self.assertFalse(ns.vad)
        self.assertFalse(ns.overwrite)
        self.assertEqual(ns.initial_prompt, "--literal text")
        self.assertEqual(ns.backend_option, ['initial_prompt=Grüezi Welt', 'beam_size=3'])
        self.assertIn("O''Brien", display_command(process_command(arguments), windows=True))

    def test_all_pipeline_options_have_a_page(self):
        parser = parsers()["run"]
        pages = {pipeline_page(action) for action in actions(parser)}
        self.assertLessEqual(pages, {"general", *PIPELINE_STEPS})
        args = command_arguments("run", {"input": "movie.mp4", "target_language": "en",
            "skip": "transcribe\nprepare-speech", "transcription_output": "movie.de.json",
            "device": "cpu", "synthesis_device": "cuda"}, parser)
        ns = validate_arguments(args)
        self.assertEqual(ns.skip, ["transcribe", "prepare-speech"])
        self.assertEqual(ns.device, "cpu")
        self.assertEqual(ns.synthesis_device, "cuda")

    def test_required_target_and_numeric_validation(self):
        with self.assertRaises(ValueError):
            validate_arguments(["run", "--input=movie.mp4"])
        with self.assertRaises(ValueError):
            validate_arguments(["synthesize", "--input=x.json", "--speed=oops"])

    def test_configured_defaults_and_explicit_repeated_replacement(self):
        from video_audio_translator.backend_registry import read_config
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "config.json")
            config = read_config(None)
            config["defaults"]["translate"]["target-language"] = "en"
            config["defaults"]["translate"]["backend-option"] = ["num_beams=2"]
            path.write_text(json.dumps(config), encoding="utf-8")
            parser = parsers(path)["translate"]
            self.assertEqual(parser.get_default("target_language"), "en")
            args = command_arguments("translate", {"input": "source.json", "backend_option": "num_beams=4",
                "config_path": str(path)}, parser)
            ns = validate_arguments(args, path)
            self.assertEqual(ns.target_language, "en")
            self.assertEqual(ns.backend_option, ["num_beams=4"])

    def test_review_handoff_keeps_existing_cli_entry(self):
        parser = parsers()["review-video-text"]
        args = command_arguments("review-video-text", {"input": "visual.json", "dictionary_check": "false"}, parser)
        self.assertEqual(process_command(args)[3:5], ["video_audio_translator", "review-video-text"])
        self.assertFalse(validate_arguments(args).dictionary_check)
        self.assertIsNone(validate_arguments(["review-video-text"]).input)


class DiscoveryTests(unittest.TestCase):
    def test_classification_ranking_nested_generated_folder_and_exclusions(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            media = root / "movie.mp4"
            media.touch()
            generated = root / "movie_generated"
            generated.mkdir()
            def write(name, data):
                path = generated / name
                path.write_text(json.dumps(data), encoding="utf-8")
                return path
            base = {"schema_version": "1.0", "source": {"path": str(media)}, "segments": [], "language": "de"}
            original = write("movie.de.json", base)
            translated = write("movie.en.json", {**base, "original_transcription": base, "language": "en"})
            write("movie.en.voices.json", {**base, "task": "synthesize"})
            visual = write("movie.visual.en.json", {"kind": "visual-text", "stage": "translated", "tracks": []})
            write("config.json", {"models": {}})
            (generated / "movie.en.voices.m4a").touch()
            (generated / "movie.de.srt").touch()
            clips = generated / "movie.en.voices.clips"
            clips.mkdir()
            (clips / "a.flac").touch()
            inventory = discover(media)
            self.assertEqual(len(inventory.candidates), 6)
            self.assertEqual(suggestions(inventory, "transcript", media)[0].path, original)
            self.assertEqual(suggestions(inventory, "speech-text", media, language="en")[0].path, translated)
            self.assertEqual(suggestions(inventory, "visual-translated", media)[0].path, visual)
            self.assertIsNone(classify(generated / "movie.en.voices.json"))

    def test_invalid_json_and_scan_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "bad.json").write_text("[]", encoding="utf-8")
            (root / "bad2.json").write_text("{", encoding="utf-8")
            self.assertFalse(discover(root).candidates)
            self.assertTrue(discover(root, limit=1).limited)


class HistoryTests(unittest.TestCase):
    def test_windows_and_xdg_state_locations(self):
        root = Path.home()
        self.assertEqual(history_directory(windows=True, environment={"LOCALAPPDATA": str(root / "appdata")}),
                         root / "appdata" / "VideoAudioTranslator")
        self.assertEqual(history_directory(windows=False, environment={"XDG_STATE_HOME": str(root / "state")}),
                         root / "state" / "video-audio-translator")
        self.assertEqual(history_directory(windows=False, environment={"XDG_STATE_HOME": "relative"}, home=root),
                         root / ".local" / "state" / "video-audio-translator")

    def test_history_text_lines_and_exact_settings_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            parser = parsers()["run"]
            values = {"input": "O'Brien & Grüezi.mp4", "target_language": "en", "vad": "false",
                      "skip": "transcribe\nprepare-speech", "synthesis_backend_option": 'a={"x": "hello world"}\nb=2',
                      "initial_prompt": "line one\nline two"}
            arguments = command_arguments("run", values, parser)
            record_call(process_command(arguments), Path.cwd(), folder)
            self.assertEqual(len(Path(folder, "command-history.txt").read_text(encoding="utf-8").splitlines()), 1)
            history = read_history(folder)
            self.assertEqual(history[0]["argv"][4:], arguments)
            restored = values_from_arguments(history[0]["argv"][4:], parser)
            self.assertEqual(command_arguments("run", restored, parser), arguments)
            with Path(folder, "command-history.jsonl").open("a", encoding="utf-8") as handle:
                handle.write('broken\n[]\n{"version": 42}\n')
            self.assertEqual(len(read_history(folder)), 1)

    def test_only_started_processes_enter_history(self):
        with tempfile.TemporaryDirectory() as folder:
            runner = CommandProcess(process_command(["validate-config", "--pause-on-error=never"]),
                                    Path.cwd(), history_path=folder)
            runner.start()
            ProcessTests().collect(runner)
            self.assertEqual(read_history(folder)[0]["argv"][4], "validate-config")
            failed = CommandProcess(["does-not-exist"], Path.cwd(), history_path=folder)
            failed.start()
            ProcessTests().collect(failed)
            self.assertEqual(len(read_history(folder)), 1)


class ProcessTests(unittest.TestCase):
    def collect(self, runner, timeout=12):
        deadline = time.monotonic() + timeout
        events = []
        while time.monotonic() < deadline:
            try:
                item = runner.events.get(timeout=0.1)
                events.append(item)
                if item[0] in {"exit", "error"}:
                    return events
            except queue.Empty:
                pass
        self.fail("CLI child did not finish in time")

    def test_stdout_stderr_unicode_log_and_exit_status(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder, "output.log")
            runner = CommandProcess([sys.executable, "-u", "-c",
                "import sys; print('Grüezi'); print('problem', file=sys.stderr); sys.exit(7)"], folder, log)
            runner.start()
            events = self.collect(runner)
            self.assertEqual(events[-1], ("exit", 7))
            runner.finished.wait(2)
            output = "".join(value for kind, value in events if kind == "output")
            self.assertIn("Grüezi", output)
            self.assertIn("problem", output)
            with log.open(encoding="utf-8", newline="") as handle:
                self.assertEqual(handle.read(), output)

    def test_existing_log_does_not_start_child_or_overwrite_file(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder, "existing.log")
            log.write_text("keep", encoding="utf-8")
            runner = CommandProcess(["nonexistent-command"], folder, log)
            runner.start()
            self.assertEqual(self.collect(runner)[-1][0], "error")
            self.assertIsNone(runner.process)
            self.assertEqual(log.read_text(encoding="utf-8"), "keep")

    def test_cancellation_and_real_cli_validation(self):
        runner = CommandProcess([sys.executable, "-u", "-c", "import time; print('ready'); time.sleep(30)"], Path.cwd())
        runner.start()
        kind, value = runner.events.get(timeout=5)
        self.assertEqual(kind, "output")
        runner.stop()
        self.assertNotEqual(self.collect(runner)[-1][1], 0)
        runner = CommandProcess(process_command(["validate-config", "--pause-on-error=never"]), Path.cwd())
        runner.start()
        self.assertEqual(self.collect(runner, timeout=25)[-1], ("exit", 0))


class TkSmokeTests(unittest.TestCase):
    def test_actual_cli_from_form_output_log_history_and_reload(self):
        import tkinter as tk
        from video_audio_translator.gui import Launcher
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.withdraw()
        app = None
        try:
            with tempfile.TemporaryDirectory() as folder, patch(
                "video_audio_translator.gui_history.history_directory", return_value=Path(folder)
            ), patch("tkinter.messagebox.showerror", side_effect=AssertionError("Unexpected GUI error")):
                app = Launcher(root, SimpleNamespace(path=None, config=None, working_directory=Path.cwd()))
                app.open_command("validate-config")
                form = app.forms[-1]
                form.window.withdraw()
                form.log.set(str(Path(folder, "cli.log")))
                form.start()
                output = app.runs[-1]
                output.window.withdraw()
                deadline = time.monotonic() + 10
                while str(output.stop_button["state"]) != "disabled" and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertIn("Completed successfully", output.status["text"])
                self.assertIn("valid", output.text.get("1.0", "end").lower())
                output.runner.finished.wait(2)
                self.assertTrue(Path(folder, "cli.log").exists())
                entry = read_history(folder)[0]
                restored = app.load_history_entry(entry)
                restored.window.withdraw()
                self.assertEqual(restored.arguments(), form.arguments())
                restored.close()
                app.show_history()
                root.update_idletasks()
                output.close()
                form.close()
        finally:
            if app:
                app.close()
            else:
                root.destroy()

    def test_every_command_form_wizard_navigation_and_review_handoff(self):
        import tkinter as tk
        from video_audio_translator.gui import Launcher
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.withdraw()
        app = None
        try:
            app = Launcher(root, SimpleNamespace(path=None, config=None, working_directory=Path.cwd()))
            for command in app.command_parsers:
                app.open_command(command)
                form = app.forms[-1]
                form.window.withdraw()
                for _ in range(len(form.page_order) - 1):
                    form.next()
                self.assertEqual(form.page_order[form.index], "review")
                self.assertEqual(str(form.start_button["state"]), "normal")
                if command == "run":
                    form.skip["transcribe"].set(True)
                    form.sync_skip()
                    self.assertIn("--skip=transcribe", form.arguments())
                if command == "review-video-text":
                    self.assertEqual(form.start_button["text"], "Open existing review GUI")
                root.update_idletasks()
                form.close()
            values = {"input": "movie.mp4", "target_language": "fr", "skip": "transcribe\nsynthesize",
                      "translation_backend_option": "num_beams=2\nmax_new_tokens=123", "vad": "false"}
            arguments = command_arguments("run", values, app.command_parsers["run"])
            form = app.load_history_entry({"argv": process_command(arguments), "cwd": str(Path.cwd())})
            form.window.withdraw()
            self.assertEqual(form.arguments(), arguments)
            self.assertTrue(form.skip["transcribe"].get())
            widget = form.fields["translation_backend_option"][1]
            self.assertEqual(widget.get("1.0", "end-1c"), values["translation_backend_option"])
            form.close()
        finally:
            if app:
                app.close()
            else:
                root.destroy()


if __name__ == "__main__":
    unittest.main()
