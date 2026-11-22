import tempfile
import unittest
from pathlib import Path

from video_audio_translator.pipeline_state import PipelineState, state_path


class PipelineStateTests(unittest.TestCase):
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
