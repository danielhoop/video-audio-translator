import json
import tempfile
import unicodedata
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

from video_audio_translator.backend_registry import read_config, reset_config_sources, set_config_sources
from video_audio_translator.number_harmonization import (
    changed_by_heuristics, format_number, harmonize_numbers, parse_number, settings_from_config, validate_settings,
)


class NumberHarmonizationTests(unittest.TestCase):
    def setUp(self):
        self.settings = settings_from_config()

    def test_grouping_decimal_formats_signs_and_precision(self):
        cases = {
            "10'000,34": '10000.34', '10’000,34': '10000.34', '10 000,34': '10000.34',
            '10\u00a0000,34': '10000.34', '10\u202f000,34': '10000.34',
            '100.345': '100345', '100,345': '100345', '100.23': '100.23', '100,23': '100.23',
            '1.234.567,89': '1234567.89', '1,234,567.89': '1234567.89',
            '1,234,567': '1234567', '0.125': '0.125', '-0,125': '-0.125',
            "-10'000,3400": '-10000.3400', "10'000,345": '10000.345',
            '+100.23': '+100.23', '007': '007',
        }
        for original, canonical in cases.items():
            with self.subTest(original=original):
                self.assertEqual(parse_number(original, self.settings)[0], canonical)
                self.assertEqual(harmonize_numbers(original, 'ru', self.settings), canonical.replace('.', ','))
                self.assertEqual(harmonize_numbers(original, 'en', self.settings), canonical)
        self.assertEqual(harmonize_numbers('x 100,23% y', 'ru', self.settings), 'x 100,23% y')

    def test_dates_versions_and_malformed_groupings_are_not_partially_rewritten(self):
        for text in ('12.05.2024', 'v1.2.3', '1.2.3', "10'00,34", '12,34,567'):
            with self.subTest(text=text):
                self.assertEqual(harmonize_numbers(text, 'en', self.settings), text)

    def test_changed_filter_compares_heuristic_numeric_text_without_verbalization_or_manual_overrides(self):
        settings = {**self.settings, 'overrides': {'ru': {'100': '999', '100.345': '100.345'}}}
        for token, expected in (('100', False), ('100,23', False), ('100.23', True),
                                ('100.345', True), ("10'000,34", True), ('0.125', True), ('12.05.2024', False)):
            with self.subTest(token=token):
                self.assertEqual(changed_by_heuristics(token, 'ru', settings), expected)
        self.assertFalse(changed_by_heuristics('0.125', 'en', settings))

    def test_russian_and_ukrainian_conversion_receive_exact_canonical_decimal(self):
        from num2words import num2words
        from video_audio_translator.backends.silero import SileroBackend
        from video_audio_translator.piper_text import prepare_text

        self.assertEqual(SileroBackend.prepare_text("10'000,34"), num2words(Decimal('10000.34'), lang='ru'))
        self.assertEqual(SileroBackend.prepare_text('100.345'), num2words(100345, lang='ru'))
        self.assertEqual(SileroBackend.prepare_text('0.125'), num2words(Decimal('0.125'), lang='ru'))
        profile = read_config()['synthesize']['models']['piper-uk']['text_normalization']
        alphabet = set(chr(index) for index in range(0x400, 0x530)) | set(chr(index) for index in range(0x300, 0x370)) | set(" '-,.")
        actual, _ = prepare_text("10'000,34%", profile, alphabet)
        expected = num2words(Decimal('10000.34'), lang='uk') + ' відсотка'
        self.assertEqual(actual, unicodedata.normalize('NFD', expected))

    def test_global_project_movie_precedence_and_mirroring(self):
        from video_audio_translator.config_mirror import mirror_settings
        from video_audio_translator.language_config import empty_language_config

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            global_path, project_path = root / 'global.json', root / 'project.json'
            global_path.write_text(json.dumps({'number-harmonization': {'three-digit-separator': 'decimal'}}), encoding='utf-8')
            project_path.write_text(json.dumps({'number-harmonization': {'three-digit-separator': 'grouping'}}), encoding='utf-8')
            for precedence, expected in ((('arguments', 'metadata', 'project', 'global'), '100345'),
                                         (('arguments', 'metadata', 'global', 'project'), '100.345')):
                token = set_config_sources(global_path, project_path, precedence)
                try:
                    settings = settings_from_config()
                    self.assertEqual(parse_number('100.345', settings)[0], expected)
                    movie = empty_language_config()
                    movie['number-harmonization'] = {'decimal-separators': {'ru': '.'}}
                    self.assertEqual(format_number('12.34', 'ru', settings_from_config(movie_config=movie)), '12.34')
                finally:
                    reset_config_sources(token)
            movie = empty_language_config()
            movie['number-harmonization'] = {'three-digit-separator': 'decimal'}
            app, paths = mirror_settings(movie, read_config())
            self.assertEqual(app['number-harmonization']['three-digit-separator'], 'decimal')
            mirrored, _ = mirror_settings(app, empty_language_config())
            self.assertEqual(mirrored['number-harmonization']['three-digit-separator'], 'decimal')

    def test_gui_choice_survives_reidentification_and_changes_synthesis_value(self):
        from num2words import num2words
        from video_audio_translator.backends.silero import SileroBackend
        from video_audio_translator.language_config import load_language_config
        from video_audio_translator.pronunciation import save_pronunciation_candidates, update_pronunciation_candidates
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            path, config = root / 'film.ru.json', root / 'language-config.json'
            path.write_text(json.dumps({'schema_version': '1.0', 'language': 'ru', 'source_language': 'de',
                'source': {'path': str(root / 'film.mp4')}, 'segments': [
                    {'id': 's1', 'text': '100.345 и 0.125', 'start': 1, 'end': 3}]}), encoding='utf-8')
            original = path.read_bytes()
            candidates = update_pronunciation_candidates(path, config)
            self.assertEqual(len(candidates), 2)
            index = next(index for index, item in enumerate(candidates) if item['word'] == '100.345')
            candidate = candidates[index]
            window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
            window.candidates, window.target_language, window.number_settings = candidates, 'ru', self.settings
            window.commit_editor, window.selected_index, window.refresh, window.status = Mock(), Mock(return_value=index), Mock(), Mock()
            window.update_review_in_place = Mock()
            window.choose_number('decimal')
            self.assertEqual(candidate['latin_pronunciation'], '100.345')
            self.assertEqual(candidate['pronunciation'], '100,345')
            save_pronunciation_candidates(config, 'ru', candidates)
            updated = update_pronunciation_candidates(path, config, transliterate=True)
            self.assertEqual(next(item for item in updated if item['word'] == '100.345')['transliteration_status'], 'manual')
            movie = load_language_config(config)
            self.assertNotIn('100.345', movie['languages']['ru'])
            settings = settings_from_config(movie_config=movie)
            backend = type('NumbersForMovie', (SileroBackend,), {'number_settings': settings})
            self.assertEqual(backend.prepare_text('100.345'), num2words(Decimal('100.345'), lang='ru'))
            self.assertEqual(path.read_bytes(), original)

    def test_settings_reject_invalid_separators_and_noncanonical_overrides(self):
        for settings in ({'three-digit-separator': 'guess'}, {'decimal-separators': {'ru': ':'}},
                         {'overrides': {'ru': {'100.345': '100,345'}}}, {'zero-integer-is-decimal': 'yes'},
                         {'grouping-separators': ['.'], 'input-decimal-separators': ['.']}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                validate_settings(settings)
