"""Starting manual area selection must not accept the selected rejected text."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from test_visual_transfer import fixture
from video_audio_translator.visual_review import ReviewSession, ReviewWindow
from video_audio_translator.visual_manual_ui import AddTextTool


class ManualRegionRejectionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "visual.json"
        path.write_text(json.dumps(fixture()), encoding="utf-8")
        self.session = ReviewSession(path)

    def test_area_selection_saves_edits_without_accepting_overlapping_rejected_text(self):
        session = self.session
        before = copy.deepcopy(session.track("s2"))
        owner = SimpleNamespace(
            session=session, identifier="s2", dirty=lambda: True, ensure_save_worker=Mock(),
            editor=Mock(), translation_editor=Mock(), language_var=Mock(),
            _editor_values=(before["text"], "", "de"), _pending_inclusion=None,
            should_trigger_translation=Mock(return_value=False), current_translation_provenance=Mock(return_value={}),
            status=Mock(), filter_var=Mock(), tree=Mock(), _frame_browser=None)
        owner.editor.get.return_value = "Corrected rejected text"
        owner.translation_editor.get.return_value = ""
        owner.language_var.get.return_value = "de"
        owner.status.get.return_value = ""
        owner.filter_var.get.return_value = "All"
        owner.save_edits_before_navigation = lambda: ReviewWindow.save_edits_before_navigation(owner)
        tool = AddTextTool.__new__(AddTextTool)
        tool.loading, tool.owner, tool.canvas = False, owner, Mock()
        tool.frame_name = lambda: "sample-000001.jpg"
        tool.cancel = Mock()
        tool.activate()
        self.assertTrue(tool.active)
        self.assertEqual(session.track("s2")["text"], "Corrected rejected text")
        self.assertFalse(session.track("s2")["enabled"])
        self.assertEqual(session.track("s2")["review_status"], "rejected")
        rejected = copy.deepcopy(session.track("s2"))
        session.add_text_region(tool.selected_frame, before["bbox"], 0, "Single frame")
        self.assertEqual(session.track("s2"), rejected)
        self.assertFalse(ReviewSession(session.path).track("s2")["enabled"])
        session.undo()  # Adding the region.
        session.undo()  # Saving the editor.
        self.assertEqual(session.track("s2"), before)

    def test_explicit_accept_still_reincludes_rejected_text(self):
        self.session.decide_editors("s2", "accepted", "Beta", "", "de")
        self.assertTrue(self.session.track("s2")["enabled"])
        self.assertEqual(self.session.track("s2")["review_status"], "accepted")


if __name__ == "__main__":
    unittest.main()
