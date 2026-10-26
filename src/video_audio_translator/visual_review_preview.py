"""Frame previews that fit their allocated space without driving layout size."""

import tkinter as tk


class ImagePreview(tk.Canvas):
    def __init__(self, parent, *, width, height, text):
        from tkinter import ttk

        super().__init__(parent, width=width, height=height, highlightthickness=0,
                         background=ttk.Style(parent).lookup("TFrame", "background"))
        self._original = None
        self._photo = None
        self.image = None
        self._image_item = self.create_image(0, 0, anchor="center")
        self._text_item = self.create_text(0, 0, text=text, anchor="center")
        self.bind("<Configure>", self._redraw)

    def set_message(self, text):
        self._original = None
        self._photo = None
        self.image = None
        self.itemconfigure(self._image_item, image="")
        self.itemconfigure(self._text_item, text=text)
        self._redraw()
        self.event_generate("<<PreviewContentChanged>>")

    def set_image(self, image):
        self._original = image
        self.itemconfigure(self._text_item, text="")
        self._redraw()
        self.event_generate("<<PreviewContentChanged>>")

    def _redraw(self, event=None):
        from PIL import Image, ImageTk

        width, height = max(1, self.winfo_width()), max(1, self.winfo_height())
        self.coords(self._text_item, width / 2, height / 2)
        self.itemconfigure(self._text_item, width=width)
        if self._original is None:
            return
        original = self._original
        scale = min(1, width / original.width, height / original.height)
        shown = original.resize((max(1, int(original.width * scale)),
                                 max(1, int(original.height * scale))), Image.Resampling.LANCZOS)
        self._photo = ImageTk.PhotoImage(shown, master=self)
        self.image = self._photo
        self.coords(self._image_item, width / 2, height / 2)
        self.itemconfigure(self._image_item, image=self._photo)


class ReviewPreviewLayout:
    """Grow pictures to native size before giving spare height to editors."""

    def __init__(self, parent, previews, editors):
        self.parent, self.previews, self.editors = parent, previews, editors
        self.pending = None
        for preview in previews:
            preview.bind("<<PreviewContentChanged>>", self.schedule, add="+")
        for widget in parent.pack_slaves():
            if widget not in (*previews, editors):
                widget.bind("<Configure>", self.schedule, add="+")
        parent.bind("<Configure>", self.schedule, add="+")
        parent.bind("<Destroy>", self.destroy, add="+")
        self.schedule()

    def schedule(self, event=None):
        if self.pending is None:
            self.pending = self.parent.after_idle(self.update)

    def destroy(self, event):
        if event.widget is self.parent and self.pending is not None:
            self.parent.after_cancel(self.pending)
            self.pending = None

    @staticmethod
    def padding(widget):
        value = widget.pack_info().get("pady", 0)
        values = value if isinstance(value, (tuple, list)) else widget.tk.splitlist(str(value))
        return sum(map(int, values)) if len(values) == 2 else int(values[0])*2

    def update(self):
        self.pending = None
        parent = self.parent
        if parent.winfo_height() <= 1:
            return
        fixed = sum(widget.winfo_reqheight() + self.padding(widget)
                    for widget in parent.pack_slaves() if widget not in (*self.previews, self.editors))
        value = parent.cget("padding")
        padding = value if isinstance(value, (tuple, list)) else parent.tk.splitlist(str(value))
        padding = tuple(int(str(item)) for item in padding)
        vertical_padding = (padding[1] + padding[3] if len(padding) == 4 else
                            2*padding[1] if len(padding) >= 2 else 2*padding[0] if padding else 0)
        available = max(0, parent.winfo_height() - vertical_padding - fixed - self.editors.winfo_reqheight()
                        - self.padding(self.editors) - sum(self.padding(p) for p in self.previews))
        targets = [max(1, int(p._original.height * min(1, p.winfo_width()/p._original.width)))
                   if p._original is not None else 40 for p in self.previews]
        scale = min(1, available/max(1, sum(targets)))
        for preview, target in zip(self.previews, targets):
            height = max(1, int(target*scale))
            if int(preview.cget("height")) != height:
                preview.configure(height=height)
