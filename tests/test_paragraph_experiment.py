"""Pure boundary/mapping tests; no model imports or downloads."""

import unittest
from importlib.util import find_spec

# Research scripts are local-only (/experiments/ is intentionally ignored).
if find_spec('experiments') is None:
    raise unittest.SkipTest('Optional local paragraph research scripts are not installed')

from experiments.paragraph_translation import CASES, mapping_diagnostic, naive_sentences, sentences, project_to_intervals


class ParagraphExperimentTests(unittest.TestCase):
    def test_source_edge_cases_preserve_sentence_boundaries_and_all_text(self):
        for case in CASES:
            for language in ('de', 'en'):
                with self.subTest(case=case['id'], language=language):
                    source = ' '.join(case[language])
                    split = sentences(source, language)
                    self.assertEqual(split, case[language])
                    self.assertEqual(' '.join(split), source)

    def test_naive_splitter_breaks_abbreviations_and_quotes(self):
        for case in CASES:
            if case['id'] in ('titles_abbreviations', 'initials', 'ellipsis'):
                self.assertNotEqual(naive_sentences(' '.join(case['en'])), case['en'])

    def test_sentence_merge_or_split_requires_fallback(self):
        for target in ('Один и два.', 'Один. Два. Три.'):
            result = mapping_diagnostic(['One.', 'Two.'], target, 'en', 'ru')
            self.assertIn('sentence_count_mismatch', result['rejection_reasons'])

    def test_equal_counts_with_shifted_numeric_anchors_require_fallback(self):
        result = mapping_diagnostic(['In 1929 it began.', 'In 1931 it ended.'],
                                    'В 1931 году всё началось. В 1929 году всё закончилось.', 'en', 'ru')
        self.assertEqual(result['source_sentence_count'], result['target_sentence_count'])
        self.assertIn('numeric_anchor_mismatch', result['rejection_reasons'])

    def test_equal_counts_do_not_verify_meaning(self):
        result = mapping_diagnostic(['The first star is not blue.', 'The second star is blue.'],
                                    'Первая звезда голубая. Вторая звезда не голубая.', 'en', 'ru')
        self.assertTrue(result['candidate_only'])
        self.assertFalse(result['semantic_alignment_verified'])

    def test_localized_grouping_is_not_a_numeric_anchor_failure(self):
        result = mapping_diagnostic(['The value is 10,000.34 metres.', 'Another value is 100,345 metres.'],
                                    'Значение составляет 10 000,34 м. Другое значение составляет 100 345 м.', 'en', 'ru')
        self.assertNotIn('numeric_anchor_mismatch', result['rejection_reasons'])

    def test_numeric_anchors_detect_sign_changes(self):
        result = mapping_diagnostic(['The value is -3.14.', 'This is a value.'],
                                    'Значение равно 3,14. Это значение.', 'en', 'ru')
        self.assertIn('numeric_anchor_mismatch', result['rejection_reasons'])

    def test_failed_mapping_reuses_complete_baseline_with_original_intervals(self):
        units = [{'source_text': 'One.', 'start': 2, 'end': 5, 'source_segment_ids': ['s1'], 'speaker_id': 3},
                 {'source_text': 'Two.', 'start': 6, 'end': 9, 'source_segment_ids': ['s2'], 'speaker_id': 3}]
        diagnostic = mapping_diagnostic(['One.', 'Two.'], 'Один и два.', 'en', 'ru')
        mapped = project_to_intervals(units, ['Один.', 'Два.'], diagnostic)
        self.assertEqual([unit['text'] for unit in mapped], ['Один.', 'Два.'])
        for original, projected in zip(units, mapped):
            for key, value in original.items():
                self.assertEqual(projected[key], value)
            self.assertEqual(projected['paragraph_alignment'], 'baseline_fallback')

    def test_ordinal_projection_retains_timing_but_explicitly_remains_unverified(self):
        units = [{'source_text': 'One.', 'start': 2, 'end': 5}, {'source_text': 'Two.', 'start': 6, 'end': 9}]
        diagnostic = mapping_diagnostic(['One.', 'Two.'], 'Один. Два.', 'en', 'ru')
        mapped = project_to_intervals(units, ['First baseline.', 'Second baseline.'], diagnostic)
        self.assertEqual([unit['text'] for unit in mapped], ['Один.', 'Два.'])
        self.assertEqual([(unit['start'], unit['end']) for unit in mapped], [(2, 5), (6, 9)])
        self.assertEqual(mapped[0]['paragraph_alignment'], 'unverified_candidate')

    def test_fragment_boundaries_and_ellipsis_are_conservatively_rejected(self):
        result = mapping_diagnostic(['The distant', 'star shines.'], 'Далёкая звезда сияет.', 'en', 'ru')
        self.assertIn('source_interval_boundary_ambiguous', result['rejection_reasons'])
        result = mapping_diagnostic(['Wait ... perhaps.', 'We should go.'], 'Подожди ... возможно. Нам надо идти.', 'en', 'ru')
        self.assertIn('ellipsis_boundary_uncertain', result['rejection_reasons'])
