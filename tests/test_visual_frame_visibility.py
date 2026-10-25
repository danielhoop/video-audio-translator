"""Frame-local visibility preserves shared text, review access and saved drafts."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_family_selection import family_document, name
from test_visual_review_save import assessor
from video_audio_translator.visual_review import ReviewSession, ReviewWindow, frame_index
from video_audio_translator.visual_timeline import active_at, display_spans, hidden_at
from video_audio_translator.visual_render import patch_render_intervals
from video_audio_translator.video_translation import validate_visual


class FrameVisibilityTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "visual.json"
        self.original = family_document()
        self.original["tracks"][0].update(end=8, translated_text="Shared translation")
        self.path.write_text(json.dumps(self.original), encoding="utf-8")
        self.session = ReviewSession(self.path)

    def test_hide_save_reload_restore_and_undo_without_changing_other_tracks(self):
        self.session.set_hidden_in_frame("text-1", name(3), True)
        loaded = ReviewSession(self.path)
        track = loaded.track("text-1")
        self.assertEqual(display_spans(track), [(0, 2), (3, 8)])
        self.assertTrue(track["enabled"])
        self.assertEqual(track["text"], self.original["tracks"][0]["text"])
        self.assertEqual(track["translated_text"], "Shared translation")
        self.assertEqual(loaded.document["tracks"][1:], self.original["tracks"][1:])
        frames = {frame["name"]: frame for frame in frame_index(loaded.document)}
        self.assertIn("text-1", frames[name(3)]["track_ids"])
        self.assertEqual(loaded.document["frame_text_lengths"]["frames"][name(3)]["translation_text_length"], 0)
        intervals, _ = patch_render_intervals(track, {"bbox": track["bbox"]}, [track])
        self.assertEqual(intervals, [(0, 2), (3, 8)])
        loaded.set_hidden_in_frame("text-1", name(3), False)
        self.assertEqual(display_spans(loaded.track("text-1")), [(0, 8)])
        loaded.undo()
        self.assertTrue(hidden_at(loaded.track("text-1"), 2))
        self.session.fingerprint = loaded.fingerprint
        self.session.undo()
        self.assertEqual(self.session.document["tracks"], self.original["tracks"])
        self.assertEqual(display_spans(self.session.track("text-1")), [(0, 8)])

    def test_adjacent_hidden_frames_can_be_restored_independently(self):
        for index in (3, 4):
            self.session.set_hidden_in_frame("text-1", name(index), True)
        self.assertEqual(self.session.track("text-1")["hidden_spans"], [{"start": 2, "end": 4}])
        self.session.set_hidden_in_frame("text-1", name(3), False)
        track = self.session.track("text-1")
        self.assertTrue(active_at(track, 2))
        self.assertFalse(active_at(track, 3))
        self.assertTrue(active_at(track, 4))

    def test_existing_gaps_and_excluded_state_are_preserved_on_restore(self):
        track = self.session.track("text-1")
        track.update(enabled=False, display_spans=[{"start": 0, "end": 3}, {"start": 5, "end": 8}])
        self.session.set_hidden_in_frame("text-1", name(3), True)
        self.session.set_hidden_in_frame("text-1", name(3), False)
        track = self.session.track("text-1")
        self.assertEqual(display_spans(track), [(0, 3), (5, 8)])
        self.assertFalse(track["enabled"])

    def test_final_frame_is_capped_at_video_duration(self):
        self.session.set_hidden_in_frame("text-1", name(8), True)
        self.assertEqual(self.session.track("text-1")["hidden_spans"], [{"start": 7, "end": 8}])

    def test_failed_publication_preserves_document_and_undo(self):
        before = copy.deepcopy(self.session.document)
        with patch.object(self.session, "_commit", side_effect=ValueError("external change")):
            with self.assertRaisesRegex(ValueError, "external change"):
                self.session.set_hidden_in_frame("text-1", name(3), True)
        self.assertEqual(self.session.document, before)
        self.assertEqual(self.session.undo_stack, [])

    def test_queued_snapshots_are_immutable_and_persist_final_visibility(self):
        self.session.enable_background_saves(assessor())
        queue = self.session.save_queue
        self.addCleanup(queue.shutdown)
        before = self.session.document
        self.session.set_hidden_in_frame("text-1", name(3), True)
        first = self.session.document
        self.session.set_hidden_in_frame("text-1", name(4), True)
        self.assertNotIn("hidden_spans", before["tracks"][0])
        self.assertEqual(first["tracks"][0]["hidden_spans"], [{"start": 2, "end": 3}])
        queue.executor.submit(lambda: None).result(timeout=10)
        self.assertIsNone(queue.error)
        saved = ReviewSession(self.path)
        self.assertEqual(saved.track("text-1")["hidden_spans"], [{"start": 2, "end": 4}])

    def test_invalid_hidden_intervals_fail_validation(self):
        for spans in (None, [{"start": 2, "end": 1}], [{"start": 0, "end": float("inf")}],
                      [{"start": 0, "end": 9}], [{"start": 0, "end": 2}, {"start": 1, "end": 3}]):
            data = copy.deepcopy(self.original)
            data["tracks"][0]["hidden_spans"] = spans
            with self.subTest(spans=spans), self.assertRaisesRegex(ValueError, "hidden_spans"):
                validate_visual(data)

    def test_preview_and_encoded_video_hide_only_the_selected_interval(self):
        try:
            import av
            from PIL import Image
        except ImportError as error:
            self.skipTest(str(error))
        from collections import OrderedDict
        from fractions import Fraction
        from types import SimpleNamespace
        from test_visual_transfer import fixture
        from video_audio_translator.visual_render import render_video
        from video_audio_translator.visual_review_render import FinalTextPreview
        from video_audio_translator.visual_text import DEFAULTS

        data = fixture()
        track = data["tracks"][0]
        track.update(end=2, translated_text="Sun", hidden_spans=[{"start": 0.5, "end": 1.5}])
        data["tracks"] = [track]
        data["source"]["duration"] = 2
        preview = FinalTextPreview.__new__(FinalTextPreview)
        preview.cache, preview.cache_bytes = OrderedDict(), 0
        for timestamp, visible in ((0, True), (0.5, False), (1, False), (1.5, True)):
            image, _ = preview._render(Image.new("RGB", (500, 200), "white"), [track],
                                       (500, 200), DEFAULTS, "sample.jpg", timestamp)
            pixel = image.getpixel((10, 20))
            self.assertEqual(max(pixel) < 100, visible)
        media = self.path.parent / "source.mp4"
        output = self.path.parent / "rendered.mp4"
        with av.open(str(media), "w") as container:
            stream = container.add_stream("libx264", rate=4)
            stream.width, stream.height, stream.pix_fmt = 500, 200, "yuv420p"
            for index in range(8):
                frame = av.VideoFrame.from_image(Image.new("RGB", (500, 200), "white"))
                frame.pts, frame.time_base = index, Fraction(1, 4)
                for packet in stream.encode(frame):
                    container.mux(packet)
            for packet in stream.encode():
                container.mux(packet)
        args = SimpleNamespace(input=media, translated_audio=None, target_language="en", overwrite=True, font=None)
        render_video(args, media, output, data, DEFAULTS)
        with av.open(str(output)) as container:
            pixels = [frame.to_image().getpixel((10, 20)) for frame in container.decode(video=0)]
        self.assertEqual(len(pixels), 8)
        for index, pixel in enumerate(pixels):
            self.assertEqual(max(pixel) < 100, index in (0, 1, 6, 7))
        report = json.loads(output.with_suffix(".render.json").read_text())
        self.assertEqual(report["tracks"][0]["rendered_intervals"],
                         [{"start": 0, "end": 0.5}, {"start": 1.5, "end": 2}])

    def test_checkbox_keeps_frame_context_and_editor_drafts(self):
        import tkinter as tk
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        owner = ReviewWindow(root, self.path)
        owner.hide_similar.set(False)
        owner.set_selected_frames_filter([name(3)])
        owner.identifier = "text-1"
        owner.show_current()
        self.assertEqual(owner.selected_frame_name(), name(3))
        self.assertEqual(str(owner.hidden_in_frame_box.cget("state")), "normal")
        owner.editor.insert("end", " draft")
        draft = owner.editor.get("1.0", "end-1c")
        owner.included_var.set(False)
        owner.toggle_inclusion()
        pending = owner._pending_inclusion
        owner.hidden_in_frame_box.invoke()
        self.assertFalse(active_at(owner.session.track("text-1"), 2))
        self.assertEqual(owner.editor.get("1.0", "end-1c"), draft)
        self.assertEqual(owner._pending_inclusion, pending)
        owner.refresh_list(force=True)
        owner.identifier = "text-1"
        owner.show_current()
        self.assertTrue(owner.hidden_in_frame_var.get())
        owner.hidden_in_frame_box.invoke()
        self.assertTrue(active_at(owner.session.track("text-1"), 2))


if __name__ == "__main__":
    unittest.main()
