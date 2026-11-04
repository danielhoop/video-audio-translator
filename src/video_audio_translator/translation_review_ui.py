"""Tk review of translated speech; parsing and persistence stay off Tk's thread."""

import os
import gc
import queue
import re
import subprocess
import sys
import threading
from pathlib import Path

from .translation_review import FILTERS, TERM_FILTERS, TranslationReviewSession


class TranslationReviewWindow:
    def __init__(self, root, args):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk, self.root, self.args = tk, ttk, root, args
        self.session, self.current_key = None, None
        self.busy, self.closed = False, False
        self.close_after_save = False
        self.events = queue.Queue()
        self.editor_texts, self.word_index = {}, None
        self.unstaged = False
        self.current_term_key = None
        self.active_term_editor = "term"
        self.sort_orders, self.column_titles = {}, {}
        root.title("Speech translation review")
        root.geometry("1250x930")
        root.minsize(950, 750)
        outer = ttk.Frame(root, padding=12)
        outer.pack(fill="both", expand=True)
        top = ttk.Frame(outer)
        top.pack(fill="x")
        self.path_var = tk.StringVar(value=str(args.input or ""))
        ttk.Entry(top, textvariable=self.path_var).pack(side="left", fill="x", expand=True)
        ttk.Button(top, text="Open JSON…", command=self.choose_file).pack(side="left", padx=6)
        ttk.Button(top, text="Save all", command=self.save).pack(side="left")
        self.update_srt = tk.BooleanVar(value=args.update_srt)
        ttk.Checkbutton(top, text="Update SRT", variable=self.update_srt).pack(side="left", padx=8)
        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill="both", expand=True, pady=(8, 0))
        self.phrases_tab, self.terms_tab = ttk.Frame(self.notebook), ttk.Frame(self.notebook)
        self.notebook.add(self.phrases_tab, text="Phrases")
        self.notebook.add(self.terms_tab, text="Terms")
        toolbar = ttk.Frame(self.phrases_tab)
        toolbar.pack(fill="x", pady=8)
        self.filter_var, self.search_var = tk.StringVar(value=args.filter), tk.StringVar()
        ttk.Label(toolbar, text="Show").pack(side="left")
        choices = ttk.Combobox(toolbar, textvariable=self.filter_var, values=FILTERS, state="readonly", width=21)
        choices.pack(side="left", padx=6)
        choices.bind("<<ComboboxSelected>>", lambda event: self.refresh())
        ttk.Label(toolbar, text="Search").pack(side="left")
        search = ttk.Entry(toolbar, textvariable=self.search_var)
        search.pack(side="left", fill="x", expand=True, padx=6)
        search.bind("<Return>", lambda event: self.refresh())
        ttk.Button(toolbar, text="Filter", command=self.refresh).pack(side="left")
        ttk.Button(toolbar, text="Next needing review", command=self.next_needed).pack(side="left", padx=6)
        ttk.Button(toolbar, text="Open original media", command=self.open_media).pack(side="left")
        pane = ttk.Panedwindow(self.phrases_tab, orient="vertical")
        pane.pack(fill="both", expand=True)
        table_frame = ttk.Frame(pane)
        self.table = ttk.Treeview(table_frame, columns=("time", "quality", "review", "text"), show="headings", height=9,
                                  selectmode="browse")
        for key, title, width in (("time", "Time", 95), ("quality", "Assessment", 120),
                                  ("review", "Review", 110), ("text", "Translated text", 750)):
            self.table.heading(key, text=title)
            self.table.column(key, width=width, stretch=key == "text")
        self.register_sort(self.table)
        self.table.tag_configure("needs", foreground="black")
        self.table.tag_configure("reviewed", foreground="#17652d")
        bar = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", self.select)
        self.bind_table_navigation(self.table)
        pane.add(table_frame, weight=2)
        detail = ttk.Frame(pane)
        pane.add(detail, weight=5)
        texts = ttk.Frame(detail)
        texts.pack(fill="x")
        for column in range(2):
            texts.columnconfigure(column, weight=1)
        ttk.Label(texts, text="Source (read only)").grid(row=0, column=0, sticky="w")
        ttk.Label(texts, text="Model-corrected sentence (read only)").grid(row=0, column=1, sticky="w")
        self.source = tk.Text(texts, height=4, wrap="word", state="disabled")
        self.suggested = tk.Text(texts, height=4, wrap="word", state="disabled")
        self.source.grid(row=1, column=0, sticky="ew", padx=(0, 5))
        self.suggested.grid(row=1, column=1, sticky="ew", padx=(5, 0))
        self.reason = tk.StringVar()
        ttk.Label(detail, textvariable=self.reason, wraplength=1150, foreground="#7a3700").pack(fill="x", pady=6)
        segment_row = ttk.Frame(detail)
        segment_row.pack(fill="x")
        ttk.Label(segment_row, text="Edit timed segment").pack(side="left")
        self.segment_var = tk.StringVar()
        self.segment_choice = ttk.Combobox(segment_row, textvariable=self.segment_var, state="readonly", width=32)
        self.segment_choice.pack(side="left", padx=6)
        self.segment_choice.bind("<<ComboboxSelected>>", self.change_segment)
        self.target_editor = tk.Text(detail, height=4, wrap="word", undo=True)
        self.target_editor.pack(fill="x", pady=5)
        self.target_editor.bind("<<Modified>>", self.modified)
        decisions = ttk.Frame(detail)
        decisions.pack(fill="x")
        self.phrase_buttons = []
        self.review_style = ttk.Style(root)
        # Vista's native Button.button ignores background colors. Replace only
        # its outer painter; retain the normal focus/padding/label layout.
        element = "UserCorrection.background"
        if element not in self.review_style.element_names():
            images = []
            for fill in ("#b8d8f8", "#dbe5ef", "#83b6e6", "#9fc9f1"):
                image = tk.PhotoImage(master=root, width=9, height=9)
                image.put("#6b9fce", to=(0, 0, 9, 9))
                image.put(fill, to=(1, 1, 8, 8))
                images.append(image)
            self.review_style.element_create(element, "image", images[0], ("disabled", images[1]),
                                             ("pressed", images[2]), ("active", images[3]),
                                             border=(2, 2, 2, 2), sticky="nsew")
            root._translation_review_button_images = images  # Keep Tk image resources alive.
            def release_images(event):
                if event.widget is root:
                    for resource in root._translation_review_button_images:
                        try:
                            root.tk.call("image", "delete", resource.name)
                        except tk.TclError:
                            pass
                        resource.name = None  # Later GC must not call Tk from a worker.
                    root._translation_review_button_images = []
            root.bind("<Destroy>", release_images, add="+")
        layout = self.review_style.layout("TButton")
        self.review_style.layout("UserCorrection.TButton", [(element, layout[0][1]), *layout[1:]])
        self.review_style.configure("UserCorrection.TButton", foreground="#07559b", background="#b8d8f8",
                                    bordercolor="#6b9fce", lightcolor="#d5e9fc", darkcolor="#6b9fce")
        self.review_style.map("UserCorrection.TButton", foreground=[("disabled", "#777777"), ("active", "#07559b")],
                              background=[("disabled", "#dbe5ef"), ("pressed", "#83b6e6"), ("active", "#9fc9f1")])
        for label, callback in (("Save current & mark done", self.save_current_done),
                                ("Accept model suggestion / save / done", self.accept_model_done),
                                ("Reject model suggestion / save / done", self.reject_model_done),
                                ("Transfer model text", self.transfer_model_text),
                                ("Recover original", self.recover_original)):
            button = ttk.Button(decisions, text=label, command=callback)
            button.pack(side="left", padx=(0, 4))
            self.phrase_buttons.append(button)
        self.correction_button = self.phrase_buttons[1]
        ttk.Label(detail, text="The first three actions save immediately and mark done. Transfer and Recover only change the editor.").pack(anchor="w", pady=(4, 0))
        ttk.Label(detail, text="Term suggestions — the first three term actions save immediately and update the user-corrected sentence.").pack(anchor="w", pady=(10, 4))
        self.words = ttk.Treeview(detail, columns=("source", "wrong", "correct", "status"), show="headings", height=4,
                                  selectmode="browse")
        for key, title, width in (("source", "Source term", 250), ("wrong", "Model's wrong translation", 270),
                                  ("correct", "Proposed correction", 270), ("status", "Decision", 120)):
            self.words.heading(key, text=title)
            self.words.column(key, width=width)
        self.register_sort(self.words)
        self.words.pack(fill="x")
        self.words.bind("<<TreeviewSelect>>", self.select_word)
        self.bind_table_navigation(self.words)
        word_row = ttk.Frame(detail)
        word_row.pack(fill="x", pady=5)
        self.word_var = tk.StringVar()
        self.word_entry = ttk.Entry(word_row, textvariable=self.word_var)
        self.word_entry.pack(fill="x")
        self.word_entry.bind("<FocusIn>", lambda event: setattr(self, "active_term_editor", "inline"))
        self.inline_term_buttons = self.add_term_actions(word_row)
        self.build_terms_tab()
        self.notebook.bind("<<NotebookTabChanged>>", self.tab_changed)
        self.status = tk.StringVar(value="Choose a translated speech JSON. No model is loaded by this window.")
        ttk.Label(outer, textvariable=self.status, wraplength=1180).pack(fill="x", pady=(8, 0))
        self.progress = ttk.Progressbar(outer, mode="indeterminate")
        root.update_idletasks()
        root.minsize(max(950, decisions.winfo_reqwidth()+24), 750)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Control-s>", lambda event: self.save())
        self.poll_id = root.after(80, self.poll)
        if args.input:
            self.load(args.input)

    def build_terms_tab(self):
        tk, ttk = self.tk, self.ttk
        toolbar = ttk.Frame(self.terms_tab, padding=(0, 8))
        toolbar.pack(fill="x")
        self.term_filter_var, self.term_search_var = tk.StringVar(value="All"), tk.StringVar()
        ttk.Label(toolbar, text="Status").pack(side="left")
        combo = ttk.Combobox(toolbar, textvariable=self.term_filter_var, values=TERM_FILTERS, state="readonly", width=14)
        combo.pack(side="left", padx=6)
        combo.bind("<<ComboboxSelected>>", lambda event: self.refresh_terms())
        ttk.Label(toolbar, text="Search terms").pack(side="left")
        search = ttk.Entry(toolbar, textvariable=self.term_search_var)
        search.pack(side="left", fill="x", expand=True, padx=6)
        search.bind("<Return>", lambda event: self.refresh_terms())
        ttk.Button(toolbar, text="Search", command=self.refresh_terms).pack(side="left")
        ttk.Button(toolbar, text="Clear", command=self.clear_term_search).pack(side="left", padx=6)
        self.term_summary = tk.StringVar()
        ttk.Label(self.terms_tab, textvariable=self.term_summary).pack(anchor="w", pady=(0, 6))
        frame = ttk.Frame(self.terms_tab)
        frame.pack(fill="both", expand=True)
        self.term_table = ttk.Treeview(frame, columns=("source", "wrong", "target", "status", "uses"),
                                      show="headings", selectmode="browse")
        for name, title, width in (("source", "Source term", 270), ("wrong", "Recorded wrong wording", 270),
                                   ("target", "Correct translation", 300), ("status", "Status", 110), ("uses", "Phrases", 70)):
            self.term_table.heading(name, text=title)
            self.term_table.column(name, width=width, stretch=name in ("source", "wrong", "target"))
        self.register_sort(self.term_table)
        bar = ttk.Scrollbar(frame, orient="vertical", command=self.term_table.yview)
        self.term_table.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.term_table.pack(fill="both", expand=True)
        self.term_table.bind("<<TreeviewSelect>>", self.select_term)
        self.bind_table_navigation(self.term_table)
        self.term_table.tag_configure("approved", foreground="#17652d")
        self.term_table.tag_configure("rejected", foreground="#777777")
        context_frame = ttk.Frame(self.terms_tab)
        context_frame.pack(fill="x", pady=6)
        context_frame.columnconfigure(0, weight=1)
        context_frame.columnconfigure(1, weight=1)
        self.term_context_widgets = {}
        for index, (key, label) in enumerate((("source", "Full source sentence(s)"), ("recorded", "Recorded translation"),
                                              ("model", "Model-corrected translation"), ("user_corrected", "User-corrected translation"))):
            row, column = divmod(index, 2)
            ttk.Label(context_frame, text=label).grid(row=row*2, column=column, sticky="w")
            widget = tk.Text(context_frame, height=3, wrap="word", state="disabled")
            widget.grid(row=row*2+1, column=column, sticky="ew", padx=(0, 5) if column == 0 else (5, 0))
            self.term_context_widgets[key] = widget
        self.term_source_var, self.term_target_var = tk.StringVar(), tk.StringVar()
        ttk.Label(self.terms_tab, textvariable=self.term_source_var).pack(anchor="w", pady=(10, 4))
        self.term_original_var, self.term_model_var = tk.StringVar(), tk.StringVar()
        ttk.Label(self.terms_tab, textvariable=self.term_original_var, wraplength=1150).pack(anchor="w")
        ttk.Label(self.terms_tab, textvariable=self.term_model_var, wraplength=1150).pack(anchor="w", pady=(0, 4))
        self.term_entry = ttk.Entry(self.terms_tab, textvariable=self.term_target_var)
        self.term_entry.pack(fill="x")
        self.term_entry.bind("<FocusIn>", lambda event: setattr(self, "active_term_editor", "term"))
        row = ttk.Frame(self.terms_tab)
        row.pack(fill="x", pady=8)
        self.term_buttons = self.add_term_actions(row)
        ttk.Button(row, text="Show associated phrase", command=self.show_term_phrase).pack(side="right")
        ttk.Label(self.terms_tab, text="Terms are deduplicated for the current language pair, including movie-config terms without a phrase. "
                  "Save all writes decisions to the shared movie config; it does not replace words across the transcript.",
                  wraplength=1150).pack(fill="x", pady=(0, 8))

    def add_term_actions(self, parent):
        row = self.ttk.Frame(parent)
        row.pack(fill="x", pady=4)
        result = []
        for label, callback in (("Save current & mark done", lambda: self.term_save_done("save_current")),
                                ("Accept model suggestion / save / done", lambda: self.term_save_done("accept_model")),
                                ("Reject model suggestion / save / done", lambda: self.term_save_done("reject_model")),
                                ("Transfer model text", self.transfer_term_model), ("Recover original", self.recover_term_original)):
            button = self.ttk.Button(row, text=label, command=callback, state="disabled")
            button.pack(side="left", padx=(0, 4))
            result.append(button)
        return result

    def register_sort(self, table):
        self.column_titles[table] = {column: table.heading(column, "text") for column in table["columns"]}
        for column in table["columns"]:
            table.heading(column, command=lambda column=column, table=table: self.sort_column(table, column))

    def bind_table_navigation(self, table):
        for label, last in (("Home", False), ("End", True)):
            table.bind("<"+label+">", lambda event, last=last: self.navigate_table(table, last))

    def navigate_table(self, table, last=False):
        if self.busy or not self.session:
            return "break"
        rows = table.get_children()
        if not rows:
            return "break"
        identifier = rows[-1] if last else rows[0]
        table.selection_set(identifier)
        callback = self.select if table == self.table else self.select_term if table == self.term_table else self.select_word
        callback()
        # Validation may have kept the prior selection; follow the actual row.
        selected = table.selection()
        if selected:
            table.focus(selected[0])
            table.see(selected[0])
        table.focus_set()
        return "break"

    def sort_column(self, table, column):
        if self.busy:
            return
        previous, descending = self.sort_orders.get(table, (None, False))
        self.sort_orders[table] = (column, not descending if previous == column else False)
        self.apply_table_sort(table)

    def apply_table_sort(self, table):
        if table not in self.sort_orders:
            return
        column, descending = self.sort_orders[table]
        times = {row["key"]: row["start"] for row in self.session.rows} if self.session and table == self.table and column == "time" else {}
        def key(identifier):
            if times:
                return times[identifier]
            value = table.set(identifier, column)
            return int(value) if table == self.term_table and column == "uses" else value.casefold()
        for position, identifier in enumerate(sorted(table.get_children(), key=key, reverse=descending)):
            table.move(identifier, "", position)
        for name, label in self.column_titles[table].items():
            table.heading(name, text=label + (" ▼" if descending else " ▲") if name == column else label)

    def update_term_buttons(self):
        term = self.term()
        available = not self.busy and term is not None
        replacement = self.session.superseded_term(term) if term else None
        editable = available and replacement is None
        for index, button in enumerate(self.term_buttons):
            button.configure(state="normal" if (available if index == 3 else editable) else "disabled")
        inline = available and self.word_index is not None and (self.current_key, self.word_index) in term["references"]
        for index, button in enumerate(self.inline_term_buttons):
            button.configure(state="normal" if inline and (index == 3 or replacement is None) else "disabled")
        self.word_entry.configure(state="readonly" if inline and replacement else "normal" if inline else "disabled")
        self.term_entry.configure(state="readonly" if available and replacement else "normal" if available else "disabled")
        if term:
            self.term_original_var.set("Original: " + term["original_text"])
            self.term_model_var.set("Model: " + term["model_text"])
            if replacement:
                self.term_model_var.set("Historical rejected candidate. Approved translation: " + replacement["target_text"]
                                        + ". Edit the approved entry to change it.")
        self.update_term_context()

    def update_term_context(self):
        term = self.term()
        contexts = self.session.term_context(term["key"]) if term else []
        for key, widget in self.term_context_widgets.items():
            value = "\n\n".join(f"[{context['phrase_id']}] {context[key]}" for context in contexts if context[key])
            placeholder = "No user-corrected sentence yet." if key == "user_corrected" and contexts else "No full model correction available." if key == "model" and contexts else "No associated sentence available."
            self.readonly(widget, value or placeholder)

    def term_save_done(self, action):
        from tkinter import messagebox
        term = self.term()
        if self.busy or not term:
            return
        editor = self.word_var if self.active_term_editor == "inline" and self.word_index is not None else self.term_target_var
        value = term["model_text"] if action == "accept_model" else term["original_text"] if action == "reject_model" else editor.get()
        try:
            self.session.decide_term(term["key"], value, approved=action != "reject_model", action=action, user_input=editor.get())
            self.term_target_var.set(value)
            self.word_var.set(value)
            self.refresh_terms(term["key"])
            self.refresh_sentence_suggestion()
            self.save(stage_phrase_draft=False)
        except ValueError as error:
            messagebox.showerror("Cannot save term", str(error), parent=self.root)

    def transfer_term_model(self):
        if not self.busy and self.term():
            value = self.term()["model_text"]
            self.term_target_var.set(value)
            self.word_var.set(value)
            self.status.set("Model text transferred into the term input field. Use Save current & mark done to publish it.")

    def recover_term_original(self):
        if not self.busy and self.term() and not self.session.superseded_term(self.term()):
            self.term_target_var.set(self.term()["original_text"])
            self.word_var.set(self.term()["original_text"])
            self.status.set("Original term restored in the editor; use Save current & mark done to publish it.")

    def term(self):
        if self.session and self.current_term_key:
            return next((term for term in self.session.terms if term["key"] == self.current_term_key), None)

    def stage_term_draft(self):
        from tkinter import messagebox
        term = self.term()
        if term and self.session.superseded_term(term):
            return True
        editor = self.word_var if self.active_term_editor == "inline" and self.word_index is not None else self.term_target_var
        if not term or editor.get() == term["target_text"]:
            return True
        try:
            self.session.decide_term(term["key"], editor.get())
            self.term_target_var.set(term["target_text"])
            self.word_var.set(term["target_text"])
            return True
        except ValueError as error:
            messagebox.showerror("Cannot stage term", str(error), parent=self.root)
            return False

    def refresh_terms(self, selected=None):
        if self.busy or not self.session or not self.stage_term_draft():
            return
        previous_order = self.term_table.get_children()
        previous_scroll = self.term_table.yview()[0]
        key = selected or self.current_term_key
        terms = self.session.filtered_terms(self.term_filter_var.get(), self.term_search_var.get())
        self.term_table.delete(*self.term_table.get_children())
        for term in terms:
            self.term_table.insert("", "end", iid=term["key"], values=(term["source_text"], "; ".join(term["wrong_translations"]),
                                   term["target_text"], term["status"], len({key for key, index in term["references"]})),
                                   tags=(term["status"],))
        self.apply_table_sort(self.term_table)
        key = self.next_visible_row(key, previous_order, self.term_table.get_children())
        self.current_term_key = None
        self.term_table.yview_moveto(previous_scroll)
        if key:
            self.term_table.selection_set(key)
            self.term_table.focus(key)
            self.term_table.see(key)
            self.select_term()
        else:
            self.term_source_var.set("")
            self.term_target_var.set("")
        self.term_summary.set(f"{len(terms)} / {len(self.session.terms)} terms — {self.session.source_language} → {self.session.target_language}")
        self.update_term_buttons()

    def select_term(self, event=None):
        if self.busy or not self.session or not self.term_table.selection():
            return
        key = self.term_table.selection()[0]
        if key == self.current_term_key:
            return
        if not self.stage_term_draft():
            if self.current_term_key:
                self.term_table.selection_set(self.current_term_key)
            return
        self.current_term_key = key
        self.active_term_editor = "term"
        term = self.term()
        self.term_source_var.set("Source: " + term["source_text"])
        self.term_target_var.set(term["target_text"])
        self.update_term_buttons()

    def term_decision(self, approved):
        from tkinter import messagebox
        if self.busy or not self.term():
            return
        try:
            self.session.decide_term(self.current_term_key, self.term_target_var.get(), approved=approved)
            self.refresh_terms(self.current_term_key)
            self.status.set("Term decision staged. Save all writes it to the movie language config.")
        except ValueError as error:
            messagebox.showerror("Cannot stage term", str(error), parent=self.root)

    def clear_term_search(self):
        self.term_search_var.set("")
        self.refresh_terms()

    def tab_changed(self, event=None):
        if not self.session or self.busy:
            return
        if self.notebook.select() == str(self.terms_tab):
            self.refresh_terms()
        elif self.stage_term_draft():
            self.refresh(self.current_key)

    def show_term_phrase(self):
        term = self.term()
        if self.busy or not term:
            return
        if not term["references"]:
            self.status.set("This movie-config term has no associated phrase in the selected assessment.")
            return
        if not self.stage_term_draft():
            return
        self.filter_var.set("All")
        self.search_var.set("")
        self.notebook.select(self.phrases_tab)
        self.refresh(term["references"][0][0])

    def readonly(self, widget, value):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def modified(self, event=None):
        if self.busy:
            self.target_editor.edit_modified(False)
            return
        if self.target_editor.edit_modified():
            self.unstaged = True
            self.target_editor.edit_modified(False)
        self.update_correction_button()

    def update_correction_button(self):
        available = not self.busy and self.session is not None and self.current_key is not None
        for button in self.phrase_buttons:
            button.configure(state="normal" if available else "disabled")
        enabled, has_model = False, False
        if not self.busy and self.session and self.current_key is not None:
            row = self.session.row(self.current_key)
            correction = row.get("corrected_text")
            has_model = isinstance(correction, str) and bool(correction.strip())
            # Accept is also a save/done shortcut, even if the editor already matches.
            enabled = has_model and len(row["target_ids"]) == 1
        self.correction_button.configure(state="normal" if enabled else "disabled")
        self.phrase_buttons[3].configure(state="normal" if available and has_model else "disabled")
        user_corrected = available and bool(self.session.row(self.current_key).get("review", {}).get("user_corrected_text"))
        self.phrase_buttons[0].configure(style="UserCorrection.TButton" if user_corrected else "TButton")

    def refresh_sentence_suggestion(self):
        if not self.session or self.current_key is None:
            return
        row = self.session.row(self.current_key)
        text, evidence = self.session.model_sentence(row)
        self.readonly(self.suggested, row.get("corrected_text") or "No full correction supplied for this finding.")
        warnings = [entry for entry in evidence if entry["status"] in ("not_found", "ambiguous")]
        self.reason.set((("STALE: text changed since assessment. " if row.get("stale") else "")
                        + row.get("reason", row.get("message", "")) + " "+ " ".join(
            f"Term {entry['source']!r}: {entry['status']}; edit the sentence manually." for entry in warnings)).strip())
        self.update_correction_button()

    def set_busy(self, message):
        self.busy = True
        self.update_correction_button()
        self.update_term_buttons()
        self.target_editor.configure(state="disabled")
        self.segment_choice.configure(state="disabled")
        self.table.configure(selectmode="none")
        self.words.configure(selectmode="none")
        self.term_table.configure(selectmode="none")
        self.term_entry.configure(state="disabled")
        self.status.set(message)
        self.progress.pack(fill="x", pady=(3, 0))
        self.progress.start(12)

    def background(self, kind, function):
        # Workers must not retain the Tk window. The final Tk reference must be
        # released on its owning thread, including during interpreter shutdown.
        # Reclaim closed Tk windows on their owning thread before a worker's
        # allocations can trigger cyclic collection of Tk objects.
        gc.collect()
        events = self.events
        def work():
            try:
                events.put((kind, function()))
            except Exception as error:
                events.put(("error", error))
        threading.Thread(target=work, daemon=True, name="translation-review-"+kind).start()

    def load(self, path):
        if self.busy:
            return
        self.set_busy("Loading JSON and preparing translation findings…")
        language_config, run_key = self.args.language_config, self.args.run_key
        self.background("loaded", lambda: TranslationReviewSession(path, language_config=language_config, run_key=run_key))

    def choose_file(self):
        from tkinter import filedialog
        if self.busy or not self.can_leave():
            return
        path = filedialog.askopenfilename(parent=self.root, title="Open translated speech JSON", filetypes=[("JSON", "*.json")])
        if path:
            self.load(Path(path))

    def refresh(self, selected=None):
        if not self.session or self.busy:
            return
        if self.unstaged:
            self.stage_phrase(refresh=False)
            if self.unstaged:
                return
        previous_order = self.table.get_children()
        previous_scroll = self.table.yview()[0]
        key = str(selected) if selected is not None else self.current_key
        rows = self.session.filtered(self.filter_var.get(), self.search_var.get())
        self.table.delete(*self.table.get_children())
        for row in rows:
            review = row.get("review", {}).get("status", "pending")
            if row.get("stale"):
                review = "stale"
            elif row.get("review", {}).get("term_review_needed"):
                review = "check terms"
            current = " ".join(self.session.current_texts(row).values())
            self.table.insert("", "end", iid=row["key"], values=(f"{row['start']:.1f}s", row.get("quality", row["status"]), review, current),
                              tags=("reviewed" if review in ("accepted", "edited", "dismissed") else "needs",))
        self.apply_table_sort(self.table)
        key = self.next_visible_row(key, previous_order, self.table.get_children())
        self.current_key = None
        self.table.yview_moveto(previous_scroll)
        if key is not None:
            self.table.selection_set(key)
            self.table.focus(key)
            self.table.see(key)
            self.select()
        else:
            self.readonly(self.source, "")
            self.readonly(self.suggested, "")
            self.target_editor.delete("1.0", "end")
            self.target_editor.edit_modified(False)
            self.unstaged = False
            self.words.delete(*self.words.get_children())
            self.update_correction_button()
        self.status.set(f"{len(rows)} / {len(self.session.rows)} phrases shown. "
                        + ("Staged edits need Save. " if self.session.dirty else "") + f"Terminology: {self.session.config_path}")

    @staticmethod
    def next_visible_row(selected, previous_order, visible):
        if selected in visible:
            return selected
        if selected in previous_order:
            position = previous_order.index(selected)
            for identifier in (*previous_order[position+1:], *reversed(previous_order[:position])):
                if identifier in visible:
                    return identifier
        return visible[0] if visible else None

    def select(self, event=None):
        if self.busy or not self.session or not self.table.selection():
            return
        key = self.table.selection()[0]
        if key == self.current_key:
            return
        if not self.stage_term_draft():
            if self.current_key is not None:
                self.table.selection_set(self.current_key)
            return
        if self.unstaged:
            self.stage_phrase(refresh=False)
            if self.unstaged:
                self.table.selection_set(self.current_key)
                return
        self.current_key = key
        row = self.session.row(key)
        self.readonly(self.source, row.get("source", ""))
        self.reason.set(("STALE: text changed since this assessment. " if row.get("stale") else "")
                        + row.get("reason", row.get("message", row.get("status", ""))))
        self.refresh_sentence_suggestion()
        self.editor_texts = self.session.current_texts(row)
        user_corrected = row.get("review", {}).get("user_corrected_text")
        if user_corrected and row.get("review", {}).get("term_review_needed") and len(row["target_ids"]) == 1:
            self.editor_texts[str(row["target_ids"][0])] = user_corrected
        self.segment_choice.configure(values=list(self.editor_texts))
        self.segment_var.set(next(iter(self.editor_texts)))
        self._editor_segment = self.segment_var.get()
        self.show_editor()
        self.words.delete(*self.words.get_children())
        self.word_index = None
        self.word_var.set("")
        self.active_term_editor = "term"
        self.update_term_buttons()
        saved = row.get("review", {}).get("word_decisions", [])
        for index, word in enumerate(row.get("words", [])):
            decision = next((entry for entry in reversed(saved) if entry["source_text"] == word["source"]), None)
            self.words.insert("", "end", iid=str(index), values=(word["source"], word["translated_wrong"],
                              decision["target_text"] if decision else word["translated_correctly"], decision["status"] if decision else "automatic"))
        self.apply_table_sort(self.words)

    def show_editor(self):
        self.target_editor.delete("1.0", "end")
        self.target_editor.insert("1.0", self.editor_texts[self.segment_var.get()])
        self.target_editor.edit_modified(False)
        self.unstaged = False
        self.update_correction_button()

    def change_segment(self, event=None):
        if self.busy or self.current_key is None:
            return
        self.editor_texts[self._editor_segment] = self.target_editor.get("1.0", "end-1c")
        dirty = self.unstaged
        self._editor_segment = self.segment_var.get()
        self.show_editor()
        self.unstaged = dirty

    def stage_phrase(self, refresh=True, *, user_input_texts=None):
        from tkinter import messagebox
        if self.busy or self.current_key is None:
            return False
        self.editor_texts[self.segment_var.get()] = self.target_editor.get("1.0", "end-1c")
        try:
            self.session.decide(self.current_key, self.editor_texts, action=getattr(self, "phrase_action", "save_current"), user_input_texts=user_input_texts)
            self.target_editor.edit_modified(False)
            self.unstaged = False
            if refresh:
                self.refresh(self.current_key)
            return True
        except ValueError as error:
            messagebox.showerror("Cannot stage phrase", str(error), parent=self.root)
            return False

    def save_current_done(self):
        if self.busy or self.current_key is None:
            return
        self.phrase_action = "save_current"
        if self.stage_phrase(refresh=False):
            self.save()

    def accept_model_done(self):
        if self.busy or self.current_key is None:
            return
        if not self.stage_term_draft():
            return
        row = self.session.row(self.current_key)
        if not row.get("corrected_text") or len(row["target_ids"]) != 1:
            return
        typed = {**self.editor_texts, self.segment_var.get(): self.target_editor.get("1.0", "end-1c")}
        self.use_correction()
        self.phrase_action = "accept_model"
        if self.stage_phrase(refresh=False, user_input_texts=typed):
            term = self.term()
            if term:
                self.term_target_var.set(term["target_text"])
                self.word_var.set(term["target_text"])
            else:
                self.current_term_key = None
                self.term_target_var.set("")
                self.word_var.set("")
            self.save()
        self.phrase_action = "save_current"

    def recover_original(self):
        if self.busy or self.current_key is None:
            return
        row = self.session.row(self.current_key)
        self.editor_texts = {str(identifier): self.session.original_texts[str(identifier)] for identifier in row["target_ids"]}
        self.show_editor()
        self.unstaged = True
        self.status.set("Original wording restored in the editor. Save current & mark done to publish it.")

    def reject_model_done(self):
        if self.busy or self.current_key is None:
            return
        typed = {**self.editor_texts, self.segment_var.get(): self.target_editor.get("1.0", "end-1c")}
        self.recover_original()
        self.session.decide(self.current_key, self.editor_texts, dismiss=True, action="reject_model", user_input_texts=typed)
        self.unstaged = False
        self.save()

    def use_correction(self):
        from tkinter import messagebox
        if self.busy or self.current_key is None:
            return
        row = self.session.row(self.current_key)
        value = row.get("corrected_text")
        if not value:
            return
        if len(row["target_ids"]) > 1:
            messagebox.showinfo("Correction spans several timed segments", "This full correction covers several segments. "
                                "Use Transfer model text, then edit each segment from the list. All IDs and timings are preserved; "
                                "the program does not guess how to distribute a rewritten phrase.", parent=self.root)
            return
        self.target_editor.delete("1.0", "end")
        self.target_editor.insert("1.0", value)
        self.target_editor.edit_modified(False)
        self.unstaged = True
        self.update_correction_button()
        self.status.set("Copied the saved model correction into the editor.")

    def transfer_model_text(self):
        if self.busy or not self.session or self.current_key is None:
            return
        row = self.session.row(self.current_key)
        value = row.get("corrected_text")
        if not value:
            return
        self.target_editor.delete("1.0", "end")
        self.target_editor.insert("1.0", value)
        self.target_editor.edit_modified(False)
        self.editor_texts[self.segment_var.get()] = value
        self.unstaged = True
        self.update_correction_button()
        self.status.set("Model text transferred into the editable field; not saved."
                        + (" This correction spans several segments; distribute it before saving." if len(row["target_ids"]) > 1 else ""))

    def select_word(self, event=None):
        if self.busy or self.current_key is None or not self.words.selection():
            return
        self.word_index = int(self.words.selection()[0])
        if not self.stage_term_draft():
            return
        term = next(term for term in self.session.terms if (self.current_key, self.word_index) in term["references"])
        self.current_term_key = term["key"]
        self.word_var.set(term["target_text"])
        self.term_target_var.set(term["target_text"])
        self.active_term_editor = "inline"
        self.update_term_buttons()

    def word_decision(self, approved):
        from tkinter import messagebox
        if self.busy or self.current_key is None or self.word_index is None:
            return
        if not self.stage_term_draft():
            return
        try:
            self.session.decide_word(self.current_key, self.word_index, self.word_var.get(), approved=approved)
            self.words.set(str(self.word_index), "correct", self.word_var.get().strip())
            self.words.set(str(self.word_index), "status", "approved" if approved else "rejected")
            self.apply_table_sort(self.words)
            self.status.set("Term decision staged. Save all writes it into the movie language config.")
            if self.term():
                self.term_target_var.set(self.term()["target_text"])
            self.refresh_terms()
        except ValueError as error:
            messagebox.showerror("Cannot stage term", str(error), parent=self.root)

    def apply_word(self):
        if self.busy or self.current_key is None or self.word_index is None:
            return
        value = self.word_var.get().strip()
        if not value:
            return
        row = self.session.row(self.current_key)
        wrong = row["words"][self.word_index]["translated_wrong"]
        self.editor_texts[self.segment_var.get()] = self.target_editor.get("1.0", "end-1c")
        pattern = re.compile(r"(?<!\w)" + re.escape(wrong) + r"(?!\w)")
        total = 0
        for identifier, text in self.editor_texts.items():
            self.editor_texts[identifier], count = pattern.subn(lambda match: value, text)
            total += count
        if total:
            self.show_editor()
            self.unstaged = True
            self.status.set(f"Applied term to {total} occurrence(s). Check inflection, then stage/save the phrase; term approval is separate.")
        else:
            self.status.set("The exact wrong term is absent from the current phrase. Edit the phrase manually; no replacement was made.")

    def next_needed(self):
        if self.busy or not self.session:
            return
        if self.unstaged:
            self.stage_phrase(refresh=False)
            if self.unstaged:
                return
        needed = self.session.filtered("Needs review")
        if not needed:
            self.status.set("No phrases currently need review.")
            return
        current = int(self.current_key) if self.current_key is not None else -1
        chosen = next((row for row in needed if int(row["key"]) > current), needed[0])
        self.filter_var.set("Needs review")
        self.search_var.set("")
        self.refresh(chosen["key"])

    def save(self, *, stage_phrase_draft=True):
        if self.busy or not self.session:
            return False
        if not self.stage_term_draft():
            return False
        if self.unstaged and stage_phrase_draft:
            self.stage_phrase(refresh=False)
            if self.unstaged:
                return False
        if not self.session.dirty:
            self.status.set("No staged changes to save.")
            return True
        snapshot = self.session.snapshot()
        session = self.session
        update_srt = self.update_srt.get()
        self.set_busy("Saving transcript, subtitle companion and approved terminology…")
        self.background("saved", lambda: session.save(snapshot, update_srt=update_srt))
        return True

    def poll(self):
        from tkinter import messagebox
        if self.closed:
            return
        try:
            while True:
                kind, value = self.events.get_nowait()
                self.busy = False
                self.target_editor.configure(state="normal")
                self.segment_choice.configure(state="readonly")
                self.table.configure(selectmode="browse")
                self.words.configure(selectmode="browse")
                self.term_table.configure(selectmode="browse")
                self.term_entry.configure(state="normal")
                self.progress.stop()
                self.progress.pack_forget()
                if kind == "loaded":
                    self.session = value
                    self.path_var.set(str(value.path))
                    self.current_key = None
                    self.current_term_key = None
                    self.unstaged = False
                    self.refresh()
                    self.refresh_terms()
                elif kind == "saved":
                    if self.close_after_save:
                        self.finish_close()
                        return
                    self.refresh_terms()
                    if not self.unstaged:
                        self.refresh(self.current_key)
                    self.status.set("Saved transcript and word decisions. Original review backup: " + str(self.session.backup_path))
                else:
                    self.close_after_save = False
                    self.status.set(str(value) + " Staged edits remain available.")
                    messagebox.showerror("Translation review", str(value), parent=self.root)
                self.update_correction_button()
                self.update_term_buttons()
        except queue.Empty:
            pass
        self.poll_id = self.root.after(80, self.poll)

    def can_leave(self, *, close_after_save=False):
        from tkinter import messagebox
        if not self.stage_term_draft():
            return False
        if self.unstaged or self.session and self.session.dirty:
            choice = messagebox.askyesnocancel("Unsaved translation review", "Save staged edits before leaving?", parent=self.root)
            if choice is None:
                return False
            if choice:
                self.close_after_save = close_after_save
                if not self.save():
                    self.close_after_save = False
                elif not self.busy:
                    self.close_after_save = False
                    return True
                return False
        return True

    def close(self):
        if self.busy:
            self.status.set("Wait for the current load/save to finish before closing.")
            return
        if not self.can_leave(close_after_save=True):
            return
        self.finish_close()

    def finish_close(self):
        self.closed = True
        self.root.after_cancel(self.poll_id)
        self.root.destroy()

    def open_media(self):
        from tkinter import messagebox
        if not self.session:
            return
        path = Path(self.session.document.get("source", {}).get("path", "")).expanduser()
        if not path.is_file():
            messagebox.showinfo("Original media", "The original media path is unavailable.", parent=self.root)
            return
        if os.name == "nt":
            os.startfile(path)
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def open_review(args):
    import tkinter as tk
    root = tk.Tk()
    window = TranslationReviewWindow(root, args)
    root.mainloop()
    return 0
