from video_audio_translator import cli as cli_module
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from video_audio_translator.cli import build_parser
from video_audio_translator.output import default_transcription_output
from video_audio_translator.pipeline import reusable_ocr, reusable_transcript, reusable_translation, run_pipeline
from video_audio_translator.pipeline_state import PipelineState, state_path, file_record


def baseline(media, paths):
    state = PipelineState(state_path(media))
    state.path.parent.mkdir(parents=True, exist_ok=True)
    state.data['observed_files'] = [file_record(path) for path in [media, *paths]]
    state.path.write_text(json.dumps(state.data), encoding='utf-8')


class PipelineReuseTests(unittest.TestCase):
    def test_interactive_skip_reuses_unrecorded_transcript(self):
        with tempfile.TemporaryDirectory() as directory:
            media = Path(directory) / 'movie.mp4'
            media.write_bytes(b'media')
            transcript = default_transcription_output(media, 'de')
            transcript.parent.mkdir(parents=True)
            transcript.write_text(json.dumps({'schema_version': '1.0', 'language': 'de',
                'source': {'path': str(media), 'audio_stream': 0}, 'segments': []}), encoding='utf-8')
            transcript.with_suffix('.srt').write_text('', encoding='utf-8')
            parser = build_parser(use_config_defaults=False)
            invocation = ['run', '--input', str(media), '--target-language', 'en', '--skip', 'validate-config',
                          '--skip', 'translate', '--skip', 'synthesize', '--skip', 'mux']
            args = parser.parse_args(invocation)
            args.invocation = invocation
            with patch('video_audio_translator.dependencies.interactive', return_value=True), \
                 patch('video_audio_translator.output.read_input', return_value='s'), \
                 patch('video_audio_translator.pipeline.ensure_dependencies', side_effect=AssertionError('setup')), \
                 contextlib.redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(run_pipeline(args, parser), 0)
            self.assertIn('Skipping transcription', errors.getvalue())

    def test_visual_dependency_check_does_not_require_device_attribute(self):
        from video_audio_translator.dependencies import ensure_dependencies
        args = SimpleNamespace(command='translate-video-text', config_path=None, auto_install=False)
        with patch('video_audio_translator.dependencies.operation_packages', return_value={}), \
             patch('video_audio_translator.dependencies.missing_packages', return_value=[]):
            ensure_dependencies(args)

    def test_run_records_then_reuses_complete_audio_pipeline(self):
        from video_audio_translator.translation import load_transcript
        with tempfile.TemporaryDirectory() as directory:
            media = Path(directory) / 'movie.mp4'
            media.write_bytes(b'media')
            parser = build_parser(use_config_defaults=False)
            invocation = ['run', '--input', str(media), '--target-language', 'en',
                          '--source-language', 'de', '--device', 'cpu', '--skip', 'validate-config']
            calls = []
            def execute(stage, parser):
                calls.append(stage.command)
                if stage.command in ('transcribe', 'translate'):
                    original = load_transcript(stage.input) if stage.command == 'translate' else None
                    doc = {'schema_version': '1.0', 'language': 'en' if original else 'de',
                           'source': {'path': str(media), 'audio_stream': 0},
                           'segments': [{'id': 'one', 'start': 0, 'end': 1, 'text': 'Hello' if original else 'Hallo'}]}
                    if original:
                        doc.update(source_language='de', original_transcription=original)
                    path = stage.output or default_transcription_output(media, 'de')
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(doc), encoding='utf-8')
                    path.with_suffix('.srt').write_text('subtitle', encoding='utf-8')
                    stage.result_json = path
                elif stage.command == 'synthesize':
                    stage.output.write_bytes(b'audio')
                    stage.output.with_suffix('.json').write_text('{}', encoding='utf-8')
                    stage.result_audio = stage.output
                elif stage.command == 'mux':
                    stage.output.write_bytes(b'video')
                    stage.result_video = stage.output
                return 0
            with patch('video_audio_translator.pipeline.run_stage_in_worker', side_effect=lambda *args: cli_module.run(*args)), patch('video_audio_translator.cli.run', side_effect=execute), \
                 patch('video_audio_translator.pipeline.ensure_dependencies'), \
                 patch('video_audio_translator.media.inspect_media', return_value={'has_video': True, 'audio_tracks': [{}]}), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                for iteration in range(2):
                    args = parser.parse_args(invocation)
                    args.invocation = invocation
                    self.assertEqual(run_pipeline(args, parser), 0)
            self.assertEqual(calls, ['transcribe', 'translate', 'synthesize', 'mux'])
            state = PipelineState(state_path(media))
            self.assertEqual(set(state.data['artifacts']), {'transcribe:de', 'translate:en', 'synthesize:en', 'mux:en'})

    def test_reusable_translation_requires_same_transcript_and_language(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            transcript, translated = root / "source.json", root / "ru.json"
            original = {"schema_version": "1.0", "language": "de", "source": {"path": "movie.mp4"},
                        "segments": [{"id": "one", "start": 0, "end": 1, "text": "Hallo"}]}
            transcript.write_text(json.dumps(original), encoding="utf-8")
            translated_document = {"schema_version": "1.0", "language": "ru", "source_language": "de",
                                   "source": original["source"], "original_transcription": original,
                                   "segments": [{"id": "one", "start": 0, "end": 1, "text": "Привет"}]}
            translated.write_text(json.dumps(translated_document), encoding="utf-8")
            translated.with_suffix(".srt").write_text("subtitle", encoding="utf-8")
            self.assertTrue(reusable_translation(translated, transcript, "ru"))
            self.assertFalse(reusable_translation(translated, transcript, "en"))
            original["segments"][0]["text"] = "changed"
            transcript.write_text(json.dumps(original), encoding="utf-8")
            self.assertFalse(reusable_translation(translated, transcript, "ru"))

    def test_translation_recorded_custom_transcript_is_reused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            media, transcript, translated = root / "movie.mp4", root / "custom.json", root / "translated.json"
            media.write_bytes(b"media")
            source = {"path": str(media), "audio_stream": 0}
            transcript.write_text(json.dumps({"schema_version": "1.0", "language": "de",
                "source": source, "processing": {"task": "transcribe"}, "segments": []}), encoding="utf-8")
            transcript.with_suffix(".srt").write_text("", encoding="utf-8")
            translated.write_text(json.dumps({"schema_version": "1.0", "language": "en", "source": source,
                "original_transcription": {}, "processing": {"input_transcript": str(transcript)}}), encoding="utf-8")
            baseline(media, [transcript, transcript.with_suffix('.srt')])
            parser = build_parser(use_config_defaults=False)
            invocation = ["run", "--input", str(media), "--target-language", "en", "--output", str(translated),
                          "--skip", "validate-config", "--skip", "translate", "--skip", "synthesize", "--skip", "mux"]
            args = parser.parse_args(invocation)
            args.invocation = invocation
            with patch("video_audio_translator.pipeline.ensure_dependencies", side_effect=AssertionError("setup")), \
                    contextlib.redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(run_pipeline(args, parser), 0)
            self.assertIn(str(transcript), stderr.getvalue())

    def test_ocr_reuse_requires_matching_source_range_and_language(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "custom.json"
            path.write_text("{}", encoding="utf-8")
            args = SimpleNamespace(range_from=0, range_to=None, sequence_length=None)
            visual = SimpleNamespace(source_language="de", secondary_source_language=None)
            doc = {"stage": "ocr", "source": {}}
            with patch("video_audio_translator.video_translation.load_visual", return_value=doc) as load:
                self.assertTrue(reusable_ocr(path, Path("movie.mp4"), args, visual))
                load.assert_called_once_with(path, Path("movie.mp4"), "de")
                doc["source"] = {"time_range": {"start": 10, "end": 20}}
                self.assertFalse(reusable_ocr(path, Path("movie.mp4"), args, visual))
                doc["source"] = {}
                doc["stage"] = "translated"
                self.assertFalse(reusable_ocr(path, Path("movie.mp4"), args, visual))

    def test_completed_transcript_reused_without_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            media = Path(directory) / "movie.mp4"
            media.write_bytes(b"media")
            path = default_transcription_output(media, "de")
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"schema_version": "1.0", "language": "de",
                "source": {"path": str(media), "audio_stream": 0},
                "processing": {"task": "transcribe"},
                "segments": [{"id": "one", "start": 0, "end": 1, "text": "Hallo"}]}), encoding="utf-8")
            path.with_suffix(".srt").write_text("subtitle", encoding="utf-8")
            baseline(media, [path, path.with_suffix('.srt')])
            parser = build_parser(use_config_defaults=False)
            invocation = ["run", "--input", str(media), "--target-language", "en",
                          "--skip", "validate-config", "--skip", "translate",
                          "--skip", "synthesize", "--skip", "mux"]
            args = parser.parse_args(invocation)
            args.invocation = invocation
            with patch("video_audio_translator.pipeline.ensure_dependencies", side_effect=AssertionError("setup")), \
                    contextlib.redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(run_pipeline(args, parser), 0)
            self.assertIn("Skipping transcription", stderr.getvalue())
            self.assertIn("--overwrite true", stderr.getvalue())
            args.audio_stream = 1
            self.assertFalse(reusable_transcript(path, media, args, "auto"))


if __name__ == "__main__":
    unittest.main()
