"""Guided merging of a frozen visible list, in forward-only review order."""

from .visual_merge import rectangle_overlap_matches, enclosing_box
from .visual_review_settings import merge_detection_overlap, auto_translate_after_merge


class AutoMergePlan:
    def __init__(self, document, identifiers, *, frames=None):
        from .visual_transfer import frames_for_transfer
        self.order = tuple(identifiers)
        self.positions = {identifier: index for index, identifier in enumerate(self.order)}
        scope = set(self.order)
        if frames is None:
            frames = frames_for_transfer(document)
        self.frames = {frame["name"]: frame for frame in frames
                       if len(scope.intersection(frame["track_ids"])) > 1}
        self.membership = {identifier: set() for identifier in self.order}
        for name, frame in self.frames.items():
            for identifier in scope.intersection(frame["track_ids"]):
                self.membership[identifier].add(name)
        self.cursor, self.processed = 0, set()
        self.frame, self.group = None, []
        self.created = {}
        self.edit_id = None

    def common_frames(self, identifiers):
        names = [self.membership.get(identifier, set()) for identifier in identifiers]
        return set.intersection(*names) if names else set()

    def next_group(self, document):
        tracks = {track["id"]: track for track in document["tracks"]}
        setting = merge_detection_overlap(document)  # Always resolve the latest per-JSON setting.
        eligible = {identifier for identifier in self.order[self.cursor:]
                    if identifier not in self.processed and identifier in tracks
                    and not tracks[identifier].get("merge_hidden") and not tracks[identifier].get("copy_backup")}
        return self._next_group(tracks, setting, eligible)

    def frozen_groups(self, document, *, progress):
        """Walk disjoint groups without rebuilding indexes after each merge."""
        tracks = {track["id"]: track for track in document["tracks"]}
        setting = merge_detection_overlap(document)
        eligible = set(self.order)
        while group := self._next_group(tracks, setting, eligible):
            self.advance(group)
            eligible.difference_update(group)
            yield group
            progress(len(self.order) - len(eligible))

    def _next_group(self, tracks, setting, eligible):
        while self.cursor < len(self.order):
            anchor = self.order[self.cursor]
            if anchor in eligible:
                for name in sorted(self.membership[anchor], key=lambda name: (self.frames[name]["timestamp"], name)):
                    available = eligible.intersection(self.frames[name]["track_ids"])
                    component, pending = {anchor}, [anchor]
                    while pending:
                        left = pending.pop()
                        matched = {right for right in available - component if
                                   rectangle_overlap_matches(tracks[left]["bbox"], tracks[right]["bbox"], setting)}
                        component.update(matched)
                        pending.extend(matched)
                    if len(component) > 1:
                        self.frame = name
                        self.group = sorted(component, key=self.positions.__getitem__)
                        return self.group
                eligible.discard(anchor)
            self.cursor += 1
        self.frame, self.group = None, []
        return []

    def advance(self, identifiers):
        self.processed.update(identifiers)
        positions = [self.positions[identifier] for identifier in identifiers if identifier in self.positions]
        if positions:
            self.cursor = max(self.cursor, min(positions) + 1)
        self.group = []


class AutoMergeController:
    def __init__(self, owner):
        self.owner, self.plan = owner, None
        self.menu = None
        self.presenting = False
        self.return_group = ()

    @property
    def active(self):
        return self.plan is not None

    @property
    def editing(self):
        return self.active and self.plan.edit_id is not None

    def start(self):
        from tkinter import messagebox
        owner = self.owner
        if self.active or not owner.session or owner._opening_check:
            return
        if not owner.discard_allowed():
            return
        if getattr(owner, "_copy_text_source", None) is not None:
            owner.cancel_copy_selected_texts()
        identifiers = list(owner.tree.get_children())
        selected = set(owner.tree.selection())
        start = next((index for index, identifier in enumerate(identifiers) if identifier in selected), 0)
        if not messagebox.askokcancel("Auto merge", "Merge detection applies only to text elements visible in the filtered list. "
                "The search starts at the selected element and proceeds downwards.", parent=owner.root):
            return
        self.plan = AutoMergePlan(owner.session.document, identifiers)
        self.plan.cursor = start
        self.update_controls()
        self.seek()

    def scope(self):
        return set(self.plan.order) | set(self.plan.created) if self.active else None

    def sort_key(self, track):
        return self.plan.positions.get(track["id"], self.plan.created.get(track["id"], len(self.plan.order)))

    def selected(self):
        chosen = set(self.owner.tree.selection())
        return [identifier for identifier in self.plan.order if identifier in chosen] if self.active else []

    def valid_selection(self):
        identifiers = self.selected()
        return (len(identifiers) > 1 and set(identifiers) == set(self.owner.tree.selection())
                and bool(self.plan.common_frames(identifiers)))

    def selection_changed(self):
        if not self.active or self.presenting:
            return
        if self.editing:
            if (self.owner.tree.selection() == (self.plan.edit_id,) and
                    self.owner.tree.focus() == self.plan.edit_id):
                return
            self.presenting = True
            self.owner.tree.selection_set(self.plan.edit_id)
            self.owner.tree.focus(self.plan.edit_id)
            self.presenting = False
            return
        identifiers = self.selected()
        if self.valid_selection() and set(identifiers).intersection(self.return_group):
            self.return_group = tuple(identifiers)
        previous_frame = self.plan.frame
        names = self.plan.common_frames(identifiers)
        if self.plan.frame not in names:
            self.plan.frame = min(names, key=lambda name: (self.plan.frames[name]["timestamp"], name)) if names else None
        self.plan.group = identifiers
        self.update_controls()
        if previous_frame != self.plan.frame and self.owner.identifier:
            self.owner.show_current()
        else:
            self.owner.update_final_text_preview()
        if identifiers and not names:
            self.owner.status.set("Auto merge: select elements from one and the same frame.")

    def seek(self):
        if not self.active:
            return
        group = self.plan.next_group(self.owner.session.document)
        if not group:
            self.finish()
            self.owner.status.set("Auto merge finished: no further candidates in the original visible list.")
            from tkinter import messagebox
            messagebox.showinfo("Auto merge", "Auto merge complete", parent=self.owner.root)
            return
        self.present(group)
        self.owner.status.set(f"Auto merge: {len(group)} selected elements in {self.plan.frame}. "
                              "Adjust selection, merge, or choose Don't merge.")

    def present(self, identifiers):
        owner = self.owner
        self.return_group = tuple(identifiers)
        self.presenting = owner._loading = True
        try:
            owner.refresh_list(preferred=identifiers[0], force=True)
            owner._loading = True
            owner.tree.selection_set(identifiers)
            owner.tree.focus(identifiers[0])
            owner.identifier = identifiers[0]
            owner.tree.see(identifiers[-1])
            owner.tree.see(identifiers[0])
            owner.show_current()
        finally:
            self.presenting = owner._loading = False
        self.update_controls()

    def return_to_elements(self):
        if not self.active or self.editing or not self.owner.discard_allowed():
            return
        # Use table order so the focus and viewport return to the uppermost row.
        group = set(self.return_group)
        identifiers = [identifier for identifier in self.owner.tree.get_children() if identifier in group]
        if not identifiers:
            return
        self.plan.group = identifiers
        names = self.plan.common_frames(identifiers)
        if self.plan.frame not in names:
            self.plan.frame = min(names, key=lambda name: (self.plan.frames[name]["timestamp"], name)) if names else None
        self.present(identifiers)

    def update_controls(self):
        owner = self.owner
        for button in (owner.auto_merge_edit_button, owner.auto_merge_continue_button,
                       owner.auto_merge_skip_button, owner.continue_merge_button, owner.auto_merge_return_button):
            button.grid_remove() if button is not owner.auto_merge_skip_button else button.pack_forget()
        owner.auto_merge_cancel_line.pack_forget()
        owner.auto_merge_button.configure(state="disabled" if self.active else "normal")
        owner.filter_box.configure(state="disabled" if self.active else "readonly")
        if not self.active:
            return
        if self.editing:
            owner.continue_merge_button.grid()
            return
        valid = self.valid_selection()
        for button in (owner.auto_merge_edit_button, owner.auto_merge_continue_button):
            button.configure(state="normal" if valid else "disabled")
            button.grid()
        if self.return_group and set(self.return_group).isdisjoint(owner.tree.selection()):
            owner.auto_merge_return_button.grid()
        owner.auto_merge_skip_button.pack(side="right")
        owner.auto_merge_cancel_line.pack(fill="x", before=owner.editor_container)

    def merge(self, edit=False):
        from tkinter import messagebox
        from .visual_review import has_translation_languages
        owner = self.owner
        if not self.active or self.editing:
            return
        identifiers = self.selected()
        if not self.valid_selection():
            owner.status.set("Auto merge: select at least two elements in one and the same frame.")
            return
        if not owner.discard_allowed():
            return
        try:
            owner.ensure_save_worker()
            identifier = owner.session.merge_selected(identifiers, frame_name=self.plan.frame)
        except Exception as error:
            messagebox.showerror("Could not merge elements", str(error), parent=owner.root)
            return
        self.plan.created[identifier] = min(self.plan.positions[source_id] for source_id in identifiers) + .5
        # Keep the known frame available for the merged element's edit preview.
        self.plan.membership[identifier] = self.plan.common_frames(identifiers)
        self.plan.advance(identifiers)
        if has_translation_languages(owner.session.document) and auto_translate_after_merge(owner.session.document):
            try:
                track = owner.session.track(identifier)
                owner.session.request_translation(identifier, track["text"],
                                                   track.get("language", owner.session.document["source_language"]))
            except Exception as error:
                messagebox.showerror("Could not queue translation", str(error), parent=owner.root)
        if edit:
            self.plan.edit_id = identifier
            self.present([identifier])
            owner.status.set("Auto merge paused for editing. Continue merge saves edits; Discard edits restores saved text.")
        else:
            self.seek()

    def continue_edit(self):
        if not self.editing or not self.owner.save_edits_before_navigation(refresh=False):
            return
        self.plan.edit_id = None
        self.seek()

    def skip(self):
        if not self.active or self.editing or not self.owner.discard_allowed():
            return
        self.plan.advance(self.selected() or self.plan.group or [self.plan.order[self.plan.cursor]])
        self.seek()

    def cancel(self):
        from tkinter import messagebox
        if not self.active or not messagebox.askyesno("Cancel merge?", "Are you sure you want to cancel Auto merge? "
                "Already saved merges will be kept.", parent=self.owner.root):
            return
        if self.owner.discard_allowed():
            self.finish()
            self.owner.status.set("Auto merge cancelled. Already saved merges were kept.")

    def finish(self):
        self.plan = None
        self.return_group = ()
        self.update_controls()
        self.owner.refresh_list(force=True)
        self.owner.update_final_text_preview()

    def settings_changed(self):
        if not self.active or self.editing:
            return
        if not self.owner.discard_allowed():
            return
        positions = [self.plan.positions[identifier] for identifier in self.selected()]
        if positions:
            self.plan.cursor = max(self.plan.cursor, min(positions))
        self.seek()

    def popup(self, event):
        import tkinter as tk
        owner = self.owner
        if not self.editing:
            row = owner.tree.identify_row(event.y)
            if row:
                if row not in owner.tree.selection():
                    if not owner.discard_allowed():
                        return "break"
                    owner.tree.selection_set(row)
                owner.tree.focus(row)
                owner.identifier = row
                owner.show_current()
                self.selection_changed()
        if self.menu is not None:
            self.menu.destroy()
        self.menu = tk.Menu(owner.tree, tearoff=False)
        if self.editing:
            self.menu.add_command(label="Continue merge", command=self.continue_edit)
        else:
            valid = self.valid_selection()
            for label, callback in (("Merge & edit", lambda: self.merge(True)),
                                    ("Merge & continue", self.merge)):
                self.menu.add_command(label=label, command=callback, state="normal" if valid else "disabled")
            self.menu.add_command(label="Don't merge", command=self.skip)
        self.menu.add_command(label="Cancel merge", command=self.cancel)
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()
        return "break"

    def annotate(self, image):
        if not self.active or self.editing or not self.valid_selection():
            return image
        from PIL import ImageDraw
        box = enclosing_box([self.owner.session.track(identifier) for identifier in self.selected()])
        width, height = self.owner.session.document["source"]["width"], self.owner.session.document["source"]["height"]
        box = [value * (image.width / width if index % 2 == 0 else image.height / height)
               for index, value in enumerate(box)]
        result = image.copy()
        ImageDraw.Draw(result).rectangle(box, outline="#a020f0", width=4)
        return result
