"""Small Tk dialog for thresholds belonging to the currently reviewed JSON."""


class ThresholdDialog:
    def __init__(self, owner):
        import tkinter as tk
        from tkinter import ttk
        self.owner = owner
        self.window = tk.Toplevel(owner.root)
        self.window.title("Review thresholds for this JSON")
        self.window.transient(owner.root)
        self.window.resizable(False, False)
        self.values = {}
        fields = (("ocr_confidence_percent", "Low OCR score below (%)"),
                  ("source_coverage_percent", "Low source coverage below (%)"),
                  ("translation_coverage_percent", "Low translation coverage below (%)"),
                  ("numeric_skip_percent", "Skip dictionary check above digits (%)"))
        thresholds = owner.current_thresholds()
        for row, (key, title) in enumerate(fields):
            ttk.Label(self.window, text=title).grid(row=row, column=0, sticky="w", padx=12, pady=5)
            variable = tk.StringVar(value=f"{thresholds[key]:g}")
            entry = ttk.Spinbox(self.window, from_=0, to=100, increment=1, width=10, textvariable=variable)
            entry.grid(row=row, column=1, padx=12, pady=5)
            if key != "ocr_confidence_percent" and not owner.dictionary_check:
                entry.configure(state="disabled")
            self.values[key] = variable
        from .visual_transfer import child_track_matching_settings
        child_matching = child_track_matching_settings(owner.session.document)
        self.child_exact_text = tk.BooleanVar(value=child_matching["exact_text"])
        self.child_position = tk.BooleanVar(value=child_matching["position"])
        self.child_operator = tk.StringVar(value=child_matching["operator"])
        self.child_position_percent = tk.StringVar(value=f"{child_matching['position_percent']:g}")
        matching = ttk.LabelFrame(self.window, text="Copy edits to matching child-frame texts", padding=8)
        matching.grid(row=4, column=0, columnspan=2, sticky="ew", padx=12, pady=(8, 0))
        ttk.Checkbutton(matching, text="Exact original text", variable=self.child_exact_text).grid(
            row=0, column=0, sticky="w")
        ttk.Checkbutton(matching, text="Rectangle position", variable=self.child_position).grid(
            row=1, column=0, sticky="w")
        ttk.Label(matching, text="Combine:").grid(row=0, column=1, sticky="e", padx=(12, 4))
        ttk.Combobox(matching, textvariable=self.child_operator, values=("And", "Or"),
                     state="readonly", width=6).grid(row=0, column=2, sticky="w")
        ttk.Spinbox(matching, from_=0, to=100, increment=0.5, width=8,
                    textvariable=self.child_position_percent).grid(row=1, column=1, padx=(12, 4))
        ttk.Label(matching, text="% position tolerance").grid(row=1, column=2, sticky="w")
        ttk.Label(matching, text="Child tracks are copied only when they match these rules.",
                  wraplength=420).grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))
        note = "Saved with this JSON. Accepted/rejected decisions stay resolved."
        if not owner.dictionary_check:
            note += "\nDictionary checks are disabled for this session."
        ttk.Label(self.window, text=note, wraplength=440).grid(row=5, column=0, columnspan=2, padx=12, pady=10)
        buttons = ttk.Frame(self.window)
        buttons.grid(row=6, column=0, columnspan=2, sticky="ew", padx=12, pady=12)
        ttk.Button(buttons, text="Apply / save", command=self.apply).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.window.destroy).pack(side="right", padx=8)
        self.window.bind("<Escape>", lambda event: self.window.destroy())
        self.window.grab_set()

    def apply(self):
        from tkinter import messagebox
        try:
            from .visual_review_settings import validate_thresholds
            from .visual_transfer import validate_region_matching
            values = validate_thresholds({key: float(value.get().replace(",", ".")) for key, value in self.values.items()})
            child_matching = validate_region_matching({
                "exact_text": self.child_exact_text.get(),
                "position": self.child_position.get(),
                "operator": self.child_operator.get(),
                "position_percent": float(self.child_position_percent.get().replace(",", ".")),
            })
            self.owner.ensure_save_worker()
            self.owner.session.save_review_thresholds(values, child_matching=child_matching)
        except Exception as error:
            messagebox.showerror("Could not save thresholds", str(error), parent=self.window)
            return
        if self.owner.dirty():
            self.owner.refresh_coverage_cells()
        else:
            self.owner.refresh_list(preferred=self.owner.identifier, force=True)
        self.owner.status.set("Thresholds queued for saving and reassessment for this JSON.")
        self.window.destroy()
