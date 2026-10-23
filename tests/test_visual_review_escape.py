"""Escape cancels pending review modes without writing or losing editor drafts."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewWindow


class ReviewEscapeTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.root.destroy)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"review.json"
        self.path.write_text(json.dumps(family_document()), encoding="utf-8")
        self.original_bytes = self.path.read_bytes()
        self.owner = ReviewWindow(self.root, self.path)
        self.owner.filter_var.set("All")
        self.owner.refresh_list(force=True)
        self.root.update()

    def escape(self, widget):
        widget.focus_force()
        self.root.update()
        widget.event_generate("<KeyPress-Escape>")
        self.root.update()

    def browser(self):
        self.owner.open_frames(name(1))
        browser = self.owner._frame_browser
        browser.tree.focus(name(1))
        browser.tree.selection_set(name(1))
        self.root.update()
        return browser

    def test_escape_from_editor_cancels_text_copy_and_preserves_draft(self):
        self.owner.start_copy_selected_texts()
        self.assertIsNotNone(self.owner._copy_text_source)
        self.owner.editor.insert("end", " unsaved draft")
        draft = self.owner.editor.get("1.0", "end-1c")
        self.escape(self.owner.editor)
        self.assertIsNone(self.owner._copy_text_source)
        self.assertEqual(self.owner.copy_text_button.winfo_manager(), "")
        self.assertEqual(self.owner.editor.get("1.0", "end-1c"), draft)
        self.assertEqual(self.path.read_bytes(), self.original_bytes)
        self.assertTrue(self.root.winfo_exists())
        self.escape(self.owner.editor)  # Idle Escape is harmless.
        self.assertTrue(self.root.winfo_exists())

    def test_save_selected_keeps_search_results_until_cancel(self):
        owner = self.owner
        owner.search.set("Alpha")
        owner.refresh_list(force=True)
        before = owner.tree.get_children()
        source = owner.identifier
        owner._context_track_id = "text-8"  # Button uses the current editor.
        owner.editor.delete("1.0", "end")
        owner.editor.insert("1.0", "Corrected wording")
        owner.save_selected_button.invoke()
        self.assertEqual(owner._copy_text_source, source)
        self.assertEqual(owner.session.track(source)["text"], "Corrected wording")
        self.assertEqual(owner.tree.get_children(), before)
        owner.refresh_list(force=True)  # Background save notifications cannot prune rows.
        owner.refresh_after_decision([source])
        self.assertEqual(owner.tree.get_children(), before)
        self.assertFalse(owner.dirty())
        owner.cancel_copy_selected_texts()
        self.assertNotIn(source, owner.tree.get_children())

    def test_copy_filter_change_rebuilds_then_freezes_and_success_exits(self):
        owner = self.owner
        owner.start_copy_selected_texts()
        source = owner._copy_text_source
        owner.search.set("text-3")
        owner.root.after_cancel(owner._search_refresh_job)
        owner._run_search_refresh()
        self.assertEqual(owner.tree.get_children(), ("text-3",))
        owner.refresh_list(force=True)
        self.assertEqual(owner.tree.get_children(), ("text-3",))
        owner.tree.selection_set("text-3")
        owner.copy_to_selected_texts()
        self.assertIsNone(owner._copy_text_source)
        self.assertEqual(owner.session.track("text-3")["text"], owner.session.track(source)["text"])

    def test_copy_context_menu_preserves_source_and_selected_destinations(self):
        owner = self.owner
        owner.start_copy_selected_texts()
        source = owner._copy_text_source
        selected = ("text-3", "text-6")
        owner.tree.selection_set(selected)
        with patch.object(owner.tree, "identify_row", return_value="text-3"), \
                patch.object(owner.copy_text_menu, "tk_popup") as popup, \
                patch.object(owner.menu, "tk_popup") as normal_popup:
            owner.context_menu(SimpleNamespace(y=0, x_root=10, y_root=20))
        popup.assert_called_once_with(10, 20)
        normal_popup.assert_not_called()
        self.assertEqual(owner.copy_text_menu.index("end"), 1)
        self.assertEqual([owner.copy_text_menu.entrycget(i, "label") for i in range(2)],
                         ["Copy to selected", "cancel copy"])
        self.assertEqual(owner._copy_text_source, source)
        self.assertEqual(set(owner.tree.selection()), set(selected))
        owner.copy_text_menu.invoke("Copy to selected")
        self.assertIsNone(owner._copy_text_source)
        for identifier in selected:
            self.assertEqual(owner.session.track(identifier)["text"], owner.session.track(source)["text"])

    def test_copy_context_menu_cancel_restores_normal_menu_without_saving(self):
        owner = self.owner
        owner.start_copy_selected_texts()
        owner.copy_text_menu.invoke("cancel copy")
        self.assertIsNone(owner._copy_text_source)
        self.assertEqual(self.path.read_bytes(), self.original_bytes)
        with patch.object(owner.tree, "identify_row", return_value=owner.identifier), \
                patch.object(owner.copy_text_menu, "tk_popup") as copy_popup, \
                patch.object(owner.menu, "tk_popup") as normal_popup:
            owner.context_menu(SimpleNamespace(y=0, x_root=10, y_root=20))
        normal_popup.assert_called_once_with(10, 20)
        copy_popup.assert_not_called()

    def test_save_selected_failure_does_not_enter_copy_mode(self):
        with patch.object(self.owner.session, "decide_editors", side_effect=OSError("save failed")), \
                patch("tkinter.messagebox.showerror") as error:
            self.owner.save_selected_button.invoke()
        error.assert_called_once()
        self.assertIsNone(self.owner._copy_text_source)
        self.assertEqual(self.owner.copy_text_button.winfo_manager(), "")

    def test_save_selected_preserves_needs_review_rows_until_filter_action(self):
        owner = self.owner
        for track in owner.session.document["tracks"]:
            track.update(reviewed=False, review_status="pending", review_reasons=["low_confidence"])
        owner.filter_var.set("Needs review")
        owner.refresh_list(force=True)
        before = owner.tree.get_children()
        source = owner.identifier
        owner.save_selected_button.invoke()
        self.assertEqual(owner.tree.get_children(), before)
        owner.refresh_after_decision([source])
        self.assertEqual(owner.tree.get_children(), before)
        owner.filter_box.event_generate("<<ComboboxSelected>>")
        self.assertNotIn(source, owner.tree.get_children())
        self.assertEqual(owner._copy_text_source, source)

    def test_escape_cancels_frame_copy_and_family_selection_without_saving(self):
        browser = self.browser()
        browser.start_copy_mode()
        self.assertIsNotNone(browser.copy_source)
        self.escape(browser.tree)
        self.assertIsNone(browser.copy_source)
        self.assertEqual(browser.copy_button.winfo_manager(), "")
        browser.start_family_selection()
        self.assertIsNotNone(browser.family_parent)
        self.escape(browser.tree)
        self.assertIsNone(browser.family_parent)
        self.assertEqual(browser.declare_children_button.winfo_manager(), "")
        self.assertTrue(browser.window.winfo_exists())
        self.assertEqual(self.path.read_bytes(), self.original_bytes)

    def test_escape_leaves_similar_frames_and_family_views(self):
        browser = self.browser()
        browser.similar_only.set(True)
        browser.similar_names = {name(1)}
        self.escape(browser.tree)
        self.assertFalse(browser.similar_only.get())
        self.assertIsNone(browser.similar_names)
        browser.family_filter = name(1)
        self.escape(browser.tree)
        self.assertIsNone(browser.family_filter)
        self.assertEqual(self.path.read_bytes(), self.original_bytes)

    def test_escape_does_not_interrupt_a_submitted_transfer(self):
        browser = self.browser()
        browser._copy_busy = True
        with patch.object(browser, "cancel_copy_mode") as cancel:
            self.escape(browser.tree)
        cancel.assert_not_called()
        browser._copy_busy = False
