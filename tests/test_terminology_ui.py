import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from video_audio_translator.terminology_ui import CleanupStore, replacement_languages


class CleanupStoreTests(unittest.TestCase):
    def test_language_choices_come_from_translation_models(self):
        config = {'backends': {'translate': {'test': {'model': {
            'language_support': [{'source_languages': ['de', 'en'], 'target_languages': ['uk', 'en']}],
            'language_pairs': {'en-rm': {}}}}}}}
        self.assertEqual(replacement_languages(config), ['de', 'en', 'rm', 'uk'])

    def test_ordered_rules_preserve_unrelated_config_and_reject_external_changes(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            path = Path(directory) / 'project.json'
            path.write_text(json.dumps({'defaults': {'translate': {'backend': 'codex'}}}))
            store = CleanupStore(path, {'fixed': [], 'regex': []})
            rules = {'fixed': [], 'regex': [{'search': ' *— *', 'replace': ' — '}]}
            store.save(rules)
            saved = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(saved['translation-cleanup'], rules)
            self.assertEqual(saved['defaults']['translate']['backend'], 'codex')
            path.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'outside'):
                store.save(rules)
            self.assertEqual(path.read_text(), '{}')

    def test_invalid_regex_does_not_publish(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            path = Path(directory) / 'project.json'
            store = CleanupStore(path, {})
            with self.assertRaises(ValueError):
                store.save({'regex': [{'search': '[', 'replace': ''}]})
            self.assertFalse(path.exists())


class TerminologyWindowTests(unittest.TestCase):
    def test_english_can_open_terminology_without_cyrillic_identification(self):
        from unittest.mock import patch
        from video_audio_translator.cli import main
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            transcript = Path(directory) / 'film.en.json'
            transcript.write_text(json.dumps({'schema_version': '1.0', 'language': 'en',
                'source_language': 'de', 'source': {'path': str(Path(directory) / 'film.mp4')},
                'segments': [{'id': 's1', 'start': 0, 'end': 1, 'text': 'Hello'}]}))
            with patch('video_audio_translator.pronunciation_review.run_pronunciation_review', return_value=0) as review:
                self.assertEqual(main(['dictionary', '--input', str(transcript),
                                       '--pause-on-error', 'never']), 0)
                self.assertEqual(review.call_args.args[1], [])
                self.assertEqual(review.call_args.args[4], 'en')

    def test_tabs_preview_dictionary_and_project_save(self):
        import tkinter as tk
        from video_audio_translator.backend_registry import read_config
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow
        from video_audio_translator.language_config import load_language_config
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.withdraw()
        window = None
        try:
            with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
                folder = Path(directory)
                global_path, project_path = folder / 'global.json', folder / 'project.json'
                global_path.write_text(json.dumps(read_config()), encoding='utf-8')
                project_path.write_text('{"unrelated": true}')
                transcript = folder / 'film.ru.json'
                transcript.write_text(json.dumps({'schema_version': '1.0', 'language': 'ru',
                    'source_language': 'de', 'source': {'path': str(folder / 'film.mp4')},
                    'segments': [{'id': 's1', 'start': 0, 'end': 1, 'text': 'NASA'}]}))
                args = SimpleNamespace(input=transcript, config_path=global_path,
                                       project_config_path=project_path, auto_install=False)
                window = PronunciationReviewWindow(root, args, [], folder / 'language.json',
                                                   'de', 'ru', {}, 'de-ru')
                root.update()
                self.assertEqual([window.notebook.tab(tab, 'text') for tab in window.notebook.tabs()],
                                 ['Transl: words / cleanup', 'Synth: names / Latin words', 'Synth: numbers'])
                panel = window.terminology
                self.assertIn('No dictionary words', panel.list_status.get())
                panel.kind.set('Regex replacements')
                panel.refresh()
                # Map the window and check hit testing, not just stored row data:
                # a sibling container previously covered the entire tree on Windows.
                root.geometry('+0+0')
                root.deiconify()
                root.lift()
                root.update()
                mapped = tk.BooleanVar(value=False)
                root.after(150, lambda: mapped.set(True))
                root.wait_variable(mapped)
                tree = panel.tree
                self.assertEqual(tree.master.winfo_class(), 'TFrame')
                self.assertEqual(tree.winfo_parent(), str(tree.master))
                x, y, width, height = tree.bbox('0', 'find')
                self.assertGreater(width, 0)
                hit = root.winfo_containing(tree.winfo_rootx() + x + width // 2,
                                            tree.winfo_rooty() + y + height // 2)
                if hit is None:
                    # Native screen hit testing is unavailable on hidden desktops.
                    self.assertTrue(tree.winfo_ismapped())
                else:
                    self.assertIs(hit, tree)
                original_rules = json.loads(json.dumps(panel.entries()))
                tree.selection_set('0')
                root.update()
                self.assertEqual(panel.search.get(), original_rules[0]['search'])
                self.assertEqual(panel.entry_buttons['Add'].winfo_manager(), '')
                self.assertEqual(panel.entry_buttons['New entry'].winfo_manager(), 'grid')
                for title in ('Update selected', 'Move up', 'Move down'):
                    self.assertEqual(panel.entry_buttons[title].winfo_manager(), 'grid')
                panel.new_entry()
                root.update()
                self.assertEqual(tree.selection(), ())
                self.assertEqual(panel.search.get(), '')
                self.assertEqual(panel.replace.get(), '')
                self.assertEqual(panel.entries(), original_rules)
                self.assertEqual(panel.entry_buttons['Add'].winfo_manager(), 'grid')
                self.assertEqual(panel.entry_buttons['New entry'].winfo_manager(), '')
                for title in ('Update selected', 'Move up', 'Move down'):
                    self.assertEqual(panel.entry_buttons[title].winfo_manager(), '')
                panel.search.set(' *— *')
                panel.replace.set(' — ')
                panel.edit(False)
                self.assertEqual(panel.entries()[:-1], original_rules)
                self.assertEqual(panel.tree.selection(), (str(len(original_rules)),))
                self.assertEqual(panel.entry_buttons['Add'].winfo_manager(), '')
                self.assertEqual(panel.entry_buttons['Update selected'].winfo_manager(), 'grid')
                self.assertIn('word·—·word', panel.preview.get())
                self.assertTrue(panel.save())
                project = json.loads(project_path.read_text(encoding='utf-8'))
                self.assertTrue(project['unrelated'])
                self.assertEqual(project['translation-cleanup']['regex'][-1], {'search': ' *— *', 'replace': ' — '})
                self.assertIn('en', panel.rule_language_choice['values'])
                self.assertIn('', panel.rule_language_choice['values'])
                panel.rule_language.set('en')
                panel.edit(True)
                self.assertEqual(panel.tree.item(panel.tree.selection()[0], 'values')[-1], 'en')
                self.assertTrue(panel.save())
                project = json.loads(project_path.read_text(encoding='utf-8'))
                self.assertEqual(project['translation-cleanup']['regex'][-1]['language'], 'en')
                panel.new_entry()
                self.assertEqual(panel.rule_language.get(), '')
                panel.kind.set('Dictionary words')
                panel.refresh()
                self.assertEqual(str(panel.language_choice['state']), 'readonly')
                self.assertIn('Ukrainian (uk)', panel.language_choice['values'])
                panel.dictionary_language.set('Ukrainian (uk)')
                panel.language_choice.event_generate('<<ComboboxSelected>>')
                self.assertEqual(panel.language.get(), 'uk')
                self.assertIn('for uk', panel.list_status.get())
                panel.dictionary_language.set('Russian (ru)')
                panel.language_choice.event_generate('<<ComboboxSelected>>')
                self.assertEqual(panel.language.get(), 'ru')
                panel.search.set('NASA')
                panel.edit(False)
                self.assertTrue(panel.save())
                self.assertIn('NASA', load_language_config(folder / 'language.json')['dictionary_extension']['ru'])
                window.notebook.select(1)
                root.update()
                self.assertEqual(window.synth_details.winfo_manager(), 'pack')
                window.notebook.select(0)
                root.update()
                self.assertEqual(window.synth_details.winfo_manager(), '')
                window.destroy()
                window = None
        finally:
            if window:
                window.destroy()
            try:
                root.destroy()
            except tk.TclError:
                pass
