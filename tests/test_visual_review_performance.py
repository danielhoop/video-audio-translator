"""Ordinary saves reuse frame rows and avoid redundant GUI-wide refreshes."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewWindow


class FrameLengthCacheTests(unittest.TestCase):
    def test_family_declaration_reuses_frame_inventory(self):
        from video_audio_translator.visual_review import ReviewSession, frame_index

        with patch("video_audio_translator.visual_review.frame_index", wraps=frame_index) as index:
            ReviewSession.prepare_frame_children(family_document(), name(1), [name(3), name(4)])
        self.assertEqual(index.call_count, 1)

    def test_cache_matches_full_rebuild(self):
        from video_audio_translator.visual_frame_text import FrameTextLengthCache, update_frame_text_lengths

        original = family_document()
        cache = FrameTextLengthCache()
        first = cache.update(original)
        self.assertEqual(first["frame_text_lengths"], update_frame_text_lengths(original)["frame_text_lengths"])
        changed = dict(original, tracks=list(original["tracks"]))
        changed["tracks"][0] = dict(changed["tracks"][0], text="Changed", translated_text="Translation")
        with patch("video_audio_translator.visual_review.frame_index", side_effect=AssertionError("index rebuilt")):
            second = cache.update(changed)
        self.assertEqual(second["frame_text_lengths"], update_frame_text_lengths(changed)["frame_text_lengths"])
        changed_again = dict(changed, tracks=list(changed["tracks"]))
        changed_again["tracks"][0] = copy.deepcopy(changed["tracks"][0])
        changed_again["tracks"][0]["display_spans"] = []
        third = cache.update(changed_again)
        self.assertEqual(third["frame_text_lengths"], update_frame_text_lengths(changed_again)["frame_text_lengths"])


class ReviewRefreshTests(unittest.TestCase):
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
        self.owner.open_frames(name(1))
        self.browser = self.owner._frame_browser

    def poll_saves(self):
        if self.owner._save_poll is not None:
            self.root.after_cancel(self.owner._save_poll)
            self.owner._save_poll = None
        self.owner.poll_saves()

    def test_refresh_reuses_rows_index_and_loaded_thumbnails(self):
        browser = self.browser
        selected = browser.tree.selection()
        thumbnail = object()
        browser._thumbnails[name(1)] = thumbnail
        with patch.object(browser.tree, "delete") as delete, \
                patch.object(browser.tree, "insert") as insert, \
                patch.object(browser.tree, "set", wraps=browser.tree.set) as cells, \
                patch("video_audio_translator.visual_review.frame_index", side_effect=AssertionError("index rebuilt")):
            browser.refresh()
        delete.assert_not_called()
        insert.assert_not_called()
        cells.assert_not_called()
        self.assertIs(browser._thumbnails[name(1)], thumbnail)
        self.assertEqual(browser.tree.selection(), selected)

    def test_main_table_refresh_reuses_rows_and_updates_changed_values(self):
        owner = self.owner
        owner.filter_var.set('All')
        owner.refresh_list(force=True)
        selection = owner.tree.selection()
        with patch.object(owner.tree, 'delete') as delete, patch.object(owner.tree, 'insert') as insert:
            owner.refresh_list(force=True)
        delete.assert_not_called()
        insert.assert_not_called()
        self.assertEqual(owner.tree.selection(), selection)
        identifier = selection[0]
        owner.session._begin_edit([identifier])
        owner.session.track(identifier)['text'] = 'Corrected table text'
        with patch.object(owner.tree, 'delete') as delete, patch.object(owner.tree, 'insert') as insert:
            owner.refresh_list(force=True)
        delete.assert_not_called()
        insert.assert_not_called()
        self.assertEqual(owner.tree.set(identifier, 'text'), 'Corrected table text')

    def test_decision_updates_counts_and_tags_without_reinserting_row(self):
        browser = self.browser
        frame = browser.frames[name(1)]
        identifiers = set(frame["track_ids"])
        original = self.owner.session.document
        tracks = copy.deepcopy(original["tracks"])
        for track in tracks:
            if track["id"] in identifiers:
                track.update(enabled=False, reviewed=True, review_status="rejected", review_reasons=[])
        self.owner.session.document = dict(original, tracks=tracks)
        with patch.object(browser.tree, "insert") as insert:
            browser.refresh()
        insert.assert_not_called()
        self.assertEqual(browser.tree.set(name(1), "pending"), "0")
        self.assertIn("excluded", browser.tree.item(name(1), "tags"))

    def test_filter_removal_and_restoration_rebuilds_only_missing_rows(self):
        browser = self.browser
        before = browser.tree.get_children()
        browser.search.set("nonexistent-frame")
        browser.refresh()
        self.assertEqual(browser.tree.get_children(), ())
        browser.search.set("")
        browser.refresh()
        self.assertEqual(browser.tree.get_children(), before)
        self.assertIn("parent", browser.tree.set(name(1), "name"))

    def test_save_completion_without_visible_changes_does_not_refresh(self):
        owner = self.owner
        owner.ensure_save_worker()
        saver = owner.session.save_queue
        self.addCleanup(saver.shutdown)
        saved = copy.deepcopy(owner.session.document)
        saver.events.put(("saved", 1, saved))
        with patch.object(owner, "refresh_list") as refresh, \
                patch.object(owner, "refresh_after_decision") as decision, \
                patch.object(owner, "dirty", return_value=False):
            self.poll_saves()
        refresh.assert_not_called()
        decision.assert_not_called()

    def test_unchanged_save_keeps_dirty_editor_without_updating_all_cells(self):
        owner = self.owner
        owner.filter_var.set("All")
        owner.refresh_list(force=True)
        owner.ensure_save_worker()
        self.addCleanup(owner.session.save_queue.shutdown)
        owner.session.save_queue.events.put(("saved", 1, copy.deepcopy(owner.session.document)))
        owner.editor.insert("end", " unfinished edit")
        with patch.object(owner, "refresh_coverage_cells") as cells:
            self.poll_saves()
        cells.assert_not_called()
        self.assertTrue(owner.dirty())

    def test_timeline_change_invalidates_cached_frame_membership(self):
        browser = self.browser
        original = self.owner.session.document
        tracks = copy.deepcopy(original["tracks"])
        for track in tracks:
            track["display_spans"] = []
        self.owner.session.document = dict(original, tracks=tracks)
        browser.refresh()
        self.assertTrue(any(frame["track_ids"] for frame in browser.frames.values()))
        self.assertTrue(all(not names for names in self.owner.search_frame_membership().values()))
        self.assertTrue(any(int(browser.tree.set(row, "total")) > 0 for row in browser.tree.get_children()))


if __name__ == "__main__":
    unittest.main()
