"""Frame acceptance stays responsive and preserves edits while preparing/saving."""

import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.visual_review import ReviewSession, ReviewWindow
from video_audio_translator.visual_transfer import frame_regions, frames_for_transfer
from video_audio_translator.visual_transfer_ui import CandidateReview


class AsyncFrameTransferTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "visual.de.json"
        self.path.write_text(json.dumps(fixture()), encoding="utf-8")
        self.owner = ReviewWindow(self.root, self.path, async_saves=True)
        self.owner.open_frames()
        source, target = frames_for_transfer(self.owner.session.document)
        self.viewer = CandidateReview(self.owner._frame_browser, source,
            frame_regions(self.owner.session.document, source),
            [dict(target, distance_percent=9.09)], "matched_keep")

    def pump(self, condition):
        deadline = time.monotonic() + 10
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.005)
        self.assertTrue(condition(), "Background operation timed out")

    def tearDown(self):
        self.pump(lambda: not getattr(self.owner, "_pending_transfers", 0))
        self.owner.session.save_queue.shutdown()
        self.root.destroy()
        self.folder.cleanup()

    def test_prepare_and_save_are_async_rebase_edits_and_close_review_on_completion(self):
        entered, release = threading.Event(), threading.Event()
        saving, release_save = threading.Event(), threading.Event()
        prepare = ReviewSession.prepare_frame_transfer
        from video_audio_translator.video_translation import stage_json
        calls, threads = [], []

        def slow_prepare(*args, **kwargs):
            calls.append(1)
            threads.append(threading.get_ident())
            if len(calls) == 1:
                entered.set()
                if not release.wait(10):
                    raise RuntimeError("Preparation test timed out")
            return prepare(*args, **kwargs)

        def slow_save(*args, **kwargs):
            threads.append(threading.get_ident())
            saving.set()
            if not release_save.wait(10):
                raise RuntimeError("Save test timed out")
            return stage_json(*args, **kwargs)

        with patch.object(ReviewSession, "prepare_frame_transfer", side_effect=slow_prepare), \
                patch("video_audio_translator.video_translation.stage_json", side_effect=slow_save):
            try:
                self.viewer.accept()
                self.pump(entered.is_set)
                heartbeat = []
                self.root.after(0, lambda: heartbeat.append(True))
                self.pump(lambda: bool(heartbeat))
                self.assertEqual(self.viewer.states["sample-000002.jpg"], "Applying")
                # An unrelated edit during preparation must survive publication.
                session = self.owner.session
                session._begin_edit(["t2"])
                session.track("t2")["text"] = "Concurrent correction"
                finished = []
                self.owner.after_pending_saves(lambda: finished.append(True))
                self.assertFalse(finished)
                release.set()
                self.pump(saving.is_set)
                self.pump(lambda: not self.viewer.window.winfo_exists())
                self.assertFalse(finished)
                self.assertGreaterEqual(len(calls), 2)
                self.assertEqual(session.track("t1")["text"], "Alpha")
                self.assertEqual(session.track("t2")["text"], "Concurrent correction")
                self.assertEqual(len(session.undo_stack), 1)
                self.assertNotIn(threading.get_ident(), threads)
                release_save.set()
                self.pump(lambda: bool(finished))
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                self.assertEqual(saved["tracks"][2]["text"], "Alpha")
                self.assertEqual(saved["tracks"][3]["text"], "Concurrent correction")
                session.undo()
                self.pump(lambda: not session.save_queue.pending)
                self.assertEqual(session.track("t1")["text"], "before A")
            finally:
                release.set()
                release_save.set()

    def test_failed_transfer_stays_open_and_can_be_retried(self):
        with patch.object(ReviewSession, "prepare_frame_transfer", side_effect=ValueError("invalid transfer")), \
                patch("tkinter.messagebox.showerror") as error:
            self.viewer.accept()
            self.pump(lambda: not self.viewer.accepting)
            error.assert_called_once()
            self.assertTrue(self.viewer.window.winfo_exists())
            self.assertNotIn("sample-000002.jpg", self.viewer.states)
            self.assertFalse(self.owner.session.undo_stack)
        self.viewer.accept()
        self.pump(lambda: not self.viewer.window.winfo_exists())
        self.assertEqual(self.owner.session.track("t1")["text"], "Alpha")

    def test_excluding_the_last_candidate_closes_without_changes(self):
        original = self.path.read_bytes()
        self.viewer.exclude()
        self.assertFalse(self.viewer.window.winfo_exists())
        self.assertEqual(self.path.read_bytes(), original)

    def check_accept_remaining_preserves_excluded_frames(self):
        self.viewer.window.destroy()
        document = self.owner.session.document
        document['source'] = dict(document['source'], duration=6)
        for number in (3, 4, 5):
            for track in copy.deepcopy(document['tracks'][2:4]):
                image = f'sample-{number:06d}.jpg'
                track.update(id=f"{track['id']}-{number}", start=number - 1, end=number,
                             review_image=image, review_frame={'timestamp': number - 1, 'image': image},
                             observations=[{'timestamp': number - 1, 'sample_image': image,
                                            'raw_text': track['raw_text']}])
                document['tracks'].append(track)
        source, *targets = frames_for_transfer(document)
        self.viewer = CandidateReview(self.owner._frame_browser, source,
            frame_regions(document, source), [dict(frame, distance_percent=9.09) for frame in targets],
            'matched_keep')
        self.viewer.accept()
        self.pump(lambda: not self.viewer.accepting)
        self.viewer.exclude()  # Frame 2 is accepted, frame 3 excluded, frames 4/5 pending.
        document = self.owner.session.document
        excluded = copy.deepcopy([track for track in document['tracks'] if track['id'].endswith('-3')])
        original_tracks = copy.deepcopy(document['tracks'])
        self.assertEqual(self.viewer.accept_remaining_button.cget('text'), 'Accept for all remaining')
        with patch('tkinter.messagebox.showerror') as error:
            self.viewer.accept_remaining_button.invoke()
            self.pump(lambda: not self.viewer.accepting)
            error.assert_not_called()
        self.assertFalse(self.viewer.window.winfo_exists())
        self.assertEqual(self.viewer.states['sample-000003.jpg'], 'Excluded; no changes saved')
        self.assertEqual(self.viewer.states['sample-000002.jpg'], 'Accepted')
        self.assertEqual(self.viewer.states['sample-000004.jpg'], 'Accepted')
        self.assertEqual(self.viewer.states['sample-000005.jpg'], 'Accepted')
        session = self.owner.session
        self.assertEqual([track for track in session.document['tracks'] if track['id'].endswith('-3')], excluded)
        self.assertEqual(session.track('t1')['text'], 'Alpha')
        self.assertEqual(session.track('t1-4')['text'], 'Alpha')
        self.assertEqual(session.track('t1-5')['text'], 'Alpha')
        self.assertEqual(len(session.undo_stack), 2)  # Earlier acceptance plus one remaining batch.
        session.undo()
        self.assertEqual(session.document['tracks'], original_tracks)

    def test_accept_remaining_async_skips_excluded_and_closes_with_one_undo(self):
        self.check_accept_remaining_preserves_excluded_frames()

    def test_accept_remaining_sync_skips_excluded_and_closes_with_one_undo(self):
        self.owner.async_saves = False
        self.check_accept_remaining_preserves_excluded_frames()

    def test_accept_remaining_failure_stays_open_and_can_retry(self):
        with patch.object(ReviewSession, 'prepare_frame_transfer', side_effect=ValueError('invalid transfer')), \
                patch('tkinter.messagebox.showerror') as error:
            self.viewer.accept_remaining()
            self.assertTrue(self.viewer.accept_remaining_button.instate(['disabled']))
            self.pump(lambda: not self.viewer.accepting)
            error.assert_called_once()
            self.assertTrue(self.viewer.window.winfo_exists())
            self.assertFalse(self.viewer.states)
            self.assertFalse(self.owner.session.undo_stack)
        self.viewer.accept_remaining()
        self.pump(lambda: not self.viewer.window.winfo_exists())
        self.assertEqual(self.owner.session.track('t1')['text'], 'Alpha')
