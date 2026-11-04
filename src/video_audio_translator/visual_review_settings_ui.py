"""Configuration dialog for the currently reviewed visual JSON."""


class ThresholdDialog:
    def __init__(self, owner):
        import tkinter as tk
        from tkinter import ttk
        self.owner = owner
        self.window = tk.Toplevel(owner.root)
        self.window.title("Configuration")
        self.window.transient(owner.root)
        self.window.resizable(False, False)
        self.window.columnconfigure(0, weight=1)
        from .visual_review_settings import target_font, merge_overlap, merge_text_settings, auto_translate_after_merge
        general = ttk.LabelFrame(self.window, text="General", padding=8)
        general.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 6))
        general.columnconfigure(0, weight=1)
        ttk.Label(general, text="Visual target font").grid(row=0, column=0, sticky="w")
        self.target_font = tk.StringVar(value=target_font(owner.session.document) or "")
        from .fonts import font_registry
        ttk.Combobox(general, textvariable=self.target_font, width=32,
                     values=tuple(font_registry(owner.review_config))).grid(
            row=1, column=0, sticky="ew", pady=(4, 0))
        ttk.Button(general, text="Browse…", command=self.browse_font).grid(row=1, column=1, padx=(8, 0))
        ttk.Label(general, text="Choose a font name or use Browse to select a .ttf or .otf file. "
                  "Missing downloadable fonts are offered on save. Leave blank for the configured or automatic font.",
                  wraplength=490).grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        merging = ttk.LabelFrame(self.window, text="Merging", padding=8)
        merging.grid(row=1, column=0, sticky="ew", padx=12, pady=6)
        overlap = merge_overlap(owner.session.document)
        self.merge_overlap_values, self.merge_overlap_units = {}, {}
        import re
        decimal_input = (self.window.register(lambda value: bool(re.fullmatch(r"-?[0-9]*(?:[.,][0-9]*)?", value))), "%P")
        for row, axis in enumerate(("horizontal", "vertical")):
            overlap_controls = ttk.Frame(merging)
            overlap_controls.grid(row=row, column=0, columnspan=2, sticky="w", pady=(8, 0))
            self.merge_overlap_values[axis] = tk.StringVar(value=str(overlap[axis]["value"]).removesuffix(".0"))
            self.merge_overlap_units[axis] = tk.StringVar(value=overlap[axis]["unit"])
            ttk.Entry(overlap_controls, width=10, textvariable=self.merge_overlap_values[axis],
                      validate="key", validatecommand=decimal_input).pack(side="left")
            ttk.Combobox(overlap_controls, textvariable=self.merge_overlap_units[axis], values=("%", "px"),
                         state="readonly", width=4).pack(side="left", padx=(6, 0))
            ttk.Label(overlap_controls, text=f"{axis.title()} overlap").pack(side="left", padx=(8, 0))
        ttk.Label(merging, text="Both overlap conditions must match. Negative values mean maximum distance "
                  "between elements. % uses the smaller rectangle's height (vertical) or width (horizontal). "
                  "Decimal px values are rounded to whole pixels for detection.",
                  wraplength=490).grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        merge_text = merge_text_settings(owner.session.document)
        self.remove_hyphen = tk.BooleanVar(value=merge_text["remove_hyphen"])
        self.dictionary_check_after_removal = tk.BooleanVar(value=merge_text["dictionary_check_after_removal"])
        ttk.Checkbutton(merging, text="Remove hyphen", variable=self.remove_hyphen).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Checkbutton(merging, text="Dictionary check after removal",
                        variable=self.dictionary_check_after_removal).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.auto_translate_after_merge = tk.BooleanVar(value=auto_translate_after_merge(owner.session.document))
        ttk.Checkbutton(merging, text="Auto translate after merge", variable=self.auto_translate_after_merge).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(4, 0))
        review = ttk.LabelFrame(self.window, text="Review thresholds for this JSON", padding=8)
        review.grid(row=2, column=0, sticky="ew", padx=12, pady=6)
        review.columnconfigure(0, weight=1)
        self.values = {}
        fields = (("ocr_confidence_percent", "Low OCR score below (%)"),
                  ("source_coverage_percent", "Low source coverage below (%)"),
                  ("translation_coverage_percent", "Low translation coverage below (%)"),
                  ("numeric_skip_percent", "Skip dictionary check above digits (%)"))
        thresholds = owner.current_thresholds()
        for row, (key, title) in enumerate(fields):
            ttk.Label(review, text=title).grid(row=row, column=0, sticky="w", pady=5)
            variable = tk.StringVar(value=f"{thresholds[key]:g}")
            entry = ttk.Spinbox(review, from_=0, to=100, increment=1, width=10, textvariable=variable)
            entry.grid(row=row, column=1, padx=12, pady=5)
            if key != "ocr_confidence_percent" and not owner.dictionary_check:
                entry.configure(state="disabled")
            self.values[key] = variable
        from .visual_text import DEFAULT_OCR_INCLUDE
        self.ocr_include = tk.StringVar(value=owner.session.document.get("processing", {}).get("ocr_include", DEFAULT_OCR_INCLUDE) or "")
        ttk.Label(review, text="OCR include regex (false or blank disables)").grid(row=4, column=0, sticky="w", pady=5)
        ttk.Entry(review, textvariable=self.ocr_include, width=22).grid(row=4, column=1, padx=12, pady=5)
        self.ocr_include_stage = tk.StringVar(value=owner.session.document.get("processing", {}).get("ocr_include_stage", "single"))
        ttk.Label(review, text="OCR include stage").grid(row=5, column=0, sticky="w", pady=5)
        ttk.Combobox(review, textvariable=self.ocr_include_stage, values=("single", "merged"),
                     state="readonly", width=20).grid(row=5, column=1, padx=12, pady=5)
        from .visual_transfer import child_track_matching_settings
        child_matching = child_track_matching_settings(owner.session.document)
        self.child_exact_text = tk.BooleanVar(value=child_matching["exact_text"])
        self.child_position = tk.BooleanVar(value=child_matching["position"])
        self.child_operator = tk.StringVar(value=child_matching["operator"])
        self.child_position_percent = tk.StringVar(value=f"{child_matching['position_percent']:g}")
        matching = ttk.LabelFrame(review, text="Copy edits to matching child-frame texts", padding=8)
        matching.grid(row=6, column=0, columnspan=2, sticky="ew", padx=12, pady=(8, 0))
        ttk.Checkbutton(matching, text="Exact original text", variable=self.child_exact_text).grid(
            row=0, column=0, sticky="w")
        ttk.Checkbutton(matching, text="Rectangle position", variable=self.child_position).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Combobox(matching, textvariable=self.child_operator, values=("And", "Or"),
                     state="readonly", width=6).grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Spinbox(matching, from_=0, to=100, increment=0.5, width=8,
                    textvariable=self.child_position_percent).grid(row=3, column=0, sticky="w", pady=(6, 0))
        ttk.Label(matching, text="% position tolerance").grid(row=3, column=1, sticky="w", pady=(6, 0))
        ttk.Label(matching, text="Child tracks are copied only when they match these rules.",
                  wraplength=460).grid(row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))
        note = "Saved with this JSON. Accepted/rejected decisions stay resolved."
        if not owner.dictionary_check:
            note += "\nDictionary checks are disabled for this session."
        ttk.Label(self.window, text=note, wraplength=510).grid(row=3, column=0, padx=12, pady=10, sticky="w")
        buttons = ttk.Frame(self.window)
        buttons.grid(row=4, column=0, sticky="ew", padx=12, pady=12)
        self.save_button = ttk.Button(buttons, text="Apply / save", command=self.apply)
        self.save_button.pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.window.destroy).pack(side="right", padx=8)
        self.window.bind("<Escape>", lambda event: self.window.destroy())
        self.window.update_idletasks()
        # The previous dialog opened at about 367 px; increase that by 50%.
        self.window.geometry(f"{max(551, self.window.winfo_reqwidth())}x{self.window.winfo_reqheight()}")
        self.window.grab_set()

    def browse_font(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(parent=self.window, title="Choose visual target font",
                                          filetypes=[("Font files", "*.ttf *.otf *.ttc"), ("All files", "*.*")])
        if path:
            self.target_font.set(path)

    def apply(self):
        from tkinter import messagebox
        try:
            if self.prepare_font_download():
                return
            from .visual_review_settings import validate_thresholds
            from .visual_transfer import validate_region_matching
            values = validate_thresholds({key: float(value.get().replace(",", ".")) for key, value in self.values.items()})
            child_matching = validate_region_matching({
                "exact_text": self.child_exact_text.get(),
                "position": self.child_position.get(),
                "operator": self.child_operator.get(),
                "position_percent": float(self.child_position_percent.get().replace(",", ".")),
            })
            try:
                overlap_values = {axis: {"value": float(self.merge_overlap_values[axis].get().replace(",", ".")),
                                         "unit": self.merge_overlap_units[axis].get()}
                                  for axis in ("horizontal", "vertical")}
            except ValueError as error:
                raise ValueError("Horizontal and vertical overlap must be numbers.") from error
            self.owner.ensure_save_worker()
            self.owner.session.save_review_thresholds(values, child_matching=child_matching,
                                                       target_font=self.target_font.get(),
                                                       merge_overlap=overlap_values,
                                                       merge_text={"remove_hyphen": self.remove_hyphen.get(),
                                                                   "dictionary_check_after_removal": self.dictionary_check_after_removal.get()},
                                                       auto_translate_after_merge=self.auto_translate_after_merge.get(),
                                                       ocr_include=self.ocr_include.get(),
                                                       ocr_include_stage=self.ocr_include_stage.get())
        except Exception as error:
            messagebox.showerror("Could not save configuration", str(error), parent=self.window)
            return
        if self.owner.dirty():
            self.owner.refresh_coverage_cells()
        else:
            self.owner.refresh_list(preferred=self.owner.identifier, force=True)
        self.owner.update_final_text_preview()
        browser = self.owner._frame_browser
        if browser is not None and browser.window.winfo_exists():
            browser.show_frame()
        self.owner.status.set("Configuration queued for saving and reassessment for this JSON.")
        self.window.destroy()
        auto = getattr(self.owner, "auto_merge", None)
        if auto and auto.active:
            auto.settings_changed()

    def prepare_font_download(self):
        """Download off Tk's thread after GUI consent; retry saving when ready."""
        from tkinter import messagebox
        from .fonts import font_selection
        value = self.target_font.get().strip()
        if not value:
            return False
        name, path, url = font_selection(value, self.owner.review_config)
        if not url or (path.is_file() and path.stat().st_size > 0):
            return False
        if not self.owner.auto_install and not messagebox.askyesno(
                "Download font", f"Download {name} to {path}?\n\n{url}", parent=self.window):
            return True
        from concurrent.futures import ThreadPoolExecutor
        from .visual_review_settings import validate_target_font
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="font-download")
        future = executor.submit(validate_target_font, value, config=self.owner.review_config, auto_install=True)
        executor.shutdown(wait=False)
        self.save_button.configure(state="disabled", text="Downloading font…")

        def poll():
            if not self.window.winfo_exists():
                return
            if not future.done():
                self.window.after(100, poll)
                return
            self.save_button.configure(state="normal", text="Apply / save")
            try:
                future.result()
            except Exception as error:
                messagebox.showerror("Could not download font", str(error), parent=self.window)
                return
            self.apply()

        self.window.after(100, poll)
        return True
