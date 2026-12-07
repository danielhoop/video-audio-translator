"""Manual temporal groups, restoration, list filters and right-click selection."""

import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_visual_harmonization import document
from video_audio_translator.visual_harmonization import harmonize_document, prepare_harmonization, validate_settings
from video_audio_translator.visual_harmonization_groups import change_groups, groups, members, roles
from video_audio_translator.video_translation import validate_visual


class GroupTests(unittest.TestCase):
    def test_master_uses_its_text_translation_and_box_and_spans_all_selected(self):
        data = document([(0, "One label", 0), (2, "Two labels", 2), (4, "Third label", 1)])
        data["tracks"][1]["translated_text"] = "Authoritative translation"
        before = copy.deepcopy(data)
        result = change_groups(data, "define", "t-1", ["t-0", "t-1", "t-2"])
        master = result["tracks"][1]
        self.assertEqual((master["start"], master["end"]), (0, 5))
        self.assertEqual(master["text"], "Two labels")
        self.assertEqual(master["bbox"], data["tracks"][1]["bbox"])
        self.assertEqual(master["translated_text"], "Authoritative translation")
        self.assertEqual([t["enabled"] for t in result["tracks"]], [False, True, False])
        self.assertEqual(data, before)
        validate_visual(result)

    def test_one_selection_uses_all_detected_members_and_multi_selection_is_exact(self):
        data = document([(0, "Long label", 0), (2, "Long label", 1), (4, "Long label", 2)])
        candidates = groups(harmonize_document(data))
        result = change_groups(data, "define", "t-1", ["t-1"], candidates)
        self.assertEqual(set(members(groups(result)[0])), {"t-0", "t-1", "t-2"})
        result = change_groups(data, "define", "t-1", ["t-0", "t-1"], candidates)
        self.assertEqual(set(members(groups(result)[0])), {"t-0", "t-1"})
        self.assertEqual(result["tracks"][2], data["tracks"][2])

    def test_dissolve_auto_group_restores_all_original_fields(self):
        data = document([(0, "Long label", 0), (1, "Garbage", 0), (2, "Long label", 2)])
        result = change_groups(harmonize_document(data), "dissolve", "t-2")
        self.assertEqual(groups(result), [])
        for before, after in zip(data["tracks"], result["tracks"]):
            history = after.pop("review_history")
            self.assertEqual(history[-1]["action"], "harmonization-dissolve")
            self.assertEqual(after, before)

    def test_remove_subordinate_restores_it_and_shrinks_remaining_span(self):
        data = document([(0, "Label", 0), (2, "Label", 1), (4, "Label", 2)])
        result = change_groups(harmonize_document(data), "remove", "t-2", ["t-2"])
        self.assertEqual(result["tracks"][0]["end"], 3)
        self.assertTrue(result["tracks"][2]["enabled"])
        self.assertNotIn("harmonized_into", result["tracks"][2])
        self.assertEqual(groups(result)[0]["disabled_element_ids"], ["t-1"])
        validate_visual(result)

    def test_reassign_master_keeps_group_exclusive_and_dissolves_cleanly(self):
        data = document([(0, "Label", 0), (2, "Label", 1), (4, "Label", 2)])
        first = harmonize_document(data)
        result = change_groups(first, "define", "t-1", ["t-1"])
        self.assertEqual(len(groups(result)), 1)
        self.assertEqual(groups(result)[0]["group_id"], groups(first)[0]["group_id"])
        self.assertEqual(groups(result)[0]["root_id"], "t-1")
        self.assertNotIn("harmonization", result["tracks"][0])
        self.assertTrue(result["tracks"][1]["enabled"])
        result = change_groups(result, "dissolve", "t-0")
        for before, after in zip(data["tracks"], result["tracks"]):
            after.pop("review_history", None)
            self.assertEqual(after, before)

    def test_partial_selection_detaches_from_previous_group_without_absorbing_others(self):
        data = document([(0, "Label", 0), (2, "Label", 1), (4, "Label", 2), (6, "Label", 3)])
        result = change_groups(harmonize_document(data), "define", "t-2", ["t-2", "t-3"])
        self.assertEqual({tuple(g["member_ids"]) for g in groups(result)}, {("t-0", "t-1"), ("t-2", "t-3")})
        self.assertEqual(result["tracks"][0]["end"], 3)
        validate_visual(result)

    def test_dissolve_retains_later_source_and_geometry_edits(self):
        data = harmonize_document(document([(0, "Label", 0), (2, "Label", 1)]))
        data["tracks"][0].update(text="Corrected label", bbox=[20, 20, 100, 50],
                                polygon=[[20, 20], [100, 20], [100, 50], [20, 50]])
        result = change_groups(data, "dissolve", "t-0")
        self.assertEqual(result["tracks"][0]["text"], "Corrected label")
        self.assertEqual(result["tracks"][0]["bbox"], [20, 20, 100, 50])
        self.assertEqual(result["tracks"][0]["end"], 1)

    def test_digits_language_rotation_protected_for_manual_group(self):
        for field, value in (("text", "Label 2"), ("language", "en"), ("rotation", 90)):
            data = document([(0, "Label 1", 0), (2, "Label 1", 1)])
            data["tracks"][1][field] = value
            with self.assertRaisesRegex(ValueError, "digits, language and rotation"):
                change_groups(data, "define", "t-0", ["t-0", "t-1"])

    def test_explicit_master_selection_can_include_a_rejected_element_reversibly(self):
        data = document([(0, "Label", 0), (2, "Label", 1)])
        data["tracks"][1].update(enabled=False, reviewed=True, review_status="rejected")
        result = change_groups(data, "define", "t-1", ["t-0", "t-1"])
        self.assertTrue(result["tracks"][1]["enabled"])
        self.assertNotIn("review_status", result["tracks"][1])
        result = change_groups(result, "dissolve", "t-1")
        self.assertFalse(result["tracks"][1]["enabled"])
        self.assertEqual(result["tracks"][1]["review_status"], "rejected")

    def test_manual_group_can_absorb_independently_stabilized_elements(self):
        data = document([(0, "First label", 0), (2, "Other label", 2)])
        for track in data["tracks"]:
            track["end"] += 1
            box = [value + 2 if index % 2 == 0 else value for index, value in enumerate(track["bbox"])]
            track["observations"].append({"timestamp": track["start"] + 1, "raw_text": track["text"], "bbox": box})
        stabilized = harmonize_document(data)
        report = stabilized["processing"]["visual_review"]["text_harmonization"]
        self.assertEqual(len(report["stabilizations"]), 2)
        self.assertEqual(report["groups"], [])
        grouped = change_groups(stabilized, "define", "t-0", ["t-0", "t-1"])
        self.assertEqual(grouped["processing"]["visual_review"]["text_harmonization"]["stabilizations"], [])
        self.assertTrue(all("geometry_stabilization" not in track for track in grouped["tracks"]))
        validate_visual(grouped)
        released = change_groups(grouped, "dissolve", "t-0")
        for before, after in zip(data["tracks"], released["tracks"]):
            after.pop("review_history", None)
            self.assertEqual(after, before)


class ReviewGroupTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name) / "review.json"
        self.original = document([(0, "Long label", 0), (2, "Long label", 1), (4, "Long label", 2)])
        self.result = prepare_harmonization(self.original, validate_settings({}), {})
        path.write_text(json.dumps(self.result), encoding="utf-8")
        self.owner = ReviewWindow(self.root, path)
        self.owner.ensure_save_worker = Mock()

    def test_role_column_and_filters_show_disabled_children_with_hide_children_on(self):
        owner = self.owner
        self.assertTrue(owner.session.document["processing"]["visual_review"]["similar_frame_groups"])
        owner.hide_similar.set(True)
        for mode, expected, label in (("Harmonization masters", ("t-0",), "Master"),
                                      ("Harmonization subordinates", ("t-1", "t-2"), "Subord.")):
            owner.filter_var.set(mode)
            owner.refresh_list(force=True)
            self.assertEqual(owner.tree.get_children(), expected)
            self.assertEqual(owner.tree.set(expected[0], "harmonization").split(" · ")[0], label)

    def test_selected_group_has_shared_tint_without_altering_status_tags(self):
        from video_audio_translator.visual_harmonization_ui import highlight_group
        owner = self.owner
        owner.filter_var.set("All")
        owner.hide_similar.set(False)
        owner.refresh_list(force=True)
        owner.identifier = "t-0"
        highlight_group(owner)
        for identifier in owner.tree.get_children():
            self.assertIn("harmonization-group", owner.tree.item(identifier, "tags"))
            self.assertIn(owner.track_tag(owner.session.track(identifier)), owner.tree.item(identifier, "tags"))

    def test_right_click_keeps_multiselection_and_clicked_row_is_master(self):
        from types import SimpleNamespace
        from video_audio_translator.visual_harmonization_ui import run_group_action
        owner = self.owner
        owner.filter_var.set("All")
        owner.hide_similar.set(False)
        owner.refresh_list(force=True)
        owner.tree.selection_set(["t-1", "t-2"])
        with patch.object(owner.tree, "identify_row", return_value="t-2"), \
             patch.object(owner.menu, "tk_popup"), patch.object(owner.menu, "grab_release"):
            owner.context_menu(SimpleNamespace(y=0, x_root=0, y_root=0))
        self.assertEqual(set(owner.tree.selection()), {"t-1", "t-2"})
        self.assertEqual(owner._context_track_id, "t-2")
        self.assertEqual(owner.harmonization_menu.entrycget(0, "label"), "Define as master element (2 elements)")
        with patch("tkinter.messagebox.showerror", side_effect=AssertionError("Unexpected error")):
            run_group_action(owner, "define")
            deadline = time.monotonic() + 5
            while owner._pending_transfers and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
        self.assertEqual(owner._pending_transfers, 0)
        self.assertEqual(groups(owner.session.document)[0]["root_id"], "t-2")
        self.assertEqual(set(members(groups(owner.session.document)[0])), {"t-1", "t-2"})
        self.assertEqual(len(owner.session.undo_stack), 1)
        owner.session.undo()
        self.assertEqual(groups(owner.session.document), groups(self.result))

    def test_candidate_filter_is_memory_only_and_ignores_family_hiding(self):
        owner = self.owner
        owner.session.document = copy.deepcopy(self.original)
        original = owner.session.document
        owner._harmonization_candidates = {"original": original, "groups": groups(self.result)}
        owner.filter_var.set("Harmonization candidates")
        owner.refresh_list(force=True)
        self.assertEqual(owner.tree.get_children(), ("t-0", "t-1", "t-2"))
        self.assertEqual(owner.tree.set("t-1", "harmonization"), "Candidate · H1")
        self.assertIs(owner.session.document, original)
        owner.session.document = copy.deepcopy(original)
        owner.refresh_list(force=True)
        self.assertEqual(owner.tree.get_children(), ())

    def test_candidate_filter_ignores_legacy_single_element_group(self):
        owner = self.owner
        data = document([(0, "feste/flüssige", 0)])
        singleton = {"group_id": "H1", "root_id": "t-0", "member_ids": ["t-0"],
                     "disabled_element_ids": [], "observation_count": 17}
        owner.session.document = data
        owner._harmonization_candidates = {"original": data, "groups": [singleton]}
        owner.filter_var.set("Harmonization candidates")
        owner.refresh_list(force=True)
        self.assertEqual(owner.tree.get_children(), ())

    def test_background_analysis_can_show_candidates_without_applying(self):
        from video_audio_translator.visual_harmonization_ui import open_harmonization, update_group_menu
        import tkinter as tk
        from tkinter import ttk
        owner = self.owner
        owner.session.document = copy.deepcopy(self.original)
        original = owner.session.document
        open_harmonization(owner)
        dialog = next(child for child in self.root.winfo_children() if isinstance(child, tk.Toplevel))
        def buttons(widget):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Button):
                    yield child
                yield from buttons(child)
        controls = {button.cget("text"): button for button in buttons(dialog)}
        controls["Recalculate"].invoke()
        deadline = time.monotonic() + 5
        while owner._pending_transfers and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertEqual(owner._pending_transfers, 0)
        controls["Show candidates in list"].invoke()
        self.assertIs(owner.session.document, original)
        self.assertEqual(owner.filter_var.get(), "Harmonization candidates")
        self.assertEqual(owner.tree.get_children(), ("t-0", "t-1", "t-2"))
        owner._context_track_id = "t-1"
        owner.tree.selection_set("t-1")
        update_group_menu(owner)
        self.assertEqual(owner.harmonization_menu.entrycget(0, "label"), "Define as master element (3 elements)")

    def test_edits_during_background_operation_are_not_overwritten(self):
        import threading
        from video_audio_translator.visual_harmonization_ui import run_group_action
        owner = self.owner
        owner.filter_var.set("All")
        owner.hide_similar.set(False)
        owner.refresh_list(force=True)
        owner._context_track_id = "t-0"
        owner.tree.selection_set("t-0")
        original = owner.session.document
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def delayed(*args):
            started.set()
            release.wait(5)
            return change_groups(*args)
        with patch("video_audio_translator.visual_harmonization_groups.change_groups", side_effect=delayed), \
             patch("tkinter.messagebox.showerror") as error:
            run_group_action(owner, "dissolve")
            self.assertTrue(started.wait(2))
            owner.editor.insert("end", " unsaved correction")
            release.set()
            deadline = time.monotonic() + 5
            while owner._pending_transfers and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
            error.assert_called_once()
        self.assertIs(owner.session.document, original)
        self.assertTrue(owner.dirty())

    def test_recalculated_candidates_replace_old_roles_for_same_master_id(self):
        from video_audio_translator.visual_harmonization_ui import review_roles
        owner = self.owner
        original = owner.session.document
        updated = prepare_harmonization(original, validate_settings({}), {})
        report = updated["processing"]["visual_review"]["text_harmonization"]
        owner._harmonization_candidates = {"original": original, "groups": report["groups"],
                                          "recalculated_roots": report["recalculated_roots"]}
        owner.filter_var.set("Harmonization candidates")
        owner.refresh_list(force=True)
        self.assertEqual(owner.tree.get_children(), ("t-0", "t-1", "t-2"))
        self.assertEqual(review_roles(owner)["t-0"]["role"], "Candidate")

    def test_recalculate_trigger_changes_existing_file_and_undo_restores_old_groups(self):
        from video_audio_translator.visual_harmonization_ui import open_harmonization
        import tkinter as tk
        from tkinter import ttk
        owner = self.owner
        original = copy.deepcopy(owner.session.document)
        open_harmonization(owner)
        dialog = next(child for child in self.root.winfo_children() if isinstance(child, tk.Toplevel))
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)
        entries = [widget for widget in descendants(dialog) if isinstance(widget, ttk.Entry)]
        entries[0].delete(0, "end")
        entries[0].insert(0, "0")
        buttons = {widget.cget("text"): widget for widget in descendants(dialog) if isinstance(widget, ttk.Button)}
        buttons["Recalculate"].invoke()
        deadline = time.monotonic() + 5
        while owner._pending_transfers and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        with patch("tkinter.messagebox.askyesno", return_value=True):
            buttons["Apply proposal"].invoke()
        self.assertEqual(groups(owner.session.document), [])
        saved = json.loads(owner.session.path.read_text(encoding="utf-8"))
        self.assertEqual(groups(saved), [])
        self.assertTrue(all(track["enabled"] for track in saved["tracks"]))
        owner.session.undo()
        self.assertEqual(groups(owner.session.document), groups(original))
