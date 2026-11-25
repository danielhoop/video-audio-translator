"""Final-text previews reuse export rules and discard obsolete navigation results."""

import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from test_visual_transfer import fixture
from video_audio_translator.visual_review_render import FinalTextPreview
from video_audio_translator.visual_render import make_patch, resolve_font, patch_render_intervals
from video_audio_translator.visual_text import DEFAULTS
from types import SimpleNamespace


class PreviewRenderTests(unittest.TestCase):
    def test_annotations_respect_active_tracks_and_selection(self):
        from video_audio_translator.visual_review_render import annotate_tracks
        tracks = [copy.deepcopy(self.data['tracks'][0]) for _ in range(4)]
        for index, track in enumerate(tracks):
            track.update(id=str(index), bbox=[10 + index * 100, 10, 80 + index * 100, 40],
                         start=0, end=2, enabled=True)
        tracks[2]['enabled'] = False
        tracks[3]['hidden_spans'] = [{'start': 0, 'end': 2}]
        document = dict(self.data, tracks=tracks, source=dict(self.data['source'], width=500, height=200))
        image = annotate_tracks(self.image, document, 1, framed=True)
        self.assertEqual(image.getpixel((10, 10)), (160, 32, 240))
        self.assertEqual(image.getpixel((110, 10)), (160, 32, 240))
        self.assertEqual(image.getpixel((210, 10)), (255, 255, 255))
        self.assertEqual(image.getpixel((310, 10)), (255, 255, 255))
        image = annotate_tracks(self.image, document, 1, ['1'], framed=True)
        self.assertEqual(image.getpixel((10, 10)), (255, 255, 255))
        self.assertEqual(image.getpixel((110, 10)), (160, 32, 240))

    def test_tall_merged_box_has_only_text_height_and_padding_without_labels(self):
        from PIL import ImageChops
        track = dict(self.data['tracks'][0], id='me-000045', bbox=[330, 273, 591, 350],
                     translated_text='galactic "Birkeland" streams', merged_from=['a', 'b'])
        font = resolve_font(SimpleNamespace(font=None), DEFAULTS)
        patch_image, _, layout = make_patch(track, (1280, 720), font, DEFAULTS)
        background = Image.new('RGB', patch_image.size, tuple(layout['background']))
        ink = ImageChops.difference(patch_image, background).getbbox()
        padding = max(2, round(77 * DEFAULTS['padding']))
        self.assertLessEqual(ink[1], padding + 1)
        self.assertLessEqual(patch_image.height - ink[3], padding + 1)
        self.assertLess(patch_image.height, layout['erase_bbox'][3] - layout['erase_bbox'][1])
        self.assertEqual(patch_image.height, layout['bbox'][3] - layout['bbox'][1])
        self.assertEqual(layout['lines'], ['galactic "Birkeland"', 'streams'])

    def test_rotated_labels_use_current_text_lines_for_all_element_types(self):
        track = copy.deepcopy(self.data['tracks'][0])
        track.update(manual_created=True, rotation=270, bbox=[11, 92, 53, 546], line_count=3,
                     translated_text='Brightness (compared to the Sun)')
        before = copy.deepcopy(track)
        font = resolve_font(SimpleNamespace(font=None), DEFAULTS)
        _, _, actual = make_patch(track, (1280, 720), font, DEFAULTS)
        _, _, expected = make_patch(dict(track, line_count=1), (1280, 720), font, DEFAULTS)
        _, _, automatic = make_patch(dict(track, manual_created=False), (1280, 720), font, DEFAULTS)
        self.assertEqual(actual['font_size'], expected['font_size'])
        self.assertEqual(actual['font_size'], automatic['font_size'])
        self.assertGreater(actual['font_size'], 28)
        self.assertEqual(actual['lines'], ['Brightness (compared to the Sun)'])
        self.assertEqual(actual['rotation'], 270)
        self.assertFalse(actual['enlarged'])
        self.assertEqual(track, before)

    def test_selection_outline_uses_final_enlarged_arranged_box(self):
        from video_audio_translator.visual_overlap import compose_patches
        tracks = [copy.deepcopy(self.data['tracks'][0]) for _ in range(2)]
        tracks[1].update(id='second-track', bbox=[10, 54, 90, 84])
        settings = dict(DEFAULTS, preview_labelled=True, preview_selected_id='second-track')
        with patch('video_audio_translator.visual_overlap.compose_patches', wraps=compose_patches) as compose:
            image, _ = self.preview._render(self.image, tracks, (500, 200), settings, 'sample.jpg', 0)
        _, diagnostics = compose_patches(*compose.call_args.args)
        placement = next(item for item in diagnostics['placements'] if item['id'] == 'second-track')
        x0, y0, x1, y1 = map(round, placement['bbox'])
        self.assertEqual(image.getpixel((x0, y0)), (160, 32, 240))
        self.assertEqual(image.getpixel((x1 - 1, y1 - 1)), (160, 32, 240))
        cached = len(self.preview.cache)
        settings['preview_selected_id'] = tracks[0]['id']
        self.preview._render(self.image, tracks, (500, 200), settings, 'sample.jpg', 0)
        self.assertEqual(len(self.preview.cache), cached)

    def test_labels_enlarge_boxes_before_overlap_arrangement_without_changing_cache(self):
        from video_audio_translator.visual_overlap import compose_patches, intersection
        tracks = [copy.deepcopy(self.data['tracks'][0]) for _ in range(2)]
        tracks[1].update(id='second-track', bbox=[10, 54, 90, 84])
        before = copy.deepcopy(tracks)
        settings = dict(DEFAULTS, preview_labelled=True)
        with patch('video_audio_translator.visual_overlap.compose_patches', wraps=compose_patches) as compose:
            image, _ = self.preview._render(self.image, tracks, (500, 200), settings, 'sample.jpg', 0)
        prepared = compose.call_args.args[1]
        for entry in prepared:
            self.assertGreater(entry['layout']['bbox'][3] - entry['layout']['bbox'][1], 30)
            self.assertEqual(entry['patch'].height, entry['layout']['bbox'][3] - entry['layout']['bbox'][1])
        _, diagnostics = compose_patches(self.image, prepared, (500, 200), settings['minimum_font_size'])
        left, right = diagnostics['placements']
        self.assertFalse(all(value > 0 for value in intersection(left['bbox'], right['bbox'])))
        self.assertEqual(tracks, before)
        self.assertTrue(all(entry['patch'].height > cached[0].height
                            for entry, cached in zip(prepared, self.preview.cache.values())))
        self.assertNotEqual(image.tobytes(), self.image.tobytes())

    def setUp(self):
        self.preview = FinalTextPreview.__new__(FinalTextPreview)
        from collections import OrderedDict
        self.preview.cache = OrderedDict()
        self.preview.cache_bytes = 0
        self.data = fixture()
        for track in self.data["tracks"]:
            track["translated_text"] = "Sun"
        self.image = Image.new("RGB", (500, 200), "white")

    def render(self, tracks=None, timestamp=0):
        return self.preview._render(self.image, tracks or self.data["tracks"],
                                    self.image.size, DEFAULTS, "sample-000001.jpg", timestamp)

    def test_pixels_match_export_patch_and_cache_invalidates_after_edit(self):
        track = self.data["tracks"][0]
        expected = self.image.copy()
        font = resolve_font(SimpleNamespace(font=None), DEFAULTS)
        patch_image, position, layout = make_patch(track, expected.size, font, DEFAULTS)
        if 'erase_bbox' in layout:
            from PIL import ImageDraw
            x0, y0, x1, y1 = layout['erase_bbox']
            ImageDraw.Draw(expected).rectangle((x0, y0, x1-1, y1-1), fill=tuple(layout['background']))
        expected.paste(patch_image, position)
        image, _ = self.render()
        self.assertEqual(image.tobytes(), expected.tobytes())
        with patch("video_audio_translator.visual_render.make_patch", wraps=make_patch) as draw:
            self.render()
            draw.assert_not_called()
            track["translated_text"] = "Moon"
            self.assertNotEqual(self.render()[0].tobytes(), image.tobytes())
            draw.assert_called_once()

    def test_per_frame_sampling_uses_original_pixels_and_keeps_saved_style(self):
        track = dict(self.data["tracks"][0], sample_background=True)
        original = copy.deepcopy(track)
        for color in ((25, 25, 25), (240, 240, 240)):
            self.image = Image.new("RGB", (500, 200), color)
            rendered, note = self.render([track])
            self.assertNotIn("Unrendered", note)
            self.assertEqual(rendered.getpixel((10, 20)), color)
            self.assertNotEqual(rendered.tobytes(), self.image.tobytes())
        self.assertEqual(track, original)

    def test_excluded_pending_and_wrong_time_keep_original_pixels(self):
        for change in ({"enabled": False},
                       {"_translation_request": "pending"}, {"translated_text": ""}):
            with self.subTest(change=change):
                track = dict(self.data["tracks"][0], **change)
                image, _ = self.render([track])
                self.assertEqual(image.tobytes(), self.image.tobytes())
        image, _ = self.render([self.data["tracks"][0]], timestamp=2)
        self.assertEqual(image.tobytes(), self.image.tobytes())

    def test_uncovered_target_language_text_keeps_original_pixels(self):
        track = dict(self.data['tracks'][0], translation_status='already-target-language')
        image, _ = self.render([track])
        self.assertEqual(image.tobytes(), self.image.tobytes())

    def test_sample_004008_already_target_text_is_pushed_below_translation(self):
        from video_audio_translator.visual_overlap import compose_patches
        from video_audio_translator.visual_render import track_render_reason

        # Actual patch geometry: enlarged quotation, author, then book title.
        entries = [
            ('text-004368', [899, 546, 1151, 579], '- Arthur Eddington', True),
            ('text-004369', [689, 578, 1159, 608],
             'The Internal Constitution of the Stars (1926)', True),
            ('text-004370', [380, 117, 1206, 588], 'Translated quotation', False),
        ]
        tracks = []
        for identifier, box, text, already_target in entries:
            track = dict(self.data['tracks'][0], id=identifier, bbox=box,
                         translated_text=text, enabled=True, reviewed=True)
            if already_target:
                track.update(text=text, language='en', translation_status='already-target-language')
            self.assertIsNone(track_render_reason(track))  # Export uses this same gate.
            tracks.append(track)
        before = copy.deepcopy(tracks)

        def patch_for(track, *args):
            box = track['bbox']
            return (Image.new('RGB', (box[2]-box[0], box[3]-box[1]), 'black'),
                    box[:2], {'bbox': box[:], 'font_size': 24, 'background': [255, 255, 255]})

        image = Image.new('RGB', (1280, 720), 'white')
        with patch('video_audio_translator.visual_render.make_patch', side_effect=patch_for), \
                patch('video_audio_translator.visual_overlap.compose_patches', wraps=compose_patches) as compose:
            _, note = self.preview._render(image, tracks, image.size, DEFAULTS, 'sample-004008', 0)
        _, diagnostics = compose_patches(*compose.call_args.args)
        self.assertEqual(len(diagnostics['placements']), 3)
        title = next(p for p in diagnostics['placements'] if p['id'] == 'text-004369')
        self.assertEqual(title['bbox'], [689, 621, 1159, 651])
        self.assertFalse(diagnostics['remaining_overlaps'])
        self.assertNotIn('Unrendered', note)
        self.assertEqual(tracks, before)

    def test_explicit_display_spans_render_outside_original_times_and_preserve_gaps(self):
        track = dict(self.data["tracks"][0], display_spans=[
            {"start": 0, "end": 0.5}, {"start": 1.5, "end": 2}])
        first, _ = self.render([track], timestamp=0.25)
        last, _ = self.render([track], timestamp=1.75)
        gap, _ = self.render([track], timestamp=1)
        self.assertEqual(first.tobytes(), last.tobytes())
        self.assertNotEqual(first.tobytes(), self.image.tobytes())
        self.assertEqual(gap.tobytes(), self.image.tobytes())

    def test_unreviewed_text_renders_by_default_but_can_be_hidden(self):
        from video_audio_translator.visual_render import track_render_reason
        track = dict(self.data["tracks"][0], reviewed=False,
                     review_reasons=["low-confidence", "low-dictionary-coverage"])
        original = copy.deepcopy(track)
        self.assertIsNone(track_render_reason(track))
        self.assertIn("low-confidence", track_render_reason(track, hide_text_for_review=True))
        image, _ = self.render([track])
        self.assertNotEqual(image.tobytes(), self.image.tobytes())
        self.assertEqual(track, original)
        self.assertIsNone(track_render_reason(dict(track, reviewed=True), hide_text_for_review=True))

    def test_overlapping_preview_shares_background_only_while_both_are_active(self):
        track = dict(self.data["tracks"][0], end=3)
        other = dict(track, id="overlap", start=1, end=2)
        for timestamp, expected in ((0, (0, 0, 0)), (1, (255, 255, 255)), (2, (0, 0, 0))):
            image, note = self.render([track, other], timestamp=timestamp)
            self.assertNotIn("Unrendered", note)
            self.assertEqual(image.getpixel((10, 20)), expected)
        # Excluded regions must not change an otherwise isolated track's color.
        other["enabled"] = False
        image, _ = self.render([track, other], timestamp=1)
        self.assertEqual(image.getpixel((10, 20)), (0, 0, 0))

    def test_retained_outdated_translation_is_rendered_without_clearing_its_flag(self):
        track = dict(self.data["tracks"][0], translation_outdated=True, translation_status="needs-translation")
        expected, _ = self.render([self.data["tracks"][0]])
        image, note = self.render([track])
        self.assertEqual(image.tobytes(), expected.tobytes())
        self.assertNotEqual(image.tobytes(), self.image.tobytes())
        self.assertNotIn("Unrendered", note)
        self.assertTrue(track["translation_outdated"])

    @patch("video_audio_translator.visual_render.BLOCK_OVERLAPPING_TEXT", True)
    def test_overlap_keeps_original_and_explains_skipped_text(self):
        other = dict(self.data["tracks"][0], id="overlapping", enabled=False)
        image, note = self.render([self.data["tracks"][0], other])
        self.assertEqual(image.tobytes(), self.image.tobytes())
        self.assertIn("cover another text block", note)

    @patch("video_audio_translator.visual_render.BLOCK_OVERLAPPING_TEXT", True)
    def test_future_blocker_does_not_hide_preview_before_it_appears(self):
        track = dict(self.data["tracks"][0], end=3)
        blocker = dict(track, id="later-block", start=2, enabled=False)
        before, note = self.render([track, blocker], timestamp=0)
        self.assertNotEqual(before.tobytes(), self.image.tobytes())
        self.assertNotIn("Unrendered", note)
        during, note = self.render([track, blocker], timestamp=2)
        self.assertEqual(during.tobytes(), self.image.tobytes())
        self.assertIn("later-block", note)
        # Returning to an earlier frame must recheck time even with a cached patch.
        returned, note = self.render([track, blocker], timestamp=1)
        self.assertEqual(returned.tobytes(), before.tobytes())
        self.assertNotIn("Unrendered", note)

    @patch("video_audio_translator.visual_render.BLOCK_OVERLAPPING_TEXT", True)
    def test_overlap_intervals_merge_and_keep_safe_parts_of_track(self):
        track = dict(self.data["tracks"][0], end=8)
        blockers = [dict(track, id=f"block-{i}", start=start, end=end)
                    for i, (start, end) in enumerate(((1, 2), (1.5, 3), (4, 5), (8, 9)))]
        allowed, blocked = patch_render_intervals(track, {"bbox": track["bbox"]}, [track, *blockers])
        self.assertEqual(allowed, [(0, 1), (3, 4), (5, 8)])
        self.assertEqual({block["track_id"] for block in blocked}, {"block-0", "block-1", "block-2"})

    def test_overlap_blocking_is_disabled_for_preview_and_export_by_default(self):
        track = dict(self.data["tracks"][0], end=3)
        other = dict(track, id="overlapping", enabled=False)
        expected, _ = self.render([track])
        actual, note = self.render([track, other])
        self.assertEqual(actual.tobytes(), expected.tobytes())
        self.assertNotIn("Unrendered", note)
        allowed, blocked = patch_render_intervals(track, {"bbox": track["bbox"]}, [track, other])
        self.assertEqual(allowed, [(0, 3)])
        self.assertEqual(blocked, [])


class PreviewWindowTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.root.destroy)

    def wait_until(self, condition):
        deadline = time.monotonic() + 5
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(condition())

    def test_navigation_discards_running_and_superseded_requests(self):
        preview = FinalTextPreview(self.root, {})
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        calls, results = [], []

        def render(image, tracks, dimensions, settings, name, timestamp):
            calls.append(name)
            if name == "first":
                started.set()
                release.wait(5)
            return image, name

        preview._render = render
        data = fixture()
        image = Image.new("RGB", (500, 200))
        for name in ("first", "second", "latest"):
            preview.request(image, data, name, 0, lambda image, note: results.append(note))
            if name == "first":
                self.assertTrue(started.wait(2))
        release.set()
        self.wait_until(lambda: bool(results))
        self.assertEqual(calls, ["first", "latest"])
        self.assertEqual(results, ["latest"])

    def test_both_windows_toggle_preview_without_discarding_editor_changes(self):
        from video_audio_translator.visual_review import ReviewWindow
        with tempfile.TemporaryDirectory() as folder:
            data = fixture()
            data.update(stage="translated", target_language="en")
            for track in data["tracks"]:
                track["translated_text"] = "Sun"
            path = Path(folder) / "visual.en.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            for index in (1, 2):
                Image.new("RGB", (500, 200), "white").save(Path(folder) / f"sample-{index:06d}.jpg")
            owner = ReviewWindow(self.root, path, review_directory=folder)
            owner.filter_var.set("All")
            owner.refresh_list(force=True)
            owner.open_frames()
            browser = owner._frame_browser
            self.assertFalse(owner.show_final_text.get())
            self.assertFalse(browser.show_final_text.get())
            owner.editor.insert("end", " unsaved")
            edited = owner.editor.get("1.0", "end-1c")
            before = copy.deepcopy(owner.session.document)
            for window, toggle in ((owner, owner.update_final_text_preview), (browser, browser.show_frame)):
                window.show_final_text.set(True)
                toggle()
                self.wait_until(lambda: window.final_text_preview.future is None)
                self.assertIn("Final text preview", (owner.context_caption if window is owner else browser.caption).cget("text"))
                window.show_final_text.set(False)
                toggle()
            self.assertEqual(owner.editor.get("1.0", "end-1c"), edited)
            self.assertEqual(owner.session.document, before)
            browser.window.destroy()


if __name__ == "__main__":
    unittest.main()
