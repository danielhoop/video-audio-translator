import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from video_audio_translator.backends.marian import MarianBackend


class MarianOutputLimitTests(unittest.TestCase):
    def test_only_limited_rows_retry_and_partial_results_are_discarded(self):
        backend = MarianBackend.__new__(MarianBackend)
        backend._translate_once = Mock(side_effect=[
            (["TRUNCATED", "Already complete"], [0]),
            (["First half", "Second half"], [])])
        with patch("video_audio_translator.stage_warnings.warn"):
            result = backend.translate_batch(["one two three four", "short"])
        self.assertEqual(result, ["First half Second half", "Already complete"])
        self.assertEqual(backend._translate_once.call_args_list[1].args[0], ["one two", "three four"])

    def test_recursive_splits_preserve_all_words_and_stop(self):
        backend = MarianBackend.__new__(MarianBackend)
        completed = []
        def translate(texts):
            incomplete = [i for i, text in enumerate(texts) if len(text.split()) > 1]
            completed.extend(text for i, text in enumerate(texts) if i not in incomplete)
            return [text.upper() if i not in incomplete else "TRUNCATED" for i, text in enumerate(texts)], incomplete
        backend._translate_once = Mock(side_effect=translate)
        with patch("video_audio_translator.stage_warnings.warn"):
            result = backend.translate_batch(["one two three four five six seven"])
        self.assertEqual(result, ["ONE TWO THREE FOUR FIVE SIX SEVEN"])
        self.assertEqual(completed, "one two three four five six seven".split())

    def test_single_word_failure_and_unrelated_error_remain_errors(self):
        backend = MarianBackend.__new__(MarianBackend)
        backend._translate_once = Mock(return_value=(["TRUNCATED"], [0]))
        with patch("video_audio_translator.stage_warnings.warn"):
            with self.assertRaisesRegex(ValueError, "single source word"):
                backend.translate_batch(["untranslatable"])
        backend._translate_once = Mock(side_effect=RuntimeError("CUDA out of memory"))
        with self.assertRaisesRegex(RuntimeError, "CUDA out of memory"):
            backend.translate_batch(["one two"])
        backend._translate_once.assert_called_once()

    def test_empty_batch_does_not_generate(self):
        backend = MarianBackend.__new__(MarianBackend)
        backend._translate_once = Mock()
        self.assertEqual(backend.translate_batch([]), [])
        backend._translate_once.assert_not_called()

    def test_eos_padding_and_forced_eos_at_limit(self):
        backend = MarianBackend.__new__(MarianBackend)
        backend.device, backend.target_prefix = "cpu", ""
        backend.settings = {"max_new_tokens": 4}
        backend.options = MarianBackend.options
        backend.configuration = {}
        backend.torch = SimpleNamespace(inference_mode=nullcontext)
        encoded = Mock()
        encoded.to.return_value = {}
        backend.tokenizer = Mock(return_value=encoded)
        backend.tokenizer.batch_decode.return_value = ["Good", "Partial", "No EOS"]
        backend.model = SimpleNamespace(config=SimpleNamespace(eos_token_id=2), generate=Mock(return_value=[
            SimpleNamespace(tolist=lambda: [0, 9, 2, 0, 0]),
            SimpleNamespace(tolist=lambda: [0, 9, 9, 9, 2]),
            SimpleNamespace(tolist=lambda: [0, 9, 9, 9, 9])]))
        with patch("video_audio_translator.backends.marian.native_call", return_value={}):
            values, incomplete = backend._translate_once(["a", "b", "c"])
        self.assertEqual(values, ["Good", "Partial", "No EOS"])
        self.assertEqual(incomplete, [1, 2])
        backend.tokenizer.batch_decode.return_value = ["", "Partial", "No EOS"]
        with patch("video_audio_translator.backends.marian.native_call", return_value={}):
            with self.assertRaisesRegex(ValueError, "empty translation"):
                backend._translate_once(["a", "b", "c"])
