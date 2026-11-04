"""Translation vocabulary and ordered cleanup editor, embedded in speech review."""

import copy
import json
import os
import tempfile
from pathlib import Path

from .translation_cleanup import TranslationCleanup


LANGUAGE_NAMES = {
    'ar': 'Arabic', 'bg': 'Bulgarian', 'ca': 'Catalan', 'cs': 'Czech',
    'da': 'Danish', 'de': 'German', 'el': 'Greek', 'en': 'English',
    'es': 'Spanish', 'et': 'Estonian', 'fa': 'Persian', 'fi': 'Finnish',
    'fr': 'French', 'he': 'Hebrew', 'hi': 'Hindi', 'hr': 'Croatian',
    'hu': 'Hungarian', 'id': 'Indonesian', 'it': 'Italian', 'ja': 'Japanese',
    'ko': 'Korean', 'lt': 'Lithuanian', 'lv': 'Latvian', 'nl': 'Dutch',
    'no': 'Norwegian', 'pl': 'Polish', 'pt': 'Portuguese', 'rm': 'Romansh',
    'ro': 'Romanian', 'ru': 'Russian', 'sk': 'Slovak', 'sl': 'Slovenian',
    'sr': 'Serbian', 'sv': 'Swedish', 'th': 'Thai', 'tr': 'Turkish',
    'uk': 'Ukrainian', 'vi': 'Vietnamese', 'zh': 'Chinese',
}


def language_label(code):
    name = LANGUAGE_NAMES.get(code) or LANGUAGE_NAMES.get(code.split('-')[0])
    return f'{name} ({code})' if name else code


def replacement_languages(configuration):
    """Enumerate declared translation-model languages, without loading models."""
    languages = set()
    for backend in configuration.get('backends', {}).get('translate', {}).values():
        model = backend.get('model', {})
        for group in model.get('language_support', []):
            languages.update(group.get('source_languages', []))
            languages.update(group.get('target_languages', []))
        for pair in model.get('language_pairs', {}):
            # Pair routing uses normalized source-target keys, including regional codes.
            from .models import normalize_language
            parts = pair.split('-')
            for index in range(1, len(parts)):
                source, target = '-'.join(parts[:index]), '-'.join(parts[index:])
                try:
                    normalize_language(source)
                    normalize_language(target)
                except ValueError:
                    continue
                languages.update((source, target))
    return sorted(languages)


class CleanupStore:
    """Publish only the edited section, protecting unrelated/external changes."""

    def __init__(self, path, fallback):
        self.path = Path(path).expanduser().resolve()
        self.before = self.path.read_bytes() if self.path.exists() else None
        self.document = json.loads(self.before.decode('utf-8-sig')) if self.before else {}
        self.rules = copy.deepcopy(fallback)
        self.rules.update(copy.deepcopy(self.document.get('translation-cleanup', {})))
        TranslationCleanup(self.rules)
        self.initial = copy.deepcopy(self.rules)

    def save(self, rules):
        TranslationCleanup(rules)
        current = self.path.read_bytes() if self.path.exists() else None
        if current != self.before:
            raise ValueError('Configuration changed outside this editor. Reopen the window before saving.')
        document = copy.deepcopy(self.document)
        document['translation-cleanup'] = rules
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=self.path.parent,
                                             delete=False, suffix='.tmp') as handle:
                temporary = Path(handle.name)
                json.dump(document, handle, ensure_ascii=False, indent=2, allow_nan=False)
                handle.write('\n')
                handle.flush()
                os.fsync(handle.fileno())
            if (self.path.read_bytes() if self.path.exists() else None) != self.before:
                raise ValueError('Configuration changed during save. Reopen the window before saving.')
            os.replace(temporary, self.path)
            self.before = self.path.read_bytes()
            self.document = document
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


class TerminologyPanel:
    TYPES = ('Dictionary words', 'Literal replacements', 'Regex replacements')

    def __init__(self, parent, owner):
        import tkinter as tk
        from tkinter import ttk, messagebox
        from .backend_registry import read_config, read_global_config, resolve_project_config
        self.owner, self.tk, self.ttk, self.messagebox = owner, tk, ttk, messagebox
        args = owner.args
        global_path = getattr(args, 'config_path', None)
        project_path = resolve_project_config(global_path, getattr(args, 'project_config_path', None))
        # The default global configuration is the same packaged file used by read_config.
        global_path = global_path or Path(__file__).with_name('config.json')
        self.stores = {'Global defaults': CleanupStore(global_path, read_global_config(global_path).get('translation-cleanup', {}))}
        if project_path:
            self.stores['Project settings'] = CleanupStore(project_path, read_config(getattr(args, 'config_path', None)).get('translation-cleanup', {}))
        self.dirty = False
        self.kind = tk.StringVar(value=self.TYPES[0])
        self.scope = tk.StringVar(value='Project settings' if project_path else 'Global defaults')
        self.language = tk.StringVar(value=owner.target_language)
        self.dictionary_language = tk.StringVar(value=language_label(owner.target_language))
        self.rule_language = tk.StringVar()
        self.search, self.replace = tk.StringVar(), tk.StringVar()
        self.sample = tk.StringVar(value='word—word   —  word')
        self.preview = tk.StringVar()
        self.location = tk.StringVar()
        self.list_status = tk.StringVar()
        toolbar = ttk.Frame(parent)
        toolbar.pack(fill='x', pady=6)
        ttk.Label(toolbar, text='Type').pack(side='left')
        kinds = ttk.Combobox(toolbar, textvariable=self.kind, values=self.TYPES, state='readonly', width=23)
        kinds.pack(side='left', padx=6)
        kinds.bind('<<ComboboxSelected>>', lambda _e: self.refresh())
        ttk.Label(toolbar, text='Cleanup scope').pack(side='left')
        scopes = ttk.Combobox(toolbar, textvariable=self.scope, values=list(self.stores), state='readonly', width=20)
        scopes.pack(side='left', padx=6)
        scopes.bind('<<ComboboxSelected>>', lambda _e: self.refresh())
        ttk.Label(parent, textvariable=self.location, wraplength=1000).pack(anchor='w', pady=4)
        ttk.Label(parent, text='Dictionary words belong to this movie. Cleanup applies to translation and speech preparation; existing subtitle text is unchanged.').pack(anchor='w')
        ttk.Label(parent, textvariable=self.list_status).pack(anchor='w', pady=(4, 0))
        table = ttk.Frame(parent)
        table.pack(fill='both', expand=True, pady=6)
        self.tree = ttk.Treeview(table, columns=('find', 'replace', 'language'), show='headings', height=7, selectmode='browse')
        self.tree.heading('find', text='Word / Find')
        self.tree.heading('replace', text='Replace with')
        self.tree.heading('language', text='Language')
        self.tree.column('find', width=350)
        self.tree.column('replace', width=350)
        self.tree.column('language', width=110, stretch=False)
        self.tree.pack(side='left', fill='both', expand=True)
        bar = ttk.Scrollbar(table, command=self.tree.yview)
        bar.pack(side='right', fill='y')
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.bind('<<TreeviewSelect>>', self.select)
        fields = ttk.Frame(parent)
        fields.pack(fill='x')
        fields.columnconfigure(1, weight=1)
        fields.columnconfigure(3, weight=1)
        ttk.Label(fields, text='Word / Find').grid(row=0, column=0)
        self.search_entry = ttk.Entry(fields, textvariable=self.search)
        self.search_entry.grid(row=0, column=1, sticky='ew', padx=6)
        self.replace_label = ttk.Label(fields, text='Replace with')
        self.replace_label.grid(row=0, column=2)
        self.replace_entry = ttk.Entry(fields, textvariable=self.replace)
        self.replace_entry.grid(row=0, column=3, sticky='ew', padx=6)
        ttk.Label(fields, text='Language').grid(row=0, column=4)
        self.rule_language_choice = ttk.Combobox(fields, textvariable=self.rule_language,
            values=('', *replacement_languages(read_config(getattr(args, 'config_path', None)))),
            state='readonly', width=10)
        self.rule_language_choice.grid(row=0, column=5, padx=6)
        self.rule_language_choice.bind('<<ComboboxSelected>>', lambda _e: self.update_preview())
        ttk.Label(parent, text='Replacement language: leave blank to apply to all languages.').pack(anchor='w')
        language_row = ttk.Frame(parent)
        self.language_row = language_row
        language_row.pack(fill='x', pady=6)
        ttk.Label(language_row, text='Language').pack(side='left')
        from .language_config import load_language_config
        self.dictionary = copy.deepcopy(load_language_config(owner.movie_config_path, missing_ok=True).get('dictionary_extension', {}))
        self.dictionary_before = copy.deepcopy(self.dictionary)
        codes = set(self.dictionary) | set(replacement_languages(read_config(getattr(args, 'config_path', None)))) | {owner.target_language}
        self.dictionary_languages = {language_label(code): code for code in codes}
        self.language_choice = ttk.Combobox(language_row, textvariable=self.dictionary_language,
            values=sorted(self.dictionary_languages), state='readonly', width=25)
        self.language_choice.pack(side='left', padx=6)
        self.language_choice.bind('<<ComboboxSelected>>', self.change_dictionary_language)
        controls = ttk.Frame(parent)
        self.entry_controls = controls
        controls.pack(fill='x', pady=6)
        self.entry_buttons = {}
        for title, command in [('New entry', self.new_entry), ('Add', lambda: self.edit(False)), ('Update selected', lambda: self.edit(True)),
                               ('Delete', self.delete), ('Move up', lambda: self.move(-1)),
                               ('Move down', lambda: self.move(1))]:
            button = ttk.Button(controls, text=title, command=command)
            button.grid(row=0, column=len(self.entry_buttons), padx=(0, 6))
            self.entry_buttons[title] = button
        ttk.Label(parent, text='Preview uses all saved-in-list rules: literal replacements first, then regexes, in order. Spaces appear as ·.').pack(anchor='w')
        ttk.Entry(parent, textvariable=self.sample).pack(fill='x', pady=4)
        ttk.Label(parent, textvariable=self.preview, wraplength=1000).pack(anchor='w')
        self.sample.trace_add('write', lambda *_: self.update_preview())
        self.refresh()

    def change_dictionary_language(self, _event=None):
        self.language.set(self.dictionary_languages[self.dictionary_language.get()])
        self.refresh()

    def entries(self):
        if self.kind.get() == self.TYPES[0]:
            from .language_config import load_language_config
            if self.dictionary is None:
                document = load_language_config(self.owner.movie_config_path, missing_ok=True)
                self.dictionary = copy.deepcopy(document.get('dictionary_extension', {}))
                self.dictionary_before = copy.deepcopy(self.dictionary)
            return self.dictionary.setdefault(self.language.get(), [])
        key = 'fixed' if self.kind.get() == self.TYPES[1] else 'regex'
        return self.stores[self.scope.get()].rules.setdefault(key, [])

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        words = self.kind.get() == self.TYPES[0]
        if words:
            self.dictionary_language.set(language_label(self.language.get()))
            self.language_row.pack(fill='x', pady=6, before=self.entry_controls)
        else:
            self.language_row.pack_forget()
        entries = self.entries()
        if words:
            self.list_status.set(f'{len(entries)} dictionary words for {self.language.get()}.' if entries else
                                 f'No dictionary words for {self.language.get()} yet. Choose Literal replacements or Regex replacements to see cleanup rules.')
        else:
            self.list_status.set(f'{len(entries)} {self.kind.get().lower()}.' if entries else
                                 'No replacement rules in this list. Enter Find and Replace with, then click Add.')
        for index, entry in enumerate(entries):
            self.tree.insert('', 'end', iid=str(index), values=(entry, '', self.language.get()) if words else
                             (entry['search'], entry['replace'], entry.get('language') or 'All languages'))
        path = self.owner.movie_config_path if words else self.stores[self.scope.get()].path
        self.location.set(f"{'Movie dictionary' if words else self.scope.get()}: {path}")
        self.replace_entry.configure(state='disabled' if words else 'normal')
        self.rule_language_choice.configure(state='disabled' if words else 'readonly')
        self.search.set('')
        self.replace.set('')
        self.rule_language.set('')
        self.update_entry_buttons()
        self.update_preview()

    def select(self, _event=None):
        selected = self.tree.selection()
        if selected:
            entry = self.entries()[int(selected[0])]
            self.search.set(entry if isinstance(entry, str) else entry['search'])
            self.replace.set('' if isinstance(entry, str) else entry['replace'])
            self.rule_language.set('' if isinstance(entry, str) else entry.get('language') or '')
            self.update_preview()
        self.update_entry_buttons()

    def update_entry_buttons(self):
        existing = bool(self.tree.selection())
        new = self.entry_buttons['New entry']
        new.grid() if existing else new.grid_remove()
        for title in ('Update selected', 'Move up', 'Move down'):
            button = self.entry_buttons[title]
            button.grid() if existing else button.grid_remove()
        add = self.entry_buttons['Add']
        add.grid_remove() if existing else add.grid()
        self.entry_buttons['Delete'].configure(state='normal' if existing else 'disabled')

    def new_entry(self):
        self.tree.selection_remove(*self.tree.selection())
        self.tree.focus('')
        self.search.set('')
        self.replace.set('')
        self.rule_language.set('')
        self.update_preview()
        self.update_entry_buttons()
        self.search_entry.focus_set()

    def edit(self, update):
        from .language_config import _language
        try:
            words = self.kind.get() == self.TYPES[0]
            entry = self.search.get().strip() if words else {'search': self.search.get(), 'replace': self.replace.get()}
            if not words and self.rule_language.get():
                entry['language'] = self.rule_language.get()
            if words:
                _language(self.language.get())
                if not entry:
                    raise ValueError('Enter a nonempty dictionary word.')
            else:
                TranslationCleanup({'fixed' if self.kind.get() == self.TYPES[1] else 'regex': [entry]})
            entries = self.entries()
            selection = self.tree.selection()
            if update:
                if not selection:
                    raise ValueError('Select an entry to update.')
                entries[int(selection[0])] = entry
                index = int(selection[0])
            else:
                entries.append(entry)
                index = len(entries) - 1
            self.dirty = True
            self.refresh()
            self.tree.selection_set(str(index))
            self.tree.focus(str(index))
            self.tree.see(str(index))
            self.select()
        except ValueError as error:
            self.messagebox.showerror('Invalid entry', str(error), parent=self.owner.root)

    def delete(self):
        selected = self.tree.selection()
        if selected:
            del self.entries()[int(selected[0])]
            self.dirty = True
            self.refresh()

    def move(self, direction):
        selected = self.tree.selection()
        if selected:
            index = int(selected[0])
            entries = self.entries()
            other = index + direction
            if 0 <= other < len(entries):
                entries[index], entries[other] = entries[other], entries[index]
                self.dirty = True
                self.refresh()
                self.tree.selection_set(str(other))
                self.select()

    def update_preview(self):
        try:
            text = self.sample.get()
            language = self.rule_language.get() or self.owner.target_language
            result = TranslationCleanup(self.stores[self.scope.get()].rules).apply(text, language)
            self.preview.set(f'After ({language}): ' + result.replace(' ', '·'))
        except ValueError as error:
            self.preview.set(str(error))

    def save(self):
        from .language_config import _update
        try:
            if self.dictionary is not None and self.dictionary != self.dictionary_before:
                def change(document):
                    if document.get('dictionary_extension', {}) != self.dictionary_before:
                        raise ValueError('Dictionary changed outside this window. Reopen before saving.')
                    document['dictionary_extension'] = copy.deepcopy(self.dictionary)
                _update(self.owner.movie_config_path, change)
                self.dictionary_before = copy.deepcopy(self.dictionary)
            for store in self.stores.values():
                if store.rules != store.initial:
                    store.save(store.rules)
                    store.initial = copy.deepcopy(store.rules)
            self.dirty = False
            self.location.set('Terminology saved. Changes apply to future translation and speech preparation.')
            return True
        except (OSError, ValueError) as error:
            self.messagebox.showerror('Save failed', str(error), parent=self.owner.root)
            return False
