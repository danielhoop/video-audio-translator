"""Named fonts preserve explicit selection and existing setup consent rules."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from video_audio_translator.fonts import font_registry, font_selection, resolve_named_font
from video_audio_translator.visual_render import resolve_font
from video_audio_translator.visual_review_settings import validate_target_font


class FontTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "fonts" / "example.ttf"
        self.config = {"models": {"fonts": {"Example Serif": {
            "path": str(self.path), "url": "https://example.org/font.ttf"}}}}

    def test_case_insensitive_mapping_and_relative_path_compatibility(self):
        name, path, url = font_selection("example SERIF", self.config)
        self.assertEqual((name, path), ("Example Serif", self.path))
        self.assertEqual(url, "https://example.org/font.ttf")
        self.assertEqual(font_selection("custom.ttf", self.config),
                         (None, Path("custom.ttf").resolve(), None))
        with self.assertRaisesRegex(ValueError, "Unknown font"):
            font_selection("unknown", self.config)

    def test_missing_font_obeys_consent_without_network_or_stdin(self):
        with patch("video_audio_translator.dependencies.interactive", return_value=False), \
                patch("builtins.input") as prompt, patch("video_audio_translator.models.urlopen") as network:
            for approval in (None, False):
                with self.assertRaisesRegex(ValueError, "auto-install true"):
                    resolve_named_font("Example Serif", config=self.config, auto_install=approval)
            prompt.assert_not_called()
            network.assert_not_called()

    def test_authorized_download_reuses_manifest_and_existing_file(self):
        def download(*args, **kwargs):
            self.assertEqual(kwargs["resolved_model"]["files"],
                             [{"name": "example.ttf", "url": "https://example.org/font.ttf"}])
            self.path.parent.mkdir()
            self.path.write_bytes(b"font")
        with patch("video_audio_translator.models.download_model", side_effect=download) as fetch:
            self.assertEqual(resolve_named_font("Example Serif", config=self.config, auto_install=True), str(self.path))
            resolve_named_font("Example Serif", config=self.config, auto_install=False)
            fetch.assert_called_once()

    def test_empty_file_is_downloaded_again_with_approval(self):
        self.path.parent.mkdir()
        self.path.touch()
        with patch("video_audio_translator.models.download_model") as fetch:
            resolve_named_font("Example Serif", config=self.config, auto_install=True)
            fetch.assert_called_once()

    def test_local_only_font_is_not_downloaded_or_substituted(self):
        self.config["models"]["fonts"]["Example Serif"]["url"] = None
        with patch("video_audio_translator.models.ensure_model") as ensure:
            with self.assertRaisesRegex(ValueError, "unavailable"):
                resolve_named_font("Example Serif", config=self.config, auto_install=True)
            ensure.assert_not_called()

    def test_review_retains_canonical_name_and_export_uses_custom_config(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b"font")
        config_path = Path(self.temporary.name) / "config.json"
        config_path.write_text(json.dumps(self.config), encoding="utf-8")
        with patch("PIL.ImageFont.truetype", side_effect=lambda path, size: SimpleNamespace(path=path)):
            self.assertEqual(validate_target_font("example serif", config_path=config_path), "Example Serif")
            args = SimpleNamespace(font=None, config_path=config_path)
            self.assertEqual(resolve_font(args, {"font": "Example Serif"}), str(self.path))
            args.font = "explicit.ttf"
            self.assertEqual(resolve_font(args, {"font": "Example Serif"}), str(Path("explicit.ttf").resolve()))

    def test_review_session_persists_name_using_its_selected_config(self):
        from test_visual_transfer import fixture
        from video_audio_translator.visual_review import ReviewSession
        self.path.parent.mkdir()
        self.path.write_bytes(b"font")
        config_path = Path(self.temporary.name) / "config.json"
        config_path.write_text(json.dumps(self.config), encoding="utf-8")
        transcript = Path(self.temporary.name) / "visual.json"
        transcript.write_text(json.dumps(fixture()), encoding="utf-8")
        session = ReviewSession(transcript, config_path=config_path)
        before = json.loads(json.dumps(session.document["tracks"]))
        with patch("PIL.ImageFont.truetype"):
            session.save_review_thresholds({}, target_font="example serif")
        reloaded = ReviewSession(transcript, config_path=config_path)
        self.assertEqual(reloaded.document["processing"]["visual_review"]["target_font"], "Example Serif")
        self.assertEqual(reloaded.document["tracks"], before)

    def test_registry_validation_needs_no_optional_libraries_or_files(self):
        self.assertEqual(font_registry(self.config), self.config["models"]["fonts"])
        for entry in ({"path": "font.ttf", "url": "http://example.org/font.ttf"},
                      {"path": "font.exe"}, {"url": "https://example.org/font.ttf"}):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                font_registry({"models": {"fonts": {"Invalid": entry}}})
        duplicate = {"models": {"fonts": {"Font": {"path": "a.ttf"}, "FONT": {"path": "b.ttf"}}}}
        with self.assertRaises(ValueError):
            font_registry(duplicate)

    def test_cli_accepts_quoted_name_for_both_commands(self):
        from video_audio_translator.cli import build_parser
        parser = build_parser(use_config_defaults=False)
        for command in ("mux", "translate-video-text"):
            required = ["--audio", "voice.m4a"] if command == "mux" else ["--target-language", "en"]
            args = parser.parse_args([command, "--input", "video.mp4", "--font", "Example Serif", *required])
            self.assertEqual(args.font, "Example Serif")
