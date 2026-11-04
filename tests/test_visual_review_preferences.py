"""View preferences persist per JSON and stay shared between review screens."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewSession, ReviewWindow


class ViewPreferenceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "visual.json"
        self.data = family_document()
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        self.session = ReviewSession(self.path)

    def test_preferences_save_without_an_undo_entry_and_survive_family_undo(self):
        self.session.release_frames_from_parent([name(2)])
        self.session.save_view_settings(show_final_text=True, hide_children=False, labelled=True)
        self.assertEqual(len(self.session.undo_stack), 1)
        self.session.undo()
        restored = ReviewSession(self.path).document
        review = restored["processing"]["visual_review"]
        self.assertTrue(review["show_final_text"])
        self.assertTrue(review["labelled"])
        self.assertFalse(review["hide_children"])
        self.assertEqual(review["similar_frame_groups"], self.data["processing"]["visual_review"]["similar_frame_groups"])
        self.assertEqual(restored["tracks"], self.data["tracks"])

    def test_detail_visibility_survives_undo_and_unrelated_view_updates(self):
        self.session.release_frames_from_parent([name(2)])
        self.session.save_view_settings(show_final_text=False, hide_children=False, show_details=False)
        self.session.save_view_settings(show_final_text=True, hide_children=False)
        self.session.undo()
        review = ReviewSession(self.path).document["processing"]["visual_review"]
        self.assertFalse(review["show_details"])
        self.assertTrue(review["show_final_text"])
        with self.assertRaises(ValueError):
            self.session.save_view_settings(show_final_text=True, hide_children=False, show_details="false")

    def test_failed_save_restores_document_and_invalid_values_are_rejected(self):
        with patch.object(self.session, "_commit", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                self.session.save_view_settings(show_final_text=True, hide_children=False)
        self.assertEqual(self.session.document, self.data)
        with self.assertRaises(ValueError):
            self.session.save_view_settings(show_final_text="true", hide_children=False)

    def test_background_snapshots_do_not_share_mutated_metadata(self):
        self.session.enable_background_saves()
        self.addCleanup(self.session.save_queue.shutdown)
        with patch.object(self.session.save_queue, "submit") as submit:
            self.session.save_view_settings(show_final_text=True, hide_children=True)
            first = submit.call_args.args[0]
            self.session.save_view_settings(show_final_text=False, hide_children=False)
            second = submit.call_args.args[0]
        self.assertTrue(first["processing"]["visual_review"]["show_final_text"])
        self.assertTrue(first["processing"]["visual_review"]["hide_children"])
        self.assertFalse(second["processing"]["visual_review"]["show_final_text"])
        self.assertFalse(second["processing"]["visual_review"]["hide_children"])


class ViewPreferenceWindowTests(unittest.TestCase):
    def test_labelled_persists_per_file_and_restores_after_failed_save(self):
        owner = self.owner
        self.assertFalse(owner.labelled.get())
        self.browser.labelled_box.invoke()
        self.assertTrue(owner.labelled.get())
        self.assertTrue(ReviewSession(self.path).document['processing']['visual_review']['labelled'])
        owner.load(self.path)
        self.assertTrue(owner.labelled.get())
        other = self.path.with_name('other.json')
        other.write_text(json.dumps(family_document()), encoding='utf-8')
        owner.load(other)
        self.assertFalse(owner.labelled.get())
        owner.load(self.path)
        with patch.object(owner.session, '_commit', side_effect=OSError('failed')), \
                patch('tkinter.messagebox.showerror') as error:
            owner.labelled_box.invoke()
        self.assertTrue(owner.labelled.get())
        error.assert_called_once()

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(self.root.destroy)
        self.path = Path(folder.name) / "visual.json"
        data = family_document()
        data["processing"]["visual_review"].update(show_final_text=False, hide_children=False)
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.owner = ReviewWindow(self.root, self.path)
        self.owner.filter_var.set("All")
        self.owner.refresh_list(force=True)
        self.owner.open_frames(name(1))
        self.browser = self.owner._frame_browser

    def test_frame_window_remembers_normal_size_and_position_when_closed(self):
        before = self.path.read_bytes()
        window = self.browser.window
        with patch.object(window, "state", return_value="normal"), \
             patch.object(window, "attributes", return_value=False), \
             patch.object(window, "geometry", return_value="1020x720+47+61"), \
             patch.object(window, "winfo_width", return_value=1020), \
             patch.object(window, "winfo_height", return_value=720):
            self.browser.close()
        self.owner.open_frames(name(1))
        reopened = self.owner._frame_browser
        self.assertIsNot(reopened, self.browser)
        self.assertEqual(reopened._normal_geometry, "1020x720+47+61")
        self.assertEqual(self.path.read_bytes(), before)

    def test_frame_window_restores_maximized_and_fullscreen_state(self):
        self.browser.close()
        self.owner._frame_review_view = {"geometry": "1020x720+47+61", "state": "zoomed", "fullscreen": True}
        with patch("tkinter.Toplevel.state", return_value="normal") as state, \
             patch("tkinter.Toplevel.attributes", return_value=False) as attributes:
            self.owner.open_frames(name(1))
        state.assert_any_call("zoomed")
        attributes.assert_any_call("-fullscreen", True)
        self.assertEqual(self.owner._frame_browser._normal_geometry, "1020x720+47+61")

    def test_fullscreen_and_minimizing_preserve_the_normal_window_geometry(self):
        from types import SimpleNamespace
        browser = self.browser
        browser._normal_geometry = "1020x720+47+61"
        with patch.object(browser.window, "state", return_value="normal"), \
             patch.object(browser.window, "attributes", return_value=True), \
             patch.object(browser.window, "geometry", return_value="1920x1080+0+0"):
            browser.remember_view()
        expected = dict(self.owner._frame_review_view)
        self.assertTrue(expected["fullscreen"])
        self.assertEqual(expected["geometry"], "1020x720+47+61")
        with patch.object(browser.window, "state", return_value="iconic"):
            browser.remember_view()
        self.assertEqual(self.owner._frame_review_view, expected)
        browser.remember_view(SimpleNamespace(widget=browser.tree))
        self.assertEqual(self.owner._frame_review_view, expected)

    def test_details_toggle_persists_per_json_and_preserves_editor_drafts(self):
        self.assertEqual(self.owner.details_button.cget("text"), "Hide details")
        self.owner.editor.insert("end", " unsaved")
        draft = self.owner.editor.get("1.0", "end-1c")
        self.owner.details_button.invoke()
        self.assertFalse(self.owner.show_details.get())
        self.assertEqual(self.owner.metadata.winfo_manager(), "")
        self.assertEqual(self.owner.details_button.cget("text"), "Show details")
        self.assertEqual(self.owner.editor.get("1.0", "end-1c"), draft)
        self.assertFalse(ReviewSession(self.path).document["processing"]["visual_review"]["show_details"])
        self.owner.show_current()  # Navigation must not reveal the details.
        self.assertEqual(self.owner.metadata.winfo_manager(), "")
        self.owner.load(self.path)
        self.assertFalse(self.owner.show_details.get())
        other = self.path.with_name("older-details.json")
        other.write_text(json.dumps(family_document()), encoding="utf-8")
        self.owner.load(other)
        self.assertTrue(self.owner.show_details.get())
        self.owner.load(self.path)
        self.owner.details_button.invoke()
        self.assertTrue(self.owner.show_details.get())
        self.assertEqual(self.owner.metadata.winfo_manager(), "grid")
        self.assertTrue(ReviewSession(self.path).document["processing"]["visual_review"]["show_details"])

    def test_failed_details_save_restores_view_and_footer_is_in_left_pane(self):
        with patch.object(self.owner.session, "_commit", side_effect=OSError("failed")), \
                patch("tkinter.messagebox.showerror") as error:
            self.owner.details_button.invoke()
        self.assertTrue(self.owner.show_details.get())
        self.assertEqual(self.owner.metadata.winfo_manager(), "grid")
        error.assert_called_once()
        self.assertIs(self.owner.footer.master, self.owner.tree.master)
        self.assertIs(self.owner.activity_label.master, self.owner.tree.master)
        self.assertIs(self.owner.review_actions.master, self.owner.tree.master)

    def test_entire_review_footer_stays_beneath_table_inside_left_pane(self):
        self.root.deiconify()
        self.root.geometry("960x680")
        self.root.update()
        left = self.owner.tree.master
        for widget in (self.owner.review_actions, self.owner.footer):
            self.assertIs(widget.master, left)
            self.assertGreaterEqual(widget.winfo_y(), self.owner.tree.winfo_y() + self.owner.tree.winfo_height())
            self.assertLessEqual(widget.winfo_x() + widget.winfo_width(), left.winfo_width())
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)
        for button in descendants(self.owner.review_actions):
            if button.winfo_class() in ("TButton", "TCheckbutton"):
                self.assertTrue(button.winfo_ismapped())
                if button.master is not self.owner.action_group.content:
                    self.assertLessEqual(button.winfo_rootx() + button.winfo_width(), left.winfo_rootx() + left.winfo_width())
        group = self.owner.action_group
        self.assertLessEqual(group.winfo_rootx() + group.winfo_width(), left.winfo_rootx() + left.winfo_width())

    def test_navigation_and_horizontal_action_order_stay_in_left_panel(self):
        self.root.deiconify()
        self.root.geometry("1560x850")
        self.root.update()
        owner = self.owner
        previous, next_button = owner.previous_button, owner.next_button
        self.assertLess(previous.winfo_rootx(), next_button.winfo_rootx())
        self.assertEqual(previous.winfo_rooty(), next_button.winfo_rooty())
        actions = (owner.reject_similar_button, owner.save_selected_button, owner.save_similar_button, owner.accept_button)
        self.assertEqual(len({button.winfo_rooty() for button in actions}), 1)
        self.assertEqual([button.winfo_rootx() for button in actions],
                         sorted(button.winfo_rootx() for button in actions))
        group = owner.action_group
        self.assertEqual(group.scrollbar.winfo_manager(), "grid" if group.canvas.xview()[1] - group.canvas.xview()[0] < 1 else "")
        # Extra actions may overflow even at this window width (font/DPI dependent).
        if group.scrollbar.winfo_manager():
            self.assertGreater(group.content.winfo_width(), group.canvas.winfo_width())
        else:
            self.assertAlmostEqual(owner.accept_button.winfo_rootx() + owner.accept_button.winfo_width(),
                                   group.winfo_rootx() + group.winfo_width(), delta=1)
        self.assertAlmostEqual(owner.previous_frame_button.winfo_rootx(), owner.review_actions.winfo_rootx(), delta=1)
        # Smaller panes scroll only this container; no vertical action stacking.
        self.root.geometry("960x680")
        self.root.update()
        self.assertEqual(group.scrollbar.winfo_manager(), "grid")
        self.assertLess(group.canvas.xview()[0], 1)
        self.assertAlmostEqual(group.canvas.xview()[1], 1)
        group.canvas.xview_moveto(0)
        self.root.update()
        self.assertAlmostEqual(group.canvas.xview()[0], 0)
        self.assertEqual(len({button.winfo_rooty() for button in actions}), 1)
        left = owner.tree.master
        self.assertLessEqual(group.winfo_rootx() + group.winfo_width(), left.winfo_rootx() + left.winfo_width())

    def test_show_final_text_is_shared_saved_and_preserves_unsaved_editor_text(self):
        self.assertIs(self.browser.show_final_text, self.owner.show_final_text)
        self.owner.editor.insert("end", " unsaved")
        edited = self.owner.editor.get("1.0", "end-1c")
        self.browser.show_final_text_box.invoke()
        self.assertTrue(self.owner.show_final_text.get())
        self.assertTrue(ReviewSession(self.path).document["processing"]["visual_review"]["show_final_text"])
        self.owner.show_final_text_box.invoke()
        self.assertFalse(self.browser.show_final_text.get())
        self.assertFalse(ReviewSession(self.path).document["processing"]["visual_review"]["show_final_text"])
        self.assertEqual(self.owner.editor.get("1.0", "end-1c"), edited)

    def test_hide_children_refreshes_both_screens_and_survives_reopening_frames(self):
        self.assertIs(self.browser.hide_similar, self.owner.hide_similar)
        self.owner.hide_children_box.invoke()
        self.assertTrue(self.browser.hide_similar.get())
        self.assertFalse(self.browser.tree.exists(name(2)))
        self.assertFalse(self.owner.tree.exists("text-2"))
        self.assertTrue(ReviewSession(self.path).document["processing"]["visual_review"]["hide_children"])
        self.browser.window.destroy()
        self.owner.open_frames(name(1))
        browser = self.owner._frame_browser
        self.assertTrue(browser.hide_similar.get())
        browser.hide_children_box.invoke()
        self.assertFalse(self.owner.hide_similar.get())
        self.assertTrue(self.owner.tree.exists("text-2"))
        self.assertTrue(browser.tree.exists(name(2)))
        self.assertFalse(ReviewSession(self.path).document["processing"]["visual_review"]["hide_children"])

    def test_loading_json_restores_its_own_values_and_older_json_uses_memory(self):
        self.owner.show_final_text_box.invoke()
        self.owner.hide_children_box.invoke()
        other = self.path.with_name("other.json")
        data = family_document()
        data["processing"]["visual_review"].update(show_final_text=False, hide_children=False)
        other.write_text(json.dumps(data), encoding="utf-8")
        self.owner.load(other)
        self.assertFalse(self.owner.show_final_text.get())
        self.assertFalse(self.owner.hide_similar.get())
        self.owner.load(self.path)
        self.assertTrue(self.owner.show_final_text.get())
        self.assertTrue(self.owner.hide_similar.get())
        older = self.path.with_name("older.json")
        older.write_text(json.dumps(family_document()), encoding="utf-8")
        self.owner.load(older)
        self.assertTrue(self.owner.show_final_text.get())
        self.assertTrue(self.owner.hide_similar.get())

    def test_failed_preference_save_reverts_shared_checkbox(self):
        with patch.object(self.owner.session, "_commit", side_effect=OSError("failed")), \
                patch("tkinter.messagebox.showerror") as error:
            self.browser.show_final_text_box.invoke()
        self.assertFalse(self.owner.show_final_text.get())
        self.assertFalse(self.browser.show_final_text.get())
        error.assert_called_once()

    def test_explicit_child_navigation_preserves_saved_hide_children_preference(self):
        self.owner.hide_children_box.invoke()
        self.assertTrue(self.owner.hide_similar.get())
        self.browser.focus_frame(name(2))
        self.assertTrue(self.owner.hide_similar.get())
        self.assertTrue(self.browser.tree.exists(name(2)))
        self.assertTrue(ReviewSession(self.path).document["processing"]["visual_review"]["hide_children"])

    def test_child_marker_omits_parent_number_already_in_family_column(self):
        label = self.browser.tree.set(name(2), "name")
        self.assertIn("[child]", label)
        self.assertNotIn("CHILD OF", label)
        self.assertEqual(self.browser.tree.set(name(2), "family"), Path(name(1)).stem)
        self.assertIn("[parent · 1 children]", self.browser.tree.set(name(1), "name"))


if __name__ == "__main__":
    unittest.main()
