"""Final JSON stays compact while preserving Unicode and document structure."""

import json
import tempfile
import unittest
from pathlib import Path

from video_audio_translator.output import write_json_output, write_outputs
from video_audio_translator.video_translation import save_json


class CompactJsonTests(unittest.TestCase):
    def test_final_document_writers_use_journal_style_separators(self):
        document = {"language":"de", "segments":[{"id":"one", "start":0.0, "end":1.0,
                                                  "text":"Grüße mit Leerzeichen"}],
                    "processing":{"nested":[1,2]}}
        expected = json.dumps(document, ensure_ascii=False, separators=(",", ":"), allow_nan=False)+"\n"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for index, writer in enumerate((write_json_output, lambda doc, path, overwrite: save_json(path, doc, overwrite))):
                path = root/f"single-{index}.json"
                writer(document, path, False)
                self.assertEqual(path.read_text(encoding="utf-8"), expected)
            path = root/"paired.json"
            write_outputs(document, (path, path.with_suffix(".srt")), False)
            self.assertEqual(path.read_text(encoding="utf-8"), expected)
            self.assertIn("Grüße mit Leerzeichen", path.with_suffix(".srt").read_text(encoding="utf-8"))

    def test_nonfinite_export_metadata_still_becomes_null(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"metadata.json"
            write_json_output({"metric":float("inf")}, path, False)
            self.assertEqual(path.read_text(encoding="utf-8"), '{"metric":null}\n')
