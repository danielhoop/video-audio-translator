import unittest
from importlib.util import find_spec

# Research scripts are local-only (/experiments/ is intentionally ignored).
if find_spec('experiments') is None:
    raise unittest.SkipTest('Optional local separator research scripts are not installed')

from experiments.separator_translation import mark_sentences, analyze_output, summarize


class SeparatorExperimentTests(unittest.TestCase):
    def test_replace_endings_only_preserves_questions_abbreviations_and_numbers(self):
        original = ['Dr. Weber measured 3.14 metres.', 'Is that right?', 'Yes!', '“Why?” asks Dr. Weber.']
        text, plan = mark_sentences(original, 'bracket_ids')
        self.assertEqual(text, 'Dr. Weber measured 3.14 metres[[SENT_001]] Is that right? Yes[[SENT_003]] “Why?” asks Dr. Weber.')
        self.assertEqual([item['marker'] for item in plan], ['[[SENT_001]]', None, '[[SENT_003]]', None])
        self.assertEqual([item['source'] for item in plan], original)

    def test_closing_quotes_retained_and_terminal_ellipsis_not_replaced(self):
        text, plan = mark_sentences(['“Go!”', 'Wait...', 'Go ... now.'], 'pilcrow')
        self.assertEqual(text, '“Go¶” Wait... Go ... now¶')
        self.assertIsNone(plan[1]['marker'])

    def test_source_collision_refused(self):
        with self.assertRaisesRegex(ValueError, 'already occurs'):
            mark_sentences(['There is a ¶ here.'], 'pilcrow')

    def test_numbered_section_markers_preserve_identity_across_questions(self):
        text, plan = mark_sentences(['One.', 'Is it two?', 'Three!'], 'section_ids')
        self.assertEqual(text, 'One§001§ Is it two? Three§003§')
        result = analyze_output(plan, 'Один §001§ Это два? Три §003§', 'section_ids', 'ru')
        self.assertTrue(result['indexed_boundaries'])
        self.assertTrue(result['structural_candidate'])
        self.assertEqual(result['mapped_sentences'], ['Один.', 'Это два?', 'Три!'])

    def test_marker_identity_order_duplicates_and_missing_markers_rejected(self):
        _, plan = mark_sentences(['One.', 'Two.'], 'bracket_ids')
        for text in ('Один[[SENT_002]] Два[[SENT_001]]', 'Один[[SENT_001]] Два[[SENT_001]]',
                     'Один[[SENT_001]] Два.', 'Один[[SENT_001]] Два[[SENT_002]] [[SENT_003]]'):
            with self.subTest(text=text):
                result = analyze_output(plan, text, 'bracket_ids', 'ru')
                self.assertFalse(result['exact_sequence_retained'])
                self.assertFalse(result['structural_candidate'])

    def test_retained_markers_with_empty_sentence_are_not_mapping_success(self):
        _, plan = mark_sentences(['One.', 'Two.'], 'pipes')
        result = analyze_output(plan, 'Один ||| |||', 'pipes', 'ru')
        self.assertTrue(result['exact_sequence_retained'])
        self.assertIn('empty_marked_sentence', result['rejection_reasons'])

    def test_retained_markers_with_missing_meaning_cannot_be_certified(self):
        _, plan = mark_sentences(['The first star is not blue.', 'The second star is blue.'], 'pipes')
        result = analyze_output(plan, 'Первая звезда голубая ||| Вторая звезда не голубая |||', 'pipes', 'ru')
        self.assertTrue(result['structural_candidate'])
        self.assertFalse(result['semantic_alignment_verified'])

    def test_non_question_mapping_and_original_exclamation_restoration(self):
        _, plan = mark_sentences(['One.', 'Two!'], 'bracket_ids')
        result = analyze_output(plan, 'Один [[SENT_001]] Два [[SENT_002]]', 'bracket_ids', 'ru')
        self.assertEqual(result['mapped_sentences'], ['Один.', 'Два!'])
        self.assertTrue(result['structural_candidate'])

    def test_intervening_and_trailing_questions_mapped_without_rewriting_question_marks(self):
        _, plan = mark_sentences(['Is it a star?', 'No, a planet!', 'Are you sure?'], 'pipes')
        result = analyze_output(plan, 'Это звезда? Нет, планета ||| Ты уверен?', 'pipes', 'ru')
        self.assertTrue(result['structural_candidate'])
        self.assertEqual(result['mapped_sentences'], ['Это звезда?', 'Нет, планета!', 'Ты уверен?'])

    def test_moved_numbers_are_rejected_even_with_exact_markers(self):
        _, plan = mark_sentences(['In 1929.', 'In 1931.'], 'pipes')
        result = analyze_output(plan, 'В 1931 году ||| В 1929 году |||', 'pipes', 'ru')
        self.assertTrue(result['exact_sequence_retained'])
        self.assertIn('numeric_anchor_mismatch', result['rejection_reasons'])

    def test_unexpected_trailing_text_rejected(self):
        _, plan = mark_sentences(['One.'], 'pilcrow')
        result = analyze_output(plan, 'Один ¶ Added words.', 'pilcrow', 'ru')
        self.assertIn('unexpected_text_after_last_marker', result['rejection_reasons'])

    def test_summary_separates_tokenizer_rejections_and_question_cases(self):
        rows = [{'pair': 'en-ru', 'kind': 'pilcrow', 'source_sentences': ['One.'],
                 'exact_sequence_retained': True, 'structural_candidate': True},
                {'pair': 'en-ru', 'kind': 'pilcrow', 'source_sentences': ['Is it one?', 'No!'],
                 'exact_sequence_retained': False, 'structural_candidate': False},
                {'pair': 'en-ru', 'kind': 'pilcrow', 'source_sentences': ['Two.'], 'skipped': True,
                 'exact_sequence_retained': False, 'structural_candidate': False}]
        summary = summarize(rows)
        self.assertEqual(summary[0]['cohort'], 'non_questions_only')
        self.assertEqual(summary[0]['cases'], 2)
        self.assertEqual(summary[0]['tokenizer_rejected'], 1)
        self.assertEqual(summary[1]['cases'], 3)

    def test_all_question_units_are_unchanged_and_not_treated_as_marker_success(self):
        text, plan = mark_sentences(['Is it one?', 'Is it two?'], 'section_ids')
        self.assertEqual(text, 'Is it one? Is it two?')
        result = analyze_output(plan, 'Это один? Это два?', 'section_ids', 'ru')
        self.assertFalse(result['exact_sequence_retained'])
        self.assertIn('no_eligible_sentence_endings', result['rejection_reasons'])
