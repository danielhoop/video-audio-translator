"""Separate Tk desktop application. Launch with python -m video_audio_translator.gui."""

import argparse
import queue
import threading
from pathlib import Path

from .gui_commands import (PIPELINE_STEPS, actions, choices, command_arguments, default_label,
                           display_command, flag, parsers, path_role, pipeline_page,
                           process_command, validate_arguments, values_from_arguments)
from .gui_discovery import Inventory, discover, suggestions
from .gui_process import CommandProcess


def main(argv=None):
    bootstrap = argparse.ArgumentParser(description="Separate desktop launcher for video-audio-translator.")
    bootstrap.add_argument("path", nargs="?", type=Path, help="Initial file or folder to search.")
    bootstrap.add_argument("--config", type=Path, help="Application configuration JSON.")
    bootstrap.add_argument("--working-directory", type=Path, default=Path.cwd())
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
        self.body.bind("<Configure>", lambda _: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda event: self.canvas.itemconfigure(item, width=event.width))

    def wheel(self, event):
        direction = -1 if getattr(event, "num", None) == 4 else 1
        units = int(-event.delta / 120) if getattr(event, "delta", 0) else direction
        self.canvas.yview_scroll(units, "units")


class Launcher:
    def __init__(self, root, args):
        import tkinter as tk
        from tkinter import ttk
        self.root = root
        self.selection = tk.StringVar(value=str(args.path.expanduser().resolve()) if args.path else "")
        self.cwd = tk.StringVar(value=str(args.working_directory.expanduser().resolve()))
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
        ttk.Label(body, text="Video / Audio Translator", style="Title.TLabel").pack(anchor="w")
        ttk.Label(body, text="Choose your source, then a complete workflow or an individual command.").pack(anchor="w", pady=(5, 18))
        row = ttk.Frame(body)
        row.pack(fill="x")
        ttk.Entry(row, textvariable=self.selection).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Choose file…", command=self.choose_file).pack(side="left", padx=5)
        ttk.Button(row, text="Choose folder…", command=self.choose_folder).pack(side="left")
        ttk.Button(row, text="Scan", command=self.scan).pack(side="left", padx=(5, 0))
        self.scan_status = ttk.Label(body, text="Select a file or folder to discover related inputs.")
        self.scan_status.pack(anchor="w", pady=(6, 12))
        self.selection.trace_add("write", lambda *_: self._selection_changed())
        self.scan_after = None
        settings = ttk.LabelFrame(body, text="Execution context", padding=8)
        settings.pack(fill="x", pady=(0, 15))
        settings.columnconfigure(1, weight=1)
        for index, (label, variable, callback) in enumerate([
            ("Working directory", self.cwd, self.choose_cwd), ("Configuration (optional)", self.config, self.choose_config)
        ]):
            ttk.Label(settings, text=label).grid(row=index, column=0, sticky="w", padx=(0, 8), pady=3)
            ttk.Entry(settings, textvariable=variable).grid(row=index, column=1, sticky="ew")
            ttk.Button(settings, text="Browse…", command=callback).grid(row=index, column=2, padx=(8, 0))
        ttk.Label(settings, text="Relative CLI paths and model directories resolve against the working directory.").grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(5, 0))
        ttk.Button(body, text="Run complete translation pipeline", command=lambda: self.open_command("run")).pack(fill="x", ipady=9)
        ttk.Button(body, text="Command history…", command=self.show_history).pack(anchor="e", pady=(8, 0))
        ttk.Label(body, text="Individual commands", style="Heading.TLabel").pack(anchor="w", pady=(17, 6))
        page = ScrollPage(body)
        page.frame.pack(fill="both", expand=True)
        page.body.columnconfigure(1, weight=1)
        for index, (name, parser) in enumerate(self.command_parsers.items()):
            if name == "run":
                continue
            ttk.Button(page.body, text=name, width=27, command=lambda name=name: self.open_command(name)).grid(
                row=index, column=0, sticky="ew", padx=(0, 14), pady=4)
            ttk.Label(page.body, text=parser.description or self.command_help(name), wraplength=560).grid(
                row=index, column=1, sticky="w", pady=4)
        root.bind("<MouseWheel>", page.wheel)
        root.bind("<Button-4>", page.wheel)
        root.bind("<Button-5>", page.wheel)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.scan_poll_after = root.after(100, self.poll_scan)
        if self.selection.get():
            self.scan()

    def command_help(self, name):
        if name == "review-video-text":
            return "Open the existing video-text review GUI to accept, edit or reject visual text."
        # Subparser help is defined on the parent's pseudo-actions.
        from .cli import build_parser
        parent = build_parser(use_config_defaults=False)
        sub = next(item for item in parent._actions if isinstance(item, argparse._SubParsersAction))
        return next((item.help for item in sub._choices_actions if item.dest == name), "")

    def choose_file(self):
        from tkinter import filedialog
        value = filedialog.askopenfilename(parent=self.root, title="Choose a source file")
        if value:
            self.selection.set(value)

    def choose_folder(self):
        from tkinter import filedialog
        value = filedialog.askdirectory(parent=self.root, title="Search this folder and its subfolders")
        if value:
            self.selection.set(value)

    def choose_cwd(self):
        from tkinter import filedialog
        value = filedialog.askdirectory(parent=self.root, initialdir=self.cwd.get())
        if value:
            self.cwd.set(value)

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
        ttk.Label(body, text="Select a call to load its settings. Loading does not execute it.", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(body, text=f"History location: {history_directory()}", wraplength=1050).pack(anchor="w", pady=(6, 10))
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
        ttk.Button(controls, text="Copy command", command=copy).pack(side="left")
        ttk.Button(controls, text="Load settings", command=load).pack(side="right")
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
        self.auto_inputs = {}
        self.log = tk.StringVar()
        self.skip = {}
        self.page_order = ["general", *PIPELINE_STEPS, "review"] if command == "run" else ["parameters", "review"]
        outer = ttk.Frame(self.window, padding=16)
        outer.pack(fill="both", expand=True)
        self.heading = ttk.Label(outer, style="Title.TLabel")
        self.heading.pack(anchor="w")
        ttk.Label(outer, text=f"Working directory: {cwd}").pack(anchor="w", pady=(3, 8))
        ttk.Label(outer, text="Blank fields inherit CLI/config defaults. Repeated values: one per line. Changes update the command below.",
                  wraplength=980).pack(anchor="w", pady=(0, 8))
        self.host = ttk.Frame(outer)
        self.host.pack(fill="both", expand=True)
        all_actions = actions(self.parser)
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
                ttk.Checkbutton(body, text="Skip this step", variable=variable, command=self.sync_skip).pack(anchor="w", pady=(0, 8))
                explanation = {
                    "validate-config": "Validate the selected configuration before processing.",
                    "transcribe": "Create a source transcript. If skipped, choose an existing source JSON in Transcription output.",
                    "translate": "Translate the transcript. If skipped, choose an existing target JSON in Output.",
                    "prepare-speech": "Optional: apply a pronunciation map in place. With no map, the CLI omits this step automatically.",
                    "synthesize": "Create narration. If skipped, choose existing narration in Speech output for later video assembly.",
                    "translate-video-text": "Optional: choose extract or extract-and-integrate to enable visual text processing. Default: no.",
                    "mux": "Assemble the translated video. Audio-only inputs and previews skip assembly automatically."
                }[page_name]
                ttk.Label(body, text=explanation, wraplength=920).pack(anchor="w", pady=(0, 12))
            if page_name == "review":
                self._review(body)
                continue
            for action in all_actions:
                if command == "run" and (action.dest == "skip" or pipeline_page(action) != page_name):
                    continue
                self._field(body, action)
        preview_box = ttk.LabelFrame(outer, text="Live CLI command (PowerShell on Windows)", padding=8)
        preview_box.pack(fill="x", pady=(12, 7))
        self.preview = tk.Text(preview_box, height=4, wrap="word", font=("Consolas", 10))
        self.preview.pack(fill="x")
        controls = ttk.Frame(outer)
        controls.pack(fill="x")
        ttk.Button(controls, text="Copy command", command=self.copy).pack(side="left")
        ttk.Button(controls, text="Reload config defaults", command=self.reload_defaults).pack(side="left", padx=8)
        self.start_button = ttk.Button(controls, text="Open existing review GUI" if command == "review-video-text" else "Start command", command=self.start)
        self.start_button.pack(side="right")
        self.next_button = ttk.Button(controls, text="Next →", command=self.next)
        self.next_button.pack(side="right", padx=8)
        self.back_button = ttk.Button(controls, text="← Back", command=self.back)
        self.back_button.pack(side="right")
        for variable in self.variables.values():
            variable.trace_add("write", lambda *_: self.update_preview())
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.window.bind(event, lambda event: self.pages[self.page_order[self.index]].wheel(event))
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.sync_skip()
        self.refresh_suggestions()
        self.show_page()

    def _field(self, parent, action):
        import tkinter as tk
        from tkinter import ttk
        variable = self.variables[action.dest]
        frame = ttk.LabelFrame(parent, text=flag(action) + (" *" if action.required else ""), padding=8)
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
        role = path_role(self.command, action)
        if action.type is Path:
            ttk.Button(row, text="Browse…", command=lambda: self.browse(action)).pack(side="left", padx=(6, 0))
        if role:
            ttk.Button(row, text="Suggestions…", command=lambda: self.pick_suggestion(action)).pack(side="left", padx=(6, 0))
        label = ttk.Label(frame, text=default_label(action), foreground="#555555", wraplength=920)
        label.pack(anchor="w", pady=(4, 0))
        if action.help:
            ttk.Label(frame, text=action.help, wraplength=920).pack(anchor="w", pady=(3, 0))
        if repeated:
            ttk.Label(frame, text="One value per line; do not add CLI flags or shell quotes.").pack(anchor="w")
        self.fields[action.dest] = (action, widget, label)

    def _review(self, body):
        from tkinter import ttk
        ttk.Label(body, text="Review and launch", style="Heading.TLabel").pack(anchor="w", pady=(0, 10))
        self.summary = ttk.Label(body, wraplength=920)
        self.summary.pack(anchor="w", pady=(0, 12))
        if self.command == "review-video-text":
            ttk.Label(body, text="The existing video-text review GUI will open in a separate process. "
                      "Use that window for all review actions; close it when finished. "
                      "If Input is blank, it will show its existing file chooser.", wraplength=920).pack(anchor="w", pady=(0, 12))
        ttk.Label(body, text="The CLI runs in a separate process. Its output opens in a new window.\n"
                  "It cannot ask terminal questions here. Set --auto-install=true to authorize missing packages/models, "
                  "and --overwrite=true to replace existing outputs. Otherwise the CLI keeps its normal protections and may stop with guidance.",
                  wraplength=920).pack(anchor="w", pady=(0, 18))
        ttk.Label(body, text="Optional log file (choose a new filename)").pack(anchor="w")
        row = ttk.Frame(body)
        row.pack(fill="x", pady=6)
        ttk.Entry(row, textvariable=self.log).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Choose log…", command=self.choose_log).pack(side="left", padx=(6, 0))
        ttk.Label(body, text="A selected folder supplies suggestions; each launch processes one selected input file.\n"
                  "Existing logs are never overwritten. The log captures merged CLI stdout and stderr.", wraplength=920).pack(anchor="w", pady=8)

    def current_values(self):
        return {name: variable.get() for name, variable in self.variables.items()}

    def arguments(self):
        return command_arguments(self.command, self.current_values(), self.parser)

    def update_preview(self):
        if not hasattr(self, "preview"):
            return
        command = display_command(process_command(self.arguments()))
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
        self.start_button.configure(state="normal" if name == "review" else "disabled")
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
        self.window.clipboard_append(display_command(process_command(self.arguments())))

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
        ttk.Label(body, text="Ranked by selected file, source metadata, generated-folder naming and target language.", wraplength=950).pack(anchor="w")
        table = ttk.Treeview(body, columns=("kind", "language", "path"), show="headings", selectmode="browse")
        for name, width in (("kind", 140), ("language", 75), ("path", 710)):
            table.heading(name, text=name.title())
            table.column(name, width=width)
        bar = ttk.Scrollbar(body, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        table.pack(fill="both", expand=True, pady=10)
        for index, item in enumerate(ranked):
            table.insert("", "end", iid=str(index), values=(item.kind, item.language, str(item.path)))
        if ranked:
            table.selection_set("0")
        else:
            ttk.Label(body, text="No matching files found. Wait for the scan, rescan from the main screen, or browse manually.").pack(anchor="w")

        def accept(_=None):
            selected = table.selection()
            if selected:
                self.variables[action.dest].set(str(ranked[int(selected[0])].path))
                self.auto_inputs.pop(action.dest, None)
                dialog.destroy()
        table.bind("<Double-1>", accept)
        table.bind("<Return>", accept)
        ttk.Button(body, text="Use selected file", command=accept).pack(side="right")

    def browse(self, action):
        from tkinter import filedialog
        name = flag(action)[2:]
        options = {"parent": self.window, "initialdir": str(self.cwd)}
        if "model-path" in name or name == "review-directory":
            value = filedialog.askdirectory(**options)
        elif "output" in name:
            value = filedialog.asksaveasfilename(**options)
        else:
            value = filedialog.askopenfilename(**options)
        if value:
            self.variables[action.dest].set(value)
            self.auto_inputs.pop(action.dest, None)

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
        self.window = tk.Toplevel(launcher.root)
        self.window.title("CLI output — " + argv[4])
        self.window.geometry("1050x650")
        body = ttk.Frame(self.window, padding=12)
        body.pack(fill="both", expand=True)
        self.status = ttk.Label(body, text="Running…", style="Heading.TLabel")
        self.status.pack(anchor="w", pady=(0, 8))
        self.text = ScrolledText(body, wrap="word", font=("Consolas", 10), background="#17212b", foreground="#e5edf5")
        self.text.pack(fill="both", expand=True)
        self.append(f"Working directory: {cwd}\n{display_command(argv)}\n")
        if log:
            self.append(f"Log file: {log}\n")
        controls = ttk.Frame(body)
        controls.pack(fill="x", pady=(8, 0))
        self.stop_button = ttk.Button(controls, text="Stop command", command=self.stop)
        self.stop_button.pack(side="right")
        ttk.Button(controls, text="Copy output", command=self.copy).pack(side="left")
        from .gui_history import history_directory
        self.runner = CommandProcess(argv, cwd, log, history_path=history_directory())
        self.runner.start()
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.poll_after = self.window.after(70, self.poll)

    def append(self, text):
        follow = self.text.yview()[1] >= 0.99
        self.text.configure(state="normal")
        self.text.insert("end", text)
        # Bound the live view; optional disk logging retains all output.
        if int(self.text.index("end-1c").split(".")[0]) > 15000:
            self.text.delete("1.0", "3000.0")
        self.text.configure(state="disabled")
        if follow:
            self.text.see("end")

    def poll(self):
        try:
            for _ in range(150):
                kind, value = self.runner.events.get_nowait()
                if kind == "output":
                    self.append(value.replace("\r\n", "\n").replace("\r", "\n"))
                else:
                    if kind == "error":
                        status = "Failed: " + str(value)
                    elif self.runner.stopping.is_set():
                        status = f"Stopped (exit code {value}). Completed artifacts and caches are retained."
                    else:
                        status = "Completed successfully." if value == 0 else f"Failed (exit code {value}). See output above."
                    self.status.configure(text=status)
                    self.append("\n" + status + "\n")
                    self.stop_button.configure(state="disabled")
                    if not self.launcher.closed and self.launcher.selection.get().strip():
                        self.launcher.scan()
        except queue.Empty:
            pass
        self.poll_after = self.window.after(70, self.poll)

    def copy(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(self.text.get("1.0", "end-1c"))

    def stop(self):
        self.status.configure(text="Stopping command…")
        self.stop_button.configure(state="disabled")
        self.runner.stop()

    def close(self):
        from tkinter import messagebox
        if not self.runner.finished.is_set():
            if messagebox.askyesno("Stop command?", "Stop the running command and close this output window?", parent=self.window):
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
        self.window.after_cancel(self.poll_after)
        if self in self.launcher.runs:
            self.launcher.runs.remove(self)
        self.window.destroy()


if __name__ == "__main__":
    raise SystemExit(main())
