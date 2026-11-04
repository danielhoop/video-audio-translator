"""Background temporal harmonization with an inspectable proposal and batch undo."""

import copy
import json
import queue
import threading


def review_roles(window):
    from .visual_harmonization_groups import roles
    document = window.session.document
    proposal = getattr(window, "_harmonization_candidates", None)
    candidates = proposal["groups"] if proposal and proposal["original"] is document else ()
    cached = getattr(window, "_harmonization_role_cache", None)
    if cached and cached[0] is document and cached[1] is candidates:
        return cached[2]
    result = roles(document, candidates, proposal.get("recalculated_roots", ()) if proposal and proposal["original"] is document else ())
    window._harmonization_role_cache = (document, candidates, result)
    return result


def row_label(window, identifier):
    role = review_roles(window).get(identifier)
    if not role:
        return ""
    label = "Subord." if role["role"] == "Subordinate" else role["role"]
    return f"{label} · {role['group_id']}"


def highlight_group(window):
    if not window.session:
        return
    mapping = review_roles(window)
    active = mapping.get(window.identifier, {}).get("group_id")
    tracks = {track["id"]: track for track in window.session.document["tracks"]}
    for identifier in window.tree.get_children():
        track = tracks[identifier]
        tags = (("harmonization-group", window.track_tag(track)) if active and
                mapping.get(identifier, {}).get("group_id") == active else (window.track_tag(track),))
        if tuple(window.tree.item(identifier, "tags")) != tags:
            window.tree.item(identifier, tags=tags)


def update_group_menu(window):
    from .visual_harmonization_groups import members
    menu = getattr(window, "harmonization_menu", None)
    if menu is None or not window.session:
        return
    menu.delete(0, "end")
    identifier = getattr(window, "_context_track_id", None) or window.identifier
    selected = list(window.tree.selection())
    mapping = review_roles(window)
    role = mapping.get(identifier)
    count = len(selected) if len(selected) > 1 else len(members(role["group"])) if role else 1
    menu.add_command(label=f"Define as master element ({count} elements)",
                     command=lambda: run_group_action(window, "define"), state="normal" if count > 1 else "disabled")
    removable = selected or [identifier]
    menu.add_command(label="Remove from harmonization group", command=lambda: run_group_action(window, "remove"),
                     state="normal" if all(mapping.get(item, {}).get("role") == "Subordinate" for item in removable) else "disabled")
    menu.add_command(label="Dissolve group", command=lambda: run_group_action(window, "dissolve"),
                     state="normal" if role and role["role"] != "Candidate" else "disabled")


def run_group_action(window, action):
    from tkinter import messagebox
    from .backend_registry import read_config
    from .visual_harmonization import rebuild_families, settings_for
    from .visual_harmonization_groups import change_groups
    if not window.session or not window.save_edits_before_navigation():
        return
    session = window.session
    original = session.document
    identifier = getattr(window, "_context_track_id", None) or window.identifier
    selected = list(window.tree.selection())
    proposal = getattr(window, "_harmonization_candidates", None)
    candidates = proposal["groups"] if proposal and proposal["original"] is original else ()
    recalculated_roots = proposal.get("recalculated_roots", ()) if proposal and proposal["original"] is original else ()
    config = read_config(window.config_path)
    settings = (proposal.get("settings") if proposal and proposal["original"] is original else None)
    settings = settings or settings_for(config=config, document=original)
    window.ensure_save_worker()
    window._pending_transfers = getattr(window, "_pending_transfers", 0) + 1
    window.save_status.set("Updating harmonization and rebuilding families…")
    results = queue.Queue()

    def worker():
        try:
            updated = change_groups(original, action, identifier, selected, candidates, recalculated_roots)
            updated["processing"]["visual_review"]["text_harmonization"]["settings"] = copy.deepcopy(settings)
            results.put((rebuild_families(updated, config), None))
        except Exception as error:
            results.put((None, error))

    def poll():
        try:
            updated, error = results.get_nowait()
        except queue.Empty:
            window.root.after(40, poll)
            return
        window._pending_transfers -= 1
        try:
            if error is not None:
                raise error
            if window.session is not session:
                raise ValueError("A different JSON is open; the previous file was left unchanged.")
            if window.dirty():
                raise ValueError("Text edits were made during the operation. Save them, then retry harmonization.")
            commit_proposal(session, original, updated)
            window._harmonization_candidates = None
            if window.filter_var.get() == "Harmonization candidates":
                window.filter_var.set("Harmonization masters" if action == "define" else "All")
            window.refresh_list(preferred=identifier, force=True)
            window.save_status.set("Harmonization updated. Undo restores the whole batch.")
        except Exception as failure:
            messagebox.showerror("Could not update harmonization", str(failure), parent=window.root)

    threading.Thread(target=worker, name="visual-harmonization-edit", daemon=True).start()
    window.root.after(40, poll)


def commit_proposal(session, original, updated):
    """A stale proposal must never overwrite intervening edits or translations."""
    if session.document is not original:
        raise ValueError("The review changed during analysis. Analyze again to include your latest edits.")
    before = {track["id"]: track for track in original["tracks"]}
    previous = {track["id"]: copy.deepcopy(before[track["id"]]) for track in updated["tracks"]
                if track != before[track["id"]]}
    if not previous and original.get("processing", {}) == updated.get("processing", {}):
        return 0
    previous["__visual_review_processing__"] = copy.deepcopy(original.get("processing", {}))
    from .visual_frame_text import update_frame_text_lengths
    updated = update_frame_text_lengths(updated)
    count = len(previous) - 1
    session.commit_frame_transfer(updated, previous, propagate=False)
    return count


def open_harmonization(window):
    import tkinter as tk
    from tkinter import ttk, messagebox
    from .backend_registry import read_config
    from .visual_harmonization import settings_for, validate_settings, prepare_harmonization

    if not window.session or not window.save_edits_before_navigation():
        return
    session = window.session
    config = read_config(window.config_path)
    settings = settings_for(config=config, document=session.document)
    dialog = tk.Toplevel(window.root)
    dialog.title("Recalculate harmonization")
    dialog.geometry("800x580")
    dialog.transient(window.root)
    ttk.Label(dialog, text="Recalculate automatic groups from saved OCR with the thresholds below; no OCR rerun is needed.\n"
              "Manual groups and reviewed elements are protected. Inspect the proposal before applying.",
              padding=10).pack(anchor="w")
    fields = ttk.Frame(dialog, padding=10)
    fields.pack(fill="x")
    from .visual_transfer_ui import tooltip
    variables = {}
    for row, (key, label) in enumerate((("position_percent", "Maximum average corner difference (% of frame)"),
                                      ("text_percent", "Maximum text difference (%)"),
                                      ("harmonization_lookahead_frames", "Harmonization · sampled frames"),
                                      ("harmonization_lookahead_seconds", "Harmonization · seconds"),
                                      ("gap_fill_lookahead_frames", "Gap-fill · sampled frames"),
                                      ("gap_fill_lookahead_seconds", "Gap-fill · seconds"))):
        caption = ttk.Label(fields, text=label)
        caption.grid(row=row, column=0, sticky="w")
        variables[key] = tk.StringVar(value=str(settings[key]))
        entry = ttk.Entry(fields, textvariable=variables[key], width=12)
        entry.grid(row=row, column=1, padx=10)
    status = tk.StringVar(value="Ready to recalculate. Harmonization bridges matching detections; gap-fill also adds inferred detections to sampled frames inside eligible gaps.")
    ttk.Label(dialog, textvariable=status, padding=10, wraplength=760).pack(fill="x")
    viewer_frame = ttk.Frame(dialog, padding=(10, 0, 10, 0))
    viewer_frame.pack(fill="both", expand=True)
    viewer = tk.Text(viewer_frame, wrap="none", height=15)
    viewer_scrollbar = ttk.Scrollbar(viewer_frame, orient="vertical", command=viewer.yview)
    viewer.configure(yscrollcommand=viewer_scrollbar.set)
    viewer.grid(row=0, column=0, sticky="nsew")
    viewer_scrollbar.grid(row=0, column=1, sticky="ns")
    viewer_frame.rowconfigure(0, weight=1)
    viewer_frame.columnconfigure(0, weight=1)
    viewer.configure(state="disabled")
    controls = ttk.Frame(dialog, padding=10)
    controls.pack(fill="x")
    proposal = {}
    alive = [True]
    busy = [False]

    def close():
        alive[0] = False
        spinner.stop()
        dialog.destroy()

    def apply():
        try:
            if window.session is not session:
                raise ValueError("A different JSON is open. Close this proposal and analyze the current file.")
            if not window.save_edits_before_navigation():
                return
            if session.document is not proposal["original"]:
                raise ValueError("The review changed during analysis. Recalculate to include your latest edits.")
            if not messagebox.askyesno(
                    "Apply harmonization proposal?",
                    "Apply this harmonization proposal?\n\n"
                    "This will update the text groups and frame families in this JSON. "
                    "You can undo the entire change in one step, provided you make no further "
                    "changes and keep the current review session open.\n\nProceed?",
                    parent=dialog, default="no"):
                return
            count = commit_proposal(session, proposal["original"], proposal["updated"])
        except Exception as error:
            messagebox.showerror("Could not apply harmonization", str(error), parent=dialog)
            return
        window.refresh_list(force=True)
        window.save_status.set(f"Harmonized {count} elements; Undo restores the whole batch.")
        close()

    def show_candidates():
        if not window.save_edits_before_navigation():
            return
        if window.session is not session or session.document is not proposal["original"]:
            status.set("The review changed. Analyze again to inspect current candidates.")
            return
        window._harmonization_candidates = {"original": proposal["original"], "groups": proposal["groups"],
            "settings": proposal["updated"]["processing"]["visual_review"]["text_harmonization"]["settings"],
            "recalculated_roots": proposal["updated"]["processing"]["visual_review"]["text_harmonization"].get("recalculated_roots", [])}
        window.filter_var.set("Harmonization candidates")
        window.refresh_list(force=True, filters_changed=True)
        close()

    def analyze():
        if busy[0]:
            return
        try:
            selected = validate_settings({key: int(variable.get()) if key.endswith("_frames") else float(variable.get())
                                          for key, variable in variables.items()})
        except ValueError as error:
            messagebox.showerror("Invalid thresholds", str(error), parent=dialog)
            return
        original = session.document
        results = queue.Queue()
        busy[0] = True
        window._pending_transfers = getattr(window, "_pending_transfers", 0) + 1
        apply_button.configure(state="disabled")
        candidates_button.configure(state="disabled")
        analyze_button.configure(state="disabled")
        status.set("Analyzing repeated text and rebuilding families in the background…")
        spinner.pack(side="left", after=analyze_button, padx=10)
        spinner.start(70)

        def worker():
            try:
                updated = prepare_harmonization(original, selected, config)
                report = json.dumps(updated["processing"]["visual_review"]["text_harmonization"],
                                    ensure_ascii=False, indent=2)
                results.put((updated, report, None))
            except Exception as error:
                results.put((None, None, error))

        def poll():
            try:
                updated, report, error = results.get_nowait()
            except queue.Empty:
                window.root.after(40, poll)
                return
            busy[0] = False
            window._pending_transfers -= 1
            if not alive[0]:
                return
            spinner.stop()
            spinner.pack_forget()
            analyze_button.configure(state="normal")
            if error is not None:
                status.set(str(error))
                return
            if window.session is not session or session.document is not original:
                status.set("The review changed during analysis. Analyze again to include the latest edits.")
                return
            proposal.update(original=original, updated=updated)
            viewer.configure(state="normal")
            viewer.delete("1.0", "end")
            viewer.insert("1.0", report)
            viewer.configure(state="disabled")
            groups = updated["processing"]["visual_review"]["text_harmonization"]["groups"]
            proposal["groups"] = groups
            stabilized = len(updated["processing"]["visual_review"]["text_harmonization"].get("stabilizations", []))
            status.set(f"{len(groups)} harmonization groups; {stabilized} existing elements with box stabilization. "
                       "Apply saves the changes and rebuilt families as one undoable batch.")
            apply_button.configure(state="normal")
            candidates_button.configure(state="normal")

        threading.Thread(target=worker, name="visual-harmonization", daemon=True).start()
        window.root.after(40, poll)

    analyze_button = ttk.Button(controls, text="Recalculate", command=analyze)
    analyze_button.pack(side="left")
    spinner = ttk.Progressbar(controls, mode="indeterminate", length=60)
    ttk.Button(controls, text="Cancel", command=close).pack(side="right")
    apply_button = ttk.Button(controls, text="Apply proposal", command=apply, state="disabled")
    apply_button.pack(side="right", padx=8)
    candidates_button = ttk.Button(controls, text="Show candidates in list", command=show_candidates, state="disabled")
    candidates_button.pack(side="right", padx=8)
    dialog.protocol("WM_DELETE_WINDOW", close)
