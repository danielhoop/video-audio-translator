"""Headless checks for rejection warnings and local hiding in both review UIs."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewSession, ReviewWindow, FrameReviewWindow
from video_audio_translator.visual_rejection import affected_frames, prepare_hide
from video_audio_translator.visual_timeline import active_at


def shared_document():
    data = family_document()
    data["processing"]["visual_review"]["similar_frame_groups"] = []
    data["tracks"][0]["end"] = 3
    return data


class RejectionImpactTests(unittest.TestCase):
    def test_frame_rejection_includes_text_between_sample_timestamps(self):
        from video_audio_translator.visual_rejection import frame_rejection_ids
        data = family_document()
        track = data["tracks"][0]
        track.update(start=0.7, end=0.8, display_spans=[{"start": 0.7, "end": 0.8}])
        frames = [{"name": name(1), "timestamp": 0.0}, {"name": name(2), "timestamp": 1.0}]
        self.assertIn(track["id"], frame_rejection_ids(data, frames, [name(1)]))
        self.assertNotIn(track["id"], frame_rejection_ids(data, frames, [name(2)]))

    def test_image_hide_parent_covers_family_only_and_undo_restores_all(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'visual.json'
            data = family_document()
            path.write_text(json.dumps(data), encoding='utf-8')
            session = ReviewSession(path)
            before = copy.deepcopy(session.document['tracks'])
            session.hide_element_in_frame_family('text-3', name(3))
            for index in (3, 4, 5):
                track = session.track(f'text-{index}')
                self.assertTrue(track['enabled'])
                self.assertFalse(active_at(track, index - .5))
            for index in (1, 2, 6, 7, 8):
                self.assertTrue(active_at(session.track(f'text-{index}'), index - .5))
            self.assertFalse(active_at(ReviewSession(path).track('text-4'), 3.5))
            self.assertEqual(len(session.undo_stack), 1)
            session.undo()
            self.assertEqual(session.document['tracks'], before)
            session.hide_element_in_frame_family('text-4', name(4))
            self.assertTrue(active_at(session.track('text-3'), 2.5))
            self.assertTrue(active_at(session.track('text-5'), 4.5))

    def test_shared_timeline_lists_only_other_frames_in_time_order_without_mutating(self):
        data = shared_document()
        before = copy.deepcopy(data)
        self.assertEqual([f["name"] for f in affected_frames(data, ["text-1"], [name(1)])], [name(2), name(3)])
        self.assertEqual([f["name"] for f in affected_frames(data, ["text-1"], [name(1), name(2)])], [name(3)])
        self.assertEqual(data, before)

    def test_hidden_and_disabled_occurrences_do_not_trigger_warning(self):
        data = shared_document()
        data["tracks"][0]["hidden_spans"] = [{"start": 1, "end": 3}]
        self.assertEqual(affected_frames(data, ["text-1"], [name(1)]), [])
        data["tracks"][0].pop("hidden_spans")
        data["tracks"][0]["enabled"] = False
        self.assertEqual(affected_frames(data, ["text-1"], [name(1)]), [])

    def test_parent_propagation_lists_child_even_for_distinct_track(self):
        data = family_document()
        before = copy.deepcopy(data)
        self.assertEqual([f["name"] for f in affected_frames(data, ["text-1"], [name(1)])], [name(2)])
        self.assertEqual(data, before)

    def test_all_occurrences_selected_does_not_warn(self):
        self.assertEqual(affected_frames(shared_document(), ["text-1"], [name(1), name(2), name(3)]), [])

    def test_local_hiding_preserves_unselected_frames_and_originals(self):
        data = shared_document()
        before = copy.deepcopy(data)
        working, previous = prepare_hide(data, ["text-1"], [name(1), name(3)])
        track = working["tracks"][0]
        self.assertTrue(track["enabled"])
        self.assertFalse(active_at(track, .5))
        self.assertTrue(active_at(track, 1.5))
        self.assertFalse(active_at(track, 2.5))
        self.assertEqual(set(previous), {"text-1"})
        self.assertEqual(data, before)
        self.assertEqual(track["text"], before["tracks"][0]["text"])

    def test_local_hiding_parent_does_not_change_child(self):
        data = family_document()
        working, previous = prepare_hide(data, ["text-1", "text-2"], [name(1)])
        self.assertEqual(set(previous), {"text-1"})
        self.assertEqual(working["tracks"][1], data["tracks"][1])
        with self.assertRaises(ValueError):
            prepare_hide(data, ["text-1"], ["missing.jpg"])


class RejectionActionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "visual.json"
        path.write_text(json.dumps(shared_document()), encoding="utf-8")
        self.session = ReviewSession(path)
        # Skip first-backup hardlink creation, unavailable in restricted Windows runners.
        self.session.backup_path.write_bytes(path.read_bytes())
        self.owner = ReviewWindow.__new__(ReviewWindow)
        self.owner.session = self.session
        self.owner.identifier = "text-1"
        self.owner.root = Mock()
        self.owner.selected_frames_filter = None
        self.owner.selected_frame_name = Mock(return_value=name(1))
        self.owner.dirty = Mock(return_value=False)
        self.owner.refresh_list = Mock()
        self.owner.refresh_coverage_cells = Mock()
        self.owner.final_text_preview = Mock()
        self.owner.update_final_text_preview = Mock()
        self.owner.status = Mock()
        self.owner.discard_allowed = Mock(return_value=True)
        self.owner.ensure_save_worker = Mock()
        self.owner.tree = Mock()
        self.owner.hide_similar = Mock()
        self.owner.hide_similar.get.return_value = False
        self.owner.tree.selection.return_value = ["text-1"]

    def test_cancel_leaves_document_and_undo_untouched(self):
        before = copy.deepcopy(self.session.document)
        with patch("video_audio_translator.visual_rejection.choose_rejection", return_value="cancel") as popup:
            self.assertEqual(self.owner.rejection_choice(["text-1"]), "cancel")
        self.assertEqual(len(popup.call_args.args[1]), 2)
        self.assertTrue(popup.call_args.kwargs["text_elements"])
        self.assertEqual(self.session.document, before)
        self.assertEqual(self.session.undo_stack, [])

    def test_hide_in_frames_is_one_undoable_batch_and_survives_reload(self):
        before = copy.deepcopy(self.session.document)
        with patch("video_audio_translator.visual_rejection.choose_rejection", return_value="hide"):
            self.owner.rejection_choice(["text-1"], frames=[name(1)])
        self.assertEqual(len(self.session.undo_stack), 1)
        restored = ReviewSession(self.session.path)
        self.assertTrue(active_at(restored.track("text-1"), 1.5))
        self.assertFalse(active_at(restored.track("text-1"), .5))
        self.session.undo()
        self.assertEqual(self.session.document["tracks"], before["tracks"])
        self.assertEqual(self.session.document["processing"], before["processing"])

    def test_text_gui_selected_frames_filter_controls_local_hide_scope(self):
        self.owner.selected_frames_filter = {name(1), name(2)}
        with patch("video_audio_translator.visual_rejection.choose_rejection", return_value="hide") as popup:
            self.owner.rejection_choice(["text-1"])
        self.assertEqual(len(popup.call_args.args[1]), 1)
        self.assertFalse(active_at(self.session.track("text-1"), 1.5))
        self.assertTrue(active_at(self.session.track("text-1"), 2.5))

    def test_failed_local_save_rolls_back_entire_document(self):
        before = copy.deepcopy(self.session.document)
        with patch.object(self.session, "_commit", side_effect=OSError("external change")):
            with self.assertRaises(OSError):
                self.session.hide_in_frames(["text-1", "text-2"], [name(1), name(2)])
        self.assertEqual(self.session.document, before)
        self.assertEqual(self.session.undo_stack, [])

    def test_hiding_preserves_dirty_editor_and_refreshes_picture(self):
        self.owner.dirty.return_value = True
        self.owner._frame_browser = Mock()
        with patch("video_audio_translator.visual_rejection.choose_rejection", return_value="hide"):
            self.owner.rejection_choice(["text-1"])
        self.owner.refresh_list.assert_not_called()
        self.owner.refresh_coverage_cells.assert_called_once()
        self.owner.update_final_text_preview.assert_called_once()

    def browser(self):
        browser = FrameReviewWindow.__new__(FrameReviewWindow)
        browser.owner, browser.session = self.owner, self.session
        browser.tree, browser.window = Mock(), Mock()
        browser.tree.selection.return_value = [name(1)]
        browser.hide_similar = self.owner.hide_similar
        browser._copy_busy = False
        return browser

    def test_frame_rejection_respects_hidden_children_in_both_views(self):
        for hidden in (False, True):
            for view in ("browser", "main"):
                with self.subTest(hidden=hidden, view=view):
                    self.session.path.write_text(json.dumps(family_document()), encoding="utf-8")
                    self.owner.session = self.session = ReviewSession(self.session.path)
                    self.owner.hide_similar.get.return_value = hidden
                    with patch.object(self.owner, "rejection_choice", return_value="reject") as choice:
                        if view == "browser":
                            self.browser().reject()
                        else:
                            self.owner.frame_action("reject")
                    self.assertFalse(self.session.track("text-1")["enabled"])
                    self.assertEqual(self.session.track("text-2")["enabled"], not hidden)
                    self.assertEqual(list(choice.call_args.kwargs["frames"]),
                                     [name(1), name(2)] if hidden else [name(1)])

    def test_frame_overview_reject_everywhere_disables_shared_element(self):
        with patch("video_audio_translator.visual_rejection.choose_rejection", return_value="reject") as popup:
            self.browser().reject()
        self.assertFalse(self.session.track("text-1")["enabled"])
        self.assertFalse(popup.call_args.kwargs["text_elements"])

    def test_frame_overview_hide_all_is_local_for_single_and_multiple_frames(self):
        for selected in ([name(1)], [name(1), name(2)]):
            with self.subTest(selected=selected):
                before = copy.deepcopy(self.session.document)
                browser = self.browser()
                browser.tree.selection.return_value = selected
                browser.refresh = Mock()
                with patch("video_audio_translator.visual_rejection.choose_rejection") as popup:
                    browser.hide_all_in_frames()
                popup.assert_not_called()
                track = self.session.track("text-1")
                self.assertTrue(track["enabled"])
                self.assertFalse(active_at(track, .5))
                self.assertEqual(active_at(track, 1.5), len(selected) == 1)
                self.assertTrue(active_at(track, 2.5))
                browser.refresh.assert_called_once()
                self.assertEqual(len(self.session.undo_stack), 1)
                self.session.undo()
                self.assertEqual(self.session.document["tracks"], before["tracks"])

    def test_unhide_all_restores_only_selected_windows_and_supports_undo(self):
        from video_audio_translator.visual_rejection import all_frame_elements_hidden
        identifiers = [track["id"] for track in self.session.document["tracks"]]
        self.session.decide("text-2", "rejected")
        self.session.hide_in_frames(identifiers, [name(1), name(2)])
        self.assertTrue(all_frame_elements_hidden(self.session.document, [name(1), name(2)]))
        hidden = copy.deepcopy(self.session.document)
        browser = self.browser()
        browser.refresh = Mock()
        browser.unhide_all_in_frames()
        self.assertFalse(all_frame_elements_hidden(self.session.document, [name(1)]))
        self.assertTrue(all_frame_elements_hidden(self.session.document, [name(2)]))
        self.assertTrue(active_at(self.session.track("text-1"), .5))
        self.assertFalse(active_at(self.session.track("text-1"), 1.5))
        self.assertFalse(self.session.track("text-2")["enabled"])
        self.session.undo()
        self.assertEqual(self.session.document["tracks"], hidden["tracks"])

    def test_context_menu_switches_hide_to_unhide_for_all_hidden_selection(self):
        import tkinter as tk
        from types import SimpleNamespace
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        browser = self.browser()
        browser.copy_source, browser.family_parent = None, None
        browser.show_frame = Mock()
        browser.tree.identify_row.return_value = name(1)
        browser.frame_menu = tk.Menu(root, tearoff=False)
        event = SimpleNamespace(y=0, x_root=0, y_root=0)
        with patch.object(tk.Menu, "tk_popup"), patch.object(tk.Menu, "grab_release"):
            browser.context_menu(event)
            self.assertIsNotNone(browser.frame_menu.index("Hide all in this frame"))
            self.session.hide_in_frames([track["id"] for track in self.session.document["tracks"]], [name(1), name(2)])
            browser.context_menu(event)
            self.assertIsNotNone(browser.frame_menu.index("Unhide all elements in this frame"))
            browser.tree.selection.return_value = [name(1), name(2)]
            browser.context_menu(event)
            self.assertIsNotNone(browser.frame_menu.index("Unhide all elements in selected frames"))

    def test_frame_overview_hide_does_not_reject_shared_element(self):
        with patch("video_audio_translator.visual_rejection.choose_rejection", return_value="hide"):
            self.browser().reject()
        self.assertTrue(self.session.track("text-1")["enabled"])
        self.assertTrue(active_at(self.session.track("text-1"), 1.5))

    def test_text_reject_button_cancel_stops_before_editor_read_or_save(self):
        with patch("video_audio_translator.visual_rejection.choose_rejection", return_value="cancel"):
            self.owner.decide("rejected")
        self.assertTrue(self.session.track("text-1")["enabled"])
        self.assertEqual(self.session.undo_stack, [])

    def test_bulk_reject_and_delete_cancel_without_mutations(self):
        with patch("video_audio_translator.visual_rejection.choose_rejection", return_value="cancel"):
            self.owner.bulk_decide("rejected")
            self.owner.exclude_selected()
        self.assertEqual(self.session.undo_stack, [])

    def test_no_warning_when_all_affected_frames_are_in_scope(self):
        with patch("video_audio_translator.visual_rejection.choose_rejection") as popup:
            self.assertEqual(self.owner.rejection_choice(["text-1"], frames=[name(1), name(2), name(3)]), "reject")
        popup.assert_not_called()

    def test_parent_frame_hide_leaves_child_enabled_and_visible(self):
        self.session.path.write_text(json.dumps(family_document()), encoding="utf-8")
        session = ReviewSession(self.session.path)
        self.owner.session = self.session = session
        self.session.hide_in_frames(["text-1"], [name(1)])
        self.assertTrue(session.track("text-1")["enabled"])
        self.assertTrue(session.track("text-2")["enabled"])
        self.assertTrue(active_at(session.track("text-2"), 1.5))
        self.assertEqual(len(session.undo_stack), 1)

    def test_queued_hide_snapshot_is_not_changed_by_a_later_hide(self):
        self.session.enable_background_saves()
        self.addCleanup(self.session.save_queue.shutdown)
        with patch.object(self.session.save_queue, "submit") as submit:
            self.session.hide_in_frames(["text-1"], [name(1)])
            first = submit.call_args.args[0]
            self.session.hide_in_frames(["text-1"], [name(2)])
        self.assertEqual(first["tracks"][0]["hidden_spans"], [{"start": 0, "end": 1}])
        self.assertEqual(self.session.track("text-1")["hidden_spans"], [{"start": 0, "end": 2}])

    def test_main_frame_reject_cancel_preserves_all_elements(self):
        before = copy.deepcopy(self.session.document)
        with patch("video_audio_translator.visual_rejection.choose_rejection", return_value="cancel") as popup:
            self.owner.frame_action("reject")
        self.assertFalse(popup.call_args.kwargs["text_elements"])
        self.assertEqual(self.session.document, before)

    def test_pending_inclusion_exclusion_is_guarded_before_navigation(self):
        self.owner._pending_inclusion = ("text-1", False)
        self.owner.included_var = Mock()
        with patch("video_audio_translator.visual_rejection.choose_rejection", return_value="cancel"):
            self.assertFalse(self.owner.save_edits_before_navigation())
        self.assertEqual(self.session.undo_stack, [])
        with patch("video_audio_translator.visual_rejection.choose_rejection", return_value="hide"):
            self.assertFalse(self.owner.save_edits_before_navigation())
        self.assertIsNone(self.owner._pending_inclusion)
        self.owner.included_var.set.assert_called_once_with(True)
        self.assertTrue(self.session.track("text-1")["enabled"])


if __name__ == "__main__":
    unittest.main()
