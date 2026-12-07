"""Review decisions persist immediately and the desktop GUI uses those decisions."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from video_audio_translator.visual_review import ReviewSession, needs_review, reference_preview, frame_index
from unittest.mock import patch, Mock


class BackupCleanupTests(unittest.TestCase):
    def test_close_removes_all_visited_backups_only_after_close_is_accepted(self):
        from video_audio_translator.visual_review import ReviewWindow
        with tempfile.TemporaryDirectory() as folder:
            paths = {Path(folder)/name for name in ("first.review-backup.json", "second.review-backup.json")}
            for path in paths:
                path.write_text("{}", encoding="utf-8")
            window = ReviewWindow.__new__(ReviewWindow)
            window.root = Mock()
            window.session = None
            window._search_refresh_job = None
            window._retranslation_executor = Mock()
            window._review_backup_paths = paths
            window.discard_allowed = Mock(return_value=False)
            window.close()
            self.assertTrue(all(path.exists() for path in paths))
            window.root.destroy.assert_not_called()
            window.discard_allowed.return_value = True
            window.close()
            self.assertTrue(all(not path.exists() for path in paths))
            window.root.destroy.assert_called_once()
            window.cleanup_backups()  # Also safe from mainloop's finally block.


def document():
    tracks = []
    for index in range(2):
        x = 10+index*200
        tracks.append({"id": f"text-{index+1:06d}", "text": "S0nne" if index == 0 else "8",
                       "raw_text": "S0nne" if index == 0 else "8", "start": index, "end": index+1,
                       "bbox": [x,10,x+100,40], "polygon": [[x,10],[x+100,10],[x+100,40],[x,40]],
                       "confidence": 0.6, "line_count": 1, "enabled": True, "reviewed": False,
                       "review_reasons": ["low-confidence", "ocr-ambiguity"], "words": [],
                       "style": {"background": [20,20,20], "foreground": [255,255,255]}})
    return {"schema_version": "1.0", "kind": "visual-text", "stage": "ocr", "source_language": "de",
            "source": {"path": "missing-source-is-fine-for-review.mp4", "width": 1000, "height": 600,
                       "duration": 10, "time_origin": 0}, "processing": {}, "tracks": tracks}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/"visual.de.json"
        self.original = document()
        self.path.write_text(json.dumps(self.original),encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_gzip_review_edits_persist_and_backup_remains_readable(self):
        from video_audio_translator.video_translation import load_json, save_json

        path = self.path.with_name("visual.de.json.gz")
        save_json(path, self.original, False)
        session = ReviewSession(path)
        session.decide("text-000001", "accepted", "Sonne")
        self.assertEqual(ReviewSession(path).track("text-000001")["text"], "Sonne")
        self.assertEqual(load_json(session.backup_path)["tracks"][0]["text"], "S0nne")
        self.assertEqual(path.read_bytes()[:2], b"\x1f\x8b")

    def test_sqlite_review_recovers_edits_and_exports_before_removing_workspace(self):
        from video_audio_translator.video_translation import load_json

        original = self.path.read_bytes()
        session = ReviewSession(self.path, use_sqlite=True)
        database = session.store.path
        session.enable_background_saves()
        session.decide("text-000001", "accepted", "Sonne")
        session.save_queue.shutdown()
        self.assertIsNone(session.save_queue.error)
        self.assertEqual(self.path.read_bytes(), original)
        reopened = ReviewSession(database)
        self.assertEqual(reopened.track("text-000001")["text"], "Sonne")
        destination = reopened.store.export()
        self.assertEqual(destination.name, "visual.de.json.gz")
        self.assertEqual(load_json(destination)["tracks"][0]["text"], "Sonne")
        self.assertFalse(database.exists())

    def test_sqlite_review_retains_edits_if_source_changes_before_export(self):
        session = ReviewSession(self.path, use_sqlite=True)
        session.decide("text-000001", "accepted", "Sonne")
        self.path.write_bytes(self.path.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "source or export path changed"):
            session.store.export()
        self.assertEqual(ReviewSession(session.store.path).track("text-000001")["text"], "Sonne")

    def test_done_excludes_flagged_and_unclear_tracks_from_needs_review(self):
        for evidence in ({"review_reasons": ["low-confidence"]},
                         {"review_reasons": [], "unclear": True}):
            with self.subTest(evidence=evidence):
                track = dict(enabled=True, reviewed=False, **evidence)
                self.assertTrue(needs_review(track))
                track["done"] = True
                self.assertFalse(needs_review(track))
                track["done"] = False
                self.assertTrue(needs_review(track))

    def test_done_toggle_updates_review_filter_and_survives_reload_and_undo(self):
        from video_audio_translator.visual_review import ReviewWindow
        window = ReviewWindow.__new__(ReviewWindow)
        window.session = ReviewSession(self.path)
        window.identifier = "text-000001"
        window.done_var = Mock()
        window.done_var.get.return_value = True
        window.refresh_list = Mock()
        window.toggle_done()
        self.assertFalse(needs_review(window.session.track(window.identifier)))
        self.assertFalse(needs_review(ReviewSession(self.path).track(window.identifier)))
        window.refresh_list.assert_called_once_with(preferred=window.identifier, force=True)
        window.done_var.get.return_value = False
        window.toggle_done()
        self.assertTrue(needs_review(ReviewSession(self.path).track(window.identifier)))
        window.session.undo()
        self.assertFalse(needs_review(ReviewSession(self.path).track(window.identifier)))

    def test_needs_review_decisions_only_remove_resolved_rows(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        root = tk.Tk()
        root.withdraw()
        try:
            window = ReviewWindow(root, self.path)
            window.filter_var.set("Needs review")
            window.refresh_list(force=True)
            first, second = window.tree.get_children()
            window.identifier = first
            window.show_current()
            with patch.object(window,"refresh_list",wraps=window.refresh_list) as full, \
                    patch.object(window.tree,"insert",wraps=window.tree.insert) as insert:
                with patch("tkinter.messagebox.askyesno", return_value=False):
                    window.accept()
                self.assertEqual(window.tree.get_children(),(second,))
                self.assertEqual(window.identifier,second)
                self.assertEqual(window._unresolved_ids,{second})
                # Ordinary save completion has no new evidence and must not rebuild.
                saved = copy.deepcopy(window.session.document)
                changed = window.session.merge_dictionary_results(saved)
                window.refresh_after_decision(changed,preferred=second)
                self.assertEqual(window.tree.get_children(),(second,))
                import queue
                from types import SimpleNamespace
                events = queue.Queue()
                events.put(("saved",1,saved))
                window.session.save_queue = SimpleNamespace(events=events,
                    fingerprint=window.session.fingerprint,pending=0,error=None,activity=("idle","Saved"))
                try:
                    window.poll_saves()
                    self.assertEqual(window.tree.get_children(),(second,))
                finally:
                    window.session.save_queue = None
                window.reject()
                self.assertEqual(window.tree.get_children(),())
                self.assertEqual(window._unresolved_ids,set())
                full.assert_not_called()
                insert.assert_not_called()
            window.undo()
            self.assertEqual(window.tree.get_children(),(second,))
        finally:
            root.destroy()

    def test_needs_review_bulk_decisions_prune_without_rebuilding(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        root = tk.Tk()
        root.withdraw()
        try:
            window = ReviewWindow(root,self.path)
            window.filter_var.set("Needs review")
            window.refresh_list(force=True)
            window.tree.selection_set(window.tree.get_children())
            with patch.object(window,"refresh_list",wraps=window.refresh_list) as full:
                window.bulk_decide("accepted")
                self.assertEqual(window.tree.get_children(),())
                full.assert_not_called()
            # New evidence for an unresolved track still requires normal filtering.
            window.session.track("text-000001").update(reviewed=False,done=False,review_reasons=["low-confidence"])
            with patch.object(window,"refresh_list",wraps=window.refresh_list) as full:
                window.refresh_after_decision(["text-000001"])
                full.assert_called_once()
            self.assertEqual(window.tree.get_children(),("text-000001",))
        finally:
            root.destroy()

    def test_delete_excludes_selection_preserves_draft_and_undoes_batch(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            window = ReviewWindow(root, self.path)
            window.filter_var.set("All")
            window.refresh_list()
            identifiers = window.tree.get_children()
            self.assertIn("exclude_selected", window.tree.bind("<Delete>"))
            window.tree.selection_set(identifiers)
            window.editor.insert("end", " unsaved draft")
            draft = window.editor.get("1.0", "end-1c")
            self.assertEqual(window.exclude_selected(), "break")
            self.assertEqual(window.editor.get("1.0", "end-1c"), draft)
            self.assertTrue(window.dirty())
            self.assertFalse(window.included_var.get())
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.assertTrue(all(not track["enabled"] for track in saved["tracks"]))
            self.assertEqual([track["text"] for track in saved["tracks"]],
                             [track["text"] for track in self.original["tracks"]])
            self.assertEqual(len(window.session.undo_stack), 1)
            window.session.undo()
            self.assertEqual(window.session.document, self.original)
            window.show_current()
            window.tree.selection_set(identifiers[0])
            window.exclude_selected()
            self.assertEqual([track["enabled"] for track in window.session.document["tracks"]],
                             [False, True])
            window.tree.selection_remove(*window.tree.selection())
            before = len(window.session.undo_stack)
            self.assertEqual(window.exclude_selected(), "break")
            self.assertEqual(len(window.session.undo_stack), before)
        finally:
            root.destroy()

    def test_reject_selected_frames_includes_hidden_tracks_and_undoes_one_batch(self):
        from video_audio_translator.visual_review import ReviewWindow
        data = document()
        prototype = data["tracks"][0]
        data["tracks"] = []
        for index, frame in enumerate((1, 1, 2, 2, 3), 1):
            track = copy.deepcopy(prototype)
            track.update(id=f"text-{index:06d}", review_image=f"sample-{frame:06d}.jpg",
                         start=frame, end=frame + 1)
            data["tracks"].append(track)
        # One hidden track belongs to both selected frames and must be handled once.
        data["tracks"][1]["observations"] = [
            {"timestamp": 2, "sample_image": "sample-000002.jpg", "raw_text": "S0nne"}]
        self.path.write_text(json.dumps(data), encoding="utf-8")
        owner = ReviewWindow.__new__(ReviewWindow)
        owner.root = Mock()
        owner.session = ReviewSession(self.path)
        owner.identifier = "text-000001"
        owner.selected_frame_name = lambda identifier: owner.session.track(identifier)["review_image"]
        owner.discard_allowed = Mock(return_value=True)
        owner.show_current = Mock()
        owner.refresh_list = Mock()
        owner.filter_var = Mock()
        owner.filter_var.get.return_value = "All"
        owner.hide_similar = Mock()
        owner.hide_similar.get.return_value = False
        owner.search = Mock()
        owner.search.get.return_value = ""
        owner.tree = Mock()
        owner.tree.selection.return_value = ("text-000001", "text-000003", "text-000004")
        owner.tree.identify_row.return_value = "text-000003"
        owner.menu = Mock()
        owner.menu.index.return_value = 4
        owner.context_menu(Mock(y=1, x_root=0, y_root=0))
        owner.tree.selection_set.assert_not_called()
        with patch.object(owner, "rejection_choice", return_value="cancel"):
            owner.frame_action("reject")
        self.assertEqual(owner.session.document, data)
        with patch.object(owner, "rejection_choice", return_value="reject") as confirm:
            owner.frame_action("reject")
        self.assertEqual(len(confirm.call_args.args[0]), 4)
        self.assertEqual(len(confirm.call_args.kwargs["frames"]), 2)
        self.assertEqual([track["enabled"] for track in owner.session.document["tracks"]],
                         [False, False, False, False, True])
        self.assertEqual(len(owner.session.undo_stack), 1)
        self.assertTrue(all(len(track["review_history"]) == 1
                            for track in owner.session.document["tracks"][:4]))
        owner.session.undo()
        self.assertEqual(owner.session.document, data)

    def test_frame_index_uses_all_observations_without_duplicates_or_review_filter(self):
        data = document()
        for track in data["tracks"]:
            track["review_image"] = "old/sample-000342.jpg"
            track["review_frame"] = {"image":"old/sample-000342.jpg", "timestamp":341}
            track.update(start=341, end=343)
            track["observations"] = [{"sample_image":"old/sample-000343.jpg", "timestamp":342}]*2
        data["tracks"][1]["review_reasons"] = []
        frames = frame_index(data)
        self.assertEqual([frame["name"] for frame in frames], ["sample-000342.jpg", "sample-000343.jpg"])
        self.assertEqual(frames[1]["track_ids"], ["text-000001", "text-000002"])
        self.assertEqual(frames[0]["timestamp"], 341)

    def test_accept_edits_preserve_raw_geometry_and_audit_and_backup(self):
        session = ReviewSession(self.path)
        session.decide("text-000001", "accepted", "Sonne", language="de")
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        track = saved["tracks"][0]
        self.assertEqual(track["text"],"Sonne")
        self.assertEqual(track["raw_text"],"S0nne")
        self.assertEqual(track["review_reasons"],[])
        self.assertTrue(track["enabled"] and track["reviewed"])
        self.assertEqual(track["review_status"],"accepted")
        self.assertEqual(track["bbox"],self.original["tracks"][0]["bbox"])
        self.assertEqual(track["review_history"][0]["resolved_reasons"],["low-confidence","ocr-ambiguity"])
        self.assertEqual(json.loads(session.backup_path.read_text(encoding="utf-8")),self.original)
        self.assertFalse(needs_review(track))
        self.assertEqual(ReviewSession(self.path).track(track["id"])["text"],"Sonne")

    def test_rejection_explicitly_resolves_flags_and_undo_restores(self):
        session = ReviewSession(self.path)
        session.decide("text-000002","rejected")
        track = ReviewSession(self.path).track("text-000002")
        self.assertFalse(track["enabled"])
        self.assertTrue(track["reviewed"])
        self.assertEqual(track["review_status"],"rejected")
        self.assertEqual(track["review_reasons"],[])
        self.assertFalse(needs_review(track))
        session.undo()
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")),self.original)

    def test_external_changes_prevent_overwrite_and_rollback_memory(self):
        session = ReviewSession(self.path)
        external = copy.deepcopy(self.original)
        external["external_edit"] = "keep this"
        self.path.write_text(json.dumps(external),encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"changed outside"):
            session.decide("text-000001","accepted","Sonne")
        self.assertEqual(session.document,self.original)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")),external)

    def test_source_correction_invalidates_stale_translation_but_target_edit_does_not(self):
        data = copy.deepcopy(self.original)
        data["stage"], data["target_language"] = "translated", "en"
        data["tracks"][0]["translated_text"] = "wrong"
        self.path.write_text(json.dumps(data),encoding="utf-8")
        session = ReviewSession(self.path)
        session.decide("text-000001","accepted","Sun",field="translated_text")
        self.assertEqual(session.track("text-000001")["text"],"S0nne")
        self.assertEqual(session.track("text-000001")["translated_text"],"Sun")
        session.decide("text-000001","accepted","Sonne",language="de")
        self.assertEqual(session.track("text-000001")["translated_text"], "Sun")
        self.assertTrue(session.track("text-000001")["translation_outdated"])
        session.decide("text-000001", "accepted", "Sun", field="translated_text")
        self.assertNotIn("translation_outdated", session.track("text-000001"))

    def test_invalid_acceptance_leaves_file_unchanged(self):
        session = ReviewSession(self.path)
        raw = self.path.read_bytes()
        with self.assertRaises(ValueError):
            session.decide("text-000001","accepted","   ")
        self.assertEqual(self.path.read_bytes(),raw)

    def test_bulk_decisions_save_once_and_undo_together(self):
        session = ReviewSession(self.path)
        ids = [t["id"] for t in session.document["tracks"]]
        with patch.object(session, "_commit", wraps=session._commit) as commit:
            session.decide_many(ids, "rejected")
            self.assertEqual(commit.call_count, 1)
        self.assertTrue(all(not t["enabled"] and not needs_review(t) for t in ReviewSession(self.path).document["tracks"]))
        session.undo()
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), self.original)
        session.decide_many(ids, "accepted")
        self.assertTrue(all(t["reviewed"] and t["enabled"] for t in session.document["tracks"]))

    def test_bulk_invalid_entry_and_external_conflict_do_not_partially_save(self):
        session = ReviewSession(self.path)
        ids = [t["id"] for t in session.document["tracks"]]
        with self.assertRaises(ValueError):
            session.decide_many(ids, "accepted", edits={ids[1]: ("", None)})
        self.assertEqual(session.document, self.original)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), self.original)
        self.path.write_text(json.dumps({**self.original, "external": True}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed outside"):
            session.decide_many(ids, "rejected")
        self.assertEqual(session.document, self.original)
        self.assertFalse(session.undo_stack)

    def test_reference_preview_exact_limits(self):
        for value in ("x"*200, "one\ntwo\nthree"):
            self.assertEqual(reference_preview(value), value)
        for value in ("x"*201, "one\ntwo\nthree\nfour"):
            self.assertEqual(reference_preview(value), value[:100]+"...")

    def test_review_can_override_between_declared_source_languages(self):
        data = document()
        data["secondary_source_language"] = "en"
        self.path.write_text(json.dumps(data),encoding="utf-8")
        session = ReviewSession(self.path)
        session.decide("text-000001","accepted","The Sun",language="en")
        track = ReviewSession(self.path).track("text-000001")
        self.assertEqual(track["language"],"en")
        self.assertEqual(track["review_history"][0]["previous_language"],"de")

    def test_legacy_images_resolve_using_next_context_not_nearest_prior_frame(self):
        import os
        folder = self.path.with_suffix(".review")
        folder.mkdir()
        crop = folder/"text-000001.png"
        crop.write_bytes(b"test")
        before, after = folder/"sample-000001.jpg", folder/"sample-000002.jpg"
        before.write_bytes(b"test")
        after.write_bytes(b"test")
        os.utime(before,ns=(1_000_000_000,1_000_000_000))
        os.utime(crop,ns=(2_000_000_000,2_000_000_000))
        os.utime(after,ns=(4_000_000_000,4_000_000_000))
        session = ReviewSession(self.path)
        self.assertEqual(session.image_paths(session.track("text-000001")),(crop,after))

    def test_explicit_review_frame_policy_never_guesses_context_from_crop_timestamps(self):
        data = document()
        data["processing"]["ocr_save_review_frames"] = "none"
        self.path.write_text(json.dumps(data), encoding="utf-8")
        folder = self.path.with_suffix(".review")
        folder.mkdir()
        crop = folder/"text-000001.png"
        crop.write_bytes(b"crop")
        (folder/"f-000001.jpg").write_bytes(b"old context")
        session = ReviewSession(self.path)
        self.assertEqual(session.image_paths(session.track("text-000001")), (crop, None))


class DesktopReviewTests(unittest.TestCase):
    setUp = ReviewTests.setUp
    tearDown = ReviewTests.tearDown

    def test_confirmed_navigation_save_checks_done_before_commit_and_undo_restores_it(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        root = tk.Tk()
        root.withdraw()
        try:
            owner = ReviewWindow(root, self.path)
            identifier = owner.identifier
            owner.editor.insert("end", " corrected")
            before = copy.deepcopy(owner.session.track(identifier))
            commit = owner.session._commit
            def checked_commit():
                self.assertTrue(owner.done_var.get())
                self.assertTrue(owner.session.track(identifier)["done"])
                commit()
            with patch("tkinter.messagebox.askyesnocancel", return_value=True), \
                    patch.object(owner, "ensure_save_worker"), \
                    patch.object(owner.session, "_commit", side_effect=checked_commit):
                self.assertTrue(owner.discard_allowed())
            self.assertTrue(owner.done_var.get())
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.assertTrue(next(t for t in saved["tracks"] if t["id"] == identifier)["done"])
            owner.session.undo()
            self.assertEqual(owner.session.track(identifier), before)
        finally:
            root.destroy()

    def test_failed_confirmed_navigation_save_restores_done_checkbox(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        root = tk.Tk()
        root.withdraw()
        try:
            owner = ReviewWindow(root, self.path)
            owner.editor.insert("end", " unsaved")
            with patch("tkinter.messagebox.askyesnocancel", return_value=True), \
                    patch("tkinter.messagebox.showerror"), \
                    patch.object(owner, "ensure_save_worker"), \
                    patch.object(owner.session, "_commit", side_effect=OSError("failed")):
                self.assertFalse(owner.discard_allowed())
            self.assertFalse(owner.done_var.get())
            self.assertFalse(owner.session.track(owner.identifier).get("done",False))
            self.assertTrue(owner.editor.get("1.0", "end-1c").endswith(" unsaved"))
        finally:
            root.destroy()

    def test_review_information_is_selectable_copyable_and_read_only(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        from video_audio_translator.gui_widgets import SelectableLabel
        root = tk.Tk()
        try:
            owner = ReviewWindow(root, self.path)
            for label in (owner.metadata, owner.path_label, owner.context_caption, owner.field_hint,
                          owner.source_title, owner.activity_label, owner.save_label):
                self.assertIsInstance(label, SelectableLabel)
                text = label.cget("text")
                label.select_all()
                label.copy()
                self.assertEqual(root.clipboard_get(), text)
                label.insert("1.0", "forbidden edit")
                self.assertEqual(label.get("1.0", "end-1c"), text)
            owner.metadata.tag_remove("sel", "1.0", "end")
            owner.metadata.tag_add("sel", "1.0", "1.4")
            owner.metadata.copy()
            self.assertEqual(root.clipboard_get(), owner.metadata.cget("text")[:4])
            owner.status.set("Changed status: source text saved")
            status = next(widget for widget in owner.footer.winfo_children() if isinstance(widget, SelectableLabel))
            status.select_all()
            status.copy()
            self.assertEqual(root.clipboard_get(), "Changed status: source text saved")
            owner.activity_text.set("Loading dictionaries…")
            self.assertEqual(owner.activity_label.cget("text"), "Loading dictionaries…")
            # Copy support does not replace click actions on reference links.
            link = owner.references["Original OCR"][0].winfo_children()[0]
            self.assertTrue(link.bind("<Button-1>"))
            self.assertTrue(link.bind("<Button-3>"))
        finally:
            root.destroy()

    def test_editor_stack_reaches_pane_bottom_beside_left_footer_and_loading_status(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        root = tk.Tk()
        try:
            owner = ReviewWindow(root, self.path)
            for translated in (False, True):
                data = document()
                if translated:
                    data.update(stage="translated", target_language="en")
                    for track in data["tracks"]:
                        track["translated_text"] = "English translation"
                path = self.path.with_name("translated.json" if translated else "source.json")
                path.write_text(json.dumps(data), encoding="utf-8")
                owner.load(path)
                for size in ("1560x850", "960x680"):
                    for details in (True, False):
                        with self.subTest(translated=translated, size=size, details=details):
                            owner.show_details.set(details)
                            owner.update_details_visibility()
                            owner.activity_text.set("Loading and assessing source and translation dictionaries…")
                            owner.activity_label.grid()
                            root.geometry(size)
                            root.update()
                            right = owner.editor.master.master
                            bottom = right.winfo_rooty() + right.winfo_height()
                            for editor in (owner.editor, owner.translation_editor) if translated else (owner.editor,):
                                self.assertTrue(editor.winfo_ismapped())
                                gap = bottom - (editor.winfo_rooty() + editor.winfo_height())
                                self.assertLessEqual(gap, 12)
                            self.assertEqual(owner.editor.master.winfo_manager(), "pack")
                            self.assertTrue(all(child.winfo_manager() in ("pack", "") for child in right.winfo_children()))
        finally:
            root.destroy()

    def test_translated_editors_remain_side_by_side_at_small_window_sizes(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        data = document()
        data.update(stage="translated", target_language="en")
        for track in data["tracks"]:
            track["translated_text"] = "Corrected English translation"
        self.path.write_text(json.dumps(data), encoding="utf-8")
        root = tk.Tk()
        try:
            owner = ReviewWindow(root, self.path)
            for size in ("1560x850", "1200x750", "960x680"):
                with self.subTest(size=size):
                    root.geometry(size)
                    root.update()
                    source, target = owner.editor, owner.translation_editor
                    self.assertTrue(source.winfo_ismapped())
                    self.assertTrue(target.winfo_ismapped())
                    self.assertGreaterEqual(source.winfo_height(), source.winfo_reqheight())
                    self.assertGreaterEqual(target.winfo_height(), target.winfo_reqheight())
                    self.assertGreater(target.winfo_x(), source.winfo_x())
                    self.assertGreaterEqual(target.winfo_width(), 180)
                    self.assertEqual(target.get("1.0", "end-1c"), "Corrected English translation")
        finally:
            root.destroy()

    def test_frame_browser_keeps_samples_without_saved_images(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        data = document()
        data["processing"]["ocr_save_review_frames"] = "none"
        data["frame_ocr"] = {"frames": [
            {"id": "f-000001", "timestamp": 0, "image": None},
            {"id": "f-000002", "timestamp": 1, "image": None}]}
        for index, track in enumerate(data["tracks"]):
            track["observations"] = [{"timestamp": index, "sample_image": None}]
        self.path.write_text(json.dumps(data), encoding="utf-8")
        root = tk.Tk()
        root.withdraw()
        try:
            owner = ReviewWindow(root, self.path)
            owner.open_frames()
            browser = owner._frame_browser
            self.assertEqual(set(browser.frames), {"f-000001.jpg", "f-000002.jpg"})
            self.assertEqual(browser.frames["f-000001.jpg"]["track_ids"], ["text-000001"])
            browser.tree.focus("f-000001.jpg")
            browser.show_frame()
            self.assertTrue(any(browser.preview.itemcget(item, "text")
                                for item in browser.preview.find_all() if browser.preview.type(item) == "text"))
            self.assertFalse(browser._current_image_data)
        finally:
            root.destroy()

    def test_missing_images_keep_text_review_usable_and_clear_previous_preview(self):
        import tkinter as tk
        from PIL import Image
        from video_audio_translator.visual_review import ReviewWindow
        root = tk.Tk()
        root.withdraw()
        try:
            window = ReviewWindow(root, self.path)
            # A source-video fallback can supply a context even with no saved JPEG.
            with patch("video_audio_translator.visual_transfer_ui.frame_image", return_value=Image.new("RGB", (100,60))):
                window.show_current()
            self.assertIsNotNone(window._context_original)
            self.assertIn("context", window._current_image_data)
            with patch("video_audio_translator.visual_transfer_ui.frame_image", side_effect=FileNotFoundError("Original video unavailable.")):
                window.show_current()
            self.assertIsNone(window._context_original)
            self.assertNotIn("context", window._current_image_data)
            self.assertIsNone(window.context_label._original)
            message = window.context_label.itemcget(window.context_label._text_item, "text")
            self.assertIn("You can still review and edit the text", message)
            self.assertEqual(window.editor.get("1.0", "end-1c"), window.session.track(window.identifier)["text"])
            self.assertEqual(str(window.included_box.cget("state")), "normal")
            # Opening an absent picture is a safe no-op.
            window.open_image("context")
            window.open_image("crop")
        finally:
            root.destroy()


    def test_frame_navigation_and_similar_switch_keep_a_fixed_single_source(self):
        import tkinter as tk
        from PIL import Image
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            data = document()
            folder = self.path.with_suffix(".review")
            folder.mkdir()
            for number in (1,2,3):
                Image.new("RGB",(320,180),"black").save(folder/f"sample-{number:06d}.jpg")
            for track in data["tracks"]:
                track.update(start=0,end=3,review_image="sample-000002.jpg",
                             review_frame={"timestamp":1,"image":"sample-000002.jpg"})
                track["observations"] = [{"timestamp":number-1,"sample_image":f"sample-{number:06d}.jpg",
                    "raw_text":track["raw_text"] if number < 3 else "Completely different label"} for number in (1,2,3)]
            self.path.write_text(json.dumps(data),encoding="utf-8")
            owner = ReviewWindow(root,self.path)
            with patch.object(owner.tree,"identify_row",return_value=owner.identifier):
                self.assertEqual(owner.open_text_frame(Mock(y=1)),"break")
            browser = owner._frame_browser
            root.update()
            self.assertEqual(browser.tree.focus(),"sample-000002.jpg")
            browser.tree.selection_set(browser.tree.get_children())
            root.update()
            self.assertTrue(browser.similar_switch.instate(["disabled"]))
            browser.tree.selection_set("sample-000002.jpg")
            browser.tree.focus("sample-000002.jpg")
            root.update()
            self.assertFalse(browser.similar_switch.instate(["disabled"]))
            from video_audio_translator.visual_transfer import frame_similarity_settings
            settings = dict(frame_similarity_settings(owner.session.document),rectangles=False,text=True)
            owner.session.save_transfer_search(settings)
            browser.similar_switch.invoke()
            root.after(200,root.quit)
            root.mainloop()
            self.assertEqual(set(browser.tree.get_children()),{"sample-000001.jpg","sample-000002.jpg"})
            browser.tree.selection_set(browser.tree.get_children())
            root.update()
            self.assertFalse(browser.similar_switch.instate(["disabled"]))
            self.assertEqual(browser.similar_source["name"],"sample-000002.jpg")
            owner.refresh_list(force=True)
            self.assertEqual(set(browser.tree.get_children()),{"sample-000001.jpg","sample-000002.jpg"})
            browser.similar_switch.invoke()
            self.assertEqual(len(browser.tree.get_children()),3)
            owner.confidence_threshold.set("90")
            with patch.object(browser.tree,"identify_row",return_value="sample-000003.jpg"):
                browser.return_to_texts(Mock(y=1))
            self.assertTrue(browser.window.winfo_exists())
            self.assertEqual(owner.selected_frames_filter, frozenset(["sample-000003.jpg"]))
            self.assertEqual(owner.search.get(), "")
            self.assertEqual(owner.filter_var.get(),"All")
            self.assertEqual(owner.confidence_threshold.get(),"0")
            self.assertEqual(len(owner.tree.get_children()),2)
            self.assertIn("sample-000003.jpg",owner.context_caption.cget("text"))
            owner.open_frames()
            self.assertEqual(owner._frame_browser.tree.focus(),"sample-000003.jpg")
        finally:
            root.destroy()

    def test_reused_sample_without_jpeg_can_return_to_all_associated_texts(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            data = document()
            for track in data["tracks"]:
                track.update(start=0,end=2,review_image="sample-000001.jpg")
                track["observations"] = [{"timestamp":1,"sample_image":None,"raw_text":track["raw_text"]}]
            data["frame_ocr"] = {"frames":[{"id":"sample-000002","timestamp":1,"image":None,
                "raw_text":"8\nS0nne","raw_text_length":7,"raw_texts":["8","S0nne"]}]}
            self.path.write_text(json.dumps(data),encoding="utf-8")
            owner = ReviewWindow(root,self.path)
            owner.open_frames()
            browser = owner._frame_browser
            browser.focus_frame("sample-000002.jpg")
            self.assertEqual(browser.tree.focus(),"sample-000002.jpg")
            with patch.object(browser.tree,"identify_row",return_value="sample-000002.jpg"):
                browser.return_to_texts(Mock(y=1))
            self.assertEqual(len(owner.tree.get_children()),2)
            owner.open_frames()
            self.assertEqual(owner._frame_browser.tree.focus(),"sample-000002.jpg")
        finally:
            root.destroy()

    def test_both_tables_offer_frame_actions_and_main_rejection_includes_hidden_items(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            data = document()
            for track in data["tracks"]:
                track.update(start=0,end=1,review_image="sample-000001.jpg")
                track["observations"] = [{"timestamp":0,"sample_image":"sample-000001.jpg","raw_text":track["raw_text"]}]
            data["tracks"][1]["review_reasons"] = []
            self.path.write_text(json.dumps(data),encoding="utf-8")
            owner = ReviewWindow(root,self.path)
            self.assertEqual(len(owner.tree.get_children()),1)
            owner.editor.insert("end"," draft")
            with patch.object(owner.tree,"identify_row",return_value="text-000001"), patch.object(owner.menu,"tk_popup"):
                owner.context_menu(Mock(y=1,x_root=0,y_root=0))
            self.assertTrue(owner.editor.get("1.0","end-1c").endswith(" draft"))
            owner.show_current()
            owner.menu.invoke("Show all in this frame")
            self.assertEqual(owner.selected_frames_filter, frozenset(["sample-000001.jpg"]))
            self.assertEqual(owner.search.get(), "")
            self.assertEqual(owner.filter_var.get(),"All")
            self.assertEqual(len(owner.tree.get_children()),2)
            self.assertEqual(owner.menu.entrycget("Show all in this frame","label"),"Show all in this frame")
            self.assertEqual(owner.menu.entrycget("Reject all text in this frame","label"),"Reject all text in this frame")
            with patch("tkinter.messagebox.askyesno",return_value=True) as confirm:
                owner.menu.invoke("Reject all text in this frame")
            confirm.assert_not_called()
            self.assertTrue(all(not track["enabled"] for track in owner.session.document["tracks"]))
            owner.undo()
            self.assertEqual(owner.session.document,data)
            with patch("video_audio_translator.visual_transfer_ui.TransferDialog") as dialog:
                owner.menu.invoke("Frame -> similar frame(s)")
                browser = owner._frame_browser
                self.assertEqual(dialog.call_count,1)
                self.assertEqual(browser.tree.focus(),"sample-000001.jpg")
                browser.frame_menu.invoke("Copy -> similar")
                self.assertEqual(dialog.call_count,2)
        finally:
            root.destroy()

    def test_rejected_frame_can_return_to_texts_when_needs_review_is_empty(self):
        self.check_rejected_frame_return(False)

    def test_rejected_frame_double_click_with_background_saves_and_empty_review_filter(self):
        self.check_rejected_frame_return(True)

    def check_rejected_frame_return(self, async_saves):
        import tkinter as tk
        from PIL import Image
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            callback_errors = []
            root.report_callback_exception = lambda *error: callback_errors.append(error)
            data = document()
            name = "sample-000001.jpg"
            folder = self.path.with_suffix(".review")
            folder.mkdir()
            Image.new("RGB",(320,180),"black").save(folder/name)
            for track in data["tracks"]:
                track.update(start=0, end=1, review_image=name,review_frame={"image":name,"timestamp":0})
            self.path.write_text(json.dumps(data),encoding="utf-8")
            owner = ReviewWindow(root,self.path,async_saves=async_saves)
            owner.open_frames()
            browser = owner._frame_browser
            root.update()
            with patch("tkinter.messagebox.askyesno",return_value=True):
                browser.reject()
            root.update()
            self.assertEqual(owner.filter_var.get(),"Needs review")
            self.assertEqual(owner.tree.get_children(),())
            self.assertIsNone(owner.identifier)
            if async_saves:
                x,y,width,height = browser.tree.bbox(name)
                for stamp in (1000,1100):
                    browser.tree.event_generate("<ButtonPress-1>",x=x+20,y=y+height//2,time=stamp)
                    if browser.tree.winfo_exists():
                        browser.tree.event_generate("<ButtonRelease-1>",x=x+20,y=y+height//2,time=stamp+10)
            else:
                with patch.object(browser.tree,"identify_row",return_value=name):
                    self.assertEqual(browser.return_to_texts(Mock(y=1)),"break")
            root.update()
            self.assertEqual(owner.filter_var.get(),"All")
            self.assertEqual(len(owner.tree.get_children()),2)
            self.assertTrue(browser.window.winfo_exists())
            self.assertTrue(root.winfo_exists())
            self.assertEqual(callback_errors,[])
            self.assertTrue(all(not track["enabled"] for track in owner.session.document["tracks"]))
        finally:
            if 'owner' in locals() and owner.session.save_queue:
                owner.session.save_queue.shutdown()
            root.destroy()

    def test_frame_context_rejection_preserves_multiple_selected_frames_and_excludes_others(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            data = document()
            third = copy.deepcopy(data["tracks"][0])
            third.update(id="text-000003",start=2,end=3)
            data["tracks"].append(third)
            for index,track in enumerate(data["tracks"],1):
                track.update(review_image=f"sample-{index:06d}.jpg")
            self.path.write_text(json.dumps(data),encoding="utf-8")
            owner = ReviewWindow(root,self.path)
            owner.open_frames()
            browser = owner._frame_browser
            names = browser.tree.get_children()
            self.assertEqual(len(names),3)
            browser.tree.selection_set(names[:2])
            with patch.object(browser.tree,"identify_row",return_value=names[0]), \
                    patch.object(browser.frame_menu,"tk_popup"):
                browser.context_menu(Mock(y=1,x_root=0,y_root=0))
            self.assertEqual(set(browser.tree.selection()),set(names[:2]))
            self.assertEqual(browser.frame_menu.entrycget(1,"label"),"Reject all text in selected frames")
            with patch("tkinter.messagebox.askyesno",return_value=True) as confirm:
                browser.frame_menu.invoke("Reject all text in selected frames")
            confirm.assert_not_called()
            self.assertEqual([track["enabled"] for track in owner.session.document["tracks"]],[False,False,True])
            self.assertEqual(len(owner.session.undo_stack),1)
            owner.undo()
            self.assertEqual(owner.session.document,data)
            browser.tree.selection_set(names[:2])
            with patch.object(browser.tree,"identify_row",return_value=names[2]), \
                    patch.object(browser.frame_menu,"tk_popup"):
                browser.context_menu(Mock(y=1,x_root=0,y_root=0))
            self.assertEqual(browser.tree.selection(),(names[2],))
            self.assertEqual(browser.frame_menu.entrycget(1,"label"),"Reject all text in this frame")
        finally:
            root.destroy()

    def test_frame_browser_includes_clean_frames_rejects_all_tracks_and_undoes_batch(self):
        import tkinter as tk
        from PIL import Image
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            data = document()
            folder = self.path.with_suffix(".review")
            folder.mkdir()
            for number in (342,343,344):
                Image.new("RGB", (320,180), "black").save(folder/f"sample-{number:06d}.jpg")
            for track in data["tracks"]:
                track["review_image"] = "moved/sample-000342.jpg"
                track["observations"] = [{"sample_image":"moved/sample-000343.jpg", "timestamp":342}]
            for track in data["tracks"]:
                track.update(start=341, end=343)
            data["tracks"][1]["end"] = 344
            data["source"]["duration"] = 345
            data["tracks"][1]["review_reasons"] = []
            data["tracks"][1]["observations"].append({"sample_image":"moved/sample-000344.jpg", "timestamp":343})
            self.path.write_text(json.dumps(data), encoding="utf-8")
            owner = ReviewWindow(root, self.path)
            owner.filter_var.set("All")
            owner.search.set("sample-000343")
            owner.refresh_list()
            root.update()
            self.assertEqual(len(owner.tree.get_children()), 2)
            owner.filter_var.set("Needs review")
            owner.refresh_list()
            self.assertEqual(len(owner.tree.get_children()), 1)
            owner.open_frames()
            root.update()
            browser = owner._frame_browser
            self.assertEqual(len(browser.tree.get_children()), 3)
            self.assertEqual(browser.tree.set("sample-000344.jpg", "pending"), "0")
            browser.filter.set("No review needed")
            browser.refresh()
            self.assertEqual(browser.tree.get_children(), ("sample-000344.jpg",))
            self.assertTrue(any(browser.preview.type(item) == "image" for item in browser.preview.find_all()))
            browser.filter.set("All frames")
            browser.refresh()
            browser.tree.selection_set("sample-000343.jpg")
            browser.tree.focus("sample-000343.jpg")
            with patch("video_audio_translator.visual_rejection.choose_rejection", return_value="cancel"):
                browser.reject()
            self.assertTrue(all(track["enabled"] for track in owner.session.document["tracks"]))
            browser.tree.selection_set(browser.tree.get_children())
            with patch.object(browser.tree,"identify_row",return_value="sample-000343.jpg"), \
                 patch.object(browser.frame_menu,"tk_popup"):
                browser.context_menu(Mock(y=1,x_root=0,y_root=0))
            self.assertEqual(set(browser.tree.selection()),set(browser.tree.get_children()))
            self.assertEqual(browser.frame_menu.entrycget(1,"label"),"Reject all text in selected frames")
            with patch("tkinter.messagebox.askyesno", return_value=True):
                browser.frame_menu.invoke("Reject all text in selected frames")
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.assertTrue(all(not track["enabled"] for track in saved["tracks"]))
            owner.undo()
            self.assertEqual(owner.session.document, data)
            self.assertEqual(int(browser.tree.set("sample-000343.jpg", "pending")), 1)
            browser.window.destroy()
            owner.open_frames()
            self.assertTrue(owner._frame_browser.window.winfo_exists())
        finally:
            root.destroy()

    def test_both_image_viewers_open_resize_and_keep_their_photo(self):
        import tkinter as tk
        from PIL import Image
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            window = ReviewWindow(root, self.path)
            image_path = self.path.parent/"viewer.png"
            Image.new("RGB", (180, 90), "black").save(image_path)
            window._current_image_paths = {"crop": image_path, "context": image_path}
            for kind in ("crop", "context"):
                window.open_image(kind)
                root.update()
                viewers = [child for child in root.winfo_children() if isinstance(child, tk.Toplevel)]
                self.assertEqual(len(viewers), 1)
                viewer = viewers[0]
                canvas = viewer.winfo_children()[0]
                self.assertIsInstance(canvas, tk.Canvas)
                self.assertEqual((viewer.winfo_width(), viewer.winfo_height()), (180,90))
                self.assertEqual((canvas.image.width(), canvas.image.height()), (180,90))
                viewer.geometry("640x480")
                root.update()
                self.assertEqual((canvas.image.width(), canvas.image.height()), (640,320))
                viewer.geometry("1000x750")
                root.update()
                self.assertEqual((canvas.image.width(), canvas.image.height()), (1000,500))
                viewer.geometry("150x100")
                root.update()
                self.assertEqual((canvas.image.width(), canvas.image.height()), (150,75))
                viewer.destroy()
        finally:
            root.destroy()

    def test_sort_search_confidence_discard_and_bulk_without_confirmation(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            data = document()
            data["tracks"][0]["confidence"] = .9
            self.path.write_text(json.dumps(data), encoding="utf-8")
            window = ReviewWindow(root, self.path)
            root.update()
            self.assertFalse(window.translation_editor.winfo_manager())
            self.assertEqual(window.source_title.cget("text"), "Source text (de)")
            window.sort_by("confidence")
            self.assertEqual(window.tree.get_children(), ("text-000002", "text-000001"))
            window.sort_by("confidence")
            self.assertEqual(window.tree.get_children(), ("text-000001", "text-000002"))
            window.sort_by("text")
            self.assertEqual(window.tree.get_children()[0], "text-000002")
            window.sort_by("characters")
            self.assertEqual(window.tree.get_children(), ("text-000002", "text-000001"))
            self.assertEqual(window.tree.set("text-000001","characters"), "5")
            window.sort_by("characters")
            self.assertEqual(window.tree.get_children(), ("text-000001", "text-000002"))
            window.session.track("text-000001")["text"] = "abcdefghijkl"
            window.session.track("text-000002")["text"] = "BB"
            window.refresh_list(force=True)
            window.sort_by("characters")
            self.assertEqual(window.tree.get_children(), ("text-000002", "text-000001"))
            self.assertEqual(window.tree.set("text-000001","characters"), "12")
            window.session.track("text-000001")["text"] = "S0nne"
            window.session.track("text-000002")["text"] = "8"
            window.refresh_list(force=True)
            window.search.set("0NN")
            window.refresh_list()
            self.assertEqual(window.tree.get_children(), ("text-000001",))
            window.search.set("000002")
            window.refresh_list()
            self.assertEqual(window.tree.get_children(), ("text-000002",))
            window.search.set("")
            window.refresh_list()
            window.confidence_threshold.set("85")
            window.confidence_mode.set("Below")
            self.assertEqual(window.tree.get_children(), ("text-000002",))
            window.confidence_mode.set("At least")
            self.assertEqual(window.tree.get_children(), ("text-000001",))
            self.assertFalse(window.references["Original OCR"][0].winfo_manager())
            window.editor.insert("end", " corrected")
            root.update()
            self.assertEqual(window.references["Original OCR"][0].winfo_manager(), "grid")
            raw = self.path.read_bytes()
            window.discard_button.invoke()
            root.update()
            self.assertEqual(window.editor.get("1.0", "end-1c"), "S0nne")
            self.assertEqual(self.path.read_bytes(), raw)
            window.confidence_threshold.set("0")
            window.select_all()
            root.update()
            self.assertEqual(len(window.tree.selection()), 2)
            with patch("tkinter.messagebox.askyesno", return_value=False) as confirm:
                window.bulk_decide("rejected")
                confirm.assert_not_called()
            self.assertTrue(all(not t["enabled"] for t in json.loads(self.path.read_text(encoding="utf-8"))["tracks"]))
            window.undo()
            root.update()
            self.assertEqual(len(window.tree.get_children()), 2)
            window.select_all()
            with patch("tkinter.messagebox.askyesno", return_value=False) as confirm:
                window.bulk_decide("accepted")
                confirm.assert_not_called()
            self.assertTrue(all(t["review_status"] == "accepted" for t in
                                json.loads(self.path.read_text(encoding="utf-8"))["tracks"]))
        finally:
            root.destroy()

    def test_translation_availability_and_live_reference_text(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            data = document()
            data.update(stage="translated", target_language="en")
            data["tracks"][0]["translated_text"] = "Sun"
            self.path.write_text(json.dumps(data), encoding="utf-8")
            window = ReviewWindow(root, self.path)
            root.update()
            self.assertEqual(window.translation_editor.winfo_manager(), "grid")
            self.assertEqual(window.editor.get("1.0", "end-1c"), "S0nne")
            self.assertEqual(window.translation_editor.get("1.0", "end-1c"), "Sun")
            self.assertEqual(window.translation_title.cget("text"), "Translation (en)")
            self.assertFalse(window.references["Source text"][0].winfo_manager())
            window.editor.delete("1.0", "end")
            window.editor.insert("1.0", "Sonne")
            with patch("tkinter.messagebox.askyesno", return_value=False):
                window.accept()
            root.update()
            window.filter_var.set("All")
            window.refresh_list(preferred="text-000001")
            self.assertEqual(window.translation_editor.winfo_manager(), "grid")
            self.assertTrue(window.session.track("text-000001")["translation_outdated"])
            window.editor.delete("1.0", "end")
            window.editor.insert("1.0", "Die Sonne")
            window.translation_editor.delete("1.0", "end")
            window.translation_editor.insert("1.0", "The sun")
            self.assertTrue(window.dirty())
            with patch("tkinter.messagebox.askyesnocancel", return_value=None):
                self.assertFalse(window.discard_allowed())
            with patch("tkinter.messagebox.askyesno", return_value=False):
                window.accept()
            saved = json.loads(self.path.read_text(encoding="utf-8"))["tracks"][0]
            self.assertEqual((saved["text"], saved["translated_text"]), ("Die Sonne", "The sun"))
            self.assertNotIn("translation_outdated", saved)
            window.session.undo()
            window.refresh_list(preferred="text-000001", force=True)
            self.assertEqual(window.editor.get("1.0", "end-1c"), "Sonne")
            self.assertEqual(window.translation_editor.get("1.0", "end-1c"), "Sun")
            with patch.object(window, "text_dialog") as dialog:
                window.translation_help()
                self.assertIn("--input", dialog.call_args.args[1])
                self.assertNotIn("--ocr-output", dialog.call_args.args[1])
                self.assertNotIn("--skip ocr", dialog.call_args.args[1])
                self.assertIn(str(self.path), dialog.call_args.args[1])
                window.show_reference("Original OCR")
                self.assertEqual(dialog.call_args.args[1], "S0nne")
        finally:
            root.destroy()
    def test_actual_tk_buttons_save_edit_and_reject_and_can_undo(self):
        try:
            import tkinter as tk
            from PIL import Image
        except ImportError:
            self.skipTest("Tk and Pillow are needed for GUI smoke checks")
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            from video_audio_translator.visual_review import ReviewWindow
            folder = self.path.with_suffix(".review")
            folder.mkdir()
            for index in (1,2):
                Image.new("RGB",(120,40),"black").save(folder/f"text-{index:06d}.png")
            window = ReviewWindow(root,self.path)
            root.update()
            self.assertEqual(window.identifier,"text-000001")
            window.editor.delete("1.0","end")
            window.editor.insert("1.0","Sonne")
            window.accept_button.invoke()
            root.update()
            self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["tracks"][0]["text"],"Sonne")
            self.assertEqual(window.identifier,"text-000002")
            window.reject()
            root.update()
            rejected = json.loads(self.path.read_text(encoding="utf-8"))["tracks"][1]
            self.assertFalse(rejected["enabled"])
            self.assertEqual(rejected["review_reasons"],[])
            self.assertEqual(len(window.tree.get_children()),0)
            window.undo()
            root.update()
            self.assertEqual(window.identifier,"text-000002")
        finally:
            root.destroy()
