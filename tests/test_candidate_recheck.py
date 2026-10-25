import unittest
from unittest.mock import Mock

from video_audio_translator.pronunciation import find_pronunciation_candidates, recheck_pronunciation_candidates
from video_audio_translator.pronunciation_review import PronunciationReviewWindow


class CandidateRecheckTests(unittest.TestCase):
    def document(self, texts):
        return {'language': 'ru', 'source_language': 'de', 'segments': [
            {'id': f's{index}', 'start': 10 * index, 'end': 10 * index + 5,
             'text': text, 'source_text': 'Milchstrasse im Original.'} for index, text in enumerate(texts)]}

    def test_rechecks_whole_words_case_insensitively_and_all_contexts(self):
        original = self.document(['Milchstrasse Milchstrasse.', 'milchstrasse und Hubble.'])
        candidates = find_pronunciation_candidates(original, {})
        milchstrasse = next(item for item in candidates if item['word'] == 'Milchstrasse')
        milchstrasse.update(pronunciation='Млечный Путь', latin_pronunciation='Milchshtrasse',
                           transliteration_status='manual', ignored=True)
        corrected = self.document(['Млечный Путь.', 'milchstrasse und Hubble.'])
        updated = recheck_pronunciation_candidates(candidates, corrected, {})
        kept = next(item for item in updated if item['word'].casefold() == 'milchstrasse')
        self.assertEqual(len(kept['contexts']), 1)
        self.assertEqual(kept['first_start'], 10)
        self.assertEqual(kept['contexts'][0]['segment_id'], 's1')
        self.assertEqual(kept['pronunciation'], 'Млечный Путь')
        self.assertTrue(kept['ignored'])
        removed = recheck_pronunciation_candidates(candidates, self.document(['Млечный Путь.', 'Milchstrassen und Hubble.']), {})
        self.assertNotIn('milchstrasse', [item['word'].casefold() for item in removed])
        self.assertIn('Hubble', [item['word'] for item in removed])

    def test_changed_number_is_removed_and_remaining_numbers_keep_decisions(self):
        candidates = find_pronunciation_candidates(self.document(['100.345 und 42.', '42.']), {})
        number = next(item for item in candidates if item['word'] == '42')
        number.update(accepted=True, transliteration_status='manual')
        updated = recheck_pronunciation_candidates(candidates, self.document(['100345 und 42.', '42.']), {})
        self.assertNotIn('100.345', [item['word'] for item in updated])
        self.assertNotIn('100345', [item['word'] for item in updated])  # Refresh existing entries only.
        self.assertFalse(next(item for item in updated if item['word'] == '42')['accepted'])

    def test_removed_row_selects_next_in_visible_sorted_order_after_reindexing(self):
        window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
        window.candidates = [{'word': word} for word in ('Alpha', 'Beta', 'Gamma', 'Delta')]
        window.editor_index = 1
        window.tree, window.refresh = Mock(), Mock()
        window.tree.selection.return_value = ('1',)
        window.tree.get_children.return_value = ('3', '1', '2', '0')
        window.install_rechecked_candidates([window.candidates[0], window.candidates[2], window.candidates[3]])
        window.refresh.assert_called_once_with(1)  # Gamma, not old numeric row 2 (= Delta).

    def test_clicked_navigation_target_survives_reindexing(self):
        window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
        window.candidates = [{'word': word} for word in ('Alpha', 'Beta', 'Gamma')]
        window.editor_index = 0
        window.tree, window.refresh = Mock(), Mock()
        window.tree.selection.return_value = ('2',)
        window.tree.get_children.return_value = ('0', '1', '2')
        window.install_rechecked_candidates(window.candidates[1:])
        window.refresh.assert_called_once_with(1)  # Preserve the clicked Gamma row.
