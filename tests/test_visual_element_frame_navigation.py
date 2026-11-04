import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewWindow


class FrameNavigationTests(unittest.TestCase):
    def test_frame_filter_advances_independently_of_selected_text(self):
        owner = ReviewWindow.__new__(ReviewWindow)
        owner.session = SimpleNamespace(document=family_document())
        owner.save_edits_before_navigation = Mock(return_value=True)
        owner.selected_frame_name = Mock(return_value=name(1))
        owner.selected_frames_filter = frozenset([name(1)])
        owner.status = Mock()
        owner.set_selected_frames_filter = Mock(side_effect=lambda names: setattr(owner, "selected_frames_filter", frozenset(names)))
        owner.navigate_frame(1)
        self.assertEqual(owner.selected_frames_filter, frozenset([name(2)]))
        owner.identifier = None  # An empty frame must still be navigable.
        owner.navigate_frame(1)
        self.assertEqual(owner.selected_frames_filter, frozenset([name(3)]))
        owner.navigate_frame(-1)
        self.assertEqual(owner.selected_frames_filter, frozenset([name(2)]))
        owner.selected_frames_filter = frozenset([name(1)])
        owner.navigate_frame(-1)
        owner.status.set.assert_called_with("No previous frame.")
        self.assertEqual(owner.set_selected_frames_filter.call_count, 3)

    def test_frame_navigation_stops_if_editor_save_is_cancelled(self):
        owner = ReviewWindow.__new__(ReviewWindow)
        owner.session = SimpleNamespace(document=family_document())
        owner.save_edits_before_navigation = Mock(return_value=False)
        owner.set_selected_frames_filter = Mock()
        owner.navigate_frame(1)
        owner.set_selected_frames_filter.assert_not_called()


if __name__ == "__main__":
    unittest.main()
