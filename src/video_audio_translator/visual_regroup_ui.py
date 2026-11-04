"""Frame-family regrouping dialog using the same algorithm as the CLI."""

import queue
import threading

from .time_range import requested_range, time_argument
from .visual_frame_similarity import group_similar_frames


def regroup_defaults(document, config):
    from .visual_text import settings_from_config
    settings = settings_from_config(config)
    result = {"family_builder": settings["family_builder"],
              "lookahead_seconds": settings["similar_frame_lookahead_seconds"],
              "minimum_frames": settings["similar_frame_minimum_frames"],
              "parent_position": settings["similar_frame_parent_position"],
              "position_percent": settings["similar_frame_position_percent"],
              "count_percent": settings["similar_frame_count_percent"],
              "text_percent": settings["similar_frame_text_percent"],
              "range_from": 0.0, "range_to": None}
    review = document.get("processing", {}).get("visual_review", {})
    groups = review.get("similar_frame_groups", [])
    saved = review.get("regroup_settings") or (groups[0].get("settings", {}) if groups else {})
    result.update({key: value for key, value in saved.items() if key in result})
    return result


def parse_regroup_fields(fields):
    from types import SimpleNamespace
    values = {"family_builder": fields["family_builder"],
              "lookahead_seconds": time_argument(fields["lookahead_seconds"]),
              "minimum_frames": int(fields["minimum_frames"]),
              "parent_position": int(fields["parent_position"]),
              "position_percent": float(fields["position_percent"].replace(",", ".")),
              "count_percent": float(fields["count_percent"].replace(",", ".")),
              "text_percent": float(fields.get("text_percent", "10").replace(",", ".")),
              "range_from": time_argument(fields["range_from"].strip() or "0"),
              "range_to": time_argument(fields["range_to"]) if fields["range_to"].strip() else None}
    requested_range(SimpleNamespace(**values))
    return values


class RegroupDialog:
    def __init__(self, browser):
        import tkinter as tk
        from tkinter import ttk
        self.browser, self.owner = browser, browser.owner
        self.session = browser.session
        self.window = tk.Toplevel(browser.window)
        self.window.title("Regroup frame families")
        self.window.transient(browser.window)
        self.window.resizable(False, False)
        self.busy = False
        self.values, self.inputs = {}, []
        defaults = regroup_defaults(self.session.document, self.owner.review_config)
        fields = (("family_builder", "Method"),
                  ("parent_position", "Parent position (1-based)"),
                  ("lookahead_seconds", "Lookahead (seconds)"),
                  ("minimum_frames", "Minimum following frames (static only)"),
                  ("position_percent", "Position tolerance (%)"),
                  ("count_percent", "Count tolerance (%)"),
                  ("text_percent", "Paired-box text difference (%; 100 ignores text)"),
                  ("range_from", "Start time (inclusive)"),
                  ("range_to", "End time (exclusive; blank = end)"))
        for row, (key, label) in enumerate(fields):
            ttk.Label(self.window, text=label).grid(row=row, column=0, sticky="w", padx=12, pady=5)
            value = defaults[key]
            variable = self.values[key] = tk.StringVar(value="" if value is None else str(value))
            if key == "family_builder":
                entry = ttk.Combobox(self.window, textvariable=variable, values=("static", "dynamic"),
                                     state="readonly", width=22)
                entry.bind("<<ComboboxSelected>>", self.update_method)
            else:
                entry = ttk.Entry(self.window, textvariable=variable, width=25)
            entry.grid(row=row, column=1, sticky="ew", padx=12, pady=5)
            self.inputs.append((key, entry))
        ttk.Label(self.window, wraplength=510, text=(
            "Times use saved frame timestamps: seconds or HH:MM:SS, with . or , milliseconds. "
            "An oversized end is capped at the JSON's end. Families outside the interval are retained; "
            "crossing families are split. Text and review decisions are preserved.\n\n"
            "Static compares against the first frame and may extend its lookahead to reach the minimum. "
            "Dynamic compares consecutive frames until a mismatch or the lookahead limit. "
            "Parent position applies to both methods.")).grid(
                row=9, column=0, columnspan=2, sticky="w", padx=12, pady=10)
        self.status = tk.StringVar(value="Changes are saved to this JSON and can be undone.")
        ttk.Label(self.window, textvariable=self.status, wraplength=510).grid(
            row=10, column=0, columnspan=2, sticky="w", padx=12)
        self.progress = ttk.Progressbar(self.window, mode="indeterminate")
        self.progress.grid(row=11, column=0, columnspan=2, sticky="ew", padx=12, pady=8)
        buttons = ttk.Frame(self.window, padding=12)
        buttons.grid(row=12, column=0, columnspan=2, sticky="ew")
        self.apply_button = ttk.Button(buttons, text="Regroup / save", command=self.apply)
        self.apply_button.pack(side="right")
        self.cancel_button = ttk.Button(buttons, text="Cancel", command=self.close)
        self.cancel_button.pack(side="right", padx=8)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", lambda event: self.close())
        self.update_method()
        self.window.grab_set()

    def update_method(self, event=None):
        for key, entry in self.inputs:
            entry.configure(state=("disabled" if self.busy or
                            (key == "minimum_frames" and self.values["family_builder"].get() == "dynamic")
                            else "readonly" if key == "family_builder" else "normal"))

    def close(self):
        if not self.busy:
            self.window.destroy()

    def apply(self):
        from tkinter import messagebox
        if self.busy:
            return
        try:
            parameters = parse_regroup_fields({key: value.get() for key, value in self.values.items()})
        except Exception as error:
            messagebox.showerror("Invalid regrouping settings", str(error), parent=self.window)
            return
        self.busy = True
        self.update_method()
        self.apply_button.configure(state="disabled")
        self.cancel_button.configure(state="disabled")
        self.status.set("Rebuilding families…")
        self.progress.start()
        self.owner._pending_transfers = getattr(self.owner, "_pending_transfers", 0) + 1
        results = queue.Queue()

        def start():
            original = self.session.document

            def worker():
                try:
                    results.put((original, group_similar_frames(original, **parameters), None))
                except Exception as error:
                    results.put((original, None, error))
            threading.Thread(target=worker, name="visual-regroup", daemon=True).start()

        def poll():
            try:
                original, updated, error = results.get_nowait()
            except queue.Empty:
                self.owner.root.after(25, poll)
                return
            if error is None and self.session.document is not original:
                # Completed translations/edits must survive the background calculation.
                start()
                self.owner.root.after(25, poll)
                return
            try:
                if error is None:
                    if self.owner.session is not self.session:
                        raise ValueError("The reviewed JSON changed. Reopen regrouping for the current JSON.")
                    self.owner.ensure_save_worker()
                    groups = updated["processing"]["visual_review"]["similar_frame_groups"]
                    self.session.update_similar_frame_groups(groups, regroup_settings=parameters)
            except Exception as failure:
                error = failure
            self.owner._pending_transfers -= 1
            self.busy = False
            self.progress.stop()
            if error is not None:
                self.update_method()
                self.apply_button.configure(state="normal")
                self.cancel_button.configure(state="normal")
                self.status.set("Regrouping failed; adjust the settings and retry.")
                messagebox.showerror("Could not regroup families", str(error), parent=self.window)
                return
            self.browser.stop_similar()
            self.browser.similar_only.set(False)
            self.browser.family_filter = None
            self.browser._show_family_filter(None)
            self.owner.refresh_list(force=True)
            if self.browser.window.winfo_exists():
                self.browser.refresh()
            self.owner.status.set(f"Rebuilt frame families ({len(groups)} total); queued for saving. Undo is available.")
            self.window.destroy()

        start()
        self.owner.root.after(25, poll)
