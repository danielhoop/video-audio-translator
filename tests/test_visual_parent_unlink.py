import copy
import json
import tempfile
import unittest
from pathlib import Path

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewSession
from video_audio_translator.visual_parent_unlink import prepare_unlink_parent_text
from video_audio_translator.visual_timeline import active_at, display_spans


class ParentUnlinkTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "visual.json"
        data = family_document()
        # Parent text spans the released windows and continues afterwards.
        data["tracks"][2]["end"] = 7
        # A typical sample rounding difference must not leave a tiny flash.
        data["tracks"][4]["review_frame"]["timestamp"] = 4.0005
        data["tracks"][4]["observations"][0]["timestamp"] = 4.0005
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.session = ReviewSession(self.path)

    def test_release_remembers_parent_persists_and_undo_restores(self):
        original = copy.deepcopy(self.session.document)
        self.session.release_frames_from_parent([name(4), name(5)])
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["processing"]["visual_review"]["former_parents"],
                         {name(4): name(3), name(5): name(3)})
        self.session.undo()
        self.assertEqual(self.session.document, original)

    def test_unlink_adjacent_windows_no_residue_and_undo(self):
        self.session.release_all_frame_children(name(3))
        before = copy.deepcopy(self.session.document)
        self.session.unlink_parent_text([name(5), name(4)])
        track = self.session.track("text-3")
        for timestamp in (3, 3.9999, 4, 4.00025, 4.0005, 4.9999):
            self.assertFalse(active_at(track, timestamp), timestamp)
        self.assertTrue(active_at(track, 2.5))
        self.assertTrue(active_at(track, 5.5))
        self.assertEqual(self.session.track("text-6"), before["tracks"][5])
        self.assertEqual(display_spans(ReviewSession(self.path).track("text-3")), display_spans(track))
        self.session.unlink_parent_text([name(4), name(5)])  # Idempotent.
        self.session.undo()
        self.assertEqual(self.session.document["tracks"], before["tracks"])

    def test_mixed_parented_selection_is_rejected_without_changes(self):
        self.session.release_frame_from_parent(name(4))
        before = copy.deepcopy(self.session.document)
        with self.assertRaises(ValueError):
            self.session.unlink_parent_text([name(4), name(5)])
        self.assertEqual(self.session.document, before)

    def test_separate_adjacent_unlinks_leave_no_flash(self):
        self.session.release_all_frame_children(name(3))
        self.session.unlink_parent_text([name(4)])
        self.session.unlink_parent_text([name(5)])
        self.assertFalse(active_at(self.session.track("text-3"), 4.00025))

    def test_missing_history_is_a_noop(self):
        before = copy.deepcopy(self.session.document)
        working, changes = prepare_unlink_parent_text(before, [name(3)])
        self.assertFalse(changes)
        self.assertEqual(working, before)


if __name__ == "__main__":
    unittest.main()
