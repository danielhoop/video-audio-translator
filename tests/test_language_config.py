"""Shared movie vocabulary, multilingual entries and editor save behavior."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from video_audio_translator.language_config import (
    add_dictionary_word, default_language_config_path, document_extensions,
    empty_language_config, language_config_path, load_language_config,
    remember_translation, remembered_translation,
)
from video_audio_translator.pronunciation import load_pronunciation_map
from video_audio_translator.visual_merge_text import LocalMergeDictionary


class LanguageConfigTests(unittest.TestCase):
    def proposal(self, target='world'):
        return {"source_language": "de", "target_language": "en", "source_text": "Welt", "target_text": target,
                "wrong_translations": ['planet'], "assessment_ids": ['a1']}

    def test_automatic_terms_are_used_but_manual_memory_wins(self):
        from video_audio_translator.language_config import save_translation_suggestions
        save_translation_suggestions(self.path, [self.proposal()], 'run1')
        self.assertEqual(remembered_translation(self.document, 'Welt', 'de', 'en'), 'world')
        remember_translation(self.path, 'de', 'en', 'Welt', 'Earth')
        self.assertEqual(remembered_translation(self.document, 'Welt', 'de', 'en'), 'Earth')

    def test_automatic_visual_label_bypasses_inference(self):
        from video_audio_translator.language_config import save_translation_suggestions
        from video_audio_translator.visual_retranslation import translate_again
        save_translation_suggestions(self.path, [self.proposal()], 'run1')
        self.document['target_language'] = 'en'
        with patch('video_audio_translator.visual_retranslation.translation_recipe', side_effect=AssertionError('inference')):
            text, metadata = translate_again(self.document, 'Welt', 'de')
        self.assertEqual(text, 'world')
        self.assertTrue(metadata['remembered'])

    def test_duplicate_terms_keep_rejection_and_conflicts_remain_inactive(self):
        from video_audio_translator.language_config import save_translation_suggestions
        save_translation_suggestions(self.path, [self.proposal(), self.proposal()], 'run1')
        config = load_language_config(self.path)
        self.assertEqual(len(config['translation_suggestions']), 1)
        config['translation_suggestions'][0]['status'] = 'rejected'
        self.path.write_text(json.dumps(config), encoding='utf-8')
        save_translation_suggestions(self.path, [self.proposal()], 'run2')
        self.assertIsNone(remembered_translation(self.document, 'Welt', 'de', 'en'))
        config = load_language_config(self.path)
        self.assertEqual(config['translation_suggestions'][0]['status'], 'rejected')
        config['translation_suggestions'][0]['status'] = 'automatic'
        self.path.write_text(json.dumps(config), encoding='utf-8')
        save_translation_suggestions(self.path, [self.proposal('Earth')], 'run3')
        self.assertIsNone(remembered_translation(self.document, 'Welt', 'de', 'en'))

    def test_terms_in_longer_visual_text_are_conditional_and_nonrecursive(self):
        from video_audio_translator.language_config import save_translation_suggestions, apply_translation_suggestions
        save_translation_suggestions(self.path, [self.proposal()], 'run1')
        text, evidence = apply_translation_suggestions(self.document, 'Die Welt ist schön', 'The planet is beautiful', 'de', 'en')
        self.assertEqual(text, 'The world is beautiful')
        self.assertEqual(evidence[0]['suggestions'][0]['status'], 'automatic')
        self.assertEqual(apply_translation_suggestions(self.document, 'Mars', 'The planet is beautiful', 'de', 'en')[0], 'The planet is beautiful')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.media = Path(self.temp.name).resolve() / 'Movie.mp4'
        self.document = {'source': {'path': str(self.media)}, 'processing': {}}
        self.path = default_language_config_path(self.media)

    def test_shared_default_and_lazy_creation_with_inactive_examples(self):
        self.assertEqual(language_config_path(self.document), self.media.parent / 'Movie_generated' / 'Movie.language-config.json')
        self.assertEqual(document_extensions(self.document), {})
        self.assertFalse(self.path.exists())
        add_dictionary_word(self.path, 'de', '  Eigenwort\n')
        data = load_language_config(self.path)
        self.assertEqual(data['dictionary_extension'], {'de': ['Eigenwort']})
        self.assertIn('_examples', data)
        self.assertNotIn('plasmafilament', document_extensions(self.document)['de'])

    def test_extend_existing_object_from_either_known_language_and_reverse_lookup(self):
        remember_translation(self.path, 'de', 'en', 'Plasmafilament', 'plasma filament')
        remember_translation(self.path, 'de', 'fr', '\n Plasmafilament ', ' filament de plasma\n')
        remember_translation(self.path, 'en', 'es', 'plasma filament', 'filamento de plasma')
        entries = load_language_config(self.path)['translation_extension']
        self.assertEqual(entries, [{'de': 'Plasmafilament', 'en': 'plasma filament',
                                   'fr': 'filament de plasma', 'es': 'filamento de plasma'}])
        self.assertEqual(remembered_translation(self.document, 'filament de plasma', 'fr', 'de'), 'Plasmafilament')

    def test_target_side_matches_existing_entry(self):
        remember_translation(self.path, 'de', 'en', 'Plasmafilament', 'plasma filament')
        remember_translation(self.path, 'fr', 'en', 'filament de plasma', 'plasma filament')
        self.assertEqual(len(load_language_config(self.path)['translation_extension']), 1)

    def test_ambiguity_does_not_change_existing_file(self):
        remember_translation(self.path, 'de', 'en', 'Wort', 'word')
        remember_translation(self.path, 'de', 'en', 'Anders', 'other')
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'Multiple remembered'):
            remember_translation(self.path, 'de', 'en', 'Wort', 'other')
        self.assertEqual(self.path.read_bytes(), before)

    def test_both_extensions_accepted_without_loading_native_dictionary_and_reload(self):
        add_dictionary_word(self.path, 'de', 'Plasmafilament')
        remember_translation(self.path, 'de', 'en', 'Plasmafilamenstruktur', 'plasma filament structure')
        checker = LocalMergeDictionary(language_config=self.path)
        with patch('video_audio_translator.visual_merge_text.LocalMergeDictionary.__init__', return_value=None):
            self.assertTrue(checker('de', 'Plasmafilament'))
            self.assertTrue(checker('de', 'Plasmafilamenstruktur'))
            add_dictionary_word(self.path, 'de', 'Neuwort')
            self.assertTrue(checker('de', 'Neuwort'))
        self.assertIsNone(checker.review)

    def test_pronunciation_compatibility_and_strict_json(self):
        data = empty_language_config()
        data['languages'] = {'de': {'Wort': 'Laut'}}
        self.path.parent.mkdir()
        self.path.write_text(json.dumps(data), encoding='utf-8')
        self.assertEqual(load_pronunciation_map(self.path, 'de'), {'Wort': 'Laut'})
        for raw in ('{"schema_version":"1.0","schema_version":"1.0"}',
                    '{"schema_version":"1.0","dictionary_extension":{"de":[2]}}'):
            self.path.write_text(raw, encoding='utf-8')
            with self.assertRaises(ValueError):
                load_language_config(self.path)

    def test_remembered_translation_bypasses_inference(self):
        from video_audio_translator.visual_retranslation import translate_again
        remember_translation(self.path, 'de', 'en', 'Plasmafilament', 'plasma filament')
        self.document['target_language'] = 'en'
        with patch('video_audio_translator.visual_retranslation.translation_recipe', side_effect=AssertionError('inference')):
            text, metadata = translate_again(self.document, 'Plasmafilament', 'de')
        self.assertEqual(text, 'plasma filament')
        self.assertTrue(metadata['remembered'])


class EditorTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name).resolve() / 'movie.language-config.json'
        document = {'stage': 'translated', 'source_language': 'de', 'target_language': 'fr',
                    'processing': {'language_config': str(self.path)}}
        self.owner = SimpleNamespace(root=self.root, session=SimpleNamespace(document=document, _commit=Mock()),
                                     ensure_save_worker=Mock(), language_var=tk.StringVar(value='de'),
                                     editor=tk.Text(self.root), translation_editor=tk.Text(self.root), status=tk.StringVar())

    def texts(self, source, target):
        self.owner.editor.insert('1.0', source)
        self.owner.translation_editor.insert('1.0', target)

    def test_single_words_save_immediately_without_changing_drafts(self):
        from video_audio_translator.visual_language_config_ui import remember_editors
        self.texts(' Wort\n', ' Mot\n')
        remember_editors(self.owner)
        self.assertFalse(hasattr(self.owner, 'remember_translation_dialog'))
        self.assertEqual(load_language_config(self.path)['translation_extension'], [{'de': 'Wort', 'fr': 'Mot'}])
        self.assertEqual(self.owner.editor.get('1.0', 'end-1c'), ' Wort\n')

    def test_phrase_dialog_discard_and_edited_save(self):
        from video_audio_translator.visual_language_config_ui import remember_editors
        self.texts('Ein Wort', 'Un mot')
        remember_editors(self.owner)
        self.owner.remember_translation_dialog.destroy()
        self.assertFalse(self.path.exists())
        remember_editors(self.owner)
        window = self.owner.remember_translation_dialog
        window.source_editor.delete('1.0', 'end')
        window.source_editor.insert('1.0', '\nWort ')
        window.target_editor.delete('1.0', 'end')
        window.target_editor.insert('1.0', ' mot\n')
        buttons = [child for child in window.winfo_children() if child.winfo_class() == 'TFrame'][0]
        [button for button in buttons.winfo_children() if button.cget('text') == 'Save'][0].invoke()
        self.assertEqual(load_language_config(self.path)['translation_extension'], [{'de': 'Wort', 'fr': 'mot'}])
        self.assertEqual(self.owner.editor.get('1.0', 'end-1c'), 'Ein Wort')

    def test_context_menu_selection_and_no_selection(self):
        from video_audio_translator.visual_language_config_ui import editor_menu
        self.texts('Wort', 'mot')
        event = SimpleNamespace(x_root=0, y_root=0)
        with patch('tkinter.Menu.tk_popup'):
            editor_menu(self.owner, self.owner.editor, 'text', event)
            menu = self.owner._language_editor_menu
            self.assertEqual(menu.entrycget(menu.index('end'), 'label'), 'Remember translation')
            self.owner.editor.tag_add('sel', '1.0', 'end-1c')
            editor_menu(self.owner, self.owner.editor, 'text', event)
            menu = self.owner._language_editor_menu
            self.assertEqual(menu.entrycget(menu.index('end'), 'label'), 'Add to dictionary')
            menu.invoke(menu.index('end'))
        self.assertEqual(load_language_config(self.path)['dictionary_extension'], {'de': ['Wort']})
