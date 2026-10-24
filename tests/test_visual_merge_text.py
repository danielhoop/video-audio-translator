"""Hyphen normalization, dictionary-gated joins and per-JSON merge settings."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_visual_transfer import fixture
from video_audio_translator.visual_merge import merge_regions, split_region
from video_audio_translator.visual_merge_text import HYPHEN_CHARACTERS, LocalMergeDictionary, join_blocks
from video_audio_translator.visual_review import ReviewSession, ReviewWindow
from video_audio_translator.visual_review_settings import merge_text_settings


class MergeTextTests(unittest.TestCase):
    def join(self, left, right, *, remove=True, check=True, checker=None):
        return join_blocks([{'id': 'left', 'text': left}, {'id': 'right', 'text': right}], 'text',
                           source_language='en', target_language=None,
                           settings={'remove_hyphen': remove, 'dictionary_check_after_removal': check},
                           word_checker=checker)

    def test_all_approved_characters_and_exact_dictionary_candidate(self):
        for character in HYPHEN_CHARACTERS:
            with self.subTest(character=character):
                checker = Mock(return_value=True)
                text, audit = self.join(f'An\nexam{character}  ', '  ple\nfollows', checker=checker)
                self.assertEqual(text, 'An example follows')
                checker.assert_called_once_with('en', 'example')
                self.assertTrue(audit[0]['hyphen_removed'])

    def test_rejected_unavailable_and_failed_dictionary_keep_normal_hyphen_without_space(self):
        for decision in (False, None):
            text, audit = self.join('toll–', 'like', checker=Mock(return_value=decision))
            self.assertEqual(text, 'toll-like')
            self.assertFalse(audit[0]['hyphen_removed'])
        checker = Mock(side_effect=RuntimeError('dictionary unavailable'))
        self.assertEqual(self.join('exam~', 'ple', checker=checker)[0], 'exam-ple')

    def test_settings_disable_removal_or_dictionary_independently(self):
        checker = Mock(side_effect=AssertionError('must not load dictionary'))
        self.assertEqual(self.join('exam～', 'ple', remove=False, checker=checker)[0], 'exam-ple')
        self.assertEqual(self.join('exam—', 'ple', check=False, checker=checker)[0], 'example')
        checker.assert_not_called()

    def test_standalone_punctuation_ordinary_spacing_and_final_block_normalization(self):
        checker = Mock(return_value=True)
        for left in ('word –', 'word ~', 'word -', 'word,'):
            self.assertEqual(self.join(left, 'next', checker=checker)[0], left + ' next')
        self.assertEqual(self.join('first  line\n', ' second   line ', checker=checker)[0], 'first line second line')
        self.assertEqual(self.join('first', 'last〜', checker=checker)[0], 'first last-')
        checker.assert_not_called()

    def test_source_target_languages_raw_evidence_split_and_remerge(self):
        data = fixture()
        data.update(stage='translated', target_language='en')
        data['tracks'][0].update(text='Wort–', translated_text='exam∼')
        data['tracks'][1].update(text='teil', translated_text='ple')
        before = copy.deepcopy(data)
        checker = Mock(side_effect=lambda language, word: (language, word) in {('de', 'Wortteil'), ('en', 'example')})
        merged, _, identifier = merge_regions(data, ['s1', 's2'], word_checker=checker)
        track = merged['tracks'][-1]
        self.assertEqual(track['text'], 'Wortteil')
        self.assertEqual(track['translated_text'], 'example')
        self.assertEqual([call.args for call in checker.call_args_list], [('de', 'Wortteil'), ('en', 'example')])
        self.assertEqual(track['raw_text'], 'raw-a raw-b')
        self.assertEqual(len(track['merge_text_preparation']['boundaries']), 2)
        self.assertEqual(data, before)
        restored, _, _ = split_region(merged, identifier)
        self.assertEqual(restored['tracks'][0]['text'], 'Wort–')
        checker.reset_mock()
        reused, _, reused_id = merge_regions(restored, ['s2', 's1'], word_checker=checker)
        self.assertEqual(reused_id, identifier)
        self.assertEqual(reused['tracks'][-1]['text'], 'Wortteil')
        checker.assert_not_called()

    def test_chained_boundaries_and_mixed_source_languages(self):
        tracks = [{'id': str(index), 'text': text} for index, text in enumerate(('exam–', 'ple~', 'word'))]
        text, audit = join_blocks(tracks, 'text', source_language='en', target_language=None,
                                  settings={'remove_hyphen': True, 'dictionary_check_after_removal': False})
        self.assertEqual(text, 'exampleword')
        self.assertEqual(len(audit), 2)
        tracks[0].update(text='exam–', language='de')
        tracks[1].update(text='ple', language='en')
        checker = Mock(return_value=True)
        text, audit = join_blocks(tracks[:2], 'text', source_language='de', target_language=None,
                                  settings=merge_text_settings({}), word_checker=checker)
        self.assertEqual(text, 'exam-ple')
        self.assertEqual(audit[0]['reason'], 'different-or-missing-language')
        checker.assert_not_called()

    def test_local_dictionary_strips_outer_punctuation_and_never_sets_up_missing_files(self):
        checker = LocalMergeDictionary()
        dictionary = Mock()
        dictionary.accepts.return_value = True
        checker.review = SimpleNamespace(settings={'dictionaries': {'en': {'engine': 'spylls'}},
                                                   'maximum_word_length': 64},
                                         loaded={'en': dictionary}, dictionary=Mock(return_value=dictionary))
        self.assertTrue(checker('en', 'example,'))
        dictionary.accepts.assert_called_once_with('example')
        self.assertIsNone(checker('unknown', 'example'))
        with tempfile.TemporaryDirectory() as folder:
            checker.review.settings['dictionaries']['en'].update(directory=folder, files=[{'name': 'missing.dic'}])
            checker.review.settings['engines'] = {'spylls': {'dependencies': {}}}
            checker.review.loaded.clear()
            checker.review.dictionary.reset_mock()
            with patch('video_audio_translator.dependencies.missing_packages', return_value={}):
                self.assertIsNone(checker('en', 'example'))
            checker.review.dictionary.assert_not_called()

    def test_gui_defaults_and_persistence(self):
        import tkinter as tk
        from video_audio_translator.visual_review_settings_ui import ThresholdDialog
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'visual.json'
            path.write_text(json.dumps(fixture()), encoding='utf-8')
            owner = ReviewWindow(root, path)
            owner.ensure_save_worker = Mock()
            dialog = ThresholdDialog(owner)
            self.assertTrue(dialog.remove_hyphen.get())
            self.assertTrue(dialog.dictionary_check_after_removal.get())
            self.assertTrue(dialog.auto_translate_after_merge.get())
            dialog.remove_hyphen.set(False)
            dialog.dictionary_check_after_removal.set(False)
            dialog.auto_translate_after_merge.set(False)
            dialog.apply()
            expected = {'remove_hyphen': False, 'dictionary_check_after_removal': False}
            self.assertEqual(merge_text_settings(ReviewSession(path).document), expected)
            from video_audio_translator.visual_review_settings import auto_translate_after_merge
            self.assertFalse(auto_translate_after_merge(ReviewSession(path).document))
            reopened = ThresholdDialog(owner)
            self.assertFalse(reopened.remove_hyphen.get())
            self.assertFalse(reopened.dictionary_check_after_removal.get())
            self.assertFalse(reopened.auto_translate_after_merge.get())
            reopened.window.destroy()


if __name__ == '__main__':
    unittest.main()
