"""Saved source/target preview selection is independent of the text editors."""

import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.visual_review import ReviewSession, ReviewWindow
from video_audio_translator.visual_review_render import preview_languages, preview_tracks


def document():
    data = fixture()
    data.update(stage="translated", target_language="en")
    for track in data["tracks"]:
        track["translated_text"] = "English target"
    return data


class PreviewLanguageTests(unittest.TestCase):
    def test_saved_font_reaches_preview_and_explicit_export_font_wins(self):
        from types import SimpleNamespace
        from video_audio_translator.visual_review_render import FinalTextPreview
        from video_audio_translator.visual_render import resolve_font
        from video_audio_translator.visual_text import DEFAULTS
        data = document()
        data['processing']['visual_review'] = {'target_font': 'saved-font.ttf'}
        preview = FinalTextPreview.__new__(FinalTextPreview)
        preview.settings, preview.generation, preview.future = DEFAULTS, 0, object()
        preview.request(None, data, 'sample-000001.jpg', 0, lambda *args: None)
        self.assertEqual(preview.pending[4]['font'], 'saved-font.ttf')
        self.assertEqual(DEFAULTS['font'], None)
        with patch('PIL.ImageFont.truetype', side_effect=lambda path, size: SimpleNamespace(path=path)):
            self.assertEqual(resolve_font(SimpleNamespace(font=None), DEFAULTS, data),
                             str(Path('saved-font.ttf').resolve()))
            self.assertEqual(resolve_font(SimpleNamespace(font=Path('override.ttf')), DEFAULTS, data),
                             str(Path('override.ttf').resolve()))

    def test_source_selection_uses_corrected_text_and_ignores_pending_target(self):
        data = document()
        data["tracks"][0].update(text="Corrected source", _translation_request="pending",
                                 translation_status="already-target-language")
        before = copy.deepcopy(data)
        source = preview_tracks(data, "de")
        target = preview_tracks(data, "en")
        self.assertEqual(source[0]["translated_text"], "Corrected source")
        self.assertNotIn("_translation_request", source[0])
        self.assertNotIn("translation_status", source[0])
        self.assertEqual(target[0]["translated_text"], "English target")
        self.assertEqual(target[0]["_translation_request"], "pending")
        self.assertFalse(source[1]["enabled"])
        self.assertEqual(data, before)

    def test_secondary_language_selection_and_language_catalog(self):
        data = document()
        data["secondary_source_language"] = "fr"
        data["tracks"][1]["language"] = "fr"
        tracks = preview_tracks(data, "fr")
        self.assertIsNone(tracks[0]["translated_text"])
        self.assertEqual(tracks[1]["translated_text"], data["tracks"][1]["text"])
        self.assertEqual(preview_languages(data), ("de", "fr", "en"))
        with self.assertRaises(ValueError):
            preview_tracks(data, "ru")
        data["secondary_source_language"] = "en"
        self.assertEqual(preview_languages(data), ("de", "en"))

    def test_rendered_pixels_follow_selected_language_and_cache_separates_text(self):
        from collections import OrderedDict
        from PIL import Image
        from video_audio_translator.visual_review_render import FinalTextPreview
        from video_audio_translator.visual_text import DEFAULTS
        data = document()
        before = copy.deepcopy(data)
        preview = FinalTextPreview.__new__(FinalTextPreview)
        preview.cache, preview.cache_bytes = OrderedDict(), 0
        image = Image.new("RGB", (500,200), "white")
        def render(language):
            return preview._render(image, preview_tracks(data, language), image.size,
                                   DEFAULTS, "sample-000001.jpg", 0)[0]
        target = render("en")
        source = render("de")
        self.assertNotEqual(target.tobytes(), source.tobytes())
        self.assertEqual(render("en").tobytes(), target.tobytes())
        self.assertEqual(data, before)

    def test_ocr_only_preview_renders_saved_source_by_default(self):
        from PIL import Image
        from video_audio_translator.visual_review_render import FinalTextPreview
        from video_audio_translator.visual_text import DEFAULTS

        data = fixture()
        data["tracks"][0]["text"] = "Corrected OCR"
        tracks = preview_tracks(data)
        self.assertEqual(preview_languages(data), ("de",))
        self.assertEqual(tracks[0]["translated_text"], "Corrected OCR")
        self.assertFalse(tracks[1]["enabled"])
        image = Image.new("RGB", (500, 200), "white")
        result, _ = FinalTextPreview(None, {})._render(image, tracks, image.size,
                                                      DEFAULTS, "sample-000001.jpg", 0)
        self.assertNotEqual(result.tobytes(), image.tobytes())
        self.assertNotIn("translated_text", data["tracks"][0])

    def test_language_preference_survives_family_undo_and_rejects_unknown_language(self):
        from test_visual_family_selection import family_document, name
        data = family_document()
        data.update(stage="translated", target_language="en")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"translated.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            session = ReviewSession(path)
            session.release_frames_from_parent([name(2)])
            session.save_view_settings(show_final_text=True, hide_children=False, render_language="de")
            with self.assertRaises(ValueError):
                session.save_view_settings(show_final_text=True, hide_children=False, render_language="ru")
            session.undo()
            self.assertEqual(ReviewSession(path).document["processing"]["visual_review"]["render_language"], "de")

    def test_dropdown_saves_shares_restores_and_preserves_editor_drafts(self):
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        try:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder)/"translated.json"
                path.write_text(json.dumps(document()), encoding="utf-8")
                owner = ReviewWindow(root, path)
                owner.filter_var.set("All")
                owner.refresh_list(force=True)
                self.assertEqual(owner.render_language.get(), "en")
                self.assertEqual(tuple(owner.render_language_box.cget("values")), ("de", "en"))
                self.assertEqual(owner.render_language_box.winfo_manager(), "pack")
                owner.open_frames()
                browser = owner._frame_browser
                self.assertIs(browser.render_language, owner.render_language)
                owner.editor.insert("end", " unsaved")
                draft = owner.editor.get("1.0", "end-1c")
                owner.render_language.set("de")
                owner.change_render_language()
                self.assertEqual(owner.editor.get("1.0", "end-1c"), draft)
                self.assertEqual(ReviewSession(path).document["processing"]["visual_review"]["render_language"], "de")
                owner.load(path)
                self.assertEqual(owner.render_language.get(), "de")
                owner.render_language.set("en")
                with patch.object(owner.session, "_commit", side_effect=OSError("failed")), \
                        patch("tkinter.messagebox.showerror"):
                    owner.change_render_language()
                self.assertEqual(owner.render_language.get(), "de")
                source = document()
                source.update(stage="ocr")
                source.pop("target_language")
                source_path = Path(folder)/"source.json"
                source_path.write_text(json.dumps(source), encoding="utf-8")
                owner.load(source_path)
                self.assertEqual(owner.render_language.get(), "de")
                self.assertEqual(owner.render_language_box.winfo_manager(), "")
        finally:
            root.destroy()
