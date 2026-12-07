"""SQLite review history follows committed actions across worker and process restarts."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_review import document
from video_audio_translator.visual_review import ReviewSession, ReviewWindow


class ReviewHistoryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "example.de.visual.json"
        self.data = document()
        self.first, self.second = (track["id"] for track in self.data["tracks"])

    def open(self):
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        return ReviewSession(self.path, use_sqlite=True)

    def test_undo_redo_limit_recovery_and_branching(self):
        session = self.open()
        for number in range(1, 23):
            session.decide(self.first, "accepted", f"Text {number}")
        for number in range(21, 16, -1):
            self.assertEqual(session.undo(), self.first)
            self.assertEqual(session.track(self.first)["text"], f"Text {number}")
        session = ReviewSession(session.store.path)
        for number in range(18, 23):
            self.assertEqual(session.redo(), self.first)
            self.assertEqual(session.track(self.first)["text"], f"Text {number}")
        self.assertIsNone(session.redo())
        for _ in range(20):
            self.assertEqual(session.undo(), self.first)
        self.assertEqual(session.track(self.first)["text"], "Text 2")
        self.assertIsNone(session.undo())
        session.decide(self.first, "accepted", "New branch")
        self.assertIsNone(session.redo())
        self.assertEqual(session.undo(), self.first)
        self.assertEqual(session.track(self.first)["text"], "Text 2")

    def test_grouped_insert_delete_and_metadata_preserve_later_view_settings(self):
        self.data["tracks"][0]["manual_created"] = True
        session = self.open()
        original = session.document
        new = dict(original["tracks"][0], id="new-text", text="New")
        changes = dict(original, tracks=[original["tracks"][1], new])
        processing = original.get("processing", {})
        changes["processing"] = dict(processing, visual_review=dict(
            processing.get("visual_review", {}), similar_frame_groups=[]))
        session.commit_family_update(changes, [
            (self.first, original["tracks"][0]), ("new-text", None),
            ("__visual_review_processing__", processing),
        ])
        session.save_view_settings(show_final_text=True, hide_children=True)
        session.undo()
        self.assertEqual(session.document["tracks"], original["tracks"])
        review = session.document["processing"]["visual_review"]
        self.assertTrue(review["show_final_text"])
        self.assertNotIn("similar_frame_groups", review)
        session.redo()
        self.assertEqual(session.document["tracks"], changes["tracks"])
        self.assertEqual(session.document["processing"]["visual_review"]["similar_frame_groups"], [])

    def test_failed_queued_saves_retry_in_order_and_redo_reuses_translation(self):
        self.data.update(stage="translated", target_language="en")
        self.data["tracks"][0]["translated_text"] = "Sun"
        session = self.open()
        session.enable_background_saves()
        saver = session.save_queue
        self.addCleanup(saver.shutdown)
        with patch("video_audio_translator.visual_retranslation.translate_again", return_value=("House", {})) as translate:
            with patch.object(session.store, "write_rows", side_effect=OSError("disk full")):
                session.decide(self.first, "accepted", "Haus", auto_translate=True)
                session.decide(self.second, "rejected")
                saver.executor.submit(lambda: None).result(timeout=10)
            self.assertEqual(str(saver.error), "disk full")
            recovery = ReviewSession(session.store.path)
            self.assertIsNone(recovery.undo())
            self.assertEqual(recovery.track(self.first)["text"], "S0nne")

            saver.submit(session.document, retry=True)
            saver.executor.submit(lambda: None).result(timeout=10)
            self.assertIsNone(saver.error)
            self.assertEqual(session.undo(), self.second)
            self.assertTrue(session.track(self.second)["enabled"])
            self.assertEqual(session.track(self.first)["translated_text"], "House")
            self.assertEqual(session.undo(), self.first)
            self.assertEqual(session.track(self.first)["translated_text"], "Sun")
            self.assertEqual(session.redo(), self.first)
            self.assertEqual(session.track(self.first)["translated_text"], "House")
            self.assertEqual(session.redo(), self.second)
            self.assertFalse(session.track(self.second)["enabled"])
            translate.assert_called_once()

    def test_gui_undo_drains_queued_saves_before_restoring_and_redo_refreshes_editor(self):
        import tkinter as tk

        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.withdraw()
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        window = ReviewWindow(root, self.path, async_saves=True, use_sqlite=True)
        window.filter_var.set("All")
        self.addCleanup(window.session.save_queue.shutdown)
        self.addCleanup(lambda: root.after_cancel(window._save_poll))
        window.session.decide(self.first, "accepted", "Sonne")
        window.undo()
        window.session.save_queue.executor.submit(lambda: None).result(timeout=10)
        root.after_cancel(window._save_poll)
        window.poll_saves()
        self.assertEqual(window.session.track(self.first)["text"], "S0nne")
        window.redo_button.invoke()
        self.assertEqual(window.identifier, self.first)
        self.assertEqual(window.editor.get("1.0", "end-1c"), "Sonne")
