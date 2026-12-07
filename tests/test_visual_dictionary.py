"""Coverage rules remain independent of language-specific spellcheck engines."""

import copy
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from video_audio_translator.backend_registry import read_config
from video_audio_translator.visual_dictionary import DictionaryReview, SpyllsDictionary, dictionary_settings, dictionary_words
from video_audio_translator.visual_review import needs_review


class CoverageTests(unittest.TestCase):
    def test_spylls_capitalization_failure_marks_the_word_unknown(self):
        dictionary = SpyllsDictionary.__new__(SpyllsDictionary)
        dictionary.dictionary = Mock()
        dictionary.dictionary.lookup.side_effect = IndexError("invalid capitalization")
        self.assertFalse(dictionary._accepts("word"))

    def setUp(self):
        self.config = copy.deepcopy(read_config())
        self.review = DictionaryReview(self.config, auto_install=False)
        self.dictionary = Mock()
        self.dictionary.accepts.side_effect = lambda word: word in {"In", "einem", "Haus"}
        self.review.loaded["de"] = self.dictionary

    def test_whole_token_count_punctuation_and_threshold(self):
        self.assertEqual(self.review.assess('In einem Haus.', 'de')['coverage_percent'], 100)
        evidence = self.review.assess('In ein@m Haus', 'de')
        self.assertAlmostEqual(evidence['coverage_percent'], 200 / 3)
        self.assertEqual(evidence['unknown_words'], ['ein@m'])
        self.assertTrue(self.review.flag(evidence))
        self.assertTrue(needs_review({'review_reasons': ['low-dictionary-coverage']}))
        evidence['minimum_coverage_percent'] = evidence['coverage_percent']
        self.assertFalse(self.review.flag(evidence))

    def test_numeric_skip_is_strictly_greater_than_cutoff(self):
        self.assertEqual(self.review.assess('1234a', 'de')['status'], 'numeric-text')
        self.dictionary.accepts.assert_not_called()
        self.assertEqual(self.review.assess('123a', 'de')['coverage_percent'], 0)
        self.assertEqual(self.review.assess('123 45', 'de')['status'], 'numeric-text')
        self.assertEqual(self.review.assess('12 + 3', 'de')['status'], 'no-words')

    def test_punctuation_separates_words_before_dictionary_lookup(self):
        for separator in (' ', '\n', '\t', '\u00a0', '-', '‐', '‑', '–', '—', '/', '\\',
                          '.', ',', ':', ';', '!', '?', '…', '(', ')', '[', ']', '{', '}',
                          '"', '«', '»', '_', '&', '+', '|', '=', '÷', '×', '。', '、', '，'):
            with self.subTest(separator=separator):
                self.dictionary.accepts.reset_mock()
                evidence = self.review.assess(f'In{separator}einem{separator}Haus', 'de')
                self.assertEqual(evidence['coverage_percent'], 100)
                self.assertEqual(evidence['assessed_words'], 3)
                self.assertEqual([call.args[0] for call in self.dictionary.accepts.call_args_list],
                                 ['In', 'einem', 'Haus'])

    def test_internal_apostrophes_marks_and_corruption_are_preserved(self):
        self.assertEqual(dictionary_words("'don't' «l’homme» п’ять пʼять 'e\u0301te\u0301'"),
                         ["don't", 'l’homme', 'п’ять', 'пʼять', 'été'])
        self.assertEqual(dictionary_words('ein@m ein#m ein%m 123 45.6'),
                         ['ein@m', 'ein#m', 'ein%m'])

    def test_source_and_target_coverage_use_the_same_splitting(self):
        self.review.loaded['en'] = self.dictionary
        track = self.review.assess_track(
            {'text': 'In/einem-Haus', 'translated_text': 'In.einem—Haus'}, 'de', 'en')
        for key in ('dictionary_review', 'translation_dictionary_review'):
            self.assertEqual(track[key]['coverage_percent'], 100)
            self.assertEqual(track[key]['assessed_words'], 3)
        self.assertEqual(track['text'], 'In/einem-Haus')
        self.assertEqual(track['translated_text'], 'In.einem—Haus')

    def test_disabled_unsupported_and_empty_never_load_dictionary(self):
        with patch.object(self.review, 'dictionary', side_effect=AssertionError('unexpected load')):
            self.assertEqual(self.review.assess('Hello', 'zz')['status'], 'unsupported-language')
            self.assertEqual(self.review.assess('', 'de')['status'], 'no-words')
            self.review.settings['enabled'] = False
            self.assertEqual(self.review.assess('Haus', 'de')['status'], 'disabled')

    def test_long_tokens_do_not_enter_compound_search(self):
        result = self.review.assess('a' * 65, 'de')
        self.assertEqual(result['coverage_percent'], 0)
        self.dictionary.accepts.assert_not_called()

    def test_second_language_uses_its_own_dictionary(self):
        self.review.settings['dictionaries']['fr'] = copy.deepcopy(self.review.settings['dictionaries']['de'])
        french = Mock()
        french.accepts.return_value = True
        self.review.loaded['fr'] = french
        self.assertEqual(self.review.assess('maison', 'fr')['coverage_percent'], 100)
        french.accepts.assert_called_once_with('maison')
        self.dictionary.accepts.assert_not_called()

    def test_invalid_settings_rejected_without_dependencies(self):
        for key, value in [('enabled', 1), ('minimum_coverage_percent', 101),
                           ('numeric_skip_percent', float('nan')), ('maximum_word_length', 0)]:
            config = copy.deepcopy(self.config)
            config['dictionary-review'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                dictionary_settings(config)
        config = copy.deepcopy(self.config)
        config['dictionary-review']['dictionaries']['de']['files'][0]['name'] = '../escape.aff'
        with self.assertRaises(ValueError):
            dictionary_settings(config)

    def test_synthesis_language_dictionary_routes_and_review_flag_defaults(self):
        from video_audio_translator.cli import build_parser
        configured = self.config['dictionary-review']['dictionaries']
        languages = {language for model in self.config['synthesize']['models'].values()
                     for language in model['languages']}
        self.assertTrue(languages <= configured.keys())
        parser = build_parser()
        self.assertTrue(parser.parse_args(['review-video-text']).dictionary_check)
        self.assertFalse(parser.parse_args(['review-video-text', '--dictionary-check', 'false']).dictionary_check)


@unittest.skipUnless(importlib.util.find_spec('spylls') and
                    Path('models/dictionaries/de-DE-frami/de_DE_frami.dic').is_file(),
                    'Local German dictionary and Spylls required; no downloads during tests')
class GermanDictionaryTests(unittest.TestCase):
    def test_real_dictionary_compounds_inflections_and_cached_lookups(self):
        review = DictionaryReview(read_config(), auto_install=False)
        for word in ('Tischbeinkorrektur', 'Arbeitszimmer', 'Sonnenlicht', 'Tischen'):
            with self.subTest(word=word):
                self.assertEqual(review.assess(word, 'de')['coverage_percent'], 100)
        self.assertAlmostEqual(review.assess('In ein@m Haus', 'de')['coverage_percent'], 200 / 3)
        dictionary = review.dictionary('de')
        dictionary.accepts('Tischbeinkorrektur')
        before = dictionary.accepts.cache_info().hits
        dictionary.accepts('Tischbeinkorrektur')
        self.assertEqual(dictionary.accepts.cache_info().hits, before + 1)
