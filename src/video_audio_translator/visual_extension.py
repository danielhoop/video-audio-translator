"""Extend one shared text element into explicitly selected frame windows."""

import copy
from datetime import datetime, timezone


def prepare_extension(document, identifier, names):
    from .visual_review import frame_index
    from .visual_timeline import display_spans, frame_window, merge_spans, stored_spans, subtract_spans
    from .visual_frame_text import update_frame_text_lengths
    from .video_translation import validate_visual

    frames = frame_index(document)
    names = set(names)
    if not names or names - {frame["name"] for frame in frames}:
        raise ValueError("Select target frames first.")
    before = next(track for track in document["tracks"] if track["id"] == identifier)
    windows = merge_spans(frame_window(document, frames, frame["name"]) for frame in frames if frame["name"] in names)
    track = copy.deepcopy(before)
    track["display_spans"] = stored_spans(merge_spans([*display_spans(before, include_hidden=True), *windows]))
    if track.get("hidden_spans"):
        remaining = subtract_spans([(span["start"], span["end"]) for span in track["hidden_spans"]], windows)
        if remaining:
            track["hidden_spans"] = stored_spans(remaining)
        else:
            track.pop("hidden_spans", None)
    if track == before:
        return document, {}
    track.setdefault("review_history", []).append({"action": "extend-to-frames", "frames": sorted(names),
                                                 "time": datetime.now(timezone.utc).isoformat()})
    working = dict(document, tracks=[track if item["id"] == identifier else item for item in document["tracks"]])
    working.pop("frame_text_lengths", None)
    validate_visual(working)
    return update_frame_text_lengths(working), {identifier: copy.deepcopy(before)}


class ExtensionMode:
    def __init__(self, browser, buttons):
        import tkinter as tk
        from tkinter import ttk
        self.browser = browser
        self.source = None
        self.notice = tk.Label(browser.window, background="#b3e5fc", foreground="black",
                               font=browser.copy_font, padx=10, pady=8)
        self.apply_button = ttk.Button(buttons, text="Extend to frame(s)", command=self.apply)
        self.cancel_button = ttk.Button(buttons, text="Cancel extension", command=self.cancel)
        self.menu = tk.Menu(browser.tree, tearoff=False)
        self.menu.add_command(label="Extend to frame(s)", command=self.apply)
        self.menu.add_command(label="Cancel extension", command=self.cancel)

    def start(self, identifier):
        browser = self.browser
        if browser._copy_busy or not browser.owner.save_edits_before_navigation():
            return
        browser.cancel_copy_mode()
        browser.cancel_family_selection()
        self.source = (browser.session, identifier)
        browser.video_preview_button.pack_forget()
        browser.regroup_button.pack_forget()
        self.notice.configure(text=f"Extend element {identifier}: select target frames, then click Extend to frame(s).")
        self.notice.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 8))
        self.apply_button.pack(side="left", padx=(0, 8))
        self.cancel_button.pack(side="left", after=self.apply_button, padx=(0, 8))

    def cancel(self):
        if self.source is None:
            return
        self.source = None
        self.notice.grid_remove()
        self.apply_button.pack_forget()
        self.cancel_button.pack_forget()
        browser = self.browser
        browser.regroup_button.pack(side="left")
        browser.video_preview_button.pack(side="left", before=browser.regroup_button, padx=(0, 8))

    def apply(self):
        from tkinter import messagebox
        browser = self.browser
        if self.source is None:
            return
        session, identifier = self.source
        if session is not browser.session:
            self.cancel()
            return
        if not browser.owner.discard_allowed():
            return
        try:
            working, previous = prepare_extension(session.document, identifier, browser.tree.selection())
            session.commit_frame_transfer(working, previous, propagate=False)
        except Exception as error:
            messagebox.showerror("Could not extend element", str(error), parent=browser.window)
            return
        self.cancel()
        browser.owner.refresh_list(force=True)
        browser.refresh()
        browser.owner.status.set(f"Extended {identifier} to the selected frames.")
