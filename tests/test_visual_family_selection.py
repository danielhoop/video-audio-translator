"""Explicit family selection merges parents atomically and keeps a frozen parent."""

import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.visual_frame_similarity import frame_parent_map
from video_audio_translator.visual_review import ReviewSession, ReviewWindow
from video_audio_translator.video_translation import validate_visual


def name(index):
    return f"sample-{index:06d}.jpg"


def family_document():
    data = fixture()
    template = data["tracks"][0]
    data["tracks"] = []
    data["source"]["duration"] = 8
    for index in range(1, 9):
        track = copy.deepcopy(template)
        track.update(id=f"text-{index}", start=index - 1, end=index,
                     review_image=name(index), review_frame={"image": name(index), "timestamp": index - 1},
                     observations=[{"timestamp": index - 1, "sample_image": name(index),
                                    "raw_text": "Alpha", "bbox": track["bbox"]}])
        data["tracks"].append(track)
    data["processing"]["visual_review"] = {"similar_frame_groups": [
        {"parent_frame": name(1), "family_id": name(1), "child_frames": [name(2)],
         "similar_frames": [name(1), name(2)], "settings": {"position_percent": 3}},
        {"parent_frame": name(3), "child_frames": [name(4), name(5)]},
        {"parent_frame": name(6), "child_frames": [name(7), name(8)]}]}
    # These fixtures exercise independent static matching, not dynamic chains.
    for group in data["processing"]["visual_review"]["similar_frame_groups"]:
        group.setdefault("settings", {})["family_builder"] = "static"
    return data


class FamilyAssignmentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "visual.json"
        self.data = family_document()
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        self.session = ReviewSession(self.path)

    def test_absorbs_parent_children_preserves_siblings_and_undoes_entire_batch(self):
        count = self.session.declare_frame_children(name(1), [name(3), name(7), name(3), name(1)])
        children, parents = frame_parent_map(self.session.document)
        self.assertEqual(count, 5)
        self.assertEqual(set(parents[name(1)]), {name(i) for i in (2, 3, 4, 5, 7)})
        self.assertEqual(parents[name(6)], [name(8)])
        self.assertNotIn(name(3), parents)
        self.assertEqual(children[name(7)], name(1))
        for index in (1, 6, 8):
            self.assertEqual(self.session.track(f"text-{index}"), self.data["tracks"][index - 1])
        for index in (2, 3, 4, 5, 7):
            self.assertEqual(self.session.track(f"text-{index}")["review_history"][-1]["source_track_id"], "text-1")
        validate_visual(self.session.document)
        self.assertEqual(json.loads(self.path.read_text()), self.session.document)
        self.assertEqual(len(self.session.undo_stack), 1)
        self.session.undo()
        self.assertEqual(self.session.document, self.data)

    def test_child_can_become_parent_of_its_former_parent_without_a_cycle(self):
        self.session.declare_frame_children(name(4), [name(3)])
        children, parents = frame_parent_map(self.session.document)
        self.assertEqual(set(parents[name(4)]), {name(3), name(5)})
        self.assertNotIn(name(4), children)
        self.assertNotIn(name(3), parents)
        validate_visual(self.session.document)

    def test_invalid_selection_and_failed_save_preserve_family_metadata(self):
        original_bytes = self.path.read_bytes()
        for selection in ([name(1)], ["missing.jpg"]):
            with self.assertRaises(ValueError):
                self.session.declare_frame_children(name(1), selection)
        with patch.object(self.session, "_commit", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                self.session.declare_frame_children(name(1), [name(3)])
        self.assertEqual(self.session.document, self.data)
        self.assertEqual(self.path.read_bytes(), original_bytes)
        self.assertFalse(self.session.undo_stack)

    def test_background_save_persists_one_family_transaction(self):
        self.session.document["tracks"][0].update(text="Curated parent", done=True)
        self.session.enable_background_saves()
        self.addCleanup(self.session.save_queue.shutdown)
        self.session.declare_frame_children(name(1), [name(3)])
        self.session.save_queue.executor.submit(lambda: None).result(timeout=5)
        self.assertIsNone(self.session.save_queue.error)
        saved = json.loads(self.path.read_text())
        self.assertEqual(set(frame_parent_map(saved)[1][name(1)]), {name(i) for i in (2, 3, 4, 5)})
        for index in (2, 3, 4, 5):
            self.assertEqual(saved["tracks"][index - 1]["text"], "Curated parent")
            self.assertTrue(saved["tracks"][index - 1]["done"])
        self.assertEqual(len(self.session.undo_stack), 1)
        self.session.undo()
        self.session.save_queue.executor.submit(lambda: None).result(timeout=5)
        restored = json.loads(self.path.read_text())
        self.assertEqual(restored["processing"]["visual_review"], self.data["processing"]["visual_review"])
        self.assertEqual(restored["tracks"][3], self.data["tracks"][3])

    def test_declaration_propagates_attributes_to_every_matching_child_and_undo_restores_both(self):
        data = copy.deepcopy(self.data)
        data.update(stage="translated", target_language="en")
        for track in data["tracks"]:
            track.update(translated_text="Old target", translation_status="translated")
        parent = data["tracks"][0]
        parent.update(text="Corrected parent", translated_text="Final translation", enabled=False,
                      reviewed=True, done=True, review_status="rejected", rotation=90,
                      style={"background": [20, 30, 40], "foreground": [240, 240, 240]})
        data["tracks"][1]["bbox"] = [12, 20, 92, 50]  # Within the child-position tolerance.
        data["tracks"][2]["bbox"] = [300, 20, 380, 50]  # Unmatched parent of children 4 and 5.
        for track in data["tracks"][1:3]:
            x0, y0, x1, y1 = track["bbox"]
            track["polygon"] = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.session = ReviewSession(self.path)
        self.session.declare_frame_children(name(1), [name(3)])
        fields = ("text", "translated_text", "translation_status", "enabled", "reviewed", "done",
                  "review_status", "bbox", "polygon", "rotation", "line_count")
        for index in (2, 4, 5):
            target = self.session.track(f"text-{index}")
            for field in fields:
                self.assertEqual(target[field], parent[field])
            self.assertEqual(target["style"], data["tracks"][index - 1]["style"])
            for field in ("id", "start", "end", "raw_text", "confidence", "observations", "review_frame"):
                self.assertEqual(target[field], data["tracks"][index - 1][field])
        self.assertEqual(self.session.track("text-3"), data["tracks"][2])
        self.assertEqual(self.session.track("text-6"), data["tracks"][5])
        self.assertEqual(len(self.session.undo_stack), 1)
        self.session.undo()
        self.assertEqual(self.session.document, data)

    def test_declaration_uses_child_matching_independently_of_frame_copy_matching(self):
        data = copy.deepcopy(self.data)
        review = data["processing"]["visual_review"]
        review["child_track_matching"] = dict(exact_text=True, position=False, operator="And", position_percent=0)
        review["frame_region_matching"] = dict(exact_text=False, position=True, operator="And", position_percent=0)
        data["tracks"][0]["text"] = "Corrected parent"
        data["tracks"][1]["observations"][0]["raw_text"] = "Different OCR"
        data["tracks"][2]["bbox"] = [300, 20, 380, 50]
        data["tracks"][2]["polygon"] = [[300, 20], [380, 20], [380, 50], [300, 50]]
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.session = ReviewSession(self.path)
        self.session.declare_frame_children(name(1), [name(3)])
        self.assertEqual(self.session.track("text-2"), data["tracks"][1])
        self.assertEqual(self.session.track("text-3")["text"], "Corrected parent")
        self.assertEqual(self.session.track("text-3")["bbox"], data["tracks"][0]["bbox"])

    def test_redeclaring_existing_child_still_synchronizes_attributes(self):
        self.session.document["tracks"][0]["text"] = "Corrected parent"
        self.session.declare_frame_children(name(1), [name(2)])
        self.assertEqual(self.session.track("text-2")["text"], "Corrected parent")

    def test_release_selected_children_across_families_is_one_undoable_change(self):
        count = self.session.release_frames_from_parent([name(2), name(4), name(6), name(4)])
        self.assertEqual(count, 2)
        children, parents = frame_parent_map(self.session.document)
        self.assertNotIn(name(2), children)
        self.assertNotIn(name(4), children)
        self.assertNotIn(name(1), parents)
        self.assertEqual(parents[name(3)], [name(5)])
        self.assertEqual(parents[name(6)], [name(7), name(8)])
        self.assertEqual(self.session.document["tracks"], self.data["tracks"])
        self.assertEqual(len(self.session.undo_stack), 1)
        validate_visual(self.session.document)
        self.session.undo()
        self.assertEqual(self.session.document, self.data)

    def test_declaration_and_later_parent_edits_preserve_each_childs_sampled_colors(self):
        for index, track in enumerate(self.session.document["tracks"], 1):
            track["style"]["background"] = [index * 20, index * 10, index * 5]
        original_styles = {track["id"]: copy.deepcopy(track["style"]) for track in self.session.document["tracks"]}
        self.session.declare_frame_children(name(1), [name(3)])
        self.session.decide("text-1", "accepted", "Corrected parent")
        for index in (2, 3, 4, 5):
            target = self.session.track(f"text-{index}")
            self.assertEqual(target["text"], "Corrected parent")
            self.assertEqual(target["style"], original_styles[target["id"]])

    def test_explicit_full_layout_copy_to_child_preserves_its_style_and_undo(self):
        from video_audio_translator.visual_transfer import frames_for_transfer, frame_regions
        self.session.track("text-3")["style"]["background"] = [80, 100, 120]
        self.session.declare_frame_children(name(1), [name(3)])
        self.session.track("text-1")["text"] = "New parent text"
        before = copy.deepcopy(self.session.document)
        frames = {frame["name"]: frame for frame in frames_for_transfer(self.session.document)}
        sources = frame_regions(self.session.document, frames[name(1)])
        self.session.transfer_frames(sources, [frames[name(3)]], "replace_layout")
        from video_audio_translator.visual_timeline import active_at
        self.assertTrue(active_at(self.session.track("text-1"), 2))
        self.assertEqual(self.session.track("text-1")["text"], "New parent text")
        self.assertTrue(self.session.track("text-3")["copy_backup"])
        self.assertEqual(self.session.track("text-3")["style"]["background"], [80, 100, 120])
        self.session.undo()
        self.assertEqual(self.session.document, before)

    def test_repeated_hard_copy_is_a_noop_and_preserves_child_background(self):
        from video_audio_translator.visual_transfer import frames_for_transfer, frame_regions
        self.session.track("text-3")["style"]["background"] = [80, 100, 120]
        self.session.declare_frame_children(name(1), [name(3)])
        frames = {frame["name"]: frame for frame in frames_for_transfer(self.session.document)}
        sources = frame_regions(self.session.document, frames[name(1)])
        self.session.transfer_frames(sources, [frames[name(3)]], "replace_layout")
        before = copy.deepcopy(self.session.document)
        sources = frame_regions(self.session.document, frames[name(1)])
        count = self.session.transfer_frames(sources, [frames[name(3)]], "replace_layout")
        self.assertEqual(count, 0)
        self.assertEqual(self.session.document, before)
        self.assertEqual(self.session.track("text-3")["style"]["background"], [80, 100, 120])


class FamilySelectionWindowTests(unittest.TestCase):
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
        self.data = family_document()
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        self.owner = ReviewWindow(self.root, self.path)
        self.addCleanup(self.finish_background_saves)
        self.owner.open_frames()
        self.browser = self.owner._frame_browser
        self.browser.tree.selection_set(name(1))
        self.browser.tree.focus(name(1))

    def finish_background_saves(self):
        if self.owner.session.save_queue:
            self.owner.session.save_queue.shutdown()

    def wait_for_declaration(self):
        deadline = time.monotonic() + 10
        while self.browser._copy_busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.005)
        self.assertFalse(self.browser._copy_busy)

    def test_modifier_clicks_preview_child_without_changing_parent_or_range_anchor(self):
        browser = self.browser
        browser.hide_similar.set(False)
        browser.refresh()
        browser.tree.selection_set(name(1))
        browser.tree.focus(name(1))
        browser.start_family_selection()
        browser.window.update()

        def click(index, state):
            browser.tree.see(name(index))
            browser.window.update()
            x, y, width, height = browser.tree.bbox(name(index))
            browser.tree.event_generate("<ButtonPress-1>", x=x + 20, y=y + height // 2, state=state)
            browser.window.update()
            browser.tree.event_generate("<ButtonRelease-1>", x=x + 20, y=y + height // 2, state=state)
            deadline = time.monotonic() + 2
            while name(index) not in browser.caption.cget("text") and time.monotonic() < deadline:
                browser.window.update()
                time.sleep(.01)
            self.assertIn(name(index), browser.caption.cget("text"))
            self.assertEqual(browser.family_parent, (self.owner.session, name(1)))
            self.assertEqual(browser.tree.focus(), name(1))

        click(5, 0x0004)  # Ctrl adds a child while retaining the range anchor.
        self.assertEqual(set(browser.tree.selection()), {name(1), name(5)})
        browser.tree.selection_set(name(1))
        click(3, 0x0001)
        self.assertEqual(set(browser.tree.selection()), {name(i) for i in (1, 2, 3)})
        click(4, 0x0001)
        self.assertEqual(set(browser.tree.selection()), {name(i) for i in (1, 2, 3, 4)})

    def test_parent_stays_highlighted_buttons_are_adjacent_and_declaration_merges_children(self):
        browser = self.browser
        browser.frame_menu.invoke("Select children for parent")
        self.assertEqual(browser.family_parent, (self.owner.session, name(1)))
        self.assertEqual(browser.family_notice.winfo_manager(), "grid")
        buttons = browser.declare_children_button.master.pack_slaves()
        self.assertEqual(buttons.index(browser.cancel_family_button), buttons.index(browser.declare_children_button) + 1)
        self.assertFalse(browser.copy_button.winfo_manager())
        browser.tree.selection_set(name(3))
        browser.tree.focus(name(3))
        browser.refresh()
        self.assertIn("[FAMILY PARENT]", browser.tree.set(name(1), "name"))
        self.assertEqual(browser.tree.item(name(1), "tags"), ("copy-source", "parent"))
        browser.declare_children_button.invoke()
        self.wait_for_declaration()
        self.assertEqual(set(frame_parent_map(self.owner.session.document)[1][name(1)]),
                         {name(i) for i in (2, 3, 4, 5)})
        self.assertIsNone(browser.family_parent)
        self.assertFalse(browser.declare_children_button.winfo_manager())
        self.assertFalse(browser.cancel_family_button.winfo_manager())
        self.assertEqual(browser.tree.focus(), name(1))

    def test_regroup_button_is_bottom_left_and_hidden_during_copy_and_family_selection(self):
        browser = self.browser
        self.assertEqual(browser.regroup_button.winfo_manager(), "pack")
        self.assertEqual(browser.regroup_button.pack_info()["side"], "left")
        browser.start_copy_mode()
        self.assertFalse(browser.regroup_button.winfo_manager())
        browser.cancel_copy_mode()
        self.assertEqual(browser.regroup_button.winfo_manager(), "pack")
        browser.start_family_selection()
        self.assertFalse(browser.regroup_button.winfo_manager())
        browser.cancel_family_selection()
        self.assertEqual(browser.regroup_button.winfo_manager(), "pack")

    def test_cancel_and_switching_modes_do_not_save_anything(self):
        browser = self.browser
        before = self.path.read_bytes()
        browser.start_family_selection()
        browser.tree.selection_set(name(3))
        browser.cancel_family_button.invoke()
        self.assertEqual(self.path.read_bytes(), before)
        browser.start_family_selection()
        browser.start_copy_mode()
        self.assertIsNone(browser.family_parent)
        self.assertFalse(browser.declare_children_button.winfo_manager())
        self.assertEqual(browser.copy_button.winfo_manager(), "pack")
        browser.start_family_selection()
        self.assertIsNone(browser.copy_source)
        self.assertFalse(browser.copy_button.winfo_manager())
        self.assertEqual(browser.declare_children_button.winfo_manager(), "pack")
        self.assertEqual(self.path.read_bytes(), before)

    def test_empty_selection_or_failed_declaration_keeps_mode_open(self):
        browser = self.browser
        browser.start_family_selection()
        browser.declare_children()
        self.assertIsNotNone(browser.family_parent)
        self.assertFalse(self.owner.session.undo_stack)
        browser.tree.selection_set(name(3))
        with patch.object(ReviewSession, "prepare_frame_children", side_effect=OSError("failed")), \
                patch("tkinter.messagebox.showerror") as error:
            browser.declare_children()
            self.wait_for_declaration()
        error.assert_called_once()
        self.assertIsNotNone(browser.family_parent)
        self.assertEqual(browser.declare_children_button.winfo_manager(), "pack")
        self.assertEqual(browser.frame_menu.entrycget("Set as parent within family", "label"),
                         "Set as parent within family")

    def test_family_context_menu_declares_selected_children_using_button_action(self):
        browser = self.browser
        browser.start_family_selection()
        selected = (name(3), name(6))
        browser.tree.selection_set(selected)
        with patch.object(browser.tree, "identify_row", return_value=name(3)), \
                patch.object(browser.family_menu, "tk_popup") as family_popup, \
                patch.object(browser.frame_menu, "tk_popup") as normal_popup:
            self.assertEqual(browser.context_menu(SimpleNamespace(y=0, x_root=10, y_root=20)), "break")
        family_popup.assert_called_once_with(10, 20)
        normal_popup.assert_not_called()
        self.assertEqual(browser.family_menu.index("end"), 1)
        self.assertEqual([browser.family_menu.entrycget(i, "label") for i in range(2)],
                         ["Declare children", "Cancel family selection"])
        self.assertEqual(set(browser.tree.selection()), set(selected))
        browser.family_menu.invoke("Declare children")
        self.wait_for_declaration()
        self.assertIsNone(browser.family_parent)
        children, _ = frame_parent_map(self.owner.session.document)
        self.assertEqual(children[name(3)], name(1))
        self.assertEqual(children[name(6)], name(1))
        self.assertEqual(len(self.owner.session.undo_stack), 1)

    def test_family_context_menu_cancel_keeps_document_and_restores_normal_menu(self):
        browser = self.browser
        before = self.path.read_bytes()
        browser.start_family_selection()
        browser.family_menu.invoke("Cancel family selection")
        self.assertIsNone(browser.family_parent)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(browser.declare_children_button.winfo_manager())
        with patch.object(browser.tree, "identify_row", return_value=name(1)), \
                patch.object(browser.family_menu, "tk_popup") as family_popup, \
                patch.object(browser.frame_menu, "tk_popup") as normal_popup:
            browser.context_menu(SimpleNamespace(y=0, x_root=10, y_root=20))
        normal_popup.assert_called_once_with(10, 20)
        family_popup.assert_not_called()

    def test_context_menu_updates_family_actions_after_new_command_is_inserted(self):
        browser = self.browser
        browser.hide_similar.set(False)
        browser.refresh()
        for frame, promote, release in ((name(1), False, True), (name(2), True, False), (name(1), False, True)):
            with patch.object(browser.tree, "identify_row", return_value=frame), \
                    patch.object(browser.frame_menu, "tk_popup"):
                browser.context_menu(SimpleNamespace(y=0, x_root=0, y_root=0))
            labels = {browser.frame_menu.entrycget(i, "label")
                      for i in range(browser.frame_menu.index("end") + 1)
                      if browser.frame_menu.type(i) != "separator"}
            self.assertEqual("Set as parent within family" in labels, promote)
            self.assertEqual("Release all children" in labels, release)
            self.assertEqual("Jump to parent" in labels, promote)
            self.assertEqual(browser.frame_menu.entrycget("Select children for parent", "state"), "normal")

    def test_release_menu_uses_entire_selection_even_when_focused_frame_is_a_parent(self):
        browser = self.browser
        browser.hide_similar.set(False)
        browser.refresh()
        selected = (name(2), name(4), name(6))
        browser.tree.selection_set(selected)
        with patch.object(browser.tree, "identify_row", return_value=name(6)), \
                patch.object(browser.frame_menu, "tk_popup"):
            browser.context_menu(SimpleNamespace(y=0, x_root=0, y_root=0))
        self.assertEqual(browser.frame_menu.entrycget("Release from parent", "state"), "normal")
        browser.frame_menu.invoke("Release from parent")
        children, parents = frame_parent_map(self.owner.session.document)
        self.assertNotIn(name(2), children)
        self.assertNotIn(name(4), children)
        self.assertEqual(parents[name(6)], [name(7), name(8)])
        self.assertEqual(len(self.owner.session.undo_stack), 1)
        self.owner.session.undo()
        self.assertEqual(self.owner.session.document, self.data)

    def test_rejects_parent_and_children_after_warning_and_footer_undo_restores_batch(self):
        browser = self.browser
        with patch("video_audio_translator.visual_review.confirm_with_scrollable_list") as confirm, \
                patch("tkinter.messagebox.askyesno") as ask, \
                patch("video_audio_translator.visual_rejection.choose_rejection", return_value="reject") as warning:
            browser.reject()
        warning.assert_not_called()
        confirm.assert_not_called()
        ask.assert_not_called()
        self.assertFalse(self.owner.session.track("text-1")["enabled"])
        self.assertFalse(self.owner.session.track("text-2")["enabled"])
        self.assertTrue(self.owner.session.track("text-3")["enabled"])
        self.assertEqual(len(self.owner.session.undo_stack), 1)
        footer = browser.undo_button.master
        close = next(button for button in footer.pack_slaves() if button.cget("text") == "Close")
        self.assertEqual(browser.undo_button.pack_info()["side"], "right")
        self.assertEqual(close.pack_info()["side"], "right")
        self.assertEqual(footer.pack_slaves().index(browser.undo_button), footer.pack_slaves().index(close) + 1)
        browser.undo_button.invoke()
        self.assertEqual(self.owner.session.document, self.data)

    def test_main_review_frame_rejection_warns_about_unselected_family_frames(self):
        self.owner.filter_var.set("All")
        self.owner.hide_similar.set(False)
        self.owner.refresh_list(force=True)
        self.owner._context_track_id = "text-1"
        self.owner.tree.selection_set("text-1")
        with patch("video_audio_translator.visual_review.confirm_with_scrollable_list") as confirm, \
                patch("tkinter.messagebox.askyesno") as ask, \
                patch("video_audio_translator.visual_rejection.choose_rejection", return_value="reject") as warning:
            self.owner.frame_action("reject")
        warning.assert_not_called()
        confirm.assert_not_called()
        ask.assert_not_called()
        self.assertFalse(self.owner.session.track("text-1")["enabled"])
        self.assertTrue(self.owner.session.track("text-2")["enabled"])
        self.owner._frame_browser.undo_button.invoke()
        self.assertEqual(self.owner.session.document, self.data)

    def test_view_family_clears_text_search_for_grouped_and_ungrouped_frames(self):
        self.owner.filter_var.set("All")
        self.owner.hide_similar.set(False)
        self.owner.search.set(name(2))
        self.owner.refresh_list(force=True)
        self.owner._context_track_id = "text-2"
        self.owner.frame_action("family")
        self.assertEqual(self.owner.search.get(), "")
        self.assertEqual(self.owner.family_filter, name(1))
        self.assertEqual(set(self.owner.tree.get_children()), {"text-1", "text-2"})
        self.owner.session.release_frame_from_parent(name(2))
        self.owner.family_filter = None
        self.owner.search.set(name(2))
        self.owner.refresh_list(force=True)
        self.owner._context_track_id = "text-2"
        self.owner.frame_action("family")
        self.assertEqual(self.owner.search.get(), "")
        self.assertIn("text-8", self.owner.tree.get_children())


if __name__ == "__main__":
    unittest.main()
