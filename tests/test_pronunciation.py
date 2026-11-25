from video_audio_translator import cli as cli_module
import copy
import io
import json
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from video_audio_translator.cli import build_parser
from video_audio_translator.backend_registry import read_config
from video_audio_translator.config_validation import validate_defaults
from video_audio_translator.pronunciation import apply_pronunciations, load_pronunciation_map


class PronunciationTests(unittest.TestCase):
    def test_map_discovery_explicit_override_and_false(self):
        from video_audio_translator.pronunciation import resolve_pronunciation_map
        from video_audio_translator.language_config import default_language_config_path
        from video_audio_translator.cli import build_parser
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            media = Path(directory) / 'film.mp4'
            document = {'source': {'path': str(media)}}
            expected = default_language_config_path(media)
            self.assertIsNone(resolve_pronunciation_map(None, document))
            expected.parent.mkdir()
            expected.write_text('{}')
            self.assertEqual(resolve_pronunciation_map(None, document), expected)
            self.assertEqual(resolve_pronunciation_map(Path(directory) / 'other.json', document),
                             Path(directory).resolve() / 'other.json')
            for value in (False, Path('false'), 'FALSE'):
                self.assertIsNone(resolve_pronunciation_map(value, document))
            parser = build_parser(use_config_defaults=False)
            args = parser.parse_args(['synthesize', '--pronunciation-map', 'false'])
            self.assertIsNone(resolve_pronunciation_map(args.pronunciation_map, document))

    def test_cyrillic_and_latin_identifiers_are_reviewed_as_whole_tokens(self):
        from video_audio_translator.pronunciation import find_pronunciation_candidates
        from video_audio_translator.number_harmonization import settings_from_config

        for language in ('ru', 'uk'):
            with self.subTest(language=language):
                text = 'Галактика М61, 1978A; M61 1978А 61М А1Б2 NASA. Обычные слова.'
                document = {'language': language, 'segments': [
                    {'id': 's1', 'start': 2, 'end': 5, 'text': text},
                    {'id': 's2', 'start': 6, 'end': 7, 'text': 'Снова М61.'}]}
                candidates = find_pronunciation_candidates(document, settings_from_config())
                words = {item['word']: item for item in candidates if item.get('kind', 'word') == 'word'}
                self.assertEqual(set(words), {'М61', '1978A', 'M61', '1978А', '61М', 'А1Б2', 'NASA'})
                for item in words.values():
                    for context in item['contexts']:
                        segment = next(segment for segment in document['segments'] if segment['id'] == context['segment_id'])
                        self.assertEqual(segment['text'][context['character_start']:context['character_end']], item['word'])
                self.assertEqual(len(words['М61']['contexts']), 2)
                self.assertEqual(words['М61']['first_start'], 2)

    def test_german_transliteration_rules_and_number_speech(self):
        from video_audio_translator.pronunciation import german_to_russian
        from video_audio_translator.backends.silero import SileroBackend

        mapping = read_config()["transliteration_maps"][0]["map"]
        self.assertEqual(mapping["S"], "С")
        self.assertEqual(mapping["s"], "с")
        self.assertEqual(german_to_russian("Snapchat", mapping), "Снапхат")
        self.assertEqual(german_to_russian("Hubble", mapping), "Хуббле")
        self.assertEqual(german_to_russian("hubble", mapping), "хуббле")
        self.assertEqual(mapping["Z"], "Ц")
        self.assertEqual(mapping["z"], "ц")
        self.assertEqual(mapping["Q"], "К")
        self.assertEqual(mapping["q"], "к")
        self.assertEqual(german_to_russian("Qu", mapping), "Кв")
        self.assertEqual(german_to_russian("qu", mapping), "кв")
        self.assertEqual(german_to_russian("QU", mapping), "КВ")
        self.assertEqual(german_to_russian("qU", mapping), "кВ")
        self.assertEqual(mapping["Scho"], "Шо")
        self.assertEqual(mapping["scho"], "шо")
        self.assertEqual(mapping["Sho"], "Шо")
        self.assertEqual(mapping["sho"], "шо")
        for latin, cyrillic in (("Scha", "Ша"), ("scha", "ша"), ("Schu", "Шу"), ("schu", "шу"),
                                ("Sche", "Ше"), ("sche", "ше"), ("Sch", "Ш"), ("sch", "ш")):
            self.assertEqual(german_to_russian(latin, mapping), cyrillic)
        self.assertFalse(any(char.isascii() and char.isalpha() for value in mapping.values() for char in value))
        self.assertNotRegex(german_to_russian("ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz", mapping), r"[A-Za-z]")
        with patch.dict("sys.modules", {"num2words": type("Num", (), {
                "num2words": staticmethod(lambda value, lang: {0: "ноль", 1: "один", 2: "два", 5: "пять", 7: "семь", 25: "двадцать пять"}[int(value)])
        })()}):
            self.assertEqual(SileroBackend.prepare_text("Hubble 25; 007; 5%"), "Hubble двадцать пять; ноль ноль семь; пять процентов")

    def test_identify_and_transliterate_candidates(self):
        from video_audio_translator.pronunciation import update_pronunciation_candidates
        from video_audio_translator.language_config import load_language_config

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            input_path = root / "movie.ru.json"
            map_path = root / "movie.language-config.json"
            input_path.write_text(json.dumps({"schema_version": "1.0", "stage": "translated", "language": "ru",
                "source": {"path": str(root / "movie.mp4")}, "segments": [
                    {"id": "s1", "start": 2, "end": 3, "text": "NASA"},
                    {"id": "s2", "start": 4, "end": 5, "text": "Hubble saw Hubble"}]}), encoding="utf-8")
            candidates = update_pronunciation_candidates(input_path, map_path)
            self.assertEqual([item["word"] for item in candidates], ["NASA", "Hubble", "saw"])
            self.assertEqual(candidates[1]["first_start"], 4)
            candidates[1]["pronunciation"] = "Хаббл"
            data = load_language_config(map_path)
            data["pronunciation_candidates"] = candidates
            map_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            updated = update_pronunciation_candidates(input_path, map_path, transliterate=True)
            self.assertEqual(updated[1]["pronunciation"], "Хаббл")
            self.assertEqual(updated[1]["transliteration_status"], "manual")
            self.assertEqual(updated[0]["transliteration_status"], "fallback")

    def test_boundaries_case_longest_and_single_pass(self):
        entries = {"Hubble": "Pinch", "Pinch": "пінч", "Hubble telescope": "телескоп"}
        self.assertEqual(apply_pronunciations(
            "Hubble telescope, Hubble! hubble Hubbles Pinch _Hubble", entries),
            "телескоп, Pinch! hubble Hubbles пінч _Hubble")
        self.assertEqual(apply_pronunciations("Габбл Габбла", {"Габбл": "ім’я"}), "ім’я Габбла")

    def test_precedence_and_legacy_case_matching(self):
        self.assertEqual(apply_pronunciations("Hubble hubble Pinch Other", {"Hubble": "doc"},
                         {"hubble": "profile", "pinch": "base", "other": "old"},
                         {"HUBBLE": "cli", "Other": "new"}), "cli cli base new")
        self.assertEqual(apply_pronunciations("Hubble hubble", {"Hubble": "doc"},
                                              {"hubble": "profile"}), "doc hubble")

    def test_piper_normalizes_without_replacing_values_again(self):
        from video_audio_translator.backends.piper import PiperBackend

        profile = {"language": "uk", "latin_letter_names": dict.fromkeys("abcdefghijklmnopqrstuvwxyz", "а"),
                   "pronunciation_overrides": {"Pinch": "профіль"}}

        class Backend(PiperBackend):
            model_configuration = {"text_normalization": profile}

        text = apply_pronunciations("Hubble", {"Hubble": "Pinch", "Pinch": "пінч"},
                                    Backend.pronunciation_configuration(), {"Pinch": "опція"})
        self.assertEqual(text, "Pinch")
        with tempfile.TemporaryDirectory() as directory, redirect_stderr(io.StringIO()):
            native = Path(directory) / "model.onnx"
            Path(str(native) + ".json").write_text(json.dumps({
                "phoneme_type": "text", "phoneme_id_map": dict.fromkeys(" абвгґдеєжзиіїйклмнопрстуфхцчшщьюя", [])
            }), encoding="utf-8")
            with patch("video_audio_translator.backends.piper.configured_model_file", return_value=native):
                prepared = Backend.prepare_texts(Path(directory), [text],
                    {"pronunciation_overrides": {"Pinch": "опція"}}, pronunciations_applied=True)
            self.assertEqual(prepared, ["а а а а а"])

    def test_validation_and_language_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.json"
            with self.assertRaisesRegex(ValueError, "Pronunciation map"):
                load_pronunciation_map(path, "uk")
            valid = {"schema_version": "1.0", "languages": {"uk": {"Hubble": "Габбл"}, "ru": {}}}
            path.write_text(json.dumps(valid), encoding="utf-8")
            self.assertEqual(load_pronunciation_map(path, "UK"), valid["languages"]["uk"])
            self.assertEqual(load_pronunciation_map(path, "ru"), {})
            for language in ("en", "it", "uk"):
                path.write_text(json.dumps({"schema_version": "1.0", "languages": {}}), encoding="utf-8")
                self.assertEqual(load_pronunciation_map(path, language), {})
            path.write_text(json.dumps(valid), encoding="utf-8")
            self.assertEqual(load_pronunciation_map(path, "it"), {})
            invalid = ["{", '{"schema_version":"1.0","schema_version":"1.0","languages":{}}',
                       json.dumps({**valid, "schema_version": "2.0"}),
                       json.dumps({**valid, "languages": {"uk": {"Hubble": 2}}}),
                       json.dumps({**valid, "languages": {"uk": {"": "name"}}}),
                       json.dumps({**valid, "languages": {"uk": {"name": " "}}}),
                       json.dumps({**valid, "languages": {"UK": {}}})]
            for content in invalid:
                with self.subTest(content=content):
                    path.write_text(content, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        load_pronunciation_map(path)

    def test_defaults_inheritance_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.json"
            path.write_text('{"schema_version":"1.0","languages":{"uk":{}}}', encoding="utf-8")
            config = copy.deepcopy(read_config())
            config["defaults"]["synthesize"]["pronunciation-map"] = str(path)
            config["defaults"]["translate"]["target-language"] = "uk"
            config_path = Path(directory) / "config.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            parser = build_parser(config_path)
            self.assertEqual(parser.parse_args(["synthesize"]).pronunciation_map, path)
            self.assertEqual(parser.parse_args(["run", "--input", "unused.mp4"]).pronunciation_map, path)
            self.assertEqual(parser.parse_args(["run", "--input", "unused.mp4", "--pronunciation-map", "other.json"]).pronunciation_map,
                             Path("other.json"))
            validate_defaults(config)
            path.unlink()
            with self.assertRaisesRegex(ValueError, "Pronunciation map"):
                validate_defaults(config)

    def test_movie_command_defaults_override_global_and_cli(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            media = root / "film.mp4"
            transcript = root / "film.ru.json"
            transcript.write_text(json.dumps({"schema_version": "1.0", "language": "ru",
                "source": {"path": str(media)}, "processing": {"command_defaults": {"synthesize": {"speed": 1.7}}},
                "segments": []}), encoding="utf-8")
            global_config = copy.deepcopy(read_config())
            global_config["defaults"]["synthesize"]["speed"] = 1.5
            config_path = root / "application.json"
            config_path.write_text(json.dumps(global_config), encoding="utf-8")
            self.assertEqual(build_parser(config_path, invocation=["synthesize", "--input", str(transcript)]).parse_args(
                ["synthesize", "--input", str(transcript)]).speed, 1.7)
            self.assertEqual(build_parser(config_path, invocation=["synthesize", "--input", str(transcript), "--speed", "1.8"]).parse_args(
                ["synthesize", "--input", str(transcript), "--speed", "1.8"]).speed, 1.8)
            self.assertEqual(build_parser(config_path, invocation=["synthesize"]).parse_args(["synthesize"]).speed, 1.5)

    def test_pipeline_rejects_map_before_setup_even_without_validate_config(self):
        from video_audio_translator.pipeline import run_pipeline

        parser = build_parser(use_config_defaults=False)
        args = parser.parse_args(["run", "--input", "unused.mp4", "--target-language", "en",
                                  "--pronunciation-map", "missing-pronunciation-test.json",
                                  "--skip", "validate-config"])
        args.invocation = []
        with patch("video_audio_translator.pipeline.ensure_dependencies") as setup:
            with self.assertRaisesRegex(ValueError, "Pronunciation map"):
                run_pipeline(args, parser)
            setup.assert_not_called()

    def test_prepare_speech_preserves_original_and_rebuilds_from_text(self):
        from video_audio_translator.pronunciation import run_prepare_speech
        from video_audio_translator.output import OperationCancelled

        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            root = Path(directory)
            source = root / "film.en.json"
            document = {"schema_version": "1.0", "language": "en", "segments": [
                {"id": "one", "text": "Hubble", "synthesis_text": "stale", "speaker_id": 2,
                 "start": 1, "end": 2}]}
            original = json.dumps(document)
            source.write_text(original, encoding="utf-8")
            subtitles = source.with_suffix(".srt")
            subtitles.write_text("Hubble subtitles", encoding="utf-8")
            map_path = root / "map.json"
            map_path.write_text(json.dumps({"schema_version": "1.0", "languages": {
                "en": {"Hubble": "Pinch", "Pinch": "replacement"}}}), encoding="utf-8")
            parser = build_parser(use_config_defaults=False)
            args = parser.parse_args(["prepare-speech", "--input", str(source),
                                      "--pronunciation-map", str(map_path)])
            with patch("video_audio_translator.dependencies.interactive", return_value=False), \
                    patch("builtins.input") as prompt:
                with self.assertRaisesRegex(ValueError, "Use --overwrite true"):
                    run_prepare_speech(args)
                prompt.assert_not_called()
            with patch("video_audio_translator.dependencies.interactive", return_value=True), \
                    patch("builtins.input", return_value="n"):
                with self.assertRaises(OperationCancelled):
                    run_prepare_speech(args)
            self.assertEqual(source.read_text(encoding="utf-8"), original)
            with patch("video_audio_translator.synthesis.ensure_model") as model_setup, \
                    patch("video_audio_translator.dependencies.ensure_dependencies") as dependencies, \
                    patch("video_audio_translator.dependencies.interactive", return_value=True), \
                    patch("builtins.input", return_value="y") as prompt:
                run_prepare_speech(args)
                prompt.assert_called_once()
                model_setup.assert_not_called()
                dependencies.assert_not_called()
            self.assertEqual(args.result_json, source)
            prepared = json.loads(args.result_json.read_text(encoding="utf-8"))
            self.assertEqual(prepared["segments"][0], {**document["segments"][0], "synthesis_text": "Pinch"})
            self.assertEqual({key: value for key, value in prepared.items() if key != "speech_preparation"},
                             {**document, "segments": [{**document["segments"][0], "synthesis_text": "Pinch"}]})
            self.assertFalse(list(root.glob("*.speech.json")))
            self.assertEqual(subtitles.read_text(encoding="utf-8"), "Hubble subtitles")
            args.overwrite = False
            with self.assertRaisesRegex(ValueError, "Output already exists"):
                run_prepare_speech(args)

    def test_pipeline_hands_prepared_json_to_synthesis_without_map(self):
        from video_audio_translator.cli import run as real_run
        from video_audio_translator.pipeline import run_pipeline

        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            root = Path(directory)
            translated = root / "film.en.json"
            translated.write_text(json.dumps({"schema_version": "1.0", "language": "en", "segments": [
                {"id": "one", "text": "Hubble", "start": 0, "end": 2}]}), encoding="utf-8")
            map_path = root / "map.json"
            map_path.write_text('{"schema_version":"1.0","languages":{"en":{"Hubble":"spoken"}}}', encoding="utf-8")
            parser = build_parser(use_config_defaults=False)
            invocation = ["run", "--input", str(root / "film.mp4"), "--output", str(translated),
                          "--target-language", "en", "--pronunciation-map", str(map_path), "--device", "cpu",
                          "--skip", "validate-config", "--skip", "transcribe", "--skip", "translate", "--skip", "mux"]
            args = parser.parse_args(invocation)
            args.invocation = invocation
            calls = []

            def run(stage, parser):
                calls.append(stage.command)
                if stage.command == "synthesize":
                    self.assertIs(stage.pronunciation_map, False)
                    self.assertEqual(stage.input, translated)
                    self.assertEqual(json.loads(stage.input.read_text(encoding="utf-8"))["segments"][0]["synthesis_text"], "spoken")
                    self.assertNotIn(".speech.", stage.output.name)
                    stage.result_audio = stage.output
                    return 0
                return real_run(stage, parser)

            with patch('video_audio_translator.pipeline.run_stage_in_worker', side_effect=lambda *args: cli_module.run(*args)), patch("video_audio_translator.cli.run", side_effect=run), \
                    patch("video_audio_translator.pipeline_state.PipelineState.record"), \
                    patch("video_audio_translator.pipeline.ensure_dependencies") as dependencies:
                run_pipeline(args, parser)
            self.assertEqual(calls, ["prepare-speech", "synthesize"])
            self.assertFalse(list(root.glob("*.speech.json")))
            self.assertEqual([call.args[0].command for call in dependencies.call_args_list], ["synthesize"])
            # Skip preparation and reuse its JSON after removing the external map.
            map_path.unlink()
            calls.clear()
            args.skip.append("prepare-speech")
            with patch('video_audio_translator.pipeline.run_stage_in_worker', side_effect=lambda *args: cli_module.run(*args)), patch("video_audio_translator.cli.run", side_effect=run), \
                    patch("video_audio_translator.pipeline_state.PipelineState.record"), \
                    patch("video_audio_translator.pipeline.ensure_dependencies"):
                run_pipeline(args, parser)
            self.assertEqual(calls, ["synthesize"])
            # Preparation also works on its own when inference stages are skipped.
            map_path.write_text('{"schema_version":"1.0","languages":{"en":{"Hubble":"revised"}}}', encoding="utf-8")
            args.skip.remove("prepare-speech")
            args.skip.append("synthesize")
            # Pipeline preparation is automatic even with --overwrite false.
            args.overwrite = False
            args.invocation.extend(["--overwrite", "false"])
            calls.clear()
            with patch('video_audio_translator.pipeline.run_stage_in_worker', side_effect=lambda *args: cli_module.run(*args)), patch("video_audio_translator.cli.run", side_effect=run), \
                    patch("video_audio_translator.pipeline.ensure_dependencies") as dependencies:
                run_pipeline(args, parser)
                dependencies.assert_not_called()
            self.assertEqual(calls, ["prepare-speech"])
            self.assertEqual(json.loads(translated.read_text(encoding="utf-8"))
                             ["segments"][0]["synthesis_text"], "revised")

    def test_standalone_synthesis_keeps_configured_map_and_allows_override(self):
        from video_audio_translator.cli import main

        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            config = copy.deepcopy(read_config())
            config["defaults"]["synthesize"]["pronunciation-map"] = "configured-map.json"
            config_path = Path(directory) / "config.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            with patch('video_audio_translator.pipeline.run_stage_in_worker', side_effect=lambda *args: cli_module.run(*args)), patch("video_audio_translator.cli.run", return_value=0) as run:
                main(["synthesize", "--input", "input.json", "--global-config", str(config_path)])
                self.assertEqual(run.call_args.args[0].pronunciation_map, Path('configured-map.json'))
                main(["synthesize", "--input", "input.json", "--global-config", str(config_path),
                      "--pronunciation-map", "explicit.json"])
                self.assertEqual(run.call_args.args[0].pronunciation_map, Path("explicit.json"))

    def test_synthesis_cache_reports_and_input_preservation(self):
        import numpy as np
        from video_audio_translator import synthesis

        calls = []

        class Backend:
            sample_rate = 100
            runtime_distributions = []
            configuration = {}

            def __init__(self, *args, **kwargs):
                pass

            def synthesize(self, text, **kwargs):
                calls.append((text, kwargs))
                return np.zeros(100, dtype=np.float32)

        class Writer:
            def __init__(self, path, *args, **kwargs):
                self.path = path

            def __enter__(self):
                self.path.write_bytes(b"audio")
                return self

            def __exit__(self, *args):
                pass

            def writeframesraw(self, data):
                pass

        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            source = root / "input.json"
            source.write_text("original JSON", encoding="utf-8")
            subtitle = root / "input.srt"
            subtitle.write_text("original subtitles", encoding="utf-8")
            map_path = root / "map.json"
            document = {"language": "en", "segments": [
                {"id": 1, "start": 0, "end": 2, "text": "Hubble", "speaker_id": 0}]}
            model = {"name": "fake", "backend": "fake", "directory": str(root / "model")}
            (root / "model").mkdir()
            stack.enter_context(patch.object(synthesis, "load_transcript", return_value=document))
            stack.enter_context(patch.object(synthesis, "resolve_synthesis", return_value=(
                model, Backend, "test+unused", {"voice_ids": ["test", "unused"], "default_voice_ids": ["test", "unused"]})))
            stack.enter_context(patch.object(synthesis, "synthesis_options", return_value={}))
            stack.enter_context(patch.object(synthesis, "ensure_model"))
            stack.enter_context(patch("video_audio_translator.dependencies.ensure_dependencies"))
            stack.enter_context(patch.object(synthesis, "model_filenames", return_value=[]))
            stack.enter_context(patch.object(synthesis, "AudioWriter", Writer))
            stack.enter_context(patch.object(synthesis, "save_clip", side_effect=lambda p, pcm, rate: p.write_bytes(pcm)))
            stack.enter_context(patch.object(synthesis, "read_clip", side_effect=lambda p, rate: p.read_bytes()))
            stack.enter_context(redirect_stdout(io.StringIO()))
            stack.enter_context(redirect_stderr(io.StringIO()))
            parser = build_parser(use_config_defaults=False)

            def run(entries, other="unused"):
                map_path.write_text(json.dumps({"schema_version": "1.0", "languages": {
                    "en": entries, "uk": {"Other": other}}}), encoding="utf-8")
                args = parser.parse_args(["synthesize", "--input", str(source), "--output", str(root / "out"),
                                          "--pronunciation-map", str(map_path), "--device", "cpu", "--overwrite"])
                synthesis.run_synthesis(args)
                return json.loads(args.result_json.read_text(encoding="utf-8"))

            first = run({"Hubble": "spoken"})
            self.assertEqual(first["voice"], "test")
            self.assertEqual(first["voices"], ["test"])
            second = run({"Hubble": "spoken"}, "changed other language")
            third = run({"Hubble": "changed"})
            self.assertEqual([call[0] for call in calls], ["spoken", "changed"])
            self.assertEqual(first["segments"][0]["text"], "Hubble")
            self.assertEqual(first["segments"][0]["synthesis_text"], "spoken")
            self.assertTrue(second["segments"][0]["reused"])
            self.assertFalse(third["segments"][0]["reused"])
            self.assertEqual(source.read_text(encoding="utf-8"), "original JSON")
            self.assertEqual(subtitle.read_text(encoding="utf-8"), "original subtitles")
            # A self-contained prepared JSON works after the map is removed.
            map_path.unlink()
            document["segments"][0]["synthesis_text"] = "saved pronunciation"
            args = parser.parse_args(["synthesize", "--input", str(source), "--output", str(root / "out"),
                                      "--device", "cpu", "--overwrite"])
            synthesis.run_synthesis(args)
            self.assertEqual(calls[-1][0], "saved pronunciation")
            synthesis.run_synthesis(args)
            self.assertEqual(len(calls), 3)
            document["segments"][0]["synthesis_text"] = "edited pronunciation"
            synthesis.run_synthesis(args)
            self.assertEqual(calls[-1][0], "edited pronunciation")
            self.assertEqual(len(calls), 4)


if __name__ == "__main__":
    unittest.main()
