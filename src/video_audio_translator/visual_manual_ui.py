"""Draw manual text boxes on full-frame review canvases."""

import tkinter as tk
from tkinter import ttk, messagebox


class AddTextTool:
    def __init__(self, canvas, owner, frame_name, image_item=None, *, on_created=None, on_loaded=None, extension=None,
                 rerun_selection=None):
        self.canvas, self.owner, self.frame_name = canvas, owner, frame_name
        self.on_created = on_created
        self.on_loaded = on_loaded
        self.extension = extension
        self.rerun_selection = rerun_selection
        self.loading = False
        self.image_item = image_item if image_item is not None else canvas._image_item
        self.active = False
        self.start = None
        self.rectangle = None
        self.menu = tk.Menu(canvas, tearoff=False)
        self.menu.add_command(label="Add text", command=self.activate)
        self.menu.add_command(label="Load original frame", command=self.load_original)
        canvas.bind("<Button-3>", self.popup)
        canvas.bind("<Button-1>", self.press, add="+")
        canvas.bind("<B1-Motion>", self.drag, add="+")
        canvas.bind("<ButtonRelease-1>", self.release, add="+")
        canvas.bind("<Escape>", self.cancel, add="+")

    def popup(self, event):
        if self.owner.session and not self.owner._opening_check and self.frame_name():
            self.menu.delete(0, "end")
            if self.extension is not None and self.extension.source is not None:
                self.menu.add_command(label="Extend to frame(s)", command=self.extension.apply)
                self.menu.add_command(label="Cancel extension", command=self.extension.cancel)
            else:
                self.menu.add_command(label="Add text", command=self.activate)
                self.menu.add_command(label="Load original frame", command=self.load_original)
                self.menu.add_command(label="Rerun OCR", command=self.rerun_ocr)
                identifier = self.element_at(event)
                if identifier is not None:
                    self.menu.add_separator()
                    if self.extension is not None:
                        self.menu.add_command(label="Extend to other frames",
                                              command=lambda: self.extension.start(identifier))
                    from .visual_timeline import hidden_at
                    from .visual_review import frame_index
                    track = self.owner.session.track(identifier)
                    included = track.get("enabled", True)
                    frame = next((item for item in frame_index(self.owner.session.document) if item['name'] == self.frame_name()), None)
                    hidden = bool(frame and hidden_at(track, frame['timestamp']))
                    actions = []
                    if not included:
                        actions.append(("Accept selected", "include"))
                    if included:
                        actions.append(("Reject selected", "reject"))
                    if included and not hidden:
                        actions.append(("Hide selected", "hide"))
                    if hidden:
                        actions.append(("Unhide selected", "unhide"))
                    for label, action in actions:
                        self.menu.add_command(label=label, command=lambda action=action: self.element_action(identifier, action))
            try:
                self.menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.menu.grab_release()
        return "break"

    def rerun_ocr(self):
        from .visual_rerun_ui import rerun_frames
        name = self.frame_name()
        if name:
            selected = self.rerun_selection() if self.rerun_selection else ()
            rerun_frames(self.owner, selected or [name], self.canvas.winfo_toplevel())

    def element_at(self, event):
        from .visual_review import frame_index
        from .visual_transfer import frame_regions, sampled_region_geometry
        bounds = self.canvas.bbox(self.image_item)
        if (not bounds or bounds[2] <= bounds[0] or bounds[3] <= bounds[1]
                or not (bounds[0] <= event.x <= bounds[2] and bounds[1] <= event.y <= bounds[3])):
            return None
        document = self.owner.session.document
        x = (event.x - bounds[0]) * document["source"]["width"] / (bounds[2] - bounds[0])
        y = (event.y - bounds[1]) * document["source"]["height"] / (bounds[3] - bounds[1])
        frame = next((frame for frame in frame_index(document) if frame["name"] == self.frame_name()), None)
        if frame is None:
            return None
        regions = sampled_region_geometry(frame_regions(document, frame), frame)
        hits = [region for region in regions if region["bbox"][0] <= x <= region["bbox"][2]
                and region["bbox"][1] <= y <= region["bbox"][3]]
        if not hits:
            return None
        # Prefer visible text over rejected overlapping detections, then the
        # smallest containing region so nested boxes remain selectable.
        return min(hits, key=lambda region: (not region.get("enabled", True),
                   (region["bbox"][2]-region["bbox"][0])*(region["bbox"][3]-region["bbox"][1])))["id"]

    def element_action(self, identifier, action):
        if not self.owner.discard_allowed():
            return
        session, name = self.owner.session, self.frame_name()
        try:
            if action == "hide":
                session.hide_element_in_frame_family(identifier, name)
            elif action == "unhide":
                session.unhide_in_frames([identifier], [name])
            elif action == "reject":
                if self.owner.rejection_choice([identifier], frames=[name], parent=self.canvas.winfo_toplevel()) != "reject":
                    return
                session.decide_many([identifier], "rejected", "text")
            else:
                session.decide_many([identifier], "accepted", "text")
            self.owner.refresh_list(preferred=identifier, force=True)
        except Exception as error:
            messagebox.showerror("Could not update element", str(error), parent=self.canvas.winfo_toplevel())

    def activate(self):
        if self.loading:
            return
        if not self.owner.save_edits_before_navigation():
            return
        self.cancel()
        self.session = self.owner.session
        self.selected_frame = self.frame_name()
        self.active = True
        self.canvas.configure(cursor="crosshair")
        self.canvas.focus_set()
        self.owner.status.set("Draw a rectangle for the new text. Escape cancels.")

    def load_original(self):
        import queue
        import threading
        from .visual_review import frame_index
        from .visual_transfer_ui import original_frame_image

        if self.loading or not self.owner.session or not self.frame_name():
            return
        self.cancel()
        session, name = self.owner.session, self.frame_name()
        frame = next((item for item in frame_index(session.document) if item["name"] == name), None)
        if frame is None:
            return
        self.loading = True
        self.owner.status.set("Loading original frame…")
        results = queue.Queue()
        document = {"source": dict(session.document["source"])}

        def decode():
            try:
                results.put((original_frame_image(document, frame), None))
            except Exception as error:
                results.put((None, error))

        def finish():
            if not self.canvas.winfo_exists():
                self.loading = False
                return
            try:
                image, error = results.get_nowait()
            except queue.Empty:
                self.canvas.after(50, finish)
                return
            self.loading = False
            if self.owner.session is not session or self.frame_name() != name:
                return
            if error:
                self.owner.status.set("Could not load original frame.")
                messagebox.showerror("Could not load original frame", str(error), parent=self.canvas.winfo_toplevel())
                return
            session.original_frames[name] = image
            if self.on_loaded:
                self.on_loaded(image)
            self.owner.status.set("Original frame loaded. Add text will read this frame.")

        threading.Thread(target=decode, daemon=True, name="visual-original-frame").start()
        self.canvas.after(50, finish)

    def point(self, event):
        bounds = self.canvas.bbox(self.image_item)
        if not bounds or bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
            return None
        return (max(bounds[0], min(bounds[2], event.x)), max(bounds[1], min(bounds[3], event.y)))

    def press(self, event):
        if not self.active:
            if self.loading or not self.owner.session or self.owner._opening_check:
                return
            identifier = self.element_at(event)
            if identifier is not None:
                self.select_element(identifier)
            return
        if self.active:
            bounds = self.canvas.bbox(self.image_item)
            if not bounds or not (bounds[0] <= event.x <= bounds[2] and bounds[1] <= event.y <= bounds[3]):
                return "break"
            self.start = self.point(event)
            self.rectangle = self.canvas.create_rectangle(*self.start, *self.start, outline="#00cc00", width=2)
            return "break"

    def select_element(self, identifier):
        if identifier not in self.owner.tree.get_children():
            messagebox.showinfo("Element hidden",
                "This element is hidden by a filter and therefore not visible in the list.",
                parent=self.canvas.winfo_toplevel())
            return
        self.owner._image_selection_context = (self.owner.session, identifier, self.frame_name())
        self.owner.tree.selection_set(identifier)
        self.owner.tree.focus(identifier)
        self.owner.tree.see(identifier)
        self.owner.select()

    def drag(self, event):
        if self.active and self.start and self.rectangle:
            point = self.point(event)
            if point:
                self.canvas.coords(self.rectangle, *self.start, *point)
            return "break"

    def cancel(self, event=None):
        self.active = False
        self.start = None
        if self.rectangle:
            self.canvas.delete(self.rectangle)
            self.rectangle = None
        self.canvas.configure(cursor="")
        return "break" if event else None

    def release(self, event):
        if not self.active or not self.start:
            return
        point = self.point(event)
        bounds = self.canvas.bbox(self.image_item)
        start = self.start
        self.cancel()
        if point is None or self.owner.session is not self.session or self.frame_name() != self.selected_frame:
            return "break"
        if abs(point[0] - start[0]) < 2 or abs(point[1] - start[1]) < 2:
            return "break"
        source = self.session.document["source"]
        box = [(start[0]-bounds[0])*source["width"]/(bounds[2]-bounds[0]),
               (start[1]-bounds[1])*source["height"]/(bounds[3]-bounds[1]),
               (point[0]-bounds[0])*source["width"]/(bounds[2]-bounds[0]),
               (point[1]-bounds[1])*source["height"]/(bounds[3]-bounds[1])]
        self.options(box)
        return "break"

    def options(self, box):
        window = tk.Toplevel(self.canvas.winfo_toplevel())
        window.title("Add text")
        window.transient(self.canvas.winfo_toplevel())
        angle = tk.StringVar(value="0°")
        scope = tk.StringVar(value="Frame family")
        for row, (title, variable, values) in enumerate((
                ("Text rotation", angle, ("0°", "90°", "−90°")),
                ("Apply to", scope, ("Frame family", "Single frame")))):
            ttk.Label(window, text=title).grid(row=row, column=0, padx=12, pady=8, sticky="w")
            ttk.Combobox(window, state="readonly", textvariable=variable, values=values).grid(
                row=row, column=1, padx=12, pady=8)

        def accept():
            if self.owner.session is not self.session:
                window.destroy()
                return
            try:
                self.owner.ensure_save_worker()
                identifier = self.session.add_text_region(self.selected_frame, box,
                    {"0°": 0, "90°": 90, "−90°": 270}[angle.get()], scope.get())
                held = set(getattr(self.owner, "_manual_merge_ids", ()))
                held.add(identifier)
                self.owner._manual_merge_ids = held
                self.owner.refresh_list(preferred=identifier, force=True)
                # Reflect the new region's included-by-default state immediately,
                # including when creation follows selection of an excluded region.
                if self.owner.identifier == identifier:
                    self.owner.included_var.set(True)
                    self.owner.included_box.configure(state="normal")
                self.owner.status.set("New element created. Reading text and preparing translation…")
                window.destroy()
                if self.on_created is not None:
                    self.on_created()
            except Exception as error:
                messagebox.showerror("Could not add text", str(error), parent=window)

        buttons = ttk.Frame(window, padding=12)
        buttons.grid(row=2, column=0, columnspan=2, sticky="e")
        ttk.Button(buttons, text="OK", command=accept).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancel", command=window.destroy).pack(side="left")
        window.bind("<Escape>", lambda event: window.destroy())
        window.bind("<Return>", lambda event: accept())
        window.grab_set()
        window.focus_set()
