import json
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from contextlib import redirect_stderr, redirect_stdout

from video_audio_translator.language_config import load_language_config
from video_audio_translator.pronunciation import save_pronunciation_candidates, update_pronunciation_candidates


class PronunciationCommandStartupTests(unittest.TestCase):
    def test_main_reaches_gui_dispatch_with_default_or_explicit_verbosity(self):
        from video_audio_translator.cli import main

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            transcript, config = root / 'film.ru.json', root / 'language-config.json'
            transcript.write_text(json.dumps({
                'schema_version': '1.0', 'language': 'ru', 'source_language': 'de',
                'source': {'path': str(root / 'film.mp4')},
                'segments': [{'id': 's1', 'start': 0, 'end': 1, 'text': 'NASA 100.345'}],
            }), encoding='utf-8')
            for flags, verbose in (([], False), (['--verbose'], True)):
                with self.subTest(verbose=verbose), redirect_stdout(io.StringIO()), patch(
                        'video_audio_translator.pronunciation_review.run_pronunciation_review', return_value=0) as review:
                    self.assertEqual(main(['prevent-sync-problems', '--input=' + str(transcript),
                                           '--pronunciation-map=' + str(config), '--pause-on-error=never', *flags]), 0)
                    args = review.call_args.args[0]
                    self.assertEqual(args.verbose, verbose)
                    self.assertTrue(args.use_gui)
                    self.assertEqual({item['word'] for item in review.call_args.args[1]}, {'NASA', '100.345'})

    def test_missing_input_uses_normal_error_handling(self):
        from video_audio_translator.cli import main

        errors = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(errors):
            self.assertEqual(main(['prevent-sync-problems', '--pause-on-error=never']), 1)
        self.assertIn('requires --input', errors.getvalue())
        self.assertNotIn('AttributeError', errors.getvalue())


class IgnoredPronunciationTests(unittest.TestCase):
    def test_ignore_survives_identification_and_headless_transliteration(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            transcript = root / 'film.ru.json'
            config = root / 'film.language-config.json'
            transcript.write_text(json.dumps({
                'schema_version': '1.0', 'language': 'ru', 'source_language': 'de',
                'source': {'path': str(root / 'film.mp4')},
                'segments': [{'id': 's1', 'start': 0, 'end': 1, 'text': 'NASA Hubble'}],
            }), encoding='utf-8')
            candidates = update_pronunciation_candidates(transcript, config)
            ignored = next(item for item in candidates if item['word'] == 'NASA')
            ignored.update(ignored=True, pronunciation='наса', transliteration_status='manual')
            save_pronunciation_candidates(config, 'ru', candidates)
            updated = update_pronunciation_candidates(transcript, config, transliterate=True)
            candidate = next(item for item in updated if item['word'] == 'NASA')
            self.assertTrue(candidate['ignored'])
            self.assertEqual(candidate['pronunciation'], 'наса')
            saved = load_language_config(config)
            self.assertEqual(saved['languages']['ru']['NASA'], 'NASA')
            self.assertNotIn('NASA Hubble', saved['languages']['ru'])
            candidate['ignored'] = False
            save_pronunciation_candidates(config, 'ru', updated)
            self.assertEqual(load_language_config(config)['languages']['ru']['NASA'], 'наса')


class CandidateSentenceContextTests(unittest.TestCase):
    def test_adjacent_names_have_only_individual_entries_and_keep_every_occurrence(self):
        from video_audio_translator.language_config import empty_language_config

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            transcript, config = root / 'film.ru.json', root / 'language-config.json'
            document = {'schema_version': '1.0', 'language': 'ru', 'source_language': 'de',
                'source': {'path': str(root / 'film.mp4')}, 'segments': [
                    {'id': 't1', 'start': 1, 'end': 4, 'source_text': 'Georges Lemaitre und Georges Lemaitre.',
                     'text': 'Georges Lemaitre и Georges Lemaitre.'},
                    {'id': 't2', 'start': 5, 'end': 7, 'source_text': 'Georges Lemaitre.', 'text': 'Georges Lemaitre.'}]}
            transcript.write_text(json.dumps(document), encoding='utf-8')
            previous = empty_language_config()
            previous['languages'] = {'ru': {'Georges': 'Жорж', 'Georges Lemaitre': 'старое значение',
                                             'Manual Phrase': 'ручная фраза'}}
            previous['pronunciation_candidates'] = [{'word': 'Georges Lemaitre', 'first_start': 1,
                'pronunciation': 'старое значение', 'transliteration_status': 'fallback'}]
            config.write_text(json.dumps(previous), encoding='utf-8')
            candidates = update_pronunciation_candidates(transcript, config)
            self.assertEqual([item['word'] for item in candidates], ['Georges', 'Lemaitre'])
            for candidate in candidates:
                self.assertEqual(len(candidate['contexts']), 3)
                self.assertEqual([context['start'] for context in candidate['contexts']], [1, 1, 5])
            saved = load_language_config(config)
            self.assertNotIn('Georges Lemaitre', saved['languages']['ru'])
            self.assertEqual(saved['languages']['ru']['Georges'], 'Жорж')
            self.assertEqual(saved['languages']['ru']['Manual Phrase'], 'ручная фраза')
            again = update_pronunciation_candidates(transcript, config)
            self.assertEqual([len(item['contexts']) for item in again], [3, 3])

    def test_first_occurrence_context_is_saved_and_refreshed_without_losing_edits(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            transcript, config = root / 'film.ru.json', root / 'language-config.json'
            document = {'schema_version': '1.0', 'language': 'ru', 'source_language': 'de',
                'source': {'path': str(root / 'film.mp4')}, 'segments': [
                    {'id': 't1', 'start': 2, 'end': 4, 'source_text': 'Das Hubble Telescope zeigt Sterne.',
                     'text': 'Это Hubble Telescope.'},
                    {'id': 't2', 'start': 5, 'end': 7, 'source_text': 'Hubble sieht weiter.',
                     'text': 'Hubble видит Hubble.'}]}
            transcript.write_text(json.dumps(document), encoding='utf-8')
            candidates = update_pronunciation_candidates(transcript, config)
            self.assertNotIn('Hubble Telescope', [item['word'] for item in candidates])
            for word in ('Hubble', 'Telescope'):
                item = next(item for item in candidates if item['word'] == word)
                self.assertEqual(item['source_sentence'], document['segments'][0]['source_text'])
                self.assertEqual(item['target_sentence'], document['segments'][0]['text'])
            candidate = next(item for item in candidates if item['word'] == 'Hubble')
            self.assertEqual(len(candidate['contexts']), 3)
            self.assertEqual([context['start'] for context in candidate['contexts']], [2, 5, 5])
            self.assertEqual([context['segment_id'] for context in candidate['contexts']], ['t1', 't2', 't2'])
            for context in candidate['contexts']:
                self.assertEqual(context['target_sentence'][context['character_start']:context['character_end']], 'Hubble')
            self.assertEqual(candidate['contexts'][1]['source_sentence'], 'Hubble sieht weiter.')
            self.assertNotEqual(candidate['contexts'][1]['character_start'], candidate['contexts'][2]['character_start'])
            candidate.update(latin_pronunciation='Habl', pronunciation='Хабл', ignored=True,
                             transliteration_status='manual')
            save_pronunciation_candidates(config, 'ru', candidates)
            document['segments'][0].update(source_text='Das korrigierte Hubble Telescope.', text='Исправленный Hubble Telescope.')
            transcript.write_text(json.dumps(document), encoding='utf-8')
            updated = update_pronunciation_candidates(transcript, config)
            item = next(item for item in updated if item['word'] == 'Hubble')
            self.assertEqual(item['source_sentence'], 'Das korrigierte Hubble Telescope.')
            self.assertEqual(item['target_sentence'], 'Исправленный Hubble Telescope.')
            self.assertEqual(item['latin_pronunciation'], 'Habl')
            self.assertEqual(item['pronunciation'], 'Хабл')
            self.assertTrue(item['ignored'])
            self.assertEqual(len(item['contexts']), 3)
            self.assertEqual(item['contexts'][0]['target_sentence'], 'Исправленный Hubble Telescope.')
            saved = next(item for item in load_language_config(config)['pronunciation_candidates'] if item['word'] == 'Hubble')
            self.assertEqual(saved, item)

    def test_source_segment_links_are_used_and_missing_source_remains_unavailable(self):
        from video_audio_translator.pronunciation import sentence_context

        original = {'original_transcription': {'segments': [
            {'id': 'de1', 'text': 'Das Teleskop'}, {'id': 'de2', 'text': 'heißt Hubble.'}]}}
        segment = {'id': 't1', 'source_segment_ids': ['de1', 'de2'], 'text': 'Телескоп Hubble.'}
        self.assertEqual(sentence_context(original, segment), {
            'source_sentence': 'Das Teleskop heißt Hubble.', 'target_sentence': 'Телескоп Hubble.'})
        self.assertIsNone(sentence_context({}, segment)['source_sentence'])


class PronunciationReviewWindowTests(unittest.TestCase):
    def test_ignore_restore_and_bulk_transliteration_preserve_editor_values(self):
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow

        class Variable:
            def __init__(self):
                self.value = ''
            def get(self):
                return self.value
            def set(self, value):
                self.value = value

        class Tree:
            def __init__(self):
                self.rows, self.selected = {}, ()
            def get_children(self):
                return tuple(self.rows)
            def delete(self, child):
                self.rows.pop(child)
                self.selected = ()
            def insert(self, parent, position, *, iid, values):
                self.rows[iid] = values
            def selection(self):
                return self.selected
            def selection_set(self, iid):
                self.selected = (iid,)
            def focus(self, iid):
                pass
            def see(self, iid):
                pass

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            path = Path(directory) / 'language-config.json'
            candidates = [dict(word=word, first_start=index, pronunciation=None,
                               transliteration_status='pending', source_sentence=f'Source {word}.',
                               target_sentence=f'Target {word}.') for index, word in enumerate(('Alpha', 'Beta'))]
            candidates[0]['contexts'] = [
                {'start': 0, 'source_sentence': 'Source Alpha.', 'target_sentence': 'Target Alpha.'},
                {'start': 5, 'source_sentence': 'Another source Alpha.', 'target_sentence': 'Another target Alpha.'}]
            window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
            window.candidates = candidates
            window.movie_config_path, window.target_language = path, 'ru'
            window.mapping, window.pair = {'Alpha': 'Альфа', 'Beta': 'Бета'}, 'de-ru'
            window.tree, window.ignore_button = Tree(), Mock()
            window.source_sentence_text, window.target_sentence_text = Mock(), Mock()
            window.context_choice, window.context_value, window.context_time = Mock(), Variable(), Variable()
            window.word_label, window.latin_value, window.cyrillic_value, window.status = [Variable() for _ in range(4)]
            window.editor_index, window.saved = None, True
            window.refresh(0)
            window.source_sentence_text.insert.assert_called_with('1.0', 'Source Alpha.')
            window.target_sentence_text.insert.assert_called_with('1.0', 'Target Alpha.')
            window.context_choice.configure.assert_called_with(values=('1', '2'), state='readonly')
            self.assertEqual(window.context_value.get(), '1')
            self.assertEqual(window.context_time.get(), 'At 0.000s')
            window.latin_value.set('Alfa')
            window.context_value.set('2')
            window.select_context()
            window.source_sentence_text.insert.assert_called_with('1.0', 'Another source Alpha.')
            window.target_sentence_text.insert.assert_called_with('1.0', 'Another target Alpha.')
            self.assertEqual(window.context_time.get(), 'At 5.000s')
            self.assertEqual(window.latin_value.get(), 'Alfa')
            window.toggle_ignore()
            window.transliterate_all()
            self.assertTrue(candidates[0]['ignored'])
            self.assertIsNone(candidates[0]['pronunciation'])
            self.assertEqual(candidates[1]['pronunciation'], 'Бета')
            self.assertEqual(candidates[1]['transliteration_status'], 'fallback')
            window.toggle_ignore()
            self.assertFalse(candidates[0]['ignored'])
            self.assertEqual(window.latin_value.get(), 'Alfa')
            window.tree.selection_set('1')
            window.select_candidate()
            self.assertTrue(window.saved)
            stored = load_language_config(path)
            self.assertEqual(stored['pronunciation_candidates'][0]['latin_pronunciation'], 'Alfa')
            self.assertEqual(stored['languages']['ru']['Beta'], 'Бета')
            self.assertEqual(window.cyrillic_value.get(), 'Бета')
            window.source_sentence_text.insert.assert_called_with('1.0', 'Source Beta.')
            window.target_sentence_text.insert.assert_called_with('1.0', 'Target Beta.')
            window.target_sentence_text.configure.assert_called_with(state='normal')
            window.context_choice.configure.assert_called_with(values=('1',), state='disabled')
            self.assertEqual(window.context_value.get(), '1')
            self.assertEqual(window.context_time.get(), '')
            self.assertTrue(window.save())
            saved = load_language_config(path)
            self.assertEqual(saved['languages']['ru']['Beta'], 'Бета')
            self.assertEqual(saved['pronunciation_candidates'][1]['transliteration_status'], 'fallback')


class ReviewSaveNavigationTests(unittest.TestCase):
    def test_explicit_save_then_save_close_survive_reopening(self):
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            folder = Path(directory)
            transcript, config = folder / 'film.ru.json', folder / 'language.json'
            transcript.write_text(json.dumps({'schema_version': '1.0', 'language': 'ru',
                'source': {'path': str(folder / 'film.mp4')}, 'segments': [
                    {'id': 's1', 'start': 0, 'end': 2, 'text': 'Alpha Beta'}]}))
            candidates = update_pronunciation_candidates(transcript, config)
            for candidate in candidates:
                candidate.update(pronunciation='произношение', transliteration_status='manual')
            window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
            window.candidates, window.editor_index = candidates, 0
            window.commit_editor_without_refresh, window.refresh, window.destroy = Mock(), Mock(), Mock()
            window.tree = Mock()
            window.tree.get_children.return_value = ('0', '1')
            def select():
                window.editor_index = int(window.tree.selection_set.call_args.args[0])
            window.select_candidate = select
            def persist():
                save_pronunciation_candidates(config, 'ru', candidates)
                return True
            window.persist_changes = persist
            self.assertTrue(window.save())
            self.assertTrue(candidates[0]['accepted'])
            self.assertFalse(candidates[1].get('accepted', False))
            window.save_and_close()
            window.destroy.assert_called_once()
            for _ in range(2):
                reopened = update_pronunciation_candidates(transcript, config)
                self.assertTrue(all(item.get('accepted') for item in reopened))
                self.assertTrue(all(window.candidate_status(item) == 'accepted' for item in reopened))

    def test_local_sentence_corrections_preserve_acceptance_on_reopen(self):
        import copy
        from video_audio_translator.pronunciation import merge_candidate_review
        from video_audio_translator.sentence_edits import apply_local_edit
        fresh = {'word': 'Alpha', 'first_start': 0, 'contexts': [
            {'segment_id': 's1', 'start': 0, 'end': 2, 'target_sentence': 'Alpha here',
             'source_sentence': 'Alpha dort', 'character_start': 0, 'character_end': 5}]}
        previous = copy.deepcopy(fresh)
        apply_local_edit([previous], 'target_sentence', 'Alpha here', 'Alpha corrected')
        previous['accepted'] = True
        self.assertTrue(merge_candidate_review(fresh, previous)['accepted'])
        propagated = copy.deepcopy(fresh)
        propagated['contexts'][0]['target_sentence'] = 'Alpha corrected'
        self.assertTrue(merge_candidate_review(propagated, previous)['accepted'])
        changed = copy.deepcopy(propagated)
        changed['contexts'].append({**changed['contexts'][0], 'segment_id': 's2', 'start': 3})
        self.assertFalse(merge_candidate_review(changed, previous)['accepted'])

    def test_close_prompt_defaults_to_save_and_supports_save_discard_and_cancel(self):
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow

        for choice in (True, False, None):
            with self.subTest(choice=choice):
                window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
                window.commit_editor_without_refresh = Mock()
                window.saved, window.root, window.messagebox = False, Mock(), Mock()
                window.messagebox.askyesnocancel.return_value = choice
                window.save_and_close, window.destroy = Mock(), Mock()
                window.close_window()
                self.assertEqual(window.messagebox.askyesnocancel.call_args.kwargs['default'], 'yes')
                self.assertEqual(window.save_and_close.call_count, int(choice is True))
                self.assertEqual(window.destroy.call_count, int(choice is False))

    def test_failed_save_keeps_current_row_and_window_open(self):
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow

        window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
        window.tree, window.editor_index = Mock(), 0
        window.candidates = [{'word': 'Alpha'}, {'word': 'Beta'}]
        window.tree.selection.return_value = ('1',)
        window.autosave_before_navigation = Mock(return_value=False)
        window.select_candidate()
        window.tree.selection_set.assert_called_once_with('0')
        self.assertEqual(window.editor_index, 0)
        window.commit_editor_without_refresh = Mock()
        window.persist_changes, window.destroy = Mock(return_value=False), Mock()
        window.save_and_close()
        window.destroy.assert_not_called()

    def test_failed_autosave_blocks_tab_switch(self):
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow

        window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
        window.notebook, window.tree = Mock(), Mock()
        window.trees = {'word': window.tree, 'number': Mock()}
        window.tab_kinds = {'words-page': 'word', 'numbers-page': 'number'}
        window.notebook.select.return_value = 'numbers-page'
        window.autosave_before_navigation = Mock(return_value=False)
        window.switch_tab()
        window.notebook.select.assert_called_with('words-page')
        self.assertIs(window.tree, window.trees['word'])

    def test_invalid_numeric_edit_is_retained_and_not_published(self):
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
            window.movie_config_path = Path(directory) / 'language-config.json'
            window.target_language, window.saved = 'ru', False
            window.candidates = [{'word': '100.345', 'kind': 'number', 'first_start': 0,
                                  'latin_pronunciation': '100,345', 'pronunciation': None,
                                  'transliteration_status': 'manual'}]
            window.status, window.messagebox, window.root = Mock(), Mock(), Mock()
            self.assertFalse(window.persist_changes(show_errors=False))
            window.messagebox.showerror.assert_not_called()
            self.assertFalse(window.persist_changes())
            self.assertFalse(window.saved)
            self.assertFalse(window.movie_config_path.exists())
            self.assertEqual(window.candidates[0]['latin_pronunciation'], '100,345')
            window.messagebox.showerror.assert_called_once()

    def test_idle_autosave_publishes_editor_values_without_navigating(self):
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
            window.movie_config_path, window.target_language = Path(directory) / 'language-config.json', 'ru'
            window.candidates = [{'word': 'Hubble', 'first_start': 0, 'pronunciation': None,
                                  'transliteration_status': 'pending'}]
            window.editor_index, window.loading_editor, window.closed = 0, False, False
            window.saved, window.autosave_after = True, None
            window.root, window.tree = Mock(), Mock()
            window.root.after.return_value = 'autosave-timer'
            window.tree.get_children.return_value = ('0',)
            window.word_label, window.latin_value, window.cyrillic_value = Mock(), Mock(), Mock()
            window.word_label.get.return_value = 'Hubble'
            window.latin_value.get.return_value = 'Habl'
            window.cyrillic_value.get.return_value = 'Хабл'
            window.status, window.save_status, window.messagebox = Mock(), Mock(), Mock()
            window.mark_dirty()
            window.root.after.assert_called_once_with(750, window.autosave_current)
            self.assertFalse(window.saved)
            window.autosave_current()
            self.assertTrue(window.saved)
            self.assertEqual(load_language_config(window.movie_config_path)['languages']['ru']['Hubble'], 'Хабл')
            window.tree.selection_set.assert_not_called()
            window.save_status.set.assert_called_with('All changes saved')

    def test_home_and_end_use_visible_order_and_save_before_navigation(self):
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow

        window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
        window.tree = Mock()
        window.tree.get_children.return_value = ('7', '2', '5')
        window.autosave_before_navigation, window.select_candidate = Mock(return_value=True), Mock()
        self.assertEqual(window.navigate_boundary('first'), 'break')
        window.tree.selection_set.assert_called_with('7')
        window.navigate_boundary('last')
        window.tree.selection_set.assert_called_with('5')
        window.tree.see.assert_called_with('5')
        window.autosave_before_navigation.return_value = False
        window.tree.selection_set.reset_mock()
        window.navigate_boundary('first')
        window.tree.selection_set.assert_not_called()

    def test_save_selects_next_visible_entry_before_persisting_and_restores_on_failure(self):
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow

        window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
        window.editor_index, window.tree = 7, Mock()
        window.tree.get_children.return_value = ('7', '2', '5')
        events = []
        window.commit_editor_without_refresh, window.refresh = Mock(), Mock()
        def select():
            window.editor_index = int(window.tree.selection_set.call_args.args[0])
            events.append(('select', window.editor_index))
        def persist():
            events.append(('save', window.editor_index))
            return True
        window.select_candidate, window.persist_changes = select, persist
        self.assertTrue(window.save())
        self.assertEqual(events, [('select', 2), ('save', 2)])
        window.refresh.assert_called_once_with(2)
        window.editor_index = 7
        window.persist_changes = Mock(return_value=False)
        self.assertFalse(window.save())
        self.assertEqual(window.editor_index, 7)
        window.tree.selection_set.assert_called_with('7')


class ReviewColumnSortingTests(unittest.TestCase):
    def setUp(self):
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow
        from video_audio_translator.number_harmonization import settings_from_config

        def tree(identifiers):
            rows, widget = list(identifiers), Mock()
            widget.get_children.side_effect = lambda: tuple(rows)
            def move(identifier, parent, position):
                rows.remove(identifier)
                rows.insert(position, identifier)
            widget.move.side_effect = move
            widget.delete.side_effect = rows.remove
            widget.insert.side_effect = lambda parent, position, *, iid, values: rows.append(iid)
            return widget

        self.window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
        self.window.candidates = [
            dict(word=word, first_start=start, pronunciation=None, transliteration_status='pending')
            for word, start in (('Beta', 10), ('alpha', 2), ('Zeta', 1))]
        self.window.candidates.extend([
            dict(word=word, first_start=index, kind='number', latin_pronunciation=value,
                 pronunciation=value.replace('.', ','), transliteration_status='pending')
            for index, (word, value) in enumerate((('10', '10'), ('2', '2'), ('1000,34', '1000.34')), 3)])
        self.window.trees = {'word': tree(('0', '1', '2')), 'number': tree(('3', '4', '5'))}
        self.window.tree = self.window.trees['word']
        self.window.sort_orders = {}
        self.window.heading_labels = {kind: {'time': 'First time', 'word': 'Original text',
            'latin': 'Input', 'cyrillic': 'Output', 'status': 'Status'} for kind in ('word', 'number')}
        self.window.number_settings, self.window.target_language = settings_from_config(), 'ru'
        self.window.unchecked_only, self.window.changed_only = Mock(), Mock()
        self.window.unchecked_only.get.return_value = self.window.changed_only.get.return_value = False
        self.window.commit_editor_without_refresh = Mock()
        self.window.editor_index, self.window.saved = 1, False

    def test_header_toggle_sorts_text_case_insensitively_without_reindexing_edits(self):
        window = self.window
        window.candidates[1]['latin_pronunciation'] = 'Edited pronunciation'
        window.sort_column('word', 'word')
        self.assertEqual(window.tree.get_children(), ('1', '0', '2'))
        window.sort_column('word', 'word')
        self.assertEqual(window.tree.get_children(), ('2', '0', '1'))
        self.assertEqual(window.editor_index, 1)
        self.assertEqual(window.candidates[1]['word'], 'alpha')
        self.assertEqual(window.candidates[1]['latin_pronunciation'], 'Edited pronunciation')
        self.assertFalse(window.saved)
        self.assertIn(unittest.mock.call('word', text='Original text ▼'), window.tree.heading.call_args_list)

    def test_times_and_numeric_values_sort_numerically_and_survive_repopulation(self):
        window = self.window
        window.sort_column('word', 'time')
        self.assertEqual(window.tree.get_children(), ('2', '1', '0'))
        window.sort_column('number', 'latin')
        self.assertEqual(window.trees['number'].get_children(), ('4', '3', '5'))
        window.sort_column('number', 'latin')
        self.assertEqual(window.trees['number'].get_children(), ('5', '3', '4'))
        window.populate()
        self.assertEqual(window.tree.get_children(), ('2', '1', '0'))
        self.assertEqual(window.trees['number'].get_children(), ('5', '3', '4'))

    def test_accept_next_follows_the_visible_sort_order(self):
        window = self.window
        window.sort_column('word', 'word')
        window.selected_index, window.commit_editor = Mock(return_value=1), Mock()
        window.refresh, window.status = Mock(return_value=True), Mock()
        window.accept_next()
        window.refresh.assert_called_once_with(0)

    def test_transliteration_updates_in_place_without_status_resorting(self):
        window = self.window
        window.sort_column('word', 'status')
        previous = window.tree.get_children()
        window.tree.move.reset_mock()
        window.selected_index = Mock(return_value=1)
        window.mapping, window.pair = {'alpha': 'альфа'}, 'en-ru'
        window.latin_value, window.cyrillic_value, window.ignore_button, window.status = Mock(), Mock(), Mock(), Mock()
        window.schedule_autosave = Mock()
        window.transliterate_one()
        self.assertEqual(window.candidates[1]['pronunciation'], 'альфа')
        self.assertEqual(window.tree.get_children(), previous)
        window.tree.move.assert_not_called()
        self.assertEqual(window.editor_index, 1)

    def test_single_transliteration_overwrites_existing_cyrillic_using_current_latin_pronunciation(self):
        window = self.window
        window.selected_index = Mock(return_value=1)
        window.mapping, window.pair = {'beta': 'бета'}, 'en-ru'
        window.candidates[1].update(pronunciation='старое значение', latin_pronunciation='beta', accepted=True)
        window.latin_value, window.cyrillic_value, window.ignore_button, window.status = Mock(), Mock(), Mock(), Mock()
        window.schedule_autosave = Mock()
        window.transliterate_one()
        self.assertEqual(window.candidates[1]['pronunciation'], 'бета')
        self.assertFalse(window.candidates[1]['accepted'])
        window.cyrillic_value.set.assert_called_with('бета')
        window.schedule_autosave.assert_called_once()
        # Bulk and preview preparation retain filled entries unless explicitly overwritten.
        self.assertFalse(window.transliterate_candidate(window.candidates[1]))
        self.assertEqual(window.candidates[1]['pronunciation'], 'бета')
