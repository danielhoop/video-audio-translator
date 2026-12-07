"""Separate Tk desktop application. Launch with python -m video_audio_translator.gui."""

import argparse
import os
import queue
import threading
from functools import lru_cache
from pathlib import Path

from .gui_commands import (PIPELINE_STEPS, actions, choices, command_arguments, default_label, form_actions,
                           display_command, flag, parsers, path_role, pipeline_page,
                           process_command, validate_arguments, values_from_arguments)
from .gui_discovery import Inventory, discover, suggestions
from .gui_process import CommandProcess


# Keep review helpers next to the stages whose artifacts they operate on.
MAIN_WORKFLOW = ("transcribe", "diarize", "review-transcript",
                 "sync-srt-to-json", "translate", "assess-translation", "review-translation", "dictionary", "prepare-speech", "synthesize",
                 "translate-video-text", "correct-visual-text", "harmonize-video-text", "group-similar-frames", "review-video-text", "mirror-config", "mux")


@lru_cache(maxsize=1)
def _command_help_map():
    from .cli import build_parser
    parent = build_parser(use_config_defaults=False)
    sub = next(item for item in parent._actions if isinstance(item, argparse._SubParsersAction))
    return {item.dest: item.help for item in sub._choices_actions}


def selectable_label(parent, **options):
    from .gui_widgets import SelectableLabel
    return SelectableLabel(parent, **options)


def selectable_frame(parent, **options):
    from .gui_widgets import selectable_frame as create_frame
    return create_frame(parent, **options)


def copyable_button(parent, **options):
    from tkinter import ttk
    from .gui_widgets import copyable_control
    return copyable_control(ttk.Button(parent, **options))


def copyable_checkbutton(parent, **options):
    from tkinter import ttk
    from .gui_widgets import copyable_control
    return copyable_control(ttk.Checkbutton(parent, **options))


def main(argv=None):
    bootstrap = argparse.ArgumentParser(description="Separate desktop launcher for video-audio-translator.")
    bootstrap.add_argument("path", nargs="?", type=Path, help="Initial file or folder to search.")
    bootstrap.add_argument("--global-config", dest="config", type=Path, help="Global application configuration JSON.")
    bootstrap.add_argument("--working-directory", type=Path,
                           help="Override saved working directory; first-start default: current project folder.")
    args = bootstrap.parse_args(argv)
    # Import Tk only on GUI entry; model helpers and the CLI remain headless.
    import tkinter as tk
    from tkinter import messagebox, ttk

    try:
        root = tk.Tk()
    except tk.TclError as error:
        bootstrap.exit(1, f"Cannot open the desktop GUI: {error}\nTk and a graphical desktop are required.\n")
    root.title("Video / Audio Translator")
    root.geometry("1000x790")
    root.minsize(800, 650)
    style = ttk.Style(root)
    if "vista" in style.theme_names():
        style.theme_use("vista")
    style.configure("Title.TLabel", font=("Segoe UI", 19, "bold"))
    style.configure("Heading.TLabel", font=("Segoe UI", 12, "bold"))
    try:
        Launcher(root, args)
    except (OSError, ValueError) as error:
        messagebox.showerror("Cannot open launcher", str(error), parent=root)
        root.destroy()
        return 1
    root.mainloop()
    return 0


class ScrollPage:
    def __init__(self, parent):
        from tkinter import Canvas, ttk
        self.frame = ttk.Frame(parent)
        self.canvas = Canvas(self.frame, highlightthickness=0)
        bar = ttk.Scrollbar(self.frame, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(self.canvas, padding=12)
        item = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda _: self._update_scrollregion())

        def resize(event):
            self.canvas.itemconfigure(item, width=event.width)
            self._update_scrollregion()
        self.canvas.bind("<Configure>", resize)

    def _update_scrollregion(self):
        bounds = self.canvas.bbox("all")
        if bounds is None:
            return
        viewport = self.canvas.winfo_height()
        self.canvas.configure(scrollregion=(0, 0, bounds[2], max(bounds[3], viewport)))
        if bounds[3] <= viewport:
            self.canvas.yview_moveto(0)

    def wheel(self, event):
        bounds = self.canvas.bbox("all")
        if bounds is None or bounds[3] <= self.canvas.winfo_height():
            self.canvas.yview_moveto(0)
            return
        direction = -1 if getattr(event, "num", None) == 4 else 1
        units = int(-event.delta / 120) if getattr(event, "delta", 0) else direction
        self.canvas.yview_scroll(units, "units")


class Launcher:
    def __init__(self, root, args):
        import tkinter as tk
        from tkinter import ttk
        self.root = root
        from .gui_settings import working_directory
        self.cwd = tk.StringVar(value=str(working_directory(args.working_directory)))
        media = Path(self.cwd.get()) / "media"
        source = args.path.expanduser().resolve() if args.path else (media if media.is_dir() else Path(self.cwd.get()))
        self.selection = tk.StringVar(value=str(source))
        self.cwd_save_after = None
        self.config = tk.StringVar(value=str(args.config.expanduser().resolve()) if args.config else "")
        self.inventory = Inventory((), 0, False, 0)
        self.scan_events = queue.Queue()
        self.scan_cancel = threading.Event()
        self.scan_serial = 0
        self.forms, self.runs = [], []
        self.closed = False
        self.scan_poll_after = None
        self.command_parsers = parsers(args.config)
        body = ttk.Frame(root, padding=22)
        body.pack(fill="both", expand=True)
        selectable_label(body, text="Video / Audio Translator", style="Title.TLabel").pack(anchor="w")
        selectable_label(body, text="Choose your source, then a complete workflow or an individual command.").pack(anchor="w", pady=(5, 18))
        row = ttk.Frame(body)
        row.pack(fill="x")
        ttk.Entry(row, textvariable=self.selection).pack(side="left", fill="x", expand=True)
        copyable_button(row, text="Choose file…", command=self.choose_file).pack(side="left", padx=5)
        copyable_button(row, text="Choose folder…", command=self.choose_folder).pack(side="left")
        copyable_button(row, text="Scan", command=self.scan).pack(side="left", padx=(5, 0))
        self.scan_status = selectable_label(body, text="Select a file or folder to discover related inputs.")
        self.scan_status.pack(anchor="w", pady=(6, 12))
        self.selection.trace_add("write", lambda *_: self._selection_changed())
        self.scan_after = None
        settings = selectable_frame(body, text="Execution context", padding=8)
        settings.pack(fill="x", pady=(0, 15))
        settings.columnconfigure(1, weight=1)
        for index, (label, variable, callback) in enumerate([
            ("Working directory", self.cwd, self.choose_cwd), ("Configuration (optional)", self.config, self.choose_config)
        ]):
            selectable_label(settings, text=label).grid(row=index, column=0, sticky="w", padx=(0, 8), pady=3)
            ttk.Entry(settings, textvariable=variable).grid(row=index, column=1, sticky="ew")
            copyable_button(settings, text="Browse…", command=callback).grid(row=index, column=2, padx=(8, 0))
        selectable_label(settings, text="Relative CLI paths and model directories resolve against the working directory.").grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(5, 0))
        self.cwd_warning = selectable_label(settings, foreground="#9a4b00", wraplength=850)
        self.cwd_warning.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(5, 0))
        pipeline_row = ttk.Frame(body)
        pipeline_row.pack(fill="x")
        copyable_button(pipeline_row, text="Run complete translation pipeline", command=lambda: self.open_command("run")).pack(side="left", fill="x", expand=True, ipady=9)
        self.command_tooltips = {}
        self.command_info_icon(pipeline_row, "run").pack(side="left", padx=(6, 0))
        selectable_label(body, text="Individual commands", style="Heading.TLabel").pack(anchor="w", pady=(17, 6))
        page = ScrollPage(body)
        page.frame.pack(fill="both", expand=True)
        page.body.columnconfigure(1, weight=1)
        workflow = [name for name in MAIN_WORKFLOW if name in self.command_parsers]
        utilities = [name for name in self.command_parsers if name != "run" and name not in workflow]
        for index, name in enumerate([*workflow, *utilities]):
            if utilities and index == len(workflow):
                selectable_label(page.body, text="Utilities", style="Heading.TLabel").grid(
                    row=index, column=0, columnspan=2, sticky="w", pady=(16, 6))
            row_index = index + (1 if utilities and index >= len(workflow) else 0)
            parser = self.command_parsers[name]
            command_row = ttk.Frame(page.body)
            command_row.grid(row=row_index, column=0, sticky="ew", padx=(0, 14), pady=4)
            copyable_button(command_row, text=name, width=27, command=lambda name=name: self.open_command(name)).pack(side="left", fill="x", expand=True)
            self.command_info_icon(command_row, name).pack(side="left", padx=(6, 0))
            selectable_label(page.body, text=parser.description or self.command_help(name), wraplength=560).grid(
                row=row_index, column=1, sticky="w", pady=4)
        history_row = len(workflow) + len(utilities) + (1 if utilities else 0)
        selectable_label(page.body, text="Command history", style="Heading.TLabel").grid(
            row=history_row, column=0, columnspan=2, sticky="w", pady=(16, 6))
        copyable_button(page.body, text="Show command history...", command=self.show_history).grid(
            row=history_row + 1, column=0, sticky="ew", padx=(0, 14), pady=4)
        root.bind("<MouseWheel>", page.wheel)
        root.bind("<Button-4>", page.wheel)
        root.bind("<Button-5>", page.wheel)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.scan_poll_after = root.after(100, self.poll_scan)
        self.cwd.trace_add("write", self.schedule_save_cwd)
        self.update_cwd_warning()
        if self.selection.get():
            self.scan()

    def command_info_icon(self, parent, name):
        from .gui_help import COMMAND_HELP, COMMAND_TITLES
        from .gui_widgets import HoverHelp
        icon = copyable_button(parent, text="ⓘ", width=3, cursor="question_arrow")
        title = COMMAND_TITLES.get(name, name.replace("-", " ").capitalize())
        tooltip = HoverHelp(icon, title, COMMAND_HELP.get(name) or self.command_help(name))
        icon.configure(command=tooltip.show)
        self.command_tooltips[name] = tooltip
        return icon

    def command_help(self, name):
        if name == "review-video-text":
            return "Open the existing video-text review GUI to accept, edit or reject visual text."
        return _command_help_map().get(name, "")

    def choose_file(self):
        from tkinter import filedialog
        value = filedialog.askopenfilename(parent=self.root, title="Choose a source file",
                                          initialdir=str(self.source_initial_directory()))
        if value:
            self.selection.set(value)

    def choose_folder(self):
        from tkinter import filedialog
        value = filedialog.askdirectory(parent=self.root, title="Search this folder and its subfolders",
                                       initialdir=str(self.source_initial_directory()))
        if value:
            self.selection.set(value)

    def source_initial_directory(self):
        value = self.selection.get().strip()
        if value:
            selected = Path(value).expanduser()
            if selected.is_file():
                return selected.resolve().parent
            if selected.is_dir():
                return selected.resolve()
        cwd = Path(self.cwd.get()).expanduser()
        media = cwd / "media"
        if media.is_dir():
            return media.resolve()
        return cwd.resolve() if cwd.is_dir() else Path.cwd()

    def choose_cwd(self):
        from tkinter import filedialog
        value = filedialog.askdirectory(parent=self.root, initialdir=self.cwd.get())
        if value:
            self.cwd.set(value)

    def schedule_save_cwd(self, *_):
        self.update_cwd_warning()
        if self.cwd_save_after is not None:
            self.root.after_cancel(self.cwd_save_after)
        self.cwd_save_after = self.root.after(500, self.save_cwd)

    def update_cwd_warning(self):
        from .gui_settings import working_directory_warning
        warning = working_directory_warning(self.cwd.get())
        self.cwd_warning.configure(text=warning)
        if warning:
            self.cwd_warning.grid()
        else:
            self.cwd_warning.grid_remove()

    def save_cwd(self):
        from .gui_settings import save_working_directory
        if self.cwd_save_after is not None:
            self.root.after_cancel(self.cwd_save_after)
            self.cwd_save_after = None
        try:
            save_working_directory(self.cwd.get())
        except OSError as error:
            self.scan_status.configure(text=f"Could not save working directory: {error}")

    def choose_config(self):
        from tkinter import filedialog
        value = filedialog.askopenfilename(parent=self.root, filetypes=[("Configuration", "*.json"), ("All files", "*")])
        if value:
            self.config.set(value)

    def _selection_changed(self):
        self.scan_cancel.set()
        self.scan_serial += 1
        self.inventory = Inventory((), 0, False, 0)
        if self.scan_after:
            self.root.after_cancel(self.scan_after)
        self.scan_after = self.root.after(400, self.scan)

    def scan(self):
        self.scan_after = None
        self.scan_cancel.set()
        self.scan_cancel = threading.Event()
        self.scan_serial += 1
        serial, cancel = self.scan_serial, self.scan_cancel
        value = self.selection.get().strip()
        if not value or not Path(value).expanduser().exists():
            self.scan_status.configure(text="Choose an existing file or folder.")
            return
        selection = Path(value)
        self.scan_status.configure(text="Searching files and subfolders…")

        def work():
            try:
                self.scan_events.put((serial, discover(selection, cancelled=cancel)))
            except Exception as error:
                self.scan_events.put((serial, error))
        threading.Thread(target=work, daemon=True, name="translator-discovery").start()

    def poll_scan(self):
        if self.closed:
            return
        try:
            while True:
                serial, result = self.scan_events.get_nowait()
                if serial != self.scan_serial:
                    continue
                if isinstance(result, Exception):
                    self.scan_status.configure(text=f"Search failed: {result}")
                else:
                    self.inventory = result
                    extra = " Search limit reached; choose a narrower folder." if result.limited else ""
                    self.scan_status.configure(text=f"Found {len(result.candidates)} potential inputs in {result.visited} files."
                                               f" Unreadable folders: {result.errors}.{extra}")
                    for form in self.forms[:]:
                        if form.window.winfo_exists():
                            form.refresh_suggestions()
        except queue.Empty:
            pass
        self.scan_poll_after = self.root.after(100, self.poll_scan)

    def show_history(self):
        import tkinter as tk
        from tkinter import messagebox, ttk
        from .gui_history import history_directory, read_history
        try:
            entries = read_history()
        except OSError as error:
            messagebox.showerror("Cannot read history", str(error), parent=self.root)
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Previously executed commands")
        dialog.geometry("1100x600")
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        selectable_label(body, text="Select a call to load its settings. Loading does not execute it.", style="Heading.TLabel").pack(anchor="w")
        selectable_label(body, text=f"History location: {history_directory()}", wraplength=1050).pack(anchor="w", pady=(6, 10))
        table = ttk.Treeview(body, columns=("time", "step", "cwd"), show="headings", selectmode="browse")
        for name, width in (("time", 230), ("step", 210), ("cwd", 590)):
            table.heading(name, text={"time": "Started (UTC)", "step": "Command", "cwd": "Working directory"}[name])
            table.column(name, width=width)
        table.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        preview = tk.Text(body, height=5, wrap="word", font=("Consolas", 10))
        preview.pack(fill="x", pady=10)
        for index, entry in enumerate(entries):
            table.insert("", "end", iid=str(index), values=(entry.get("started_at", ""), entry["argv"][4], entry["cwd"]))

        def selected():
            selection = table.selection()
            return entries[int(selection[0])] if selection else None

        def preview_selection(_=None):
            entry = selected()
            preview.configure(state="normal")
            preview.delete("1.0", "end")
            preview.insert("1.0", entry["command"] if entry else "No command history yet.")
            preview.configure(state="disabled")

        def load(_=None):
            entry = selected()
            if entry:
                try:
                    form = self.load_history_entry(entry)
                    self.forms.append(form)
                    dialog.destroy()
                except (OSError, ValueError, KeyError) as error:
                    messagebox.showerror("Cannot load history entry", str(error), parent=dialog)

        def copy():
            entry = selected()
            if entry:
                dialog.clipboard_clear()
                dialog.clipboard_append(entry["command"])
        controls = ttk.Frame(body)
        controls.pack(fill="x")
        copyable_button(controls, text="Copy command", command=copy).pack(side="left")
        copyable_button(controls, text="Load settings", command=load).pack(side="right")
        table.bind("<<TreeviewSelect>>", preview_selection)
        table.bind("<Double-1>", load)
        table.bind("<Return>", load)
        if entries:
            table.selection_set("0")
        preview_selection()

    def load_history_entry(self, entry):
        arguments = entry["argv"][4:]
        command = arguments[0]
        if command not in self.command_parsers:
            raise ValueError(f"This subcommand is no longer available: {command}")
        cwd = Path(entry["cwd"])
        if not cwd.is_dir():
            raise ValueError(f"The recorded working directory no longer exists: {cwd}")
        values = values_from_arguments(arguments, self.command_parsers[command])
        config = Path(values["config_path"]).expanduser() if values.get("config_path") else None
        if config and not config.is_absolute():
            config = cwd / config
        return CommandForm(self, command, cwd, config, initial_values=values)

    def open_command(self, command):
        from tkinter import messagebox
        try:
            cwd = Path(self.cwd.get()).expanduser().resolve()
            if not cwd.is_dir():
                raise ValueError("The working directory must exist.")
            config = Path(self.config.get()).expanduser() if self.config.get().strip() else None
            if config and not config.is_absolute():
                config = cwd / config
            form = CommandForm(self, command, cwd, config)
            self.forms.append(form)
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot open command", str(error), parent=self.root)

    def close(self):
        from tkinter import messagebox
        active = [run for run in self.runs if not run.runner.finished.is_set()]
        if active and not messagebox.askyesno("Stop running commands?", "Closing the launcher will stop all running commands. Continue?", parent=self.root):
            return
        self.save_cwd()
        self.scan_cancel.set()
        if self.scan_poll_after:
            self.root.after_cancel(self.scan_poll_after)
            self.scan_poll_after = None
        if self.scan_after:
            self.root.after_cancel(self.scan_after)
            self.scan_after = None
        for run in active:
            run.runner.stop()
        if active:
            self.scan_status.configure(text="Stopping running commands…")
            self.root.after(100, self._wait_close)
        else:
            self.closed = True
            self.root.destroy()

    def _wait_close(self):
        if any(not run.runner.finished.is_set() for run in self.runs):
            self.root.after(100, self._wait_close)
        else:
            self.closed = True
            self.root.destroy()


class CommandForm:
    def __init__(self, launcher, command, cwd, config, initial_values=None):
        import tkinter as tk
        from tkinter import ttk
        self.launcher, self.command, self.cwd, self.config = launcher, command, cwd, config
        self.restored_from_history = initial_values is not None
        self.parser = parsers(config)[command]
        self.window = tk.Toplevel(launcher.root)
        self.window.title("Complete translation pipeline" if command == "run" else command)
        self.window.geometry("1080x850")
        self.window.minsize(850, 650)
        self.variables, self.fields, self.pages = {}, {}, {}
        self.index = 0
        self.suggestion_paths = {}
        self.command_shell = "powershell" if os.name == "nt" else "posix"
        self.auto_inputs = {}
        self.log = tk.StringVar()
        self.skip = {}
        self.page_order = ["general", *PIPELINE_STEPS, "review"] if command == "run" else ["parameters", "review"]
        outer = ttk.Frame(self.window, padding=16)
        outer.pack(fill="both", expand=True)
        self.heading = selectable_label(outer, style="Title.TLabel")
        self.heading.pack(anchor="w")
        selectable_label(outer, text=f"Working directory: {cwd}").pack(anchor="w", pady=(3, 8))
        selectable_label(outer, text="Blank fields inherit CLI/config defaults. Repeated values: one per line. Changes update the command below.",
                  wraplength=980).pack(anchor="w", pady=(0, 8))
        self.host = ttk.Frame(outer)
        self.host.pack(fill="both", expand=True)
        all_actions = form_actions(self.parser)
        for action in all_actions:
            self.variables[action.dest] = tk.StringVar()
        if config:
            self.variables["config_path"].set(str(config))
        if "pause_on_error" in self.variables:
            self.variables["pause_on_error"].set("never")
        if initial_values is not None:
            for name, variable in self.variables.items():
                variable.set(initial_values.get(name, ""))
        for page_name in self.page_order:
            page = ScrollPage(self.host)
            self.pages[page_name] = page
            body = page.body
            body.columnconfigure(0, weight=1)
            if page_name in PIPELINE_STEPS and command == "run":
                skipped = (initial_values.get("skip", "").splitlines() if initial_values is not None
                           else (self.parser.get_default("skip") or []))
                selected = page_name in skipped
                variable = tk.BooleanVar(value=selected)
                self.skip[page_name] = variable
                copyable_checkbutton(body, text="Skip this step", variable=variable, command=self.sync_skip).pack(anchor="w", pady=(0, 8))
                explanation = {
                    "validate-config": "Validate the selected configuration before processing.",
                    "transcribe": "Create a source transcript. If skipped, choose an existing source JSON in Transcription output.",
                    "translate": "Translate the transcript. If skipped, choose an existing target JSON in Output.",
                    "dictionary": "Manage translation dictionaries and prevent speech synthesis problems with names and numbers.",
                    "prepare-speech": "Optional: prepare pronunciations in place using the movie language config or a selected map.",
                    "synthesize": "Create narration. If skipped, choose existing narration in Speech output for later video assembly.",
                    "translate-video-text": "Optional: choose extract or extract-and-integrate to enable visual text processing. Default: no.",
                    "mux": "Assemble the translated video. Audio-only inputs and previews skip assembly automatically."
                }[page_name]
                selectable_label(body, text=explanation, wraplength=920).pack(anchor="w", pady=(0, 12))
            if page_name == "review":
                self._review(body)
                continue
            for action in all_actions:
                if command == "run" and (action.dest == "skip" or pipeline_page(action) != page_name):
                    continue
                self._field(body, action)
        preview_box = self.preview_box = selectable_frame(outer, text="Live CLI command", padding=8)
        preview_box.pack(fill="x", pady=(12, 7))
        self.preview = tk.Text(preview_box, height=4, wrap="word", font=("Consolas", 10))
        self.preview.pack(fill="x")
        controls = ttk.Frame(outer)
        controls.pack(fill="x")
        copyable_button(controls, text="Copy command", command=self.copy).pack(side="left")
        copyable_button(controls, text="Reload config defaults", command=self.reload_defaults).pack(side="left", padx=8)
        if os.name == "nt":
            copyable_button(controls, text="Powershell <> cmd", command=self.toggle_command_shell).pack(side="left")
        self.start_button = copyable_button(controls, text="Start command", command=self.start)
        self.start_button.pack(side="right")
        self.next_button = copyable_button(controls, text="Next →", command=self.next)
        self.next_button.pack(side="right", padx=8)
        self.back_button = copyable_button(controls, text="← Back", command=self.back)
        self.back_button.pack(side="right")
        for variable in self.variables.values():
            variable.trace_add("write", lambda *_: self.update_preview())
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.window.bind(event, self.scroll_form)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.sync_skip()
        self.refresh_suggestions()
        self.show_page()

    def _field(self, parent, action):
        import tkinter as tk
        from tkinter import ttk
        variable = self.variables[action.dest]
        frame = selectable_frame(parent, text=flag(action) + (" *" if action.required else ""), padding=8)
        frame.pack(fill="x", pady=(0, 9))
        row = ttk.Frame(frame)
        row.pack(fill="x")
        options = choices(action)
        repeated = isinstance(action, argparse._AppendAction)
        if repeated:
            widget = tk.Text(row, height=3, wrap="none", font=("Consolas", 10))
            def modified(_):
                if widget.edit_modified():
                    variable.set(widget.get("1.0", "end-1c"))
                    widget.edit_modified(False)
            widget.bind("<<Modified>>", modified)
            widget.insert("1.0", variable.get())
        elif options:
            widget = ttk.Combobox(row, textvariable=variable, values=options, state="readonly")
        elif path_role(self.command, action):
            widget = ttk.Combobox(row, textvariable=variable)
        else:
            widget = ttk.Entry(row, textvariable=variable)
        widget.pack(side="left", fill="x", expand=True)
        if isinstance(widget, ttk.Combobox):
            # Tk's class binding otherwise changes the selected value while the
            # user is scrolling through the form, before the window sees it.
            for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                widget.bind(event, self.scroll_form)
        role = path_role(self.command, action)
        if action.type is Path:
            copyable_button(row, text="Browse…", command=lambda: self.browse(action)).pack(side="left", padx=(6, 0))
        if role:
            copyable_button(row, text="Suggestions…", command=lambda: self.pick_suggestion(action)).pack(side="left", padx=(6, 0))
        label = selectable_label(frame, text=default_label(action), foreground="#555555", wraplength=920)
        label.pack(anchor="w", pady=(4, 0))
        if action.type is Path and (action.dest == "output" or action.dest.endswith("_output")):
            selectable_label(frame, text="Leave blank for this command's standard output location and naming "
                             "(or a configured override). Generated filenames include the selected time interval "
                             "where applicable. To reuse a saved file for a skipped step, choose it explicitly "
                             "with Browse….", wraplength=920).pack(anchor="w", pady=(3, 0))
        if action.help:
            selectable_label(frame, text=action.help, wraplength=920).pack(anchor="w", pady=(3, 0))
        if repeated:
            selectable_label(frame, text="One value per line; do not add CLI flags or shell quotes.").pack(anchor="w")
        self.fields[action.dest] = (action, widget, label)

    def scroll_form(self, event):
        self.pages[self.page_order[self.index]].wheel(event)
        return "break"

    def _review(self, body):
        from tkinter import ttk
        selectable_label(body, text="Review and launch", style="Heading.TLabel").pack(anchor="w", pady=(0, 10))
        self.summary = selectable_label(body, wraplength=920)
        self.summary.pack(anchor="w", pady=(0, 12))
        if self.command == "review-video-text":
            selectable_label(body, text="The existing video-text review GUI will open in a separate process. "
                      "Use that window for all review actions; close it when finished. "
                      "If Input is blank, it will show its existing file chooser.", wraplength=920).pack(anchor="w", pady=(0, 12))
        selectable_label(body, text="The CLI runs in a separate process. Its output opens in a new window.\n"
                  "Questions about replacing files, installing packages or downloading models appear in dialogs. "
                  "Explicit --overwrite and --auto-install settings still apply.",
                  wraplength=920).pack(anchor="w", pady=(0, 18))
        selectable_label(body, text="Optional log file (choose a new filename)").pack(anchor="w")
        row = ttk.Frame(body)
        row.pack(fill="x", pady=6)
        ttk.Entry(row, textvariable=self.log).pack(side="left", fill="x", expand=True)
        copyable_button(row, text="Choose log…", command=self.choose_log).pack(side="left", padx=(6, 0))
        copyable_button(row, text="Suggest...", command=self.suggest_log).pack(side="left", padx=(6, 0))
        selectable_label(body, text="A selected folder supplies suggestions; each launch processes one selected input file.\n"
                  "Existing logs are never overwritten. The log captures merged CLI stdout and stderr.", wraplength=920).pack(anchor="w", pady=8)

    def current_values(self):
        return {name: variable.get() for name, variable in self.variables.items()}

    def arguments(self):
        return command_arguments(self.command, self.current_values(), self.parser)

    def update_preview(self):
        if not hasattr(self, "preview"):
            return
        self.preview_box.nametowidget(self.preview_box["labelwidget"]).configure(
            text=f"Live CLI command ({'PowerShell' if self.command_shell == 'powershell' else self.command_shell})")
        command = self.formatted_command()
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", command)
        self.preview.configure(state="disabled")
        if hasattr(self, "summary"):
            text = f"Command: {self.command}\nWorking directory: {self.cwd}\n"
            if self.command == "run":
                skipped = self.variables["skip"].get().splitlines()
                text += "Enabled stages: " + ", ".join(stage for stage in PIPELINE_STEPS if stage not in skipped)
                text += "\nSkipped stages: " + (", ".join(skipped) or "none")
                text += "\nOptional steps still follow the CLI's pronunciation-map, visual-text and media settings."
            self.summary.configure(text=text)

    def sync_skip(self):
        if self.command == "run":
            self.variables["skip"].set("\n".join(stage for stage, variable in self.skip.items() if variable.get()))
        self.update_preview()

    def show_page(self):
        for page in self.pages.values():
            page.frame.pack_forget()
        name = self.page_order[self.index]
        self.pages[name].frame.pack(fill="both", expand=True)
        label = name.replace("-", " ").title()
        self.heading.configure(text=f"{self.index + 1} / {len(self.page_order)}   {label}")
        self.back_button.configure(state="normal" if self.index else "disabled")
        self.next_button.configure(state="disabled" if name == "review" else "normal")
        self.start_button.configure(state="normal")
        self.update_preview()

    def next(self):
        self.refresh_suggestions()
        self.index = min(self.index + 1, len(self.page_order) - 1)
        self.show_page()

    def back(self):
        self.index = max(self.index - 1, 0)
        self.show_page()

    def copy(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(self.formatted_command())

    def formatted_command(self):
        return display_command(process_command(self.arguments()), shell=self.command_shell)

    def toggle_command_shell(self):
        self.command_shell = "cmd" if self.command_shell == "powershell" else "powershell"
        self.update_preview()

    def reload_defaults(self):
        from tkinter import messagebox
        try:
            text = self.variables["config_path"].get().strip()
            config = Path(text).expanduser() if text else None
            if config and not config.is_absolute():
                config = self.cwd / config
            self.parser = parsers(config, invocation=self.arguments())[self.command]
            for action in actions(self.parser):
                if action.dest in self.fields:
                    self.fields[action.dest][2].configure(text=default_label(action))
            self.config = config
            self.update_preview()
        except (OSError, ValueError) as error:
            messagebox.showerror("Configuration error", str(error), parent=self.window)

    def ranked(self, action):
        selection = self.launcher.selection.get().strip()
        if not selection:
            return []
        anchor = self.variables.get("input")
        anchor = anchor.get().strip() if anchor else ""
        if anchor and not Path(anchor).is_absolute():
            anchor = str(self.cwd / anchor)
        language = self.variables.get("target_language")
        language = language.get().strip() if language else ""
        language = language or str(self.parser.get_default("target_language") or "")
        return suggestions(self.launcher.inventory, path_role(self.command, action), Path(selection),
                           anchor=anchor or None, language=language)

    def refresh_suggestions(self):
        for name, (action, widget, _) in self.fields.items():
            if not path_role(self.command, action):
                continue
            ranked = self.ranked(action)
            self.suggestion_paths[name] = ranked
            widget.configure(values=[str(item.path) for item in ranked[:200]])
            # Only input is prefilled; output/reuse fields are explicit user choices.
            # Never replace edits or configured input defaults when a scan completes.
            current = self.variables[name].get()
            if not self.restored_from_history and name == "input" and ranked and (not current or current == self.auto_inputs.get(name)):
                if current or self.parser.get_default("input") is None:
                    value = str(ranked[0].path)
                    self.variables[name].set(value)
                    self.auto_inputs[name] = value

    def pick_suggestion(self, action):
        from datetime import datetime
        import tkinter as tk
        from tkinter import ttk
        self.refresh_suggestions()
        ranked = self.suggestion_paths.get(action.dest, [])
        dialog = tk.Toplevel(self.window)
        dialog.title(f"Suggested files for {flag(action)}")
        dialog.geometry("1000x430")
        dialog.transient(self.window)
        body = ttk.Frame(dialog, padding=12)
        body.pack(fill="both", expand=True)
        selectable_label(body, text="Files are sorted by last modified time, newest first.", wraplength=950).pack(anchor="w")
        table = ttk.Treeview(body, columns=("kind", "language", "edited", "path"), show="headings", selectmode="browse")
        for name, width in (("kind", 120), ("language", 75), ("edited", 140), ("path", 550)):
            table.heading(name, text="Last edited" if name == "edited" else name.title())
            table.column(name, width=width)
        bar = ttk.Scrollbar(body, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        table.pack(fill="both", expand=True, pady=10)
        def preview_path(path):
            path = Path(path)
            try:
                parts = path.resolve().relative_to(self.cwd.resolve()).parts
                prefix = "..."
            except ValueError:
                parts = path.parts
                prefix = ""
            if not parts:
                return str(path)
            shortened = [part[:15] + "..." if len(part) > 15 else part for part in parts[:-1]]
            return "\\".join(([prefix] if prefix else []) + shortened + [parts[-1]])
        modified = {}
        for index, item in enumerate(ranked):
            try:
                timestamp = item.path.stat().st_mtime
                edited = datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")
            except (OSError, OverflowError, ValueError):
                timestamp, edited = None, ""
            modified[str(index)] = timestamp
            table.insert("", "end", iid=str(index), values=(item.kind, item.language, edited, preview_path(item.path)))

        def sort_edited(reverse=True):
            rows = list(table.get_children())
            rows.sort(key=lambda row: (modified[row] is not None, modified[row] or 0), reverse=reverse)
            for position, row in enumerate(rows):
                table.move(row, "", position)
            table.heading("edited", command=lambda: sort_edited(not reverse))

        sort_edited()
        if ranked:
            table.selection_set(table.get_children()[0])
        else:
            selectable_label(body, text="No matching files found. Wait for the scan, rescan from the main screen, or browse manually.").pack(anchor="w")

        def accept(_=None):
            selected = table.selection()
            if selected:
                self.variables[action.dest].set(str(ranked[int(selected[0])].path))
                self.auto_inputs.pop(action.dest, None)
                dialog.destroy()
        table.bind("<Double-1>", accept)
        table.bind("<Return>", accept)
        copyable_button(body, text="Use selected file", command=accept).pack(side="right")

    def browse(self, action):
        from tkinter import filedialog
        name = flag(action)[2:]
        options = {"parent": self.window, "initialdir": str(self.cwd)}
        if self.command in ('dictionary', 'review-translation') and name == 'input':
            options['filetypes'] = [('Translated JSON', '*.json')]
        if self.command == 'assess-translation' and name in ('input', 'source-input'):
            options['filetypes'] = [('Speech or visual files', '*.json *.json.gz *.sqlite *.sqlite3')]
        if "model-path" in name or name in ("review-directory", "adapter-directory"):
            value = filedialog.askdirectory(**options)
        elif self.command == "mirror-config" and name == "output":
            value = filedialog.askopenfilename(**options)
        elif "output" in name:
            value = filedialog.asksaveasfilename(**options)
        else:
            value = filedialog.askopenfilename(**options)
        if value:
            self.variables[action.dest].set(value)
            self.auto_inputs.pop(action.dest, None)

    def suggest_log(self):
        source = None
        for name in ("input", "media", "audio", "transcript", "with_text", "translated_audio"):
            variable = self.variables.get(name)
            value = variable.get().strip() if variable is not None else ""
            value = value or self.parser.get_default(name)
            if value:
                source = Path(value).expanduser()
                source = source if source.is_absolute() else self.cwd / source
                break
        if source is None:
            selection = self.launcher.selection.get().strip()
            if selection:
                selected = Path(selection).expanduser()
                selected = selected if selected.is_absolute() else self.cwd / selected
                if selected.is_file():
                    source = selected
        directory = source.parent if source is not None else self.cwd
        stem = f"{source.stem}.{self.command}" if source is not None else self.command
        candidate = directory / f"{stem}.log"
        number = 2
        while candidate.exists():
            candidate = directory / f"{stem}.{number}.log"
            number += 1
        self.log.set(str(candidate))

    def choose_log(self):
        from tkinter import filedialog
        value = filedialog.asksaveasfilename(parent=self.window, initialdir=str(self.cwd), defaultextension=".log",
                                           filetypes=[("Log file", "*.log"), ("All files", "*")])
        if value:
            self.log.set(value)

    def start(self):
        from tkinter import messagebox
        try:
            arguments = self.arguments()
            config_value = self.variables["config_path"].get().strip()
            config = Path(config_value).expanduser() if config_value else None
            if config and not config.is_absolute():
                config = self.cwd / config
            namespace = validate_arguments(arguments, config)
            for name in ("input", "media", "audio", "transcript", "with_text", "translated_audio"):
                value = getattr(namespace, name, None)
                if value:
                    path = Path(value).expanduser()
                    path = path if path.is_absolute() else self.cwd / path
                    if not path.is_file():
                        raise ValueError(f"--{name.replace('_', '-')} must be an existing file:\n{path}")
            log = Path(self.log.get()).expanduser() if self.log.get().strip() else None
            if log:
                log = log if log.is_absolute() else self.cwd / log
                if log.exists():
                    raise ValueError("Choose a new log filename. Existing logs are not overwritten.")
                if not log.parent.is_dir():
                    raise ValueError("The log folder must already exist.")
            run = OutputWindow(self.launcher, process_command(arguments), self.cwd, log)
            self.launcher.runs.append(run)
        except (OSError, ValueError) as error:
            messagebox.showerror("Check command parameters", str(error), parent=self.window)

    def close(self):
        if self in self.launcher.forms:
            self.launcher.forms.remove(self)
        self.window.destroy()


class OutputWindow:
    def __init__(self, launcher, argv, cwd, log):
        import tkinter as tk
        from tkinter import ttk
        from tkinter.scrolledtext import ScrolledText
        self.launcher = launcher
        self.argv, self.cwd = list(argv), cwd
        self.base_log = Path(log) if log else None
        self.restart_count = 0
        self._closing = False
        self._terminal_received = False
        self.window = tk.Toplevel(launcher.root)
        self.window.title("CLI output — " + argv[4])
        self.window.geometry("1050x650")
        body = ttk.Frame(self.window, padding=12)
        body.pack(fill="both", expand=True)
        self.status = selectable_label(body, text="Running…", style="Heading.TLabel")
        self.status.pack(anchor="w", pady=(0, 8))
        self.text = ScrolledText(body, wrap="word", font=("Consolas", 10), background="#17212b", foreground="#e5edf5")
        self.text.pack(fill="both", expand=True)
        self.text.configure(exportselection=False)
        self.text.bind("<Control-c>", self.copy_selection)
        self.text.bind("<Command-c>", self.copy_selection)
        self.text.bind("<Button-3>", self.copy_menu)
        controls = ttk.Frame(body)
        controls.pack(fill="x", pady=(8, 0))
        self.stop_button = copyable_button(controls, text="Stop command", command=self.stop)
        self.stop_button.pack(side="right")
        copyable_button(controls, text="Copy output", command=self.copy).pack(side="left")
        self._start_command(self.base_log)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.poll_after = self.window.after(70, self.poll)

    def append(self, text):
        follow = self.text.yview()[1] >= 0.99
        self.text.configure(state="normal")
        self.text.insert("end", text)
        self.text.configure(state="disabled")
        if follow:
            self.text.see("end")

    def poll(self):
        try:
            for _ in range(150):
                kind, value = self.runner.events.get_nowait()
                if kind == "output":
                    self.append(value.replace("\r\n", "\n").replace("\r", "\n"))
                elif kind == "prompt":
                    self.answer_prompt(value)
                else:
                    if kind == "error":
                        status = "Failed: " + str(value)
                    elif self.runner.stopping.is_set():
                        status = f"Stopped (exit code {value}). Completed artifacts and caches are retained."
                    else:
                        status = "Completed successfully." if value == 0 else f"Failed (exit code {value}). See output above."
                    self.status.configure(text=status)
                    self.append("\n" + status + "\n")
                    self._terminal_received = True
                    self.stop_button.configure(state="disabled")
                    if not self.launcher.closed and self.launcher.selection.get().strip():
                        self.launcher.scan()
        except queue.Empty:
            pass
        if self._terminal_received and not self._restart_ready and self.runner.finished.is_set() and not self._closing:
            self.stop_button.configure(text="Start command", command=self.restart, state="normal")
            self._restart_ready = True
        self.poll_after = self.window.after(70, self.poll)

    def _start_command(self, log):
        from .gui_history import history_directory
        self._terminal_received = False
        self._restart_ready = False
        self.append(f"Working directory: {self.cwd}\n{display_command(self.argv)}\n")
        if log:
            self.append(f"Log file: {log}\n")
        self.status.configure(text="Running…")
        self.stop_button.configure(text="Stop command", command=self.stop, state="normal")
        self.runner = CommandProcess(self.argv, self.cwd, log, history_path=history_directory(), interactive=True)
        self.runner.start()

    def answer_prompt(self, prompt):
        from tkinter import simpledialog
        context = self.text.get("end-35l", "end-1c")[-6000:]
        self.status.configure(text="Waiting for your answer…")
        answer = simpledialog.askstring("Command needs input", context + "\n" + prompt,
                                        parent=self.window)
        self.runner.respond(answer)
        self.append((prompt or "Answer: ") + ("[cancelled]" if answer is None else answer) + "\n")
        self.status.configure(text="Running…")

    def restart(self):
        if self._closing or not self._terminal_received or not self.runner.finished.is_set():
            return
        self.restart_count += 1
        log = None
        if self.base_log:
            log = self.base_log.with_name(f"{self.base_log.stem}.restart-{self.restart_count}{self.base_log.suffix}")
            while log.exists():
                self.restart_count += 1
                log = self.base_log.with_name(f"{self.base_log.stem}.restart-{self.restart_count}{self.base_log.suffix}")
        self.append("\nRestarting command…\n")
        self._start_command(log)

    def copy(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(self.text.get("1.0", "end-1c"))

    def copy_selection(self, _event=None):
        selection = self.text.tag_ranges("sel")
        if selection:
            value = self.text.get(*selection)
            self.window.clipboard_clear()
            self.window.clipboard_append(value)
        return "break"

    def copy_menu(self, event):
        import tkinter as tk
        self.text.focus_set()
        previous = getattr(self, "_copy_menu", None)
        if previous is not None:
            previous.destroy()
        menu = tk.Menu(self.text, tearoff=False)
        self._copy_menu = menu
        menu.add_command(label="Copy", accelerator="Ctrl+C", command=self.copy_selection,
                         state="normal" if self.text.tag_ranges("sel") else "disabled")
        menu.add_command(label="Copy all output", command=self.copy)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def stop(self):
        self.status.configure(text="Stopping command…")
        self.stop_button.configure(state="disabled")
        self.runner.stop()

    def close(self):
        from tkinter import messagebox
        if not self.runner.finished.is_set():
            if messagebox.askyesno("Stop command?", "Stop the running command and close this output window?", parent=self.window):
                self._closing = True
                self.stop()
                self.window.after(100, self._wait_close)
            return
        self._destroy()

    def _wait_close(self):
        if self.runner.finished.is_set():
            self._destroy()
        else:
            self.window.after(100, self._wait_close)

    def _destroy(self):
        self._closing = True
        self.window.after_cancel(self.poll_after)
        if self in self.launcher.runs:
            self.launcher.runs.remove(self)
        self.window.destroy()


if __name__ == "__main__":
    raise SystemExit(main())
