"""Headless coverage for preview overlays, language rules and saved preferences."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from test_visual_transfer import fixture
from video_audio_translator.visual_review import ReviewSession
from video_audio_translator.visual_video_preview import (
    VideoPreviewDialog, VideoTextRenderer, preview_languages, preview_settings, text_tracks, validate_preview_settings,
)


class VideoTextTests(unittest.TestCase):
    def setUp(self):
        self.document = fixture()
        self.document["target_language"] = "en"
        self.document["tracks"] = self.document["tracks"][:1]
        self.document["tracks"][0]["translated_text"] = "Sun"

    def test_default_and_language_inventory_include_ocr_only_and_track_languages(self):
        self.assertEqual(preview_settings(self.document), {"with_text": True, "force_text": False, "language": "en", "jump_seconds": 10, "playback_speed": 1.0})
        self.document.pop("target_language")
        self.document["tracks"][0]["language"] = "uk"
        self.assertEqual(preview_languages(self.document), ("de", "uk"))
        self.assertEqual(preview_settings(self.document)["language"], "de")
        self.document["processing"]["visual_review"] = {"video_preview": {"with_text": "false", "language": "xx"}}
        self.assertTrue(preview_settings(self.document)["with_text"])
        self.assertEqual(preview_settings(self.document)["language"], "de")

    def test_same_language_needs_force_and_uses_corrected_source_text(self):
        self.assertEqual(text_tracks(self.document, "de", False), [])
        forced = text_tracks(self.document, "de", True)
        self.assertEqual(forced[0]["translated_text"], "Alpha")
        self.assertEqual(text_tracks(self.document, "en", False)[0]["translated_text"], "Sun")

    def test_force_renders_already_target_tracks_and_pending_targets_remain_suppressed(self):
        track = self.document["tracks"][0]
        track.update(language="en", translation_status="already-target-language")
        self.assertEqual(text_tracks(self.document, "en", False), [])
        forced = text_tracks(self.document, "en", True)
        self.assertNotIn("translation_status", forced[0])
        original = Image.new("RGB", (500, 200), "white")
        rendered = VideoTextRenderer(self.document, {}, "en", True)(original, .5)
        self.assertNotEqual(rendered.tobytes(), original.tobytes())
        track["_translation_request"] = "pending"
        suppressed = VideoTextRenderer(self.document, {}, "en", True)(original, .5)
        self.assertEqual(suppressed.tobytes(), original.tobytes())

    def test_actual_rendering_respects_language_timeline_and_input_immutability(self):
        before = copy.deepcopy(self.document)
        original = Image.new("RGB", (500, 200), "white")
        renderer = VideoTextRenderer(self.document, {}, "en", False)
        self.assertNotEqual(renderer(original, .5).tobytes(), original.tobytes())
        self.assertEqual(renderer(original, 2).tobytes(), original.tobytes())
        self.assertEqual(VideoTextRenderer(self.document, {}, "de", False)(original, .5).tobytes(), original.tobytes())
        self.assertNotEqual(VideoTextRenderer(self.document, {}, "de", True)(original, .5).tobytes(), original.tobytes())
        self.assertEqual(self.document, before)

    def test_validation_rejects_invalid_preferences(self):
        for values in ({}, {"with_text": 1, "force_text": False, "language": "en"},
                       {"with_text": True, "force_text": False, "language": "xx"}):
            with self.assertRaises(ValueError):
                validate_preview_settings(self.document, values)


class VideoPreferenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "visual.json"
        self.path.write_text(json.dumps(fixture()), encoding="utf-8")
        self.session = ReviewSession(self.path)
        # Hard links used for first-save backups are unavailable in restricted
        # Windows runners. The backup itself is unrelated to these preferences.
        self.session.backup_path.write_bytes(self.path.read_bytes())
        self.values = {"with_text": False, "force_text": True, "language": "de", "jump_seconds": -12.5, "playback_speed": 1.5}

    def test_save_reload_and_no_undo_entry(self):
        self.session.save_video_preview_settings(self.values)
        self.assertEqual(preview_settings(ReviewSession(self.path).document), self.values)
        self.assertEqual(self.session.undo_stack, [])

    def test_save_failure_restores_metadata_and_snapshot_is_immutable(self):
        before = copy.deepcopy(self.session.document)
        with patch.object(self.session, "_commit", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                self.session.save_video_preview_settings(self.values)
        self.assertEqual(self.session.document, before)
        self.session.enable_background_saves()
        self.addCleanup(self.session.save_queue.shutdown)
        with patch.object(self.session.save_queue, "submit") as submit:
            self.session.save_video_preview_settings(self.values)
            first = submit.call_args.args[0]
            self.session.save_video_preview_settings(dict(self.values, with_text=True))
        self.assertFalse(first["processing"]["visual_review"]["video_preview"]["with_text"])

    def test_family_undo_preserves_latest_preview_choices(self):
        from test_visual_family_selection import family_document, name
        self.path.write_text(json.dumps(family_document()), encoding="utf-8")
        session = ReviewSession(self.path)
        session.release_frames_from_parent([name(2)])
        session.save_video_preview_settings(self.values)
        session.undo()
        self.assertEqual(preview_settings(ReviewSession(self.path).document), self.values)


class PreviewControlTests(unittest.TestCase):
    def test_single_transport_button_tracks_state_and_dispatches_action(self):
        dialog = VideoPreviewDialog.__new__(VideoPreviewDialog)
        dialog.play_pause_button = Mock()
        dialog.play, dialog.pause, dialog.resume = Mock(), Mock(), Mock()
        for state, symbol, action in (("stopped", "▶", dialog.play), ("loading", "||", dialog.pause),
                                       ("playing", "||", dialog.pause), ("paused", "▶", dialog.resume),
                                       ("finished", "▶", dialog.play)):
            with self.subTest(state=state):
                dialog.play.reset_mock()
                dialog.pause.reset_mock()
                dialog.resume.reset_mock()
                dialog.transport_state = state
                dialog.play_pause_button.configure.assert_called_with(text=symbol)
                dialog.toggle_playback()
                action.assert_called_once()

    def dialog(self):
        dialog = VideoPreviewDialog.__new__(VideoPreviewDialog)
        dialog.session, dialog.status, dialog.stop = Mock(), Mock(), Mock()
        dialog.with_text, dialog.force_text, dialog.language = Mock(), Mock(), Mock()
        dialog.with_text.get.return_value = False
        dialog.force_text.get.return_value = True
        dialog.language.get.return_value = "de"
        dialog.jump_seconds = Mock()
        dialog.jump_seconds.get.return_value = "-12.5"
        dialog.playback_speed = Mock()
        dialog.playback_speed.get.return_value = "1.5"
        dialog._saved_settings = {"with_text": True, "force_text": False, "language": "en"}
        return dialog

    def test_changing_a_control_stops_playback_and_saves_all_choices(self):
        dialog = self.dialog()
        dialog.settings_changed()
        dialog.stop.assert_called_once()
        dialog.session.save_video_preview_settings.assert_called_once_with(
            {"with_text": False, "force_text": True, "language": "de", "jump_seconds": -12.5, "playback_speed": 1.5})

    def test_failed_settings_save_restores_controls_and_shows_inline_error(self):
        dialog = self.dialog()
        dialog.session.save_video_preview_settings.side_effect = OSError("external change")
        dialog.settings_changed()
        dialog.with_text.set.assert_called_once_with(True)
        dialog.force_text.set.assert_called_once_with(False)
        dialog.language.set.assert_called_once_with("en")
        self.assertIn("external change", dialog.status.set.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
