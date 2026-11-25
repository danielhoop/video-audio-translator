import tempfile
import unittest
from pathlib import Path

from video_audio_translator.pipeline_state import PipelineState, state_path


class PipelineStateTests(unittest.TestCase):
    def test_differences_report_all_changed_hashes_and_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            media, transcript = root / 'film.mp4', root / 'source.json'
            media.write_bytes(b'media')
            transcript.write_text('original', encoding='utf-8')
            state = PipelineState(root / 'pipeline.json')
            state.record('transcribe:de', {'media': media}, {'json': transcript},
                         {'configuration_sha256': 'old', 'vad': True})
            transcript.write_text('changed', encoding='utf-8')
            reasons = state.differences('transcribe:de', {'media': media}, {'json': transcript},
                                        {'configuration_sha256': 'new', 'vad': False})
            self.assertEqual(len(reasons), 3)
            self.assertIn('configuration hash old differs from the calculated hash new', reasons[0])
            self.assertTrue(any('setting vad differs' in reason for reason in reasons))
            self.assertTrue(any('stored hash of the json file' in reason for reason in reasons))

    def test_records_content_settings_and_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            media = root / "film.mp4"
            source = root / "source.json"
            output = root / "result.json"
            source.write_text("source", encoding="utf-8")
            output.write_text("result", encoding="utf-8")
            state = PipelineState(state_path(media))
            inputs, outputs = {"source": source}, {"result": output}
            state.record("translation:ru", inputs, outputs, {"backend": "codex"})
            loaded = PipelineState(state.path)
            self.assertEqual(state.path, root / "film_generated" / "film.pipeline.json")
            self.assertTrue(loaded.matches("translation:ru", inputs, outputs, {"backend": "codex"}))
            self.assertFalse(loaded.matches("translation:ru", inputs, outputs, {"backend": "marian"}))
            source.write_text("edited", encoding="utf-8")
            self.assertFalse(loaded.matches("translation:ru", inputs, outputs, {"backend": "codex"}))
            source.write_text("source", encoding="utf-8")
            output.write_text("edited", encoding="utf-8")
            self.assertFalse(loaded.matches("translation:ru", inputs, outputs, {"backend": "codex"}))


if __name__ == "__main__":
    unittest.main()
