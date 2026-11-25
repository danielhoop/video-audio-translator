"""Preview global rejection effects and prepare local, undoable hiding."""

import copy
from datetime import datetime, timezone

_dialog_position = None


def frame_rejection_ids(document, frames, selected_frames):
    """Select text active at a frame or during its sampling window."""
    from .visual_timeline import display_spans, frame_window

    selected = set(selected_frames)
    windows = [frame_window(document, frames, frame["name"])
               for frame in frames if frame["name"] in selected]
    return [track["id"] for track in document["tracks"]
            if any(start < right and end > left
                   for start, end in display_spans(track, include_hidden=True)
                   for left, right in windows)]


def affected_frames(document, identifiers, selected_frames, *, propagate=True):
    """Include real parent propagation without mutating or saving the document."""
    from .visual_review import ReviewSession, frame_index
    from .visual_timeline import timeline_membership

    identifiers = set(identifiers)
    probe = ReviewSession.__new__(ReviewSession)
    probe.document = dict(document, tracks=[dict(track, enabled=False) if track["id"] in identifiers else track
                                           for track in document["tracks"]])
    if propagate:
        probe.propagate_parent_edits(identifiers)
    after = {track["id"]: track for track in probe.document["tracks"]}
    disabled = [track for track in document["tracks"] if track.get("enabled", True)
                and not after[track["id"]].get("enabled", True)]
    if not disabled:
        return []
    frames = frame_index(document)
    timeline_membership(frames, disabled)
    selected_frames = set(selected_frames)
    return [frame for frame in frames if frame["name"] not in selected_frames and frame["track_ids"]]


def prepare_hide(document, identifiers, names, *, hidden=True):
    from .visual_review import frame_index
    from .visual_timeline import frame_window, merge_spans, stored_spans, display_spans, subtract_spans
    from .video_translation import validate_visual
    from .visual_frame_text import update_frame_text_lengths

    names, identifiers = set(names), set(identifiers)
    frames = frame_index(document)
    available = {frame["name"]: frame for frame in frames}
    if not names or names - available.keys():
        raise ValueError("Select recorded context frames before hiding these elements.")
    windows = [(frame["name"], frame_window(document, frames, frame["name"]))
               for frame in frames if frame["name"] in names]
    previous = {}
    tracks = []
    now = datetime.now(timezone.utc).isoformat()
    for original in document["tracks"]:
        track = original
        if original["id"] in identifiers and (original.get("enabled", True) or not hidden):
            spans = display_spans(original, include_hidden=not hidden)
            local = [(name, window) for name, window in windows if window[0] < window[1]
                     and any(max(start, window[0]) < min(end, window[1]) for start, end in spans)]
            if local:
                track = copy.deepcopy(original)
                existing = [(span["start"], span["end"]) for span in original.get("hidden_spans", [])]
                updated = (merge_spans([*existing, *(window for _, window in local)]) if hidden
                           else subtract_spans(existing, [window for _, window in local]))
                if updated == existing:
                    tracks.append(original)
                    continue
                if updated:
                    track["hidden_spans"] = stored_spans(updated)
                else:
                    track.pop("hidden_spans", None)
                track.setdefault("review_history", []).extend(
                    {"action": "hide-in-frame" if hidden else "show-in-frame", "frame": name, "start": window[0], "end": window[1], "time": now}
                    for name, window in local)
                previous[track["id"]] = copy.deepcopy(original)
        tracks.append(track)
    if not previous:
        return document, {}
    working = dict(document, tracks=tracks)
    working.pop("frame_text_lengths", None)
    validate_visual(working)
    return update_frame_text_lengths(working), previous


def all_frame_elements_hidden(document, names):
    """Require local hiding to cover all included text in the selected windows."""
    from .visual_review import frame_index
    from .visual_timeline import frame_window, display_spans
    frames = frame_index(document)
    names = set(names)
    windows = [frame_window(document, frames, frame["name"]) for frame in frames if frame["name"] in names]
    found = False
    for track in document["tracks"]:
        if not track.get("enabled", True):
            continue
        overlaps = lambda spans: any(max(start, left) < min(end, right)
                                     for start, end in spans for left, right in windows)
        if overlaps(display_spans(track, include_hidden=True)):
            found = True
            if overlaps(display_spans(track)):
                return False
    return found


def choose_rejection(parent, items, *, text_elements=False):
    """Three explicit choices, with Cancel also handling Escape/window close."""
    import tkinter as tk
    from tkinter import ttk

    dialog = tk.Toplevel(parent)
    dialog.title("Rejection affects other frames")
    dialog.transient(parent)
    dialog.columnconfigure(0, weight=1)
    dialog.rowconfigure(1, weight=1)
    result = {"action": "cancel"}
    message = ("Rejecting these text elements will reject them in other frames:" if text_elements else
               "Rejecting elements in these frames will reject them in other frames:")
    ttk.Label(dialog, text=message, wraplength=680, padding=12).grid(row=0, column=0, columnspan=2, sticky="ew")
    listing = tk.Listbox(dialog, height=min(18, max(1, len(items))), width=90, exportselection=False)
    listing.grid(row=1, column=0, sticky="nsew", padx=(12, 0))
    scrollbar = ttk.Scrollbar(dialog, orient="vertical", command=listing.yview)
    scrollbar.grid(row=1, column=1, sticky="ns", padx=(0, 12))
    listing.configure(yscrollcommand=scrollbar.set)
    for item in items:
        listing.insert("end", item)
    ttk.Label(dialog, text="Are you sure to do this?", padding=12).grid(row=2, column=0, columnspan=2, sticky="w")
    buttons = ttk.Frame(dialog, padding=12)
    buttons.grid(row=3, column=0, columnspan=2, sticky="ew")

    def choose(action):
        global _dialog_position
        _dialog_position = (dialog.winfo_rootx(), dialog.winfo_rooty())
        result["action"] = action
        dialog.destroy()

    for label, action in (("Hide instead", "hide"), ("Reject everywhere", "reject"), ("Cancel", "cancel")):
        button = ttk.Button(buttons, text=label, command=lambda action=action: choose(action))
        button.pack(side="left", padx=(0, 8))
        if action == "reject":
            button.focus_set()
    dialog.bind("<Return>", lambda event: choose("reject"))
    dialog.bind("<Escape>", lambda event: choose("cancel"))
    dialog.protocol("WM_DELETE_WINDOW", lambda: choose("cancel"))
    dialog.update_idletasks()
    size = (f"{min(dialog.winfo_reqwidth(), parent.winfo_screenwidth()-80)}x"
            f"{min(dialog.winfo_reqheight(), parent.winfo_screenheight()-120)}")
    if _dialog_position is not None:
        size += f"{_dialog_position[0]:+d}{_dialog_position[1]:+d}"
    dialog.geometry(size)
    dialog.grab_set()
    parent.wait_window(dialog)
    return result["action"]
