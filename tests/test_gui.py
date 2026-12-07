"""Separate desktop launcher's command fidelity, discovery and process boundaries."""

import json
import queue
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from video_audio_translator.gui_commands import (PIPELINE_STEPS, actions, command_arguments,
    display_command, parsers, path_role, pipeline_page, process_command, validate_arguments, values_from_arguments)
from video_audio_translator.gui_discovery import classify, discover, suggestions
from video_audio_translator.gui_history import history_directory, read_history, record_call
from video_audio_translator.gui_process import CommandProcess


class CommandTests(unittest.TestCase):
    def test_assessment_and_review_use_json_suggestions_and_validate_languages(self):
        assessment = parsers()['assess-translation']
        inputs = {action.dest: action for action in actions(assessment)}
        self.assertEqual(path_role('assess-translation', inputs['input']), 'assessment-target')
        self.assertEqual(path_role('assess-translation', inputs['source_input']), 'translation-assessment')
        self.assertEqual(path_role('review-translation', next(action for action in actions(parsers()['review-translation'])
                                                           if action.dest == 'input')), 'translated')
        with self.assertRaisesRegex(ValueError, 'both comparison languages'):
            validate_arguments(['assess-translation', '--input=film.en.json'])
        namespace = validate_arguments(['assess-translation', '--input=film.en.json', '--source-language=de', '--target-language=en', '--omit-good'])
        self.assertTrue(namespace.omit_good)

    def test_prevention_input_uses_translated_json_role_and_json_file_picker(self):
        from unittest.mock import Mock
        from video_audio_translator.gui import CommandForm
        parser = parsers()['dictionary']
        action = next(action for action in actions(parser) if action.dest == 'input')
        self.assertEqual(path_role('dictionary', action), 'translated')
        form = CommandForm.__new__(CommandForm)
        form.command, form.cwd, form.window = 'dictionary', Path.cwd(), Mock()
        form.variables, form.auto_inputs = {'input': Mock()}, {}
        with patch('tkinter.filedialog.askopenfilename', return_value='film.ru.json') as browse:
            form.browse(action)
        self.assertEqual(browse.call_args.kwargs['filetypes'], [('Translated JSON', '*.json')])
        form.variables['input'].set.assert_called_once_with('film.ru.json')

    def test_cmd_display_uses_double_quotes_and_no_powershell_prefix(self):
        argv = ["C:/Program Files/Python/python.exe", "--input=O'Brien & Grüezi.mp4", "--from=1006"]
        self.assertEqual(display_command(argv, shell="cmd"),
                         '\"C:/Program Files/Python/python.exe\" \"--input=O\'Brien & Grüezi.mp4\" \"--from=1006\"')
        self.assertTrue(display_command(argv, shell="powershell").startswith("& '"))

    def test_mirror_dependencies_are_explained_before_launch(self):
        for option in ("--mirror-attributes", "--mirror-added-deleted-regions"):
            with self.subTest(option=option), self.assertRaisesRegex(ValueError, "For normal video processing, clear"):
                validate_arguments(["translate-video-text", "--input=movie.mp4", option])
        with self.assertRaisesRegex(ValueError, "also requires --mirror-attributes"):
            validate_arguments(["translate-video-text", "--input=source.json", "--output=destination.json",
                                "--mirror-back", "--mirror-added-deleted-regions"])
        namespace = validate_arguments(["translate-video-text", "--input=source.json", "--output=destination.json",
                                        "--mirror-back", "--mirror-attributes", "--mirror-added-deleted-regions"])
        self.assertTrue(namespace.mirror_added_deleted_regions)

    def test_output_fields_never_discover_existing_files(self):
        for command, parser in parsers().items():
            for action in actions(parser):
                if action.type is Path and (action.dest == "output" or action.dest.endswith("_output")):
                    with self.subTest(command=command, field=action.dest):
                        self.assertIsNone(path_role(command, action))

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
    def test_discovery_uses_names_without_opening_contents(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            names = ("film.de.transcript.json", "film.en.translation.1-2.json",
                     "film.de.visuals.json.gz", "film.en.visuals.json.review.sqlite", "film.fr.json")
            for name in names:
                (root / name).touch()
            with patch("pathlib.Path.open", side_effect=AssertionError("file content was opened")):
                inventory = discover(root)
            self.assertEqual({item.path.name for item in inventory.candidates}, set(names))
            legacy = root / "film.fr.json"
            self.assertIn(legacy, [item.path for item in suggestions(inventory, "transcript", root)])
            self.assertIn(legacy, [item.path for item in suggestions(inventory, "translated", root)])

    def test_review_command_help_uses_visual_json_input(self):
        from video_audio_translator.visual_review import ReviewWindow
        path = Path("reviewed.visual.en.json")
        window = SimpleNamespace(session=SimpleNamespace(path=path, document={
            "source_language": "de", "target_language": "en", "source": {"path": "film.mp4"}}),
            hide_tooltip=Mock(), text_dialog=Mock())
        ReviewWindow.translation_help(window)
        message = window.text_dialog.call_args.args[1]
        self.assertIn("--input", message)
        self.assertIn(str(path), message)
        self.assertNotIn("--ocr-output", message)
        self.assertNotIn("--skip ocr", message)

    def test_visual_stage_suggests_videos_and_visual_json_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            video, audio = root / "film.mp4", root / "audio.mp3"
            video.touch()
            audio.touch()
            source, translated = root / "film.visual.de.json", root / "film.visual.en.json"
            for path, stage in ((source, "ocr"), (translated, "translated")):
                path.write_text(json.dumps({"kind": "visual-text", "stage": stage, "tracks": []}), encoding="utf-8")
            (root / "transcript.json").write_text(json.dumps({"schema_version": "1.0", "segments": []}), encoding="utf-8")
            action = next(a for a in actions(parsers()["translate-video-text"]) if a.dest == "input")
            actual = {item.path for item in suggestions(discover(root), path_role("translate-video-text", action), root)}
            self.assertEqual(actual, {video, source, translated})

    def test_large_visual_json_is_discovered_without_filename_timestamp(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "movie.visual.de.json"
            with path.open("w", encoding="utf-8") as handle:
                json.dump({"kind": "visual-text", "stage": "ocr", "tracks": []}, handle)
                # Real visual review files can exceed the former 32 MiB cutoff.
                for _ in range(33):
                    handle.write(" " * (1024 * 1024))
            inventory = discover(root)
            self.assertEqual([item.path for item in suggestions(inventory, "visual", root)], [path])

    def test_compressed_visual_is_suggested_but_scan_checkpoint_is_not(self):
        import gzip
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            content = json.dumps({"kind": "visual-text", "stage": "ocr", "tracks": []}).encode()
            visual = root / "movie.de.visuals.json.gz"
            visual.write_bytes(gzip.compress(content))
            (root / "movie.de.visuals.ocr-scan.json.gz").write_bytes(gzip.compress(content))
            self.assertEqual([item.path for item in suggestions(discover(root), "visual", root)], [visual])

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
            original = write("movie.de.transcript.json", base)
            translated = write("movie.en.translation.json", {**base, "original_transcription": base, "language": "en"})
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
            prevention_input = next(action for action in actions(parsers()['dictionary']) if action.dest == 'input')
            self.assertEqual([item.path for item in suggestions(inventory, path_role('dictionary', prevention_input), media)], [translated])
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
    def test_repeated_command_keeps_only_newest_occurrence(self):
        with tempfile.TemporaryDirectory() as folder:
            argv = process_command(['validate-config'])
            record_call(argv, Path.cwd(), folder)
            original = read_history(folder)[0]
            with Path(folder, 'command-history.jsonl').open('a', encoding='utf-8') as handle:
                handle.write(json.dumps(original) + '\n')
            record_call(process_command(['check-gpu']), Path.cwd(), folder)
            record_call(argv, Path.cwd(), folder)
            entries = read_history(folder)
            self.assertEqual([entry['argv'][4] for entry in entries], ['validate-config', 'check-gpu'])
            self.assertNotEqual(entries[0]['started_at'], original['started_at'])
            self.assertEqual(len(Path(folder, 'command-history.txt').read_text(encoding='utf-8').splitlines()), 2)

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


class SettingsTests(unittest.TestCase):
    def test_default_project_folder_saved_selection_and_explicit_override(self):
        from video_audio_translator.gui_settings import working_directory, save_working_directory
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            state = base / "state"
            media = base / "media"
            self.assertEqual(working_directory(base=base, directory=state), base)
            media.mkdir()
            self.assertEqual(working_directory(base=base, directory=state), base)
            selected = base / "Grüezi & files"
            selected.mkdir()
            save_working_directory(selected, directory=state)
            self.assertEqual(working_directory(base=base, directory=state), selected)
            self.assertEqual(working_directory(media, base=base, directory=state), media)
            save_working_directory(base / "unfinished-edit", directory=state)
            self.assertEqual(working_directory(base=base, directory=state), selected)
            selected.rmdir()
            self.assertEqual(working_directory(base=base, directory=state), base)
            (state / "gui-settings.json").write_text("invalid JSON", encoding="utf-8")
            self.assertEqual(working_directory(base=base, directory=state), base)

    def test_working_directory_requires_only_venv_for_advisory_check(self):
        from video_audio_translator.gui_settings import working_directory_warning
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            message = working_directory_warning(root)
            for name in ("probably", ".venv", "models", "src", "config.json"):
                self.assertIn(name, message)
            (root / ".venv").mkdir()
            self.assertEqual(working_directory_warning(root), "")


class TkSmokeTests(unittest.TestCase):
    def test_output_context_copy_survives_popup_return(self):
        import tkinter as tk
        from video_audio_translator.gui import OutputWindow
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        output = OutputWindow.__new__(OutputWindow)
        output.window = root
        output.text = tk.Text(root, exportselection=False)
        output.text.insert("1.0", "first line\nselected output\nlast line")
        output.text.configure(state="disabled")
        output.text.tag_add("sel", "2.0", "2.end")
        with patch.object(tk.Menu, "tk_popup"):
            output.copy_menu(SimpleNamespace(x_root=0, y_root=0))
        self.assertTrue(output._copy_menu.winfo_exists())
        output._copy_menu.invoke(0)
        self.assertEqual(root.clipboard_get(), "selected output")
        with patch.object(tk.Menu, "tk_popup"):
            output.copy_menu(SimpleNamespace(x_root=0, y_root=0))
        output._copy_menu.invoke(1)
        self.assertEqual(root.clipboard_get(), output.text.get("1.0", "end-1c"))

    def test_scrolling_over_dropdowns_does_not_change_command(self):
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
            app.open_command("translate-video-text")
            form = app.forms[-1]
            form.variables["input"].set("documentary.mp4")
            form.fields["input"][1].configure(values=("documentary.mp4", "unwanted.mp4"))
            root.update_idletasks()
            before = form.arguments()
            for name in ("mirror_added_deleted_regions", "input", "translation_device"):
                widget = form.fields[name][1]
                for event, kwargs in (("<MouseWheel>", {"delta": -120}),
                                      ("<MouseWheel>", {"delta": 120}),
                                      ("<Button-4>", {}), ("<Button-5>", {})):
                    widget.event_generate(event, **kwargs)
                    root.update_idletasks()
                    self.assertEqual(form.arguments(), before)
            form.close()
        finally:
            if app:
                app.close()
            else:
                root.destroy()

    def test_tooltip_heading_does_not_inflate_height_before_mapping(self):
        import tkinter as tk
        from tkinter import font
        from video_audio_translator.gui_help import COMMAND_TITLES
        from video_audio_translator.gui_widgets import HoverHelp
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        tooltip = None
        try:
            button = tk.Button(root, text="Info")
            button.pack()
            root.update_idletasks()
            tooltip = HoverHelp(button, COMMAND_TITLES["sync-srt-to-json"], "A short explanation.")
            tooltip.show()
            root.update_idletasks()
            popup = tooltip.popup
            self.assertLess(popup.winfo_height(), 60 + 10 * font.nametofont("TkDefaultFont").metrics("linespace"))
            self.assertLessEqual(popup.winfo_rooty() + popup.winfo_height(),
                                 root.winfo_vrooty() + root.winfo_vrootheight())
        finally:
            if tooltip:
                tooltip.hide()
            root.destroy()

    def setUp(self):
        persistence = patch("video_audio_translator.gui_settings.save_working_directory")
        self.saved_cwd = persistence.start()
        self.addCleanup(persistence.stop)
        from video_audio_translator.gui_discovery import Inventory
        discovery = patch("video_audio_translator.gui.discover", return_value=Inventory((), 0, False, 0))
        discovery.start()
        self.addCleanup(discovery.stop)

    def test_source_defaults_to_media_and_wrong_working_directory_warns(self):
        import tkinter as tk
        from video_audio_translator.gui import Launcher
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.withdraw()
        app = None
        try:
            with tempfile.TemporaryDirectory() as folder:
                base = Path(folder)
                media = base / "media"
                media.mkdir()
                app = Launcher(root, SimpleNamespace(path=None, config=None, working_directory=base))
                self.assertEqual(Path(app.cwd.get()), base)
                self.assertEqual(Path(app.selection.get()), media)
                self.assertIn("probably the wrong", app.cwd_warning["text"])
                with patch("tkinter.filedialog.askopenfilename", return_value="") as chooser:
                    app.choose_file()
                    self.assertEqual(chooser.call_args.kwargs["initialdir"], str(media))
                (base / ".venv").mkdir()
                app.update_cwd_warning()
                self.assertEqual(app.cwd_warning["text"], "")
        finally:
            if app:
                app.close()
            else:
                root.destroy()

    def test_selectable_status_tracks_variables_and_cleans_up_trace(self):
        import tkinter as tk
        from video_audio_translator.gui_widgets import SelectableLabel
        root = tk.Tk()
        try:
            value = tk.StringVar(value="Loading")
            label = SelectableLabel(root, textvariable=value, background="#ffff00", padding=2)
            label.pack(fill="x")
            value.set("Saved source and translation")
            self.assertEqual(label.cget("text"), value.get())
            label.tag_add("sel", "1.0", "1.5")
            label.configure(wraplength=200)
            label.copy()
            self.assertEqual(root.clipboard_get(), "Saved")
            label.destroy()
            self.assertFalse(value.trace_info())
            value.set("No destroyed-widget callback")
        finally:
            root.destroy()

    def test_selectable_labels_copy_without_allowing_edits_and_resize(self):
        import tkinter as tk
        from video_audio_translator.gui_widgets import SelectableLabel, copyable_control
        from tkinter import ttk
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        try:
            root.geometry("240x300")
            text = "Select and copy this description, including Unicode: Grüezi. " * 3
            label = SelectableLabel(root, text=text, wraplength=220)
            label.pack(fill="x")
            root.update()
            self.assertGreater(int(label["height"]), 1)
            self.assertGreaterEqual(label.winfo_height(), label._font.metrics("linespace") * int(label["height"]))
            label.tag_add("sel", "1.0", "1.6")
            label.event_generate("<<Copy>>")
            self.assertEqual(root.clipboard_get(), "Select")
            label.insert("1.0", "Forbidden edit")
            self.assertEqual(label.get("1.0", "end-1c"), text)
            label.configure(text="Updated status")
            label.select_all()
            label.copy()
            self.assertEqual(root.clipboard_get(), "Updated status")
            self.assertEqual(label["text"], "Updated status")
            invoked = []
            button = copyable_control(ttk.Button(root, text="Start command", command=lambda: invoked.append(True)))
            button.invoke()
            self.assertEqual(invoked, [True])
        finally:
            root.destroy()

    def test_scroll_page_stays_at_top_when_resized_to_fit_contents(self):
        import tkinter as tk
        from tkinter import ttk
        from video_audio_translator.gui import ScrollPage
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        try:
            root.geometry("300x80")
            page = ScrollPage(root)
            page.frame.pack(fill="both", expand=True)
            for index in range(8):
                ttk.Label(page.body, text=f"Command {index}").pack()
            root.update()
            page.canvas.yview_moveto(1)
            self.assertGreater(page.canvas.yview()[0], 0)
            root.geometry("300x400")
            root.update()
            for delta in (-120, 120, 120, -120):
                page.wheel(SimpleNamespace(delta=delta))
            self.assertEqual(page.canvas.yview(), (0.0, 1.0))
            self.assertEqual(page.canvas.canvasy(0), 0)
        finally:
            root.destroy()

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
                while str(output.stop_button["text"]) != "Start command" and time.monotonic() < deadline:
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
                from video_audio_translator.gui_help import COMMAND_HELP
                self.assertIn(command, COMMAND_HELP)
                tooltip = app.command_tooltips[command]
                tooltip.show()
                self.assertTrue(tooltip.popup.overrideredirect())
                self.assertEqual(tooltip.text, COMMAND_HELP[command])
                root.update_idletasks()
                tooltip.hide()
                app.open_command(command)
                form = app.forms[-1]
                form.window.withdraw()
                original_arguments = form.arguments()
                self.assertEqual(form.start_button["text"], "Start command")
                self.assertEqual(str(form.start_button["state"]), "normal")
                form.command_shell = "powershell"
                form.toggle_command_shell()
                self.assertEqual(form.command_shell, "cmd")
                self.assertEqual(form.preview.get("1.0", "end-1c"), form.formatted_command())
                self.assertFalse(form.formatted_command().startswith("& "))
                form.copy()
                self.assertEqual(root.clipboard_get(), form.formatted_command())
                form.toggle_command_shell()
                self.assertEqual(form.command_shell, "powershell")
                self.assertTrue(form.formatted_command().startswith("& "))
                self.assertEqual(form.arguments(), original_arguments)
                if command in {"translate-video-text", "mux", "run"}:
                    self.assertIn("hide_text_for_review", form.fields)
                    form.variables["hide_text_for_review"].set("true")
                    self.assertIn("--hide-text-for-review=true", form.arguments())
                    form.variables["hide_text_for_review"].set("false")
                    self.assertIn("--hide-text-for-review=false", form.arguments())
                for _ in range(len(form.page_order) - 1):
                    form.next()
                    self.assertEqual(str(form.start_button["state"]), "normal")
                self.assertEqual(form.page_order[form.index], "review")
                self.assertEqual(str(form.start_button["state"]), "normal")
                if command == "run":
                    form.skip["transcribe"].set(True)
                    form.sync_skip()
                    self.assertIn("--skip=transcribe", form.arguments())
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
