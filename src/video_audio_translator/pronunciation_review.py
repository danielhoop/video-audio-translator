"""Desktop review for Latin words found in translated Russian/Ukrainian text."""

from pathlib import Path


class PronunciationReviewWindow:
    def __init__(self, root, args, candidates, movie_config_path, source_language, target_language,
                 mapping, pair):
        import tkinter as tk
        from tkinter import messagebox, ttk

        self.tk = tk
        self.messagebox = messagebox
        self.ttk = ttk
        self.root = root
        self.args = args
        self.candidates = candidates
        self.movie_config_path = Path(movie_config_path)
        self.source_language = source_language
        self.target_language = target_language
        self.mapping = mapping
        self.pair = pair
        from .number_harmonization import settings_from_config
        from .language_config import load_language_config
        self.number_settings = settings_from_config(getattr(args, "config_path", None),
                                                   load_language_config(self.movie_config_path, missing_ok=True))
        self.saved = True
        self.editor_index = None
        self.loading_editor = False
        self.closed = False
        self.autosave_after = None
        self.pending_sentence_edits = {}
        self.active_context = None
        self.loaded_sentence_values = {}
        self.loading_sentences = False
        self.sentence_editing = False
        self.confirming_sentences = False
        self.root.title(f"Manage terminology — {target_language.upper()}")
        self.root.geometry(f"1100x{min(950, max(650, self.root.winfo_screenheight() - 100))}")
        self.root.minsize(850, 650)

        outer = ttk.Frame(root, padding=12)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, text="Manage terminology", font=("Segoe UI", 15, "bold")).pack(side="left")
        ttk.Button(header, text="Save terminology", command=lambda: self.terminology.save()).pack(side="right")
        ttk.Label(outer, text="Manage translation words and cleanup rules, then review names and numbers for speech.").pack(anchor="w", pady=(3, 10))

        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill="both", expand=True)
        from .terminology_ui import TerminologyPanel
        translation_page = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(translation_page, text="Transl: words / cleanup")
        self.terminology = TerminologyPanel(translation_page, self)
        self.translation_page = translation_page
        self.synth_details = ttk.Frame(outer)
        self.synth_details.pack(fill="x")
        self.trees, self.tab_kinds = {}, {}
        self.sort_orders = {kind: ("status", False) for kind in ("word", "number")}
        self.heading_labels = {}
        self.unchecked_only = tk.BooleanVar(value=False)
        self.changed_only = tk.BooleanVar(value=False)
        columns = ("time", "word", "latin", "cyrillic", "status")
        for kind, title in (("word", "Synth: names / Latin words"), ("number", "Synth: numbers")):
            page = ttk.Frame(self.notebook)
            self.notebook.add(page, text=title)
            self.tab_kinds[str(page)] = kind
            if kind == "number":
                filters = ttk.Frame(page)
                filters.pack(fill="x")
                ttk.Checkbutton(filters, text="Unchecked only", variable=self.unchecked_only,
                                command=self.filter_candidates).pack(side="left")
                ttk.Checkbutton(filters, text="Changed by heuristics only", variable=self.changed_only,
                                command=self.filter_candidates).pack(side="left", padx=(12, 0))
            navigation = ttk.Frame(page)
            navigation.pack(fill="x", pady=3)
            ttk.Button(navigation, text="Home", command=lambda: self.navigate_boundary("first")).pack(side="left")
            ttk.Button(navigation, text="End", command=lambda: self.navigate_boundary("last")).pack(side="left", padx=6)
            table_frame = ttk.Frame(page)
            table_frame.pack(fill="both", expand=True)
            tree = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse", height=5)
            tree.tag_configure("accepted", foreground="#17652d")
            self.heading_labels[kind] = {}
            for name, heading, width, anchor in (
                ("time", "First time", 90, "e"), ("word", "Original text", 190, "w"),
                ("latin", "Numeric value" if kind == "number" else "Latin pronunciation", 220, "w"),
                ("cyrillic", "Target number" if kind == "number" else "Cyrillic pronunciation", 230, "w"),
                ("status", "Status", 150, "center"),
            ):
                self.heading_labels[kind][name] = heading
                tree.heading(name, text=heading, command=lambda kind=kind, column=name: self.sort_column(kind, column))
                tree.column(name, width=width, anchor=anchor, stretch=name != "time")
            scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=tree.yview)
            tree.configure(yscrollcommand=scrollbar.set)
            tree.pack(side="left", fill="both", expand=True)
            scrollbar.pack(side="right", fill="y")
            tree.bind("<<TreeviewSelect>>", self.select_candidate)
            tree.bind("<Home>", lambda event: self.navigate_boundary("first", event))
            tree.bind("<End>", lambda event: self.navigate_boundary("last", event))
            self.trees[kind] = tree
        self.tree = self.trees["word"]
        self.notebook.bind("<<NotebookTabChanged>>", self.switch_tab)

        editor = ttk.LabelFrame(self.synth_details, text="Selected candidate", padding=8)
        editor.pack(fill="x", pady=(10, 8))
        editor.columnconfigure(1, weight=1)
        self.word_label = tk.StringVar()
        self.latin_value = tk.StringVar()
        self.cyrillic_value = tk.StringVar()
        ttk.Label(editor, text="Word / number").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
        ttk.Label(editor, textvariable=self.word_label).grid(row=0, column=1, sticky="w", pady=3)
        self.input_label = ttk.Label(editor, text="Pronunciation (Latin)")
        self.input_label.grid(row=1, column=0, sticky="w", padx=(0, 8), pady=3)
        ttk.Entry(editor, textvariable=self.latin_value).grid(row=1, column=1, sticky="ew", pady=3)
        self.output_label = ttk.Label(editor, text="Pronunciation (Cyrillic)")
        self.output_label.grid(row=2, column=0, sticky="w", padx=(0, 8), pady=3)
        self.output_entry = ttk.Entry(editor, textvariable=self.cyrillic_value)
        self.output_entry.grid(row=2, column=1, sticky="ew", pady=3)
        number_buttons = ttk.Frame(editor)
        self.number_buttons = number_buttons
        self.decimal_button = ttk.Button(number_buttons, text="Use decimal", command=lambda: self.choose_number("decimal"), state="disabled")
        self.decimal_button.pack(side="left")
        self.grouping_button = ttk.Button(number_buttons, text="Use thousands", command=lambda: self.choose_number("grouping"), state="disabled")
        self.grouping_button.pack(side="left", padx=(6, 0))
        ttk.Label(editor, text="Occurrence/context").grid(row=4, column=0, sticky="w", padx=(0, 8), pady=4)
        occurrence = ttk.Frame(editor)
        occurrence.grid(row=4, column=1, sticky="ew", pady=4)
        self.context_value = tk.StringVar(value="1")
        self.context_choice = ttk.Combobox(occurrence, textvariable=self.context_value, width=9, state="disabled")
        self.context_choice.pack(side="left")
        self.context_choice.bind("<<ComboboxSelected>>", self.select_context)
        self.context_time = tk.StringVar()
        ttk.Label(occurrence, textvariable=self.context_time).pack(side="left", padx=(8, 0))
        for row, label, attribute in (
            (5, f"Source sentence ({source_language.upper()})", "source_sentence_text"),
            (6, f"Translated sentence ({target_language.upper()})", "target_sentence_text"),
        ):
            ttk.Label(editor, text=label).grid(row=row, column=0, sticky="nw", padx=(0, 8), pady=4)
            context = ttk.Frame(editor)
            context.grid(row=row, column=1, sticky="ew", pady=4)
            field = tk.Text(context, height=2, width=1, wrap="word", state="disabled")
            field.tag_configure("candidate", background="#fff1a8")
            field.bind("<<Modified>>", self.sentence_changed)
            field.bind("<FocusOut>", self.sentence_focus_out)
            bar = ttk.Scrollbar(context, orient="vertical", command=field.yview)
            field.configure(yscrollcommand=bar.set)
            field.pack(side="left", fill="both", expand=True)
            bar.pack(side="right", fill="y")
            setattr(self, attribute, field)
        self.latin_value.trace_add("write", self.mark_dirty)
        self.cyrillic_value.trace_add("write", self.mark_dirty)

        from .cli import build_parser
        from .translation import load_transcript
        from .speech_review_preview import PreviewWorker
        self.document = load_transcript(args.input)
        self.preview_defaults = build_parser(getattr(args, "config_path", None), invocation=[
            "synthesize", "--input", str(args.input)]).parse_args(["synthesize", "--input", str(args.input)])
        self.preview_defaults.config_path = getattr(args, "config_path", None)
        if getattr(args, "auto_install", None) is not None:
            self.preview_defaults.auto_install = args.auto_install
        self.preview_defaults.invocation = []
        self.preview_worker = PreviewWorker(self.preview_defaults, self.preview_defaults.auto_install)
        from .backend_registry import read_config
        self.application_config = read_config(getattr(args, "config_path", None))
        registry = self.application_config["synthesize"]
        selected_model = self.preview_defaults.synth_model or registry.get("default_models_by_language", {}).get(target_language) or registry["default_model"]
        self.initial_preview_model = selected_model
        preview_controls = ttk.LabelFrame(self.synth_details, text="Listen to the selected sentence", padding=6)
        preview_controls.pack(fill="x", pady=(0, 8))
        self.model_value = tk.StringVar(value=selected_model)
        self.voice_value = tk.StringVar(value=self.preview_defaults.voice or "")
        self.device_value = tk.StringVar(value=self.preview_defaults.device)
        self.speed_value = tk.StringVar(value=str(self.preview_defaults.speed))
        options = ttk.Frame(preview_controls)
        options.pack(fill="x")
        ttk.Label(options, text="Model").pack(side="left")
        models = [name for name, model in registry["models"].items() if target_language in model.get("languages", {})]
        model_box = ttk.Combobox(options, textvariable=self.model_value, values=models, state="readonly", width=17)
        model_box.pack(side="left", padx=(4, 10))
        model_box.bind("<<ComboboxSelected>>", self.change_preview_model)
        ttk.Label(options, text="Voice (blank = default)").pack(side="left")
        self.voice_box = ttk.Combobox(options, textvariable=self.voice_value, state="readonly", width=17)
        self.voice_box.pack(side="left", padx=(4, 10))
        ttk.Combobox(options, textvariable=self.device_value, values=("cpu", "cuda"), state="readonly", width=7).pack(side="left", padx=(0, 10))
        ttk.Label(options, text="Speed").pack(side="left")
        ttk.Spinbox(options, textvariable=self.speed_value, from_=0.5, to=2.0, increment=0.05, width=5).pack(side="left", padx=4)
        self.update_preview_voices()
        playback = ttk.Frame(preview_controls)
        playback.pack(fill="x", pady=(6, 0))
        ttk.Button(playback, text="Play original sentence", command=self.play_original).pack(side="left")
        ttk.Button(playback, text="Synthesize sentence", command=self.synthesize_sentence).pack(side="left", padx=6)
        ttk.Button(playback, text="Translate again", command=self.translate_again).pack(side="left", padx=(0, 6))
        ttk.Button(playback, text="Stop", command=self.stop_preview).pack(side="left")
        self.preview_activity = ttk.Progressbar(playback, mode="indeterminate", length=100)
        self.last_synthesis_serial = None

        buttons = ttk.Frame(self.synth_details)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Identify problems", command=self.identify).pack(side="left")
        ttk.Button(buttons, text="Transliterate all", command=self.transliterate_all).pack(side="left", padx=(6, 0))
        ttk.Button(buttons, text="Transliterate", command=self.transliterate_one).pack(side="left", padx=(6, 0))
        ttk.Button(buttons, text="Accept / next unchecked", command=self.accept_next).pack(side="left", padx=(6, 0))
        self.ignore_button = ttk.Button(buttons, text="Ignore / keep original", command=self.toggle_ignore)
        self.ignore_button.pack(side="left", padx=(6, 0))
        save_buttons = ttk.Frame(outer)
        self.save_buttons = save_buttons
        save_buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(save_buttons, text="Save", command=self.save).pack(side="left")
        ttk.Button(save_buttons, text="Save and close", command=self.save_and_close).pack(side="right")
        ttk.Button(save_buttons, text="Close", command=self.close_window).pack(side="right", padx=(0, 6))
        self.save_status = tk.StringVar(value="All changes saved")
        ttk.Label(save_buttons, textvariable=self.save_status).pack(side="left", padx=12)
        prepared_panel = ttk.LabelFrame(self.synth_details, text="Prepared sentence (last synthesis)", padding=6)
        prepared_panel.pack(fill="x", pady=(8, 0))
        self.prepared_sentence_text = tk.Text(prepared_panel, height=2, width=1, wrap="word", state="disabled")
        prepared_scroll = ttk.Scrollbar(prepared_panel, orient="vertical", command=self.prepared_sentence_text.yview)
        self.prepared_sentence_text.configure(yscrollcommand=prepared_scroll.set)
        self.prepared_sentence_text.pack(side="left", fill="both", expand=True)
        prepared_scroll.pack(side="right", fill="y")
        self.status = tk.StringVar(value=f"Transliteration map: {pair}")
        ttk.Label(self.synth_details, textvariable=self.status, wraplength=1000).pack(anchor="w", pady=(8, 0))
        self.root.protocol("WM_DELETE_WINDOW", self.close_window)
        self.preview_poll = self.root.after(100, self.poll_preview)
        self.populate()
        self.synth_details.pack_forget()
        if target_language not in {"ru", "uk"}:
            self.notebook.tab(1, state="disabled")
            self.notebook.tab(2, state="disabled")
            self.terminology.location.set(self.terminology.location.get() + " — Synthesis review supports Russian/Ukrainian.")
        if self.tree.get_children():
            first = self.tree.get_children()[0]
            self.tree.selection_set(first)
            self.tree.focus(first)

    def mark_dirty(self, *_):
        if not self.loading_editor:
            self.schedule_autosave()

    def sentence_changed(self, event):
        field = event.widget
        if not field.edit_modified():
            return
        field.edit_modified(False)
        if self.loading_sentences or self.loading_editor or self.editor_index is None:
            return
        self.saved = False
        self.sentence_editing = True
        self.cancel_autosave()
        self.save_status.set("Sentence edits pending — confirmation required")

    def sentence_focus_out(self, _event=None):
        if self.sentence_editing and not self.confirming_sentences:
            self.commit_editor_without_refresh()
            self.schedule_autosave()

    def commit_sentence_edits(self):
        from .sentence_edits import apply_local_edit, sentence_text
        context = getattr(self, "active_context", None)
        if context is None:
            return
        item = self.candidates[self.editor_index]
        for field, attribute, language in (("source_sentence", "source_sentence_text", getattr(self, "source_language", "de")),
                                            ("target_sentence", "target_sentence_text", self.target_language)):
            original = self.loaded_sentence_values.get(field)
            widget = getattr(self, attribute, None)
            if original is None or widget is None or not hasattr(widget, "get"):
                continue
            text = widget.get("1.0", "end-1c")
            if not isinstance(text, str):
                continue
            text = sentence_text(text)
            if text == original:
                continue
            before = context.get("local_sentence_edits", {}).get(field, {}).get("original", original)
            key = (language, sentence_text(before))
            if not item.get("contexts"):
                item["contexts"] = [context]
            apply_local_edit(self.candidates, field, original, text)
            if text == sentence_text(before):
                self.pending_sentence_edits.pop(key, None)
            else:
                self.pending_sentence_edits[key] = {"language": language, "old": before, "new": text}
            self.loaded_sentence_values[field] = text
            self.saved = False
        self.sentence_editing = False

    def cancel_autosave(self):
        pending = getattr(self, "autosave_after", None)
        if pending is not None:
            self.root.after_cancel(pending)
            self.autosave_after = None

    def schedule_autosave(self):
        self.saved = False
        if hasattr(self, "save_status"):
            self.save_status.set("Unsaved changes — autosaving…")
        self.cancel_autosave()
        if hasattr(self, "root") and not getattr(self, "closed", False):
            self.autosave_after = self.root.after(750, self.autosave_current)

    def autosave_current(self):
        self.autosave_after = None
        if getattr(self, "closed", False):
            return
        self.commit_editor_without_refresh()
        if not self.saved and self.persist_changes(show_errors=False):
            index = self.editor_index
            if index is not None and str(index) in self.tree.get_children():
                item = self.candidates[index]
                self.tree.item(str(index), values=self.row_values(item),
                               tags=("accepted",) if item.get("accepted") or item.get("ignored") else ())

    def navigate_boundary(self, boundary, event=None):
        if event is not None and event.widget is not self.tree:
            return "break"
        if not self.autosave_before_navigation():
            return "break"
        rows = self.tree.get_children()
        if not rows:
            return "break"
        identifier = rows[0] if boundary == "first" else rows[-1]
        self.tree.selection_set(identifier)
        self.tree.focus(identifier)
        self.tree.see(identifier)
        if hasattr(self.tree, "focus_set"):
            self.tree.focus_set()
        self.select_candidate()
        return "break"

    @staticmethod
    def candidate_status(item):
        return ("ignored" if item.get("ignored") else "accepted" if item.get("accepted") else
                "ambiguous number" if item.get("kind") == "number" and item.get("ambiguous") else
                "unchecked" if item.get("kind") == "number" else item.get("transliteration_status", "pending"))

    def row_values(self, item):
        return (f"{item['first_start']:.3f}s", item["word"], item.get("latin_pronunciation") or "",
                item.get("pronunciation") or "", self.candidate_status(item))

    def update_review_in_place(self):
        """Keep the current display order and context while reflecting review edits."""
        for tree in getattr(self, "trees", {None: self.tree}).values():
            if hasattr(tree, "item"):
                for identifier in tree.get_children():
                    item = self.candidates[int(identifier)]
                    tree.item(identifier, values=self.row_values(item),
                              tags=("accepted",) if item.get("accepted") or item.get("ignored") else ())
        if self.editor_index is not None:
            item = self.candidates[self.editor_index]
            self.loading_editor = True
            self.latin_value.set(item.get("latin_pronunciation") or "")
            self.cyrillic_value.set(item.get("pronunciation") or "")
            self.ignore_button.configure(text="Restore candidate" if item.get("ignored") else "Ignore / keep original")
            self.loading_editor = False

    def sort_key(self, identifier, column):
        from decimal import Decimal, InvalidOperation
        item = self.candidates[int(identifier)]
        if column == "time":
            return (0, item["first_start"])
        if column == "status":
            return (bool(item.get("accepted") or item.get("ignored")), self.candidate_status(item).casefold())
        value = {"word": item["word"], "latin": item.get("latin_pronunciation") or "",
                 "cyrillic": item.get("pronunciation") or "", "status": self.candidate_status(item)}[column]
        if item.get("kind") == "number" and column in ("word", "latin", "cyrillic"):
            from .number_harmonization import parse_number
            try:
                canonical = (parse_number(value, self.number_settings)[0] if column == "word" else
                             item.get("latin_pronunciation") or "")
                number = Decimal(canonical)
                if number.is_finite():
                    return (0, number)
            except (ValueError, InvalidOperation):
                pass
        return (1, value.casefold())

    def apply_sort(self, kind):
        order = getattr(self, "sort_orders", {}).get(kind)
        if order is None:
            return
        column, reverse = order
        tree = self.trees[kind]
        identifiers = sorted(tree.get_children(), key=lambda identifier: self.sort_key(identifier, column), reverse=reverse)
        for position, identifier in enumerate(identifiers):
            tree.move(identifier, "", position)
        for name, label in self.heading_labels[kind].items():
            tree.heading(name, text=label + ((" ▼" if reverse else " ▲") if name == column else ""))

    def sort_column(self, kind, column):
        self.commit_editor_without_refresh()
        previous = self.sort_orders.get(kind)
        self.sort_orders[kind] = (column, not previous[1] if previous and previous[0] == column else False)
        tree = self.trees[kind]
        if self.editor_index is not None and str(self.editor_index) in tree.get_children():
            item = self.candidates[self.editor_index]
            tree.item(str(self.editor_index), values=self.row_values(item),
                      tags=("accepted",) if item.get("accepted") or item.get("ignored") else ())
        self.apply_sort(kind)

    def populate(self):
        for kind, tree in getattr(self, "trees", {None: self.tree}).items():
            for child in tree.get_children():
                tree.delete(child)
            for index, item in enumerate(self.candidates):
                if kind is not None and item.get("kind", "word") != kind:
                    continue
                if kind == "number" and self.unchecked_only.get() and (item.get("accepted") or item.get("ignored")):
                    continue
                if kind == "number" and self.changed_only.get():
                    from .number_harmonization import changed_by_heuristics
                    if not changed_by_heuristics(item["word"], self.target_language, self.number_settings):
                        continue
                tree.insert("", "end", iid=str(index), values=self.row_values(item))
                if hasattr(tree, "item"):
                    tree.item(str(index), tags=("accepted",) if item.get("accepted") or item.get("ignored") else ())
            self.apply_sort(kind)

    def switch_tab(self, _event=None):
        if hasattr(self, "translation_page") and self.notebook.select() == str(self.translation_page):
            if not self.autosave_before_navigation():
                previous = next(page for page, kind in self.tab_kinds.items() if self.trees[kind] is self.tree)
                self.notebook.select(previous)
                return
            self.stop_preview()
            self.synth_details.pack_forget()
            return
        if hasattr(self, "synth_details"):
            self.synth_details.pack(fill="x", before=self.save_buttons)
        tree = self.trees[self.tab_kinds[self.notebook.select()]]
        if tree is self.tree:
            return
        if not self.autosave_before_navigation():
            previous = next(page for page, kind in self.tab_kinds.items() if self.trees[kind] is self.tree)
            self.notebook.select(previous)
            return
        self.stop_preview()
        self.tree = tree
        children = self.tree.get_children()
        self.refresh(int(children[0]) if children else None)

    def filter_candidates(self):
        self.commit_editor()
        self.refresh(self.editor_index)

    def selected_index(self):
        selection = self.tree.selection()
        return int(selection[0]) if selection else None

    def commit_editor(self):
        self.commit_editor_without_refresh()

    def refresh(self, index=None):
        previous = self.editor_index
        revision = getattr(self, "candidate_revision", 0)
        requested_key = self.candidate_key(self.candidates[index]) if index is not None and index < len(self.candidates) else None
        self.populate()
        if index is None or str(index) not in self.tree.get_children():
            children = self.tree.get_children()
            index = int(children[0]) if children else None
        if previous is not None and index != previous and not self.saved:
            if not self.persist_changes():
                if str(previous) in self.tree.get_children():
                    self.tree.selection_set(str(previous))
                    self.tree.focus(str(previous))
                return False
            if revision != getattr(self, "candidate_revision", 0):
                return self.refresh(self.index_for_key(requested_key, self.editor_index))
        self.editor_index = None
        if index is not None:
            self.tree.selection_set(str(index))
            self.tree.focus(str(index))
            self.tree.see(str(index))
            self.select_candidate()
        else:
            self.loading_editor = True
            self.word_label.set("")
            self.latin_value.set("")
            self.cyrillic_value.set("")
            if hasattr(self, "context_choice"):
                self.context_choice.configure(values=(), state="disabled")
                self.context_value.set("")
            if hasattr(self, "number_buttons"):
                self.number_buttons.grid_remove()
            self.display_context({})
            self.loading_editor = False
        return True

    def select_candidate(self, _event=None):
        if _event is not None and getattr(_event, "widget", self.tree) is not self.tree:
            return
        index = self.selected_index()
        if index is None:
            return
        previous = self.editor_index
        requested_key = self.candidate_key(self.candidates[index])
        if previous is not None and index != previous and not self.autosave_before_navigation():
            self.tree.selection_set(str(previous))
            self.tree.focus(str(previous))
            return
        index = self.index_for_key(requested_key)
        if index is None:
            return  # Saving may have removed the clicked row along with its last occurrence.
        if index != self.editor_index and hasattr(self, "preview_worker"):
            self.stop_preview()
        self.commit_editor_without_refresh()
        item = self.candidates[index]
        self.editor_index = index
        self.loading_editor = True
        self.word_label.set(item["word"])
        self.latin_value.set(item.get("latin_pronunciation") or "")
        self.cyrillic_value.set(item.get("pronunciation") or "")
        contexts = self.contexts_for(item)
        if hasattr(self, "context_choice"):
            self.context_choice.configure(values=tuple(str(index) for index in range(1, len(contexts) + 1)),
                                          state="readonly" if len(contexts) > 1 else "disabled")
            self.context_value.set("1")
        self.display_context(contexts[0], show_time=len(contexts) > 1)
        if hasattr(self, "input_label"):
            numeric = item.get("kind") == "number"
            self.input_label.configure(text="Numeric value (decimal point)" if numeric else "Pronunciation (Latin)")
            self.output_label.configure(text="Target number text" if numeric else "Pronunciation (Cyrillic)")
            self.output_entry.configure(state="readonly" if numeric else "normal")
            self.decimal_button.configure(state="normal" if numeric else "disabled")
            self.grouping_button.configure(state="normal" if numeric else "disabled")
            if numeric:
                self.number_buttons.grid(row=3, column=1, sticky="w", pady=3)
            else:
                self.number_buttons.grid_remove()
        self.ignore_button.configure(text="Restore candidate" if item.get("ignored") else "Ignore / keep original")
        self.loading_editor = False

    @staticmethod
    def contexts_for(item):
        return item.get("contexts") or [{"start": item.get("first_start", 0),
                                        "source_sentence": item.get("source_sentence"),
                                        "target_sentence": item.get("target_sentence")}]

    def select_context(self, _event=None):
        if self.editor_index is None:
            return
        self.commit_editor_without_refresh()
        contexts = self.contexts_for(self.candidates[self.editor_index])
        try:
            index = int(self.context_value.get()) - 1
        except ValueError:
            return
        if 0 <= index < len(contexts):
            if hasattr(self, "preview_worker"):
                self.stop_preview()
            self.display_context(contexts[index], show_time=len(contexts) > 1)

    def display_context(self, item, *, show_time=False):
        from .sentence_edits import sentence_text
        self.active_context = item
        self.loaded_sentence_values = {field: sentence_text(item[field]) if item.get(field) is not None else None
                                       for field in ("source_sentence", "target_sentence")}
        self.loading_sentences = True
        if hasattr(self, "context_time"):
            self.context_time.set(f"At {item.get('start', 0):.3f}s" if show_time else "")
        for attribute, key, unavailable in (
            ("source_sentence_text", "source_sentence", "Source sentence unavailable in this JSON."),
            ("target_sentence_text", "target_sentence", "Translated sentence unavailable in this JSON."),
        ):
            field = getattr(self, attribute, None)
            if field is not None:
                field.configure(state="normal")
                field.delete("1.0", "end")
                field.insert("1.0", item.get(key) or unavailable)
                if hasattr(field, "tag_add") and self.editor_index is not None:
                    candidate = self.candidates[self.editor_index]
                    if key == "target_sentence" and "character_start" in item:
                        field.tag_add("candidate", f"1.0+{item['character_start']}c", f"1.0+{item['character_end']}c")
                    elif key == "source_sentence" and item.get(key):
                        import re
                        if candidate.get("kind") == "number":
                            from .number_harmonization import number_matches
                            matches = number_matches(item[key], self.number_settings)
                        else:
                            matches = re.finditer(re.escape(candidate["word"]), item[key], flags=re.IGNORECASE)
                        for match in matches:
                            field.tag_add("candidate", f"1.0+{match.start()}c", f"1.0+{match.end()}c")
                if hasattr(field, "edit_modified"):
                    field.edit_modified(False)
                field.configure(state="normal" if item.get(key) is not None else "disabled")
        self.loading_sentences = False

    def commit_editor_without_refresh(self):
        index = self.editor_index
        if index is None or not self.word_label.get():
            return
        if getattr(self, "active_context", None) is not None:
            self.commit_sentence_edits()
        item = self.candidates[index]
        latin = self.latin_value.get().strip() or None
        cyrillic = self.cyrillic_value.get().strip() or None
        if item.get("kind") == "number":
            if latin != item.get("latin_pronunciation"):
                from .number_harmonization import format_number
                item["latin_pronunciation"] = latin
                try:
                    item["pronunciation"] = format_number(latin, self.target_language, self.number_settings)
                except ValueError:
                    item["pronunciation"] = None
                item["transliteration_status"] = "manual"
                item["accepted"] = False
                self.saved = False
            return
        if latin != item.get("latin_pronunciation") or cyrillic != item.get("pronunciation"):
            if cyrillic != item.get("pronunciation"):
                item["transliteration_status"] = "manual" if cyrillic else "pending"
            item["latin_pronunciation"] = latin
            item["pronunciation"] = cyrillic
            item["accepted"] = False
            self.saved = False

    def choose_number(self, interpretation):
        self.commit_editor()
        index = self.selected_index()
        if index is None or self.candidates[index].get("kind") != "number":
            return
        from .number_harmonization import parse_number, format_number
        item = self.candidates[index]
        try:
            canonical, _ = parse_number(item["word"], self.number_settings, interpretation=interpretation)
            item["latin_pronunciation"] = canonical
            item["pronunciation"] = format_number(canonical, self.target_language, self.number_settings)
            item["transliteration_status"] = "manual"
            item["ignored"] = False
            item["accepted"] = False
            self.saved = False
            self.update_review_in_place()
            self.schedule_autosave()
            self.status.set("Number interpretation selected.")
        except ValueError as error:
            self.status.set(str(error) + " Enter the numeric value manually.")

    def toggle_ignore(self):
        self.commit_editor()
        index = self.selected_index()
        if index is None:
            self.status.set("Select a candidate to ignore or restore.")
            return
        item = self.candidates[index]
        item["ignored"] = not item.get("ignored", False)
        item["accepted"] = False
        self.saved = False
        self.update_review_in_place()
        self.schedule_autosave()
        self.status.set("Ignored: original text will be kept."
                        if item["ignored"] else "Candidate restored; saved pronunciation fields are available again.")

    def identify(self):
        from .pronunciation import merge_candidate_review, update_pronunciation_candidates

        self.commit_editor()
        old = {(item.get("kind", "word"), item["word"].casefold()): item for item in self.candidates}
        try:
            found = update_pronunciation_candidates(self.args.input, self.movie_config_path,
                                                    config_path=self.args.config_path)
            self.candidates = [merge_candidate_review(candidate, old.get((candidate.get("kind", "word"), candidate["word"].casefold()), {}))
                               for candidate in found]
            self.refresh(0 if self.candidates else None)
            self.schedule_autosave()
            self.status.set(f"Identified {len(self.candidates)} candidates.")
        except (OSError, ValueError) as error:
            self.messagebox.showerror("Identification failed", str(error), parent=self.root)

    def transliterate_candidate(self, item, *, overwrite=False):
        if item.get("kind") == "number" or item.get("ignored") or item.get("pronunciation") and not overwrite:
            return False
        source_text = item.get("latin_pronunciation") or item["word"]
        from .pronunciation import apply_transliteration

        item["pronunciation"] = apply_transliteration(source_text, self.mapping, self.pair)
        item["transliteration_status"] = "manual" if item.get("latin_pronunciation") else "fallback"
        item["accepted"] = False
        return True

    def transliterate_one(self):
        self.commit_editor()
        index = self.selected_index()
        if index is None:
            self.status.set("Select a word first.")
            return
        if not self.transliterate_candidate(self.candidates[index], overwrite=True):
            self.status.set("Select an active Latin word to transliterate.")
            return
        self.status.set("Transliterated selected candidate.")
        self.update_review_in_place()
        self.schedule_autosave()

    def transliterate_all(self):
        self.commit_editor()
        changed = sum(self.transliterate_candidate(item) for item in self.candidates)
        self.update_review_in_place()
        self.schedule_autosave()
        self.status.set(f"Transliterated {changed} candidates; ignored and filled entries were preserved.")

    def accept_next(self):
        self.commit_editor()
        index = self.selected_index()
        if index is None:
            self.status.set("Select a candidate first.")
            return
        item = self.candidates[index]
        if item.get("kind") == "number" and not item.get("ignored"):
            from .number_harmonization import format_number
            try:
                format_number(item.get("latin_pronunciation"), self.target_language, self.number_settings)
            except ValueError as error:
                self.status.set(str(error))
                return
            # Accepting the displayed value fixes its interpretation for synthesis.
            item["transliteration_status"] = "manual"
        item["accepted"] = True
        self.saved = False
        kind = item.get("kind", "word")
        visible = [int(identifier) for identifier in self.tree.get_children()]
        position = visible.index(index)
        order = visible[position + 1:] + visible[:position]
        following = next((number for number in order if self.candidates[number].get("kind", "word") == kind
                          and not self.candidates[number].get("accepted") and not self.candidates[number].get("ignored")), None)
        if not self.refresh(following if following is not None else index):
            return
        if not self.saved:
            self.schedule_autosave()
        self.status.set("Accepted." if following is not None else
                        "All visible entries in this tab have been checked.")

    def confirm_current_review(self):
        """Explicit Save confirms only the displayed row; autosave never does."""
        index = self.editor_index
        if index is None or not hasattr(self, 'candidates'):
            return True
        item = self.candidates[index]
        if item.get('kind') == 'number' and not item.get('ignored'):
            from .number_harmonization import format_number
            try:
                format_number(item.get('latin_pronunciation'), self.target_language, self.number_settings)
            except ValueError as error:
                self.status.set(str(error))
                return False
            item['transliteration_status'] = 'manual'
        item['accepted'] = True
        self.saved = False
        return True

    def update_preview_voices(self):
        model = self.application_config["synthesize"]["models"].get(self.model_value.get(), {})
        catalog = model.get("languages", {}).get(self.target_language, {}).get("voice_ids", [])
        self.voice_box.configure(values=("", *catalog))
        if self.voice_value.get() not in ("", *catalog):
            self.voice_value.set("")

    def change_preview_model(self, _event=None):
        self.stop_preview()
        self.update_preview_voices()

    def selected_context(self):
        if self.editor_index is None:
            raise ValueError("Select a candidate first.")
        contexts = self.contexts_for(self.candidates[self.editor_index])
        value = int(self.context_value.get() or "1") - 1
        if not 0 <= value < len(contexts):
            raise ValueError("Select a valid occurrence/context.")
        return contexts[value]

    def stop_preview(self):
        active = False
        if hasattr(self, "preview_worker"):
            future = self.preview_worker.future
            active = future is not None and not future.done()
            self.preview_worker.stop()
        if hasattr(self, "preview_activity"):
            self.set_preview_busy(False)
            if active:
                self.status.set("Preview stopped.")

    def set_preview_busy(self, busy):
        if busy:
            self.preview_activity.pack(side="left", padx=10)
            self.preview_activity.start(10)
        else:
            self.preview_activity.stop()
            self.preview_activity.pack_forget()

    def show_prepared_sentence(self, sentence):
        self.prepared_sentence_text.configure(state="normal")
        self.prepared_sentence_text.delete("1.0", "end")
        self.prepared_sentence_text.insert("1.0", sentence)
        self.prepared_sentence_text.configure(state="disabled")

    def ensure_playback(self, consent):
        from .speech_review_preview import review_settings, ensure_packages
        from .backend_registry import backend_dependencies
        settings = review_settings(getattr(self.args, "config_path", None))
        ensure_packages(backend_dependencies(settings), self.preview_defaults.auto_install, consent)
        return settings

    def play_original(self):
        import copy
        try:
            context = copy.deepcopy(self.selected_context())
        except (ValueError, TypeError) as error:
            self.status.set(str(error))
            return
        def job(session, stopped, consent, progress):
            from .speech_review_preview import original_audio_range, audio_chunks, play_chunks
            settings = self.ensure_playback(consent)
            if stopped.is_set():
                return
            path, stream, start, end = original_audio_range(self.document, context, settings.get("audio-padding", 0.35))
            if not path.is_file():
                raise ValueError(f"Original media not found: {path}")
            rate = settings.get("sample-rate", 24000)
            progress(f"Playing original sentence ({start:.3f}–{end:.3f}s)…")
            play_chunks(audio_chunks(path, stream, start, end, rate, stopped), rate, stopped)
        self.preview_worker.submit(job)
        self.set_preview_busy(True)
        self.status.set("Preparing original-audio playback…")

    def synthesize_sentence(self):
        import copy
        self.commit_editor()
        try:
            context = copy.deepcopy(self.selected_context())
            sentence = context.get("target_sentence")
            if not sentence:
                raise ValueError("Translated sentence text is unavailable; identify problems again.")
            segment = next((item for item in self.document["segments"] if item.get("id") == context.get("segment_id")), {})
            selection = {"synth_model": self.model_value.get(), "voice": self.voice_value.get() or None,
                         "device": self.device_value.get(), "speed": float(self.speed_value.get()),
                         "speaker_id": segment.get("speaker_id", 0),
                         "model_path": self.preview_defaults.model_path if self.model_value.get() == self.initial_preview_model else None}
            candidates = copy.deepcopy(self.candidates)
            import re
            for item in candidates:
                if item.get("kind", "word") == "word" and re.search(
                        r"(?<!\w)" + re.escape(item["word"]) + r"(?!\w)", sentence):
                    # Match the pipeline's fallback preparation without saving edits.
                    self.transliterate_candidate(item)
        except (ValueError, TypeError) as error:
            self.status.set(str(error))
            return
        def job(session, stopped, consent, progress):
            from .speech_review_preview import play_chunks
            self.ensure_playback(consent)
            result = session.synthesize(sentence, candidates, self.movie_config_path, self.target_language,
                                        selection, consent, progress, stopped)
            if result is None or stopped.is_set():
                return
            audio, rate, prepared = result
            progress(prepared, kind="prepared")
            progress("Playing synthesized speech…")
            play_chunks((audio,), rate, stopped)
        self.preview_worker.submit(job)
        self.last_synthesis_serial = self.preview_worker.serial
        self.set_preview_busy(True)
        self.status.set("Preparing speech preview using current pronunciation and number edits…")

    def translate_again(self):
        import copy
        self.commit_editor_without_refresh()
        if not self.saved and not self.persist_changes():
            return
        try:
            context = copy.deepcopy(self.selected_context())
            source = context.get("source_sentence")
            if not source:
                raise ValueError("The source sentence is unavailable in this JSON.")
            from .cli import build_parser
            invocation = ["translate", "--input", str(self.args.input), "--target-language", self.target_language]
            defaults = build_parser(getattr(self.args, "config_path", None), invocation=invocation).parse_args(invocation)
            defaults.config_path, defaults.invocation = getattr(self.args, "config_path", None), []
            defaults.auto_install = self.preview_defaults.auto_install
            segments = self.document["segments"]
            position = next((index for index, item in enumerate(segments) if item.get("id") == context.get("segment_id")), 0)
            source_language = segments[position].get("source_language") or self.source_language
            from .pronunciation import sentence_context
            before = sentence_context(self.document, segments[position - 1]).get("source_sentence") if position else None
            after = sentence_context(self.document, segments[position + 1]).get("source_sentence") if position + 1 < len(segments) else None
            document = copy.deepcopy(self.document)
        except (ValueError, TypeError) as error:
            self.status.set(str(error))
            return
        def job(session, stopped, consent, progress):
            from .speech_review_translation import SentenceTranslator
            if session.translator is None:
                session.translator = SentenceTranslator()
            result = session.translator.translate(defaults, document, source, source_language, self.target_language,
                                                   before, after, consent, progress, stopped)
            if result is not None and not stopped.is_set():
                result["context"] = context
                progress(result, kind="translation")
        self.preview_worker.submit(job)
        self.set_preview_busy(True)
        self.status.set("Preparing sentence translation…")

    def show_translation_result(self, result):
        dialog = self.tk.Toplevel(self.root)
        dialog.title("Review translated sentence")
        dialog.transient(self.root)
        dialog.geometry("760x570")
        body = self.ttk.Frame(dialog, padding=12)
        body.pack(fill="both", expand=True)
        message = ("Neighboring sentences were supplied separately to the engine." if result["context_used"] else
                   "This backend translates the selected sentence only; neighboring sentences are shown for reference.")
        self.ttk.Label(body, text=message, wraplength=720).pack(anchor="w")
        reference = self.tk.Text(body, height=7, wrap="word")
        reference.pack(fill="x", pady=8)
        reference.insert("1.0", "\n\n".join(value for value in (
            "Before: " + result["before"] if result.get("before") else None,
            "Source: " + result["source"], "After: " + result["after"] if result.get("after") else None) if value))
        reference.configure(state="disabled")
        self.ttk.Label(body, text="Translation — edit before applying").pack(anchor="w")
        editor = self.tk.Text(body, height=8, wrap="word")
        editor.pack(fill="both", expand=True, pady=8)
        editor.insert("1.0", result["text"])
        self.ttk.Label(body, text="Apply updates matching-language JSON/SRT files in this folder immediately.", wraplength=720).pack(anchor="w")
        buttons = self.ttk.Frame(body)
        buttons.pack(fill="x", pady=(8, 0))
        def apply():
            if self.apply_translation_result(result, editor.get("1.0", "end-1c")):
                dialog.destroy()
        self.ttk.Button(buttons, text="Apply to translation files", command=apply).pack(side="right")
        self.ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=6)
        dialog.grab_set()
        editor.focus_set()

    def apply_translation_result(self, result, text):
        from .sentence_edits import sentence_text
        self.commit_editor_without_refresh()
        context = self.selected_context()
        if (context.get("segment_id") != result["context"].get("segment_id")
                or sentence_text(context.get("source_sentence")) != sentence_text(result["source"])):
            self.messagebox.showerror("Sentence changed", "The source sentence changed while translating. Translate it again before applying.", parent=self.root)
            return False
        if not sentence_text(text):
            self.messagebox.showerror("Empty translation", "Enter nonempty translated text.", parent=self.root)
            return False
        # Edits made while inference was running still need their own confirmation.
        if getattr(self, "pending_sentence_edits", {}) and not self.persist_changes():
            return False
        if self.editor_index is None or self.selected_context().get("segment_id") != result["context"].get("segment_id"):
            self.messagebox.showerror("Sentence changed", "Saving removed this candidate or selected another sentence. Select the sentence again before applying.", parent=self.root)
            return False
        context = self.selected_context()
        prior_target = context.get('local_sentence_edits', {}).get('target_sentence', {}).get('original', context.get('target_sentence'))
        self.loading_sentences = True
        self.target_sentence_text.delete("1.0", "end")
        self.target_sentence_text.insert("1.0", text)
        self.target_sentence_text.edit_modified(False)
        self.loading_sentences = False
        self.commit_sentence_edits()
        local = context.get("local_sentence_edits", {}).get("target_sentence")
        if local:
            # Apply also publishes a previously saved local-only correction when
            # the returned translation happens to equal that correction.
            self.pending_sentence_edits[(self.target_language, sentence_text(local["original"]))] = {
                "language": self.target_language, "old": local["original"], "new": local["text"]}
        if 'translation_model_text' in result:
            edit = self.pending_sentence_edits.setdefault((self.target_language, sentence_text(prior_target)), {
                'language': self.target_language, 'old': prior_target, 'new': sentence_text(text)})
            edit['translation_model_text'] = result['translation_model_text']
            edit['translation_cleanup'] = result.get('translation_cleanup', {})
        if not self.persist_changes(confirm_sentences=False):
            return False
        if self.editor_index is not None:
            self.display_context(self.active_context, show_time=len(self.contexts_for(self.candidates[self.editor_index])) > 1)
        self.update_review_in_place()
        return True

    def poll_preview(self):
        from queue import Empty
        if self.closed:
            return
        while True:
            try:
                serial, kind, value = self.preview_worker.events.get_nowait()
            except Empty:
                break
            if kind == "prepared" and serial == self.last_synthesis_serial:
                # Keep the last played text even if Stop invalidated playback events.
                self.show_prepared_sentence(value)
                continue
            if serial != self.preview_worker.serial:
                if kind == "consent":
                    value["event"].set()
                continue
            if kind == "consent":
                self.set_preview_busy(False)
                value["allowed"] = self.messagebox.askyesno("Preview setup", value["message"], parent=self.root)
                value["event"].set()
                if serial == self.preview_worker.serial:
                    self.set_preview_busy(True)
            elif kind == "translation":
                self.set_preview_busy(False)
                self.show_translation_result(value)
            else:
                if kind in ("done", "error"):
                    self.set_preview_busy(False)
                self.status.set(("Preview error: " if kind == "error" else "") + value)
        self.preview_poll = self.root.after(100, self.poll_preview)

    def shutdown_preview(self):
        if self.closed:
            return
        self.closed = True
        self.cancel_autosave()
        if getattr(self, "preview_poll", None) is not None:
            self.root.after_cancel(self.preview_poll)
        self.preview_worker.close()

    def destroy(self):
        self.shutdown_preview()
        self.root.destroy()

    def clear_propagated_sentence_edits(self, candidates, edits):
        from .sentence_edits import sentence_text
        approved = {(edit["language"], sentence_text(edit["old"])) for edit in edits}
        for candidate in candidates:
            for context in candidate.get("contexts", []):
                local = context.get("local_sentence_edits", {})
                for field, language in (("source_sentence", self.source_language), ("target_sentence", self.target_language)):
                    if field in local and (language, sentence_text(local[field]["original"])) in approved:
                        local.pop(field)
                if not local:
                    context.pop("local_sentence_edits", None)

    @staticmethod
    def candidate_key(item):
        return item.get("kind", "word"), item["word"].casefold()

    def index_for_key(self, key, default=None):
        return next((index for index, item in enumerate(self.candidates) if self.candidate_key(item) == key), default)

    def install_rechecked_candidates(self, candidates):
        """Keep selection by word identity when deleted rows change numeric tree IDs."""
        selected = self.editor_index
        rows = ()
        if hasattr(self, "tree"):
            visible_selection = self.selected_index()
            selected = visible_selection if visible_selection is not None else selected
            rows = tuple(int(row) for row in self.tree.get_children())
        preferred = []
        if selected is not None:
            preferred.append(self.candidate_key(self.candidates[selected]))
            if selected in rows:
                position = rows.index(selected)
                preferred.extend(self.candidate_key(self.candidates[index]) for index in
                                 (*rows[position + 1:], *reversed(rows[:position])))
        self.candidates = candidates
        self.candidate_revision = getattr(self, "candidate_revision", 0) + 1
        following = next((index for key in preferred if (index := self.index_for_key(key)) is not None), None)
        self.editor_index = None
        self.active_context = None
        if hasattr(self, "tree"):
            self.refresh(following)
        else:
            self.editor_index = following
            if following is not None:
                self.active_context = self.contexts_for(candidates[following])[0]

    def persist_changes(self, *, show_errors=True, confirm_sentences=True):
        """Save edits; recheck occurrences only after confirmed sentence propagation."""
        from .pronunciation import save_pronunciation_candidates

        self.cancel_autosave()
        plan = None
        try:
            import copy
            changes = list(getattr(self, "pending_sentence_edits", {}).values())
            propagated = False
            if changes:
                if any(not change["new"].strip() for change in changes):
                    raise ValueError("Source and translated sentences must not be empty.")
                self.confirming_sentences = True
                try:
                    choice = (True if not confirm_sentences else self.messagebox.askyesnocancel(
                        "Propagate sentence changes?",
                        "The source and or translated sentence have been changed. Do you want to propagate this change into the translation file?"
                        "\n\nMatching-language JSON/SRT files in this folder will be updated. No saves the sentence edits only in the review list.",
                        default="yes", parent=self.root))
                finally:
                    self.confirming_sentences = False
                if choice is None:
                    if hasattr(self, "save_status"):
                        self.save_status.set("Save cancelled — sentence edits retained")
                    return False
                if choice:
                    from .sentence_edits import plan_sentence_edits
                    plan = plan_sentence_edits(self.args.input, changes)
                    plan.publish()
                    propagated = True
            snapshot = copy.deepcopy(self.candidates)
            if propagated:
                self.clear_propagated_sentence_edits(snapshot, changes)
                from .pronunciation import recheck_pronunciation_candidates
                updated_document = plan.documents.get(self.args.input.expanduser().resolve(), self.document)
                snapshot = recheck_pronunciation_candidates(snapshot, updated_document, getattr(self, "number_settings", {}))
            save_pronunciation_candidates(self.movie_config_path, self.target_language, snapshot)
            if propagated:
                self.document = updated_document
            if changes:
                self.pending_sentence_edits.clear()
            self.saved = True
            if propagated:
                self.install_rechecked_candidates(snapshot)
            if hasattr(self, "save_status"):
                self.save_status.set("All changes saved")
            self.status.set(f"Saved pronunciation candidates to {self.movie_config_path}")
            return True
        except (OSError, ValueError) as error:
            if plan is not None:
                plan.rollback()
            self.saved = False
            if hasattr(self, "save_status"):
                self.save_status.set("Not saved — correct the entry or retry Save")
            self.status.set(f"Changes could not be saved: {error}")
            if show_errors:
                self.messagebox.showerror("Save failed", str(error), parent=self.root)
            return False

    def autosave_before_navigation(self):
        self.commit_editor_without_refresh()
        return self.saved or self.persist_changes()

    def save(self):
        if hasattr(self, "terminology") and not self.terminology.save():
            return False
        if hasattr(self, "translation_page") and self.notebook.select() == str(self.translation_page):
            return True
        self.commit_editor_without_refresh()
        previous = self.editor_index
        if not self.confirm_current_review():
            return False
        rows = self.tree.get_children()
        following = previous
        if previous is not None and str(previous) in rows:
            position = rows.index(str(previous))
            if position + 1 < len(rows):
                following = int(rows[position + 1])
        if following is not None and following != previous:
            # Capture the next visible row before status changes can re-sort it.
            self.editor_index = None
            self.tree.selection_set(str(following))
            self.tree.focus(str(following))
            self.tree.see(str(following))
            self.select_candidate()
        if not self.persist_changes():
            if previous is not None and following != previous:
                self.editor_index = None
                self.tree.selection_set(str(previous))
                self.tree.focus(str(previous))
                self.select_candidate()
            return False
        self.refresh(self.editor_index)
        return True

    def save_and_close(self):
        if hasattr(self, "terminology") and not self.terminology.save():
            return
        self.commit_editor_without_refresh()
        in_translation = (hasattr(self, 'translation_page') and
                          self.notebook.select() == str(self.translation_page))
        if not in_translation and not self.confirm_current_review():
            return
        if self.persist_changes():
            self.destroy()

    def close_window(self):
        if hasattr(self, "terminology") and self.terminology.dirty:
            choice = self.messagebox.askyesnocancel("Save terminology?", "Save terminology changes before closing?", parent=self.root)
            if choice is None or (choice and not self.terminology.save()):
                return
        self.cancel_autosave()
        self.commit_editor_without_refresh()
        if self.saved:
            self.destroy()
            return
        choice = self.messagebox.askyesnocancel(
            "Save changes?", "Save speech preparation review changes before closing?",
            default="yes", parent=self.root)
        if choice is True:
            self.save_and_close()
        elif choice is False:
            self.destroy()
        else:
            self.schedule_autosave()


def run_pronunciation_review(args, candidates, movie_config_path, source_language, target_language,
                             mapping, pair):
    import tkinter as tk
    root = tk.Tk()
    window = None
    try:
        window = PronunciationReviewWindow(root, args, candidates, movie_config_path, source_language,
                                           target_language, mapping, pair)
        root.mainloop()
    finally:
        if window is not None:
            window.shutdown_preview()
        try:
            root.destroy()
        except tk.TclError:
            pass
    return 0
