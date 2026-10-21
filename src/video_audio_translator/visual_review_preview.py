"""Frame previews that fit their allocated space without driving layout size."""

import tkinter as tk


class ImagePreview(tk.Canvas):
    def __init__(self, parent, *, width, height, text):
        from tkinter import ttk

        super().__init__(parent, width=width, height=height, highlightthickness=0,
                         background=ttk.Style(parent).lookup("TFrame", "background"))
        self._original = None
        self._photo = None
        self._maximum = (width, height)
        self._image_item = self.create_image(0, 0, anchor="center")
        self._text_item = self.create_text(0, 0, text=text, anchor="center")
        self.bind("<Configure>", self._redraw)

    def set_message(self, text):
        self._original = None
        self._photo = None
        self.itemconfigure(self._image_item, image="")
        self.itemconfigure(self._text_item, text=text)
        self._redraw()

    def set_image(self, image):
        self._original = image
        self.itemconfigure(self._text_item, text="")
        self._redraw()

    def _redraw(self, event=None):
        from PIL import Image, ImageTk

        width, height = max(1, self.winfo_width()), max(1, self.winfo_height())
        self.coords(self._text_item, width / 2, height / 2)
        self.itemconfigure(self._text_item, width=width)
        if self._original is None:
            return
        original = self._original
        scale = min(4, min(width, self._maximum[0]) / original.width,
                    min(height, self._maximum[1]) / original.height)
        shown = original.resize((max(1, int(original.width * scale)),
                                 max(1, int(original.height * scale))), Image.Resampling.LANCZOS)
        self._photo = ImageTk.PhotoImage(shown, master=self)
        self.coords(self._image_item, width / 2, height / 2)
        self.itemconfigure(self._image_item, image=self._photo)
