"""Cached review snapshots keep the canonical timing format and strict JSON."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from video_audio_translator.output import millisecond_timestamps
from video_audio_translator.video_translation import stage_json
from video_audio_translator.visual_review_serialization import ReviewTimestampCache


class ReviewSerializationTests(unittest.TestCase):
    def document(self):
        return {"tracks": [{"id": "t1", "text": "Grüße", "start": 1.123456, "end": 2.987654,
                            "confidence": .987654321},
                           {"id": "t2", "text": "Другой", "start": 3.0004, "end": 4.0006}],
                "frame_ocr": {"frames": [{"timestamp": 1.123456}]},
                "processing": {"settings": {"duration": .123456789}, "duration": 9.123456},
                "settings": {"start": .123456789}}

    def test_cached_and_uncached_outputs_match_without_mutating_snapshots(self):
        cache = ReviewTimestampCache()
        document = self.document()
        original = copy.deepcopy(document)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "visual.json"
            for snapshot in (document, dict(document, tracks=[dict(document["tracks"][0], text="Changed"),
                                                             document["tracks"][1]])):
                ordinary = stage_json(target, snapshot)
                cached = stage_json(target, snapshot, timestamp_cache=cache)
                self.assertEqual(ordinary.read_bytes(), cached.read_bytes())
                self.assertEqual(json.loads(cached.read_bytes()), millisecond_timestamps(snapshot))
                ordinary.unlink()
                cached.unlink()
        self.assertEqual(document, original)

    def test_only_changed_tracks_and_sections_are_walked_again(self):
        cache = ReviewTimestampCache()
        document = self.document()
        first = cache.normalize(document)
        changed = dict(document, tracks=[dict(document["tracks"][0], start=1.9999), document["tracks"][1]])
        with patch('video_audio_translator.visual_review_serialization.millisecond_timestamps',
                   wraps=millisecond_timestamps) as normalize:
            second = cache.normalize(changed)
        self.assertEqual(normalize.call_count, 1)
        self.assertEqual(second["tracks"][0]["start"], 2.0)
        self.assertIs(second["tracks"][1], first["tracks"][1])
        self.assertIs(second["frame_ocr"], first["frame_ocr"])

    def test_replaced_metadata_removed_tracks_and_undo_do_not_leave_stale_cache(self):
        cache = ReviewTimestampCache()
        original = self.document()
        cache.normalize(original)
        changed = dict(original, tracks=[dict(original["tracks"][0], start=1.55555)],
                       processing={"duration": 8.88888})
        result = cache.normalize(changed)
        self.assertEqual(result, millisecond_timestamps(changed))
        self.assertEqual(set(cache.tracks), {"t1"})
        self.assertEqual(cache.normalize(original), millisecond_timestamps(original))

    def test_nonfinite_numbers_fail_and_leave_no_staged_file(self):
        document = self.document()
        document["tracks"][0]["start"] = float('nan')
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "visual.json"
            with self.assertRaises(ValueError):
                stage_json(target, document, timestamp_cache=ReviewTimestampCache())
            self.assertEqual(list(Path(directory).iterdir()), [])
