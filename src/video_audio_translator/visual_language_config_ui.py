"""Editor actions for a movie's shared vocabulary and remembered translations."""

from .language_config import add_dictionary_word, language_config_path, remember_translation


def editor_menu(owner, editor, field, event):
    import tkinter as tk
    if not owner.session:
        return "break"
    selected = editor.get("sel.first", "sel.last") if editor.tag_ranges("sel") else ""
    editor.focus_set()
    old = getattr(owner, "_language_editor_menu", None)
    if old is not None:
        old.destroy()
    menu = owner._language_editor_menu = tk.Menu(editor, tearoff=False)
    for label, sequence in (("Cut", "<<Cut>>"), ("Copy", "<<Copy>>"), ("Paste", "<<Paste>>")):
        menu.add_command(label=label, command=lambda sequence=sequence: editor.event_generate(sequence))
    menu.add_separator()
    if selected.strip():
        menu.add_command(label="Add to dictionary", command=lambda: add_selected(owner, field, selected))
    else:
        from .visual_review import has_translation_languages
        if has_translation_languages(owner.session.document):
            menu.add_command(label="Remember translation", command=lambda: remember_editors(owner))
    try:
        menu.tk_popup(event.x_root, event.y_root)
    finally:
        menu.grab_release()
    return "break"


def _refresh(owner, message):
    # A metadata-only snapshot reassesses dictionaries without translating or
    # overwriting editor drafts; external-file safeguards remain in the save queue.
    owner.ensure_save_worker()
    owner.session._commit()
    owner.status.set(message)


def add_selected(owner, field, selected):
    from tkinter import messagebox
    language = owner.session.document.get("target_language") if field == "translated_text" else owner.language_var.get()
    try:
        path = add_dictionary_word(language_config_path(owner.session.document), language, selected)
        _refresh(owner, f"Added {selected.strip()!r} to the {language} dictionary: {path}")
    except Exception as error:
        messagebox.showerror("Could not add to dictionary", str(error), parent=owner.root)


def save_pair(owner, source, target, source_text, target_text, *, parent=None):
    from tkinter import messagebox
    try:
        path = remember_translation(language_config_path(owner.session.document), source, target, source_text, target_text)
        _refresh(owner, f"Remembered {source} → {target} translation: {path}")
        return True
    except Exception as error:
        messagebox.showerror("Could not remember translation", str(error), parent=parent or owner.root)
        return False


def remember_editors(owner):
    import tkinter as tk
    from tkinter import ttk
    source, target = owner.language_var.get(), owner.session.document["target_language"]
    source_text = owner.editor.get("1.0", "end-1c")
    target_text = owner.translation_editor.get("1.0", "end-1c")
    if (source_text.strip() and target_text.strip() and
            not any(char.isspace() for char in source_text.strip() + target_text.strip())):
        save_pair(owner, source, target, source_text, target_text)
        return
    window = tk.Toplevel(owner.root)
    owner.remember_translation_dialog = window
    window.title("Remember translation")
    window.transient(owner.root)
    window.columnconfigure(0, weight=1)
    window.columnconfigure(1, weight=1)
    window.rowconfigure(1, weight=1)
    ttk.Label(window, text=f"Source ({source})").grid(row=0, column=0, sticky="w", padx=12, pady=(12, 4))
    ttk.Label(window, text=f"Target ({target})").grid(row=0, column=1, sticky="w", padx=12, pady=(12, 4))
    left = tk.Text(window, width=40, height=7, wrap="word", undo=True)
    right = tk.Text(window, width=40, height=7, wrap="word", undo=True)
    left.grid(row=1, column=0, sticky="nsew", padx=(12, 6))
    right.grid(row=1, column=1, sticky="nsew", padx=(6, 12))
    left.insert("1.0", source_text)
    right.insert("1.0", target_text)
    window.source_editor, window.target_editor = left, right
    buttons = ttk.Frame(window)
    buttons.grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=12)
    def save():
        if save_pair(owner, source, target, left.get("1.0", "end-1c"), right.get("1.0", "end-1c"), parent=window):
            window.destroy()
    ttk.Button(buttons, text="Save", command=save).pack(side="right")
    ttk.Button(buttons, text="Discard", command=window.destroy).pack(side="right", padx=8)
    window.bind("<Escape>", lambda event: window.destroy())
    window.grab_set()
