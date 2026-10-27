"""Draw manual text boxes on full-frame review canvases."""

import tkinter as tk
from tkinter import ttk, messagebox


class AddTextTool:
    def __init__(self, canvas, owner, frame_name, image_item=None, *, on_created=None):
        self.canvas, self.owner, self.frame_name = canvas, owner, frame_name
        self.on_created = on_created
        self.image_item = image_item if image_item is not None else canvas._image_item
        self.active = False
        self.start = None
        self.rectangle = None
        self.menu = tk.Menu(canvas, tearoff=False)
        self.menu.add_command(label="Add text", command=self.activate)
        canvas.bind("<Button-3>", self.popup)
        canvas.bind("<Button-1>", self.press, add="+")
        canvas.bind("<B1-Motion>", self.drag, add="+")
        canvas.bind("<ButtonRelease-1>", self.release, add="+")
        canvas.bind("<Escape>", self.cancel, add="+")

    def popup(self, event):
        if self.owner.session and not self.owner._opening_check and self.frame_name():
            try:
                self.menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.menu.grab_release()
        return "break"

    def activate(self):
        if not self.owner.save_edits_before_navigation():
            return
        self.cancel()
        self.session = self.owner.session
        self.selected_frame = self.frame_name()
        self.active = True
        self.canvas.configure(cursor="crosshair")
        self.canvas.focus_set()
        self.owner.status.set("Draw a rectangle for the new text. Escape cancels.")

    def point(self, event):
        bounds = self.canvas.bbox(self.image_item)
        if not bounds or bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
            return None
        return (max(bounds[0], min(bounds[2], event.x)), max(bounds[1], min(bounds[3], event.y)))

    def press(self, event):
        if self.active:
            bounds = self.canvas.bbox(self.image_item)
            if not bounds or not (bounds[0] <= event.x <= bounds[2] and bounds[1] <= event.y <= bounds[3]):
                return "break"
            self.start = self.point(event)
            self.rectangle = self.canvas.create_rectangle(*self.start, *self.start, outline="#00cc00", width=2)
            return "break"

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
