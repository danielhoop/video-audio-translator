"""Hard 1:1 copies share authoritative tracks with gaps; lists match rendering."""

import json
import tempfile
import unittest
from pathlib import Path

from test_visual_family_selection import family_document, name
from video_audio_translator.video_translation import validate_visual
from video_audio_translator.visual_review import ReviewSession, frame_index
from video_audio_translator.visual_transfer import frame_regions, frames_for_transfer
from video_audio_translator.visual_timeline import active_at, display_spans
from video_audio_translator.visual_render import patch_render_intervals, track_render_reason


class DisplaySpanTests(unittest.TestCase):
    def prepare(self, indices=(2, 6)):
        document = family_document()
        document["processing"]["visual_review"]["similar_frame_groups"] = []
        document["tracks"][3].update(translated_text="Authoritative", enabled=True)
        frames = {frame["name"]: frame for frame in frames_for_transfer(document)}
        sources = frame_regions(document, frames[name(4)])
        working, previous = ReviewSession.prepare_frame_transfer(
            document, sources, [frames[name(i)] for i in indices], "replace_layout")
        return document, working, previous

    def test_shared_source_extends_to_selected_windows_without_filling_gaps(self):
        original, working, _ = self.prepare()
        source = working["tracks"][3]
        self.assertEqual(display_spans(source), [(1, 2), (3, 4), (5, 6)])
        self.assertEqual((source["start"], source["end"]), (3, 4))
        self.assertTrue(source["done"])
        for time in (1, 3, 5):
            self.assertTrue(active_at(source, time))
        for time in (0, 2, 4, 6):
            self.assertFalse(active_at(source, time))
        frames = {frame["name"]: frame for frame in frames_for_transfer(working)}
        self.assertEqual(frames[name(2)]["track_ids"], ["text-4"])
        self.assertEqual(frames[name(6)]["track_ids"], ["text-4"])
        self.assertEqual(frames[name(3)]["track_ids"], ["text-3"])
        for index in (2, 6):
            backup = working["tracks"][index - 1]
            self.assertFalse(backup["enabled"])
            self.assertTrue(backup["copy_backup"])
            self.assertEqual(backup["text"], original["tracks"][index - 1]["text"])
            self.assertEqual(backup["observations"], original["tracks"][index - 1]["observations"])
        self.assertEqual(len(working["tracks"]), len(original["tracks"]))
        validate_visual(working)

    def test_partial_destination_survives_outside_selected_frame(self):
        document = family_document()
        document["tracks"][1].update(start=0, end=8, translated_text="Previous")
        frames = {frame["name"]: frame for frame in frames_for_transfer(document)}
        working, _ = ReviewSession.prepare_frame_transfer(document,
            frame_regions(document, frames[name(4)]), [frames[name(6)]], "replace_layout")
        # The long-lived region is also in the source frame, so it is part of
        # that frame's authoritative set and must not be suppressed.
        self.assertTrue(active_at(working["tracks"][1], 5))
        document["tracks"][1].update(start=4, end=8)
        frames = {frame["name"]: frame for frame in frames_for_transfer(document)}
        working, _ = ReviewSession.prepare_frame_transfer(document,
            frame_regions(document, frames[name(4)]), [frames[name(6)]], "replace_layout")
        target = working["tracks"][1]
        self.assertEqual(display_spans(target), [(4, 5), (6, 8)])
        self.assertTrue(target["enabled"])
        self.assertFalse(active_at(target, 5))
        self.assertTrue(active_at(target, 6))
        self.assertEqual(target["copy_backup_state"]["display_spans"], [{"start": 4, "end": 8}])

    def test_render_intervals_have_same_gaps_and_backups_never_render(self):
        _, working, _ = self.prepare()
        source = working["tracks"][3]
        intervals, blocked = patch_render_intervals(source, {"bbox": source["bbox"]}, working["tracks"])
        self.assertEqual(intervals, [(1, 2), (3, 4), (5, 6)])
        self.assertEqual(blocked, [])
        self.assertEqual(track_render_reason(working["tracks"][1]), "hard-copy backup")

    def test_legacy_frame_search_membership_includes_unobserved_active_tracks(self):
        document = family_document()
        document["tracks"][0]["end"] = 3
        frames = {frame["name"]: frame for frame in frame_index(document)}
        self.assertIn("text-1", frames[name(2)]["track_ids"])
        self.assertIn("text-1", frames[name(3)]["track_ids"])
        self.assertNotIn("text-1", frames[name(4)]["track_ids"])

    def test_hard_copy_persists_and_undo_restores_original_tracks(self):
        original, _, _ = self.prepare()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "visual.json"
            path.write_text(json.dumps(original), encoding="utf-8")
            session = ReviewSession(path)
            frames = {frame["name"]: frame for frame in frames_for_transfer(original)}
            session.transfer_frames(frame_regions(original, frames[name(4)]),
                                    [frames[name(2)], frames[name(6)]], "replace_layout")
            self.assertEqual(len(session.undo_stack), 1)
            loaded = ReviewSession(path)
            self.assertEqual(display_spans(loaded.track("text-4")), [(1, 2), (3, 4), (5, 6)])
            session.undo()
            self.assertEqual(session.document, original)

    def test_invalid_display_spans_fail_validation(self):
        for spans in ([{"start": 2, "end": 1}], [{"start": 0, "end": float("inf")}],
                      [{"start": 0, "end": 9}], [{"start": 0, "end": 2}, {"start": 1, "end": 3}]):
            document = family_document()
            document["tracks"][0]["display_spans"] = spans
            with self.subTest(spans=spans), self.assertRaisesRegex(ValueError, "display_spans"):
                validate_visual(document)

    def test_real_video_export_obeys_display_gaps(self):
        try:
            import av
            from PIL import Image
        except ImportError as error:
            self.skipTest(str(error))
        from fractions import Fraction
        from types import SimpleNamespace
        from test_visual_transfer import fixture
        from video_audio_translator.visual_render import render_video, resolve_font
        from video_audio_translator.visual_text import DEFAULTS
        document = fixture()
        track = document["tracks"][0]
        track.update(translated_text="Sun", display_spans=[
            {"start": 0, "end": 0.5}, {"start": 1.5, "end": 2}])
        document["tracks"] = [track]
        document["source"]["duration"] = 2
        with tempfile.TemporaryDirectory() as folder:
            media = Path(folder) / "source.mp4"
            output = Path(folder) / "rendered.mp4"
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
            args.resolved_visual_font = resolve_font(SimpleNamespace(font=None), DEFAULTS)
            render_video(args, media, output, document, DEFAULTS)
            with av.open(str(output)) as container:
                pixels = [frame.to_image().getpixel((10, 20)) for frame in container.decode(video=0)]
            self.assertEqual(len(pixels), 8)
            for index, pixel in enumerate(pixels):
                if index in (0, 1, 6, 7):
                    self.assertLess(max(pixel), 100)
                else:
                    self.assertGreater(min(pixel), 240)
            report = json.loads(output.with_suffix(".render.json").read_text())
            self.assertEqual(report["tracks"][0]["rendered_intervals"], track["display_spans"])
