"""Review-window entry point for cancellable selected-frame OCR replacement."""

import queue
import threading
from concurrent.futures import CancelledError


def rerun_frames(owner, names, parent=None, *, insert_between=False):
    import tkinter as tk
    from tkinter import ttk, messagebox
    from .visual_frame_similarity import frame_parent_map
    from .visual_rerun import selected_frames, recognize_frames, replace_frames

    if getattr(owner, "_ocr_rerun_active", False) or not owner.session or not owner.save_edits_before_navigation():
        return
    names = tuple(dict.fromkeys(names))
    title = "Add frames between selected frames" if insert_between else "Rerun OCR"
    session = owner.session
    try:
        selected_frames(session.document, names)
        if insert_between and len(names) < 2:
            raise ValueError("Select at least two frames to add frames between them.")
    except ValueError as error:
        messagebox.showerror(title, str(error), parent=parent or owner.root)
        return
    children, parents = frame_parent_map(session.document)
    messages = []
    if any(name in children for name in names):
        messages.append("This will remove the frame from its family.")
    if any(name in parents and set(parents[name]) - set(names) for name in names):
        messages.append("The parent role will pass to an unselected member of the family.")
    if messages and not messagebox.askokcancel(title, "\n\n".join(messages) +
            ("\n\nAdd intermediate frames and regroup the selection?" if insert_between else
             f"\n\nRerun OCR for {len(names)} selected frame(s)?"), parent=parent or owner.root):
        return
    owner._ocr_rerun_active = True

    def start():
        if owner.session is not session:
            owner._ocr_rerun_active = False
            return
        window = tk.Toplevel(parent or owner.root)
        window.title(title)
        window.transient(parent or owner.root)
        status = tk.StringVar(value="Loading the recorded OCR model on CPU…")
        ttk.Label(window, textvariable=status, padding=15, wraplength=540).pack(fill="x")
        bar = ttk.Progressbar(window, mode="indeterminate", length=500)
        bar.pack(fill="x", padx=15, pady=10)
        bar.start()
        stopped = threading.Event()
        events = queue.Queue()
        original = session.document
        affected = set(names)
        added = []
        owner._pending_transfers = getattr(owner, "_pending_transfers", 0) + 1
        owner.update_activity()

        def cancel():
            stopped.set()
            status.set("Cancelling after the current OCR step…")
        ttk.Button(window, text="Cancel", command=cancel).pack(pady=12)
        window.protocol("WM_DELETE_WINDOW", cancel)
        window.bind("<Escape>", lambda event: cancel())
        window.grab_set()

        def progress(message):
            if stopped.is_set():
                raise CancelledError()
            events.put(("progress", message))

        def work():
            try:
                if insert_between:
                    from .visual_insert_frames import add_midpoints, finish_insertion
                    expanded, additions = add_midpoints(original, names, progress)
                    added.extend(additions)
                    affected.update(additions)
                    fresh = recognize_frames(expanded, additions, owner.config_path, progress)
                    progress("Regrouping selected and inserted frames…")
                    result = finish_insertion(original, expanded, names, additions, fresh, owner.config_path)
                else:
                    fresh = recognize_frames(original, names, owner.config_path, progress)
                    progress("Preparing frame replacement…")
                    result = replace_frames(original, names, fresh)
                events.put(("done", result))
            except Exception as error:
                events.put(("error", error))

        def poll():
            try:
                kind, value = events.get_nowait()
            except queue.Empty:
                owner.root.after(30, poll)
                return
            if kind == "progress":
                status.set(value)
                owner.root.after(30, poll)
                return
            error = value if kind == "error" else None
            try:
                if not error and not stopped.is_set():
                    if owner.session is not session or session.document is not original:
                        raise ValueError("The JSON changed during OCR. Results were not applied; retry with the current document.")
                    owner.ensure_save_worker()
                    session.commit_family_update(*value)
            except Exception as failure:
                error = failure
            owner._pending_transfers -= 1
            owner._ocr_rerun_active = False
            bar.stop()
            window.grab_release()
            window.destroy()
            owner.update_activity()
            if error and not isinstance(error, CancelledError):
                messagebox.showerror("Could not rerun OCR", str(error), parent=parent or owner.root)
            elif not stopped.is_set() and not error:
                browser = getattr(owner, "_frame_browser", None)
                if browser is not None:
                    for name in affected:
                        browser._thumbnails.pop(name, None)
                        browser._thumbnail_failed.discard(name)
                        future = browser._thumbnail_futures.pop(name, None)
                        if future is not None:
                            future.cancel()
                owner.refresh_list(force=True)
                owner.status.set((f"Added {len(added)} intermediate frames; OCR and family regrouping are queued for saving. "
                                  if insert_between else f"Reran OCR for {len(names)} frames; fresh text and families are queued for saving. ")
                                 + "Undo is available.")
            else:
                owner.status.set("OCR rerun cancelled; frame contents were kept.")

        threading.Thread(target=work, name="visual-rerun-ocr", daemon=True).start()
        owner.root.after(30, poll)

    owner.after_pending_saves(start)
