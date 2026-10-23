"""Selectable, read-only text with label appearance for the desktop launcher."""

import math
import tkinter as tk
from tkinter import font, ttk


class SelectableLabel(tk.Text):
    def __init__(self, parent, *, text="", textvariable=None, style="TLabel", wraplength=0, foreground=None, **options):
        theme = ttk.Style(parent)
        self._text = str(text)
        self._font = font.Font(parent, font=options.pop("font", None) or theme.lookup(style, "font") or "TkDefaultFont")
        self._wraplength = wraplength
        background = options.pop("background", None) or theme.lookup("TFrame", "background") or parent.winfo_toplevel().cget("background")
        padding = options.pop("padding", 0)
        cursor = options.pop("cursor", "xterm")
        super().__init__(parent, height=1, width=1, wrap="word", borderwidth=0,
                         highlightthickness=0, padx=padding, pady=padding, cursor=cursor,
                         background=background,
                         foreground=foreground or theme.lookup(style, "foreground") or "black",
                         font=self._font, state="disabled", exportselection=False, **options)
        self.configure(text=text)
        self.bind("<Configure>", self._fit_height)
        self.bind("<Button-1>", lambda _: self.focus_set())
        self.bind("<Control-a>", self.select_all)
        self.bind("<Command-a>", self.select_all)
        self.bind("<Control-c>", self.copy)
        self.bind("<Command-c>", self.copy)
        self.bind("<Button-3>", self._menu)
        self.bind("<Button-2>", self._menu) if self.tk.call("tk", "windowingsystem") == "aqua" else None
        self._variable = textvariable
        self._variable_trace = None
        if textvariable is not None:
            self.configure(text=textvariable.get())
            self._variable_trace = textvariable.trace_add("write", self._variable_changed)
            self.bind("<Destroy>", self._remove_variable_trace, add="+")

    def _variable_changed(self, *_args):
        self.configure(text=self._variable.get())

    def _remove_variable_trace(self, event):
        if event.widget is self and self._variable_trace is not None:
            self._variable.trace_remove("write", self._variable_trace)
            self._variable_trace = None

    def configure(self, cnf=None, **options):
        if isinstance(cnf, dict):
            options = {**cnf, **options}
            cnf = None
        if "wraplength" in options:
            self._wraplength = options.pop("wraplength")
            options.setdefault("text", self._text)
        if "text" in options:
            self._text = str(options.pop("text"))
            if self.get("1.0", "end-1c") != self._text:
                super().configure(state="normal")
                self.delete("1.0", "end")
                self.insert("1.0", self._text)
                super().configure(state="disabled")
            pixels = max((self._font.measure(line) for line in self._text.splitlines()), default=1)
            if self._wraplength:
                pixels = min(pixels, self._wraplength)
            super().configure(width=max(1, math.ceil(pixels / max(1, self._font.measure("0")))))
            self._fit_height()
        return super().configure(cnf, **options)

    config = configure

    def cget(self, key):
        return self._text if key == "text" else super().cget(key)

    __getitem__ = cget

    def _fit_height(self, _event=None):
        lines = self.count("1.0", "end", "displaylines")
        height = max(1, lines[0] if lines else 1)
        if int(super().cget("height")) != height:
            super().configure(height=height)
        self.yview_moveto(0)

    def select_all(self, _event=None):
        self.tag_add("sel", "1.0", "end-1c")
        return "break"

    def copy(self, _event=None):
        selection = self.tag_ranges("sel")
        value = self.get(*selection) if selection else self._text
        self.clipboard_clear()
        self.clipboard_append(value)
        return "break"

    def _menu(self, event):
        if not hasattr(self, "_context_menu"):
            self._context_menu = tk.Menu(self, tearoff=False)
            self._context_menu.add_command(label="Copy", command=self.copy)
            self._context_menu.add_command(label="Select all", command=self.select_all)
        try:
            self._context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._context_menu.grab_release()
        return "break"


def copyable_control(control):
    """Button captions stay clickable; their context menu can copy the caption."""
    def copy():
        control.clipboard_clear()
        control.clipboard_append(control.cget("text"))

    menu = tk.Menu(control, tearoff=False)
    menu.add_command(label="Copy label text", command=copy)

    def popup(event):
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"
    control.bind("<Button-3>", popup)
    if control.tk.call("tk", "windowingsystem") == "aqua":
        control.bind("<Button-2>", popup)
    return control


def selectable_frame(parent, *, text="", **options):
    frame = ttk.LabelFrame(parent, **options)
    frame.configure(labelwidget=SelectableLabel(frame, text=text))
    return frame


class HoverHelp:
    """Delayed, borderless hover help; keep it open while reading/copying inside."""

    def __init__(self, widget, title, text):
        self.widget, self.title, self.text = widget, title, text
        self.popup = None
        self.show_job = self.check_job = None
        widget.bind("<Enter>", self.schedule, add="+")
        widget.bind("<Leave>", self.cancel_show, add="+")
        widget.bind("<Escape>", self.hide, add="+")
        widget.bind("<Destroy>", self.destroy, add="+")

    def schedule(self, _event=None):
        self.cancel_show()
        self.show_job = self.widget.after(350, self.show)

    def cancel_show(self, _event=None):
        if self.show_job is not None:
            self.widget.after_cancel(self.show_job)
            self.show_job = None

    def show(self):
        self.cancel_show()
        if self.popup is not None or not self.widget.winfo_exists():
            return
        popup = self.popup = tk.Toplevel(self.widget)
        popup.withdraw()
        popup.overrideredirect(True)
        popup.transient(self.widget.winfo_toplevel())
        popup.configure(borderwidth=1, relief="solid")
        width = max(200, min(640, self.widget.winfo_vrootwidth() - 32))
        popup.geometry(f"{width}x240")
        body = ttk.Frame(popup, padding=12)
        body.pack(fill="both", expand=True)
        title = SelectableLabel(body, text=self.title, style="Heading.TLabel")
        title.pack(fill="x", pady=(0, 8))
        content = ttk.Frame(body)
        content.pack(fill="both", expand=True)
        text = tk.Text(content, wrap="word", borderwidth=0, highlightthickness=0,
                       font="TkDefaultFont", exportselection=False,
                       background=title.cget("background"), foreground=title.cget("foreground"))
        bar = ttk.Scrollbar(content, orient="vertical", command=text.yview)
        bar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.configure(yscrollcommand=bar.set)
        text.insert("1.0", self.text)
        text.configure(state="disabled")
        text.bind("<Control-a>", lambda _: (text.tag_add("sel", "1.0", "end-1c"), "break")[-1])
        text.bind("<Command-a>", lambda _: (text.tag_add("sel", "1.0", "end-1c"), "break")[-1])
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            def scroll(event):
                delta = (-1 if event.num == 4 else 1) if not event.delta else int(-event.delta / 120)
                text.yview_scroll(delta, "units")
                return "break"
            popup.bind(event, scroll)
        popup.bind("<Escape>", self.hide)
        # Measure before mapping: a withdrawn Text still has a one-pixel width,
        # so its display-line count would make even short tooltips screen-high.
        def wrapped_lines(value, text_font, available):
            line_count = 0
            for paragraph in value.split("\n"):
                used = 0
                line_count += 1
                for word in paragraph.split():
                    size = text_font.measure(word + " ")
                    if used and used + size > available:
                        line_count += 1
                        used = 0
                    extra_lines, used = divmod(used + size, available)
                    line_count += extra_lines
            return line_count

        text_font = font.nametofont("TkDefaultFont")
        line_count = wrapped_lines(self.text, text_font, width - 52)
        # The selectable heading is also a Text widget: its withdrawn requested
        # height can reflect one character per line. Measure it at its final width.
        title_font = font.Font(popup, font=title.cget("font"))
        title_height = wrapped_lines(self.title, title_font, width - 26) * title_font.metrics("linespace")
        height = (line_count + 1) * text_font.metrics("linespace")
        height = min(max(110, height + title_height + 40), int(self.widget.winfo_vrootheight() * 0.7))
        left, top = self.widget.winfo_vrootx(), self.widget.winfo_vrooty()
        right, bottom = left + self.widget.winfo_vrootwidth(), top + self.widget.winfo_vrootheight()
        x = min(self.widget.winfo_rootx() + self.widget.winfo_width() + 6, right - width - 8)
        y = min(self.widget.winfo_rooty(), bottom - height - 8)
        popup.geometry(f"{width}x{height}+{max(left, x)}+{max(top, y)}")
        popup.deiconify()
        popup.lift()
        self.check_job = self.widget.after(250, self._check_pointer)

    def _check_pointer(self):
        self.check_job = None
        if self.popup is None:
            return
        x, y = self.widget.winfo_pointerxy()
        for window in (self.widget, self.popup):
            if (window.winfo_rootx() <= x < window.winfo_rootx() + window.winfo_width()
                    and window.winfo_rooty() <= y < window.winfo_rooty() + window.winfo_height()):
                self.check_job = self.widget.after(250, self._check_pointer)
                return
        self.hide()

    def hide(self, _event=None):
        self.cancel_show()
        if self.check_job is not None:
            self.widget.after_cancel(self.check_job)
            self.check_job = None
        if self.popup is not None:
            self.popup.destroy()
            self.popup = None

    def destroy(self, event):
        if event.widget is self.widget:
            self.hide()
