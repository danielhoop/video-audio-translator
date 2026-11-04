import copy
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from video_audio_translator.backend_registry import read_config
from video_audio_translator.cli import main
from video_audio_translator.translation_assessment import (
    adapter_options, atomic_json, build_units, call_adapter, make_batches,
    mirror_back_commands, validate_response,
)


def segment(identifier, text, start=0, end=1, **extra):
    return dict(id=identifier, text=text, start=start, end=end, **extra)


def speech(language, segments, original=None):
    document = dict(schema_version="1.0", language=language,
                    source={"path": str(Path.cwd() / "film.mp4"), "audio_stream": 0}, segments=segments)
    if original is not None:
        document["original_transcription"] = original
    return document


def visual(source="de", target="ru", tracks=None):
    return dict(schema_version="1.0", stage="translated" if target else "ocr", source_language=source,
                **({"target_language": target} if target else {}),
                source={"path": str(Path.cwd() / "film.mp4")}, tracks=tracks or [])


class MatchingTests(unittest.TestCase):
    def test_speech_follows_two_hops_and_groups_splits(self):
        de = speech("de", [segment("d1", "Die Milchstraße."), segment("d2", "Viele Sterne.", 1, 2)])
        en = speech("en", [segment("e1", "The Milky Way. Many stars.", 0, 2, source_segment_ids=["d1", "d2"])], de)
        ru = speech("ru", [segment("r1", "Млечный Путь.", 0, 1, source_segment_ids=["e1"]),
                           segment("r2", "Много звёзд.", 1, 2, source_segment_ids=["e1"])], en)
        before = copy.deepcopy(ru)
        units, skipped = build_units(de, ru, "de", "ru")
        self.assertEqual(skipped, [])
        self.assertEqual(len(units), 1)
        self.assertEqual(units[0]["source_ids"], ["d1", "d2"])
        self.assertEqual(units[0]["target_ids"], ["r1", "r2"])
        self.assertEqual(ru, before)

    def test_does_not_guess_from_position_or_timing(self):
        de = speech("de", [segment("same-id", "Hallo")])
        ru = speech("ru", [segment("same-id", "Привет")])
        callback = []
        units, skipped = build_units(de, ru, "de", "ru", on_unmatched=callback.append)
        self.assertEqual(units, [])
        self.assertEqual(skipped[0]["status"], "unmatched_source")
        self.assertEqual(callback, skipped)

    def test_mismatched_media_and_duplicate_ids_rejected(self):
        de = speech("de", [segment("d", "Hallo")])
        ru = speech("ru", [segment("r", "Привет", source_segment_ids=["d"])], de)
        ru["source"]["audio_stream"] = 1
        with self.assertRaisesRegex(ValueError, "audio streams"):
            build_units(de, ru, "de", "ru")
        ru["source"]["audio_stream"] = 0
        ru["segments"] *= 2
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            build_units(de, ru, "de", "ru")

    def test_visual_merge_unmatched_excluded_and_pending(self):
        source = visual(target=None, tracks=[segment("a", "Milchstraße", enabled=True),
                                             segment("b", "Sterne", 1, 2, enabled=True)])
        target = visual(tracks=[segment("a", "Milchstraße", merge_hidden=True),
                                segment("b", "Sterne", merge_hidden=True),
                                segment("m", "Milchstraße Sterne", translated_text="Млечный Путь и звёзды",
                                        merged_from=["a", "b"], enabled=True),
                                segment("new", "Neu", translated_text="Новое", enabled=True),
                                segment("pending", "Text", translated_text="Текст", _translation_request="request")])
        callback = []
        units, skipped = build_units(source, target, "de", "ru", on_unmatched=callback.append)
        self.assertEqual(units[0]["source_ids"], ["a", "b"])
        self.assertEqual(units[0]["target_ids"], ["m"])
        self.assertEqual(callback, [{"target_ids": ["new"], "status": "unmatched_source"}])
        self.assertIn("pending_translation", [item["status"] for item in skipped])

    def test_visual_missing_one_half_of_source_merge_is_ambiguous(self):
        source = visual(target=None, tracks=[segment("a", "A", merge_hidden=True), segment("b", "B", merge_hidden=True),
                                             segment("m", "AB", merged_from=["a", "b"])])
        target = visual(tracks=[segment("a", "A", translated_text="А")])
        units, skipped = build_units(source, target, "de", "ru")
        self.assertEqual(units, [])
        self.assertEqual(skipped[0]["status"], "ambiguous_source")

    def test_mirror_route_through_existing_english_pivot_and_safe_quoting(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temporary:
            root = Path(temporary)
            source_path, pivot_path, target_path = root / "source's de.json", root / "en.visuals.json", root / "ru.visuals.json"
            source, pivot, target = visual(target=None), visual(target="en"), visual(source="en")
            for path, document in ((source_path, source), (pivot_path, pivot), (target_path, target)):
                path.write_text(json.dumps(document), encoding="utf-8")
            commands = mirror_back_commands(source_path, target_path, source, target)
            self.assertEqual(len(commands), 2)
            self.assertIn(str(target_path), commands[0])
            self.assertIn(str(pivot_path), commands[0])
            self.assertIn("--mirror-added-deleted-regions", commands[1])
            if os.name == "nt":
                self.assertIn("source''s de.json", commands[1])


class ResponseTests(unittest.TestCase):
    def test_context_text_and_file_forms_preserve_values_and_validate_syntax(self):
        from video_audio_translator.translation_assessment import parse_context, read_context
        self.assertEqual(parse_context('text=Documentary about E=mc²'), ('text', 'Documentary about E=mc²'))
        self.assertEqual(read_context('text=Plasma, galaxies and magnetic fields.'), ('Plasma, galaxies and magnetic fields.', None))
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            path = Path(directory) / 'context with spaces.txt'
            path.write_text('Scientific terminology: Milchstraße = Milky Way.', encoding='utf-8-sig')
            text, selected = read_context('file="'+str(path)+'"')
            self.assertEqual(selected, path.resolve())
            self.assertEqual(text, 'Scientific terminology: Milchstraße = Milky Way.')
        for value in ('Documentary', 'text=', 'file=', 'file=""', 'other=words'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_context(value)
        with self.assertRaises(ValueError):
            read_context('text=words', Path('context.txt'))
    def test_existing_assessment_menu_cancel_is_last_and_empty_or_eof_cancels(self):
        from video_audio_translator.translation_assessment import existing_assessment_choice
        from video_audio_translator.output import OperationCancelled
        document = {'translation_assessment': {'runs': {'run': {}}}}
        for answer in ('', '3', EOFError()):
            output = io.StringIO()
            kwargs = {'side_effect': answer} if isinstance(answer, Exception) else {'return_value': answer}
            with patch('video_audio_translator.dependencies.interactive', return_value=True), patch('builtins.input', **kwargs), redirect_stdout(output):
                with self.assertRaises(OperationCancelled):
                    existing_assessment_choice(document)
            text = output.getvalue()
            self.assertLess(text.index('1: Add missing'), text.index('2: Delete existing & recreate'))
            self.assertLess(text.index('2: Delete existing & recreate'), text.index('3: Cancel'))

    def test_existing_assessment_menu_resolves_add_and_recreate(self):
        from video_audio_translator.translation_assessment import existing_assessment_choice
        document = {'translation_assessment': {'runs': {'run': {}}}}
        for answer, mode in (('1', 'add-missing'), ('2', 'recreate')):
            with patch('video_audio_translator.dependencies.interactive', return_value=True), patch('builtins.input', side_effect=['invalid', answer]), redirect_stdout(io.StringIO()):
                self.assertEqual(existing_assessment_choice(document), mode)
    def test_medium_and_poor_require_a_complete_rewrite(self):
        for quality in ("medium", "poor"):
            item = {"id": "a", "quality": quality, "reason": "Literal name", "words": []}
            with self.assertRaisesRegex(ValueError, "corrected_text"):
                validate_response({"items": [item]}, {"a"})
            item["corrected_text"] = "The Milky Way is our galaxy."
            self.assertEqual(validate_response({"items": [item]}, {"a"})["a"]["corrected_text"], item["corrected_text"])
    def test_timeout_saves_evidence_and_stops_adapter(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temporary:
            root = Path(temporary)
            adapter = root / "slow.py"
            adapter.write_text("import time\nprint('started', flush=True)\ntime.sleep(30)\n", encoding="utf-8")
            result = call_adapter(adapter, {}, 1, root / "attempt")
            self.assertEqual(result["status"], "adapter_error")
            self.assertIn("timed out", result["message"])
            self.assertIn("started", (root / "attempt.stdout.txt").read_text())

    def test_missing_duplicate_unknown_ids_and_invalid_quality_fail(self):
        good = dict(id="a", quality="good", words=[])
        for items in ([], [good, good], [{**good, "id": "b"}], [{**good, "quality": "excellent"}],
                      [{**good, "quality": "poor"}]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                validate_response({"items": items}, {"a"})
        self.assertNotIn("reason", validate_response({"items": [{**good, "reason": None}]}, {"a"})["a"])

    def test_batch_limits_preceding_context_and_oversized_unit(self):
        units = [{"id": str(i), "source": "hello", "target": "привет"} for i in range(5)]
        batches = make_batches(units, 2, 1, 1000)
        self.assertEqual([len(batch["items"]) for batch in batches], [2, 2, 1])
        self.assertEqual(batches[1]["preceding_context"], [units[1]])
        self.assertTrue(make_batches([{"source": "x"*1000}], 20, 3, 100)[0]["oversized"])

    def test_external_fingerprint_protection(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temporary:
            path = Path(temporary) / "target.json"
            path.write_text("external", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "externally"):
                atomic_json(path, {}, expected="old", check_expected=True)
            self.assertEqual(path.read_text(), "external")


FAKE_ADAPTER = '''import json, sys
from pathlib import Path
request=json.load(sys.stdin)
counter=Path(__file__).with_suffix('.calls')
with counter.open('a') as f: f.write('call\\n')
items=request['batch']['items']
raw='unreadable' if items[0]['target']=='BAD' else json.dumps({'items':[{'id':x['id'],'quality':'good','reason':None,'words':[]} for x in items]})
print(json.dumps({'protocol_version':'1.0','raw_response':raw}))
'''


class CommandTests(unittest.TestCase):
    def test_inline_context_reaches_requests_and_overrides_configured_file(self):
        config = json.loads(self.config.read_text(encoding='utf-8'))
        config['defaults']['assess-translation']['context-file'] = str(self.root / 'missing configured context.txt')
        self.config.write_text(json.dumps(config), encoding='utf-8')
        context = 'This documentary covers plasma physics; E=mc².'
        code, output = self.invoke([*self.flags, '--context', 'text='+context])
        self.assertEqual(code, 1)  # The fixture deliberately returns unreadable output for BAD.
        report = self.report()[1]
        self.assertEqual(report['context'], context)
        request = json.loads(Path(report['batches'][0]['artifacts']).with_suffix('.request.json').read_text(encoding='utf-8'))
        self.assertEqual(request['documentary_context'], context)
        self.assertIsNone(report['context_file'])

    def test_file_context_loads_utf8_and_is_recorded(self):
        path = self.root / 'documentary context.txt'
        path.write_text('Milchstraße means the astronomical Milky Way.', encoding='utf-8')
        code, output = self.invoke([*self.flags, '--context', 'file='+str(path)])
        self.assertEqual(code, 1)
        self.assertEqual(self.report()[1]['context'], path.read_text(encoding='utf-8'))
        self.assertEqual(self.report()[1]['context_file'], str(path.resolve()))
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.adapter = self.root / "fake.py"
        self.adapter.write_text(FAKE_ADAPTER, encoding="utf-8")
        config = read_config()
        config["translation-assessment"]["adapters"]["fake.py"] = {"options": {}}
        self.config = self.root / "config.json"
        self.config.write_text(json.dumps(config), encoding="utf-8")
        self.source_path, self.target_path = self.root / "de.json", self.root / "ru.json"
        self.source = speech("de", [segment("d1", "Hallo"), segment("d2", "Welt", 1, 2)])
        self.target = speech("ru", [segment("r1", "BAD", source_segment_ids=["d1"]),
                                   segment("r2", "Мир", 1, 2, source_segment_ids=["d2"])], self.source)
        self.source_path.write_text(json.dumps(self.source), encoding="utf-8")
        self.target_path.write_text(json.dumps(self.target), encoding="utf-8")
        self.flags = ["assess-translation", "--source-input", str(self.source_path), "--input", str(self.target_path),
                      "--source-language", "de", "--target-language", "ru", "--adapter-directory", str(self.root),
                      "--adapter", "fake.py", "--global-config", str(self.config), "--overwrite", "true",
                      "--batch-size", "1", "--pause-on-error", "never", "--language-config", str(self.root / 'movie.language-config.json'),
                      "--existing-assessments", "add-missing"]

    def invoke(self, flags=None):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            result = main(flags or self.flags)
        return result, output.getvalue()

    def report(self):
        data = json.loads(self.target_path.read_text(encoding="utf-8"))
        report = data["translation_assessment"]
        return data, report["runs"][report["latest_run"]]

    def test_failed_batch_continues_and_add_missing_retries_only_failed_units(self):
        subtitle = self.target_path.with_suffix(".srt")
        subtitle.write_bytes(b"keep subtitles")
        self.target["custom"] = {"start": 0.123456789}
        self.target_path.write_text(json.dumps(self.target), encoding="utf-8")
        self.assertEqual(self.invoke()[0], 1)
        data, report = self.report()
        self.assertEqual([item["status"] for item in report["items"]], ["unreadable", "assessed"])
        self.assertEqual(report["items"][0]["message"], "LLM answer unreadable")
        self.assertEqual(data["custom"]["start"], 0.123456789)
        del data["translation_assessment"]
        self.assertEqual(data, self.target)
        self.assertEqual(subtitle.read_bytes(), b"keep subtitles")
        self.assertEqual(self.invoke()[0], 1)
        self.assertEqual(self.adapter.with_suffix(".calls").read_text().count("call"), 5)
        self.assertEqual(self.invoke([*self.flags, "--retry-failed"])[0], 1)
        self.assertEqual(self.adapter.with_suffix(".calls").read_text().count("call"), 7)
        self.assertEqual(len(list(self.root.glob("ru.assessment/*/*.stdout.txt"))), 7)
        self.assertEqual(json.loads(self.source_path.read_text()), self.source)

    def test_changed_text_invalidates_successful_cache(self):
        self.target["segments"][0]["text"] = "Привет"
        self.target_path.write_text(json.dumps(self.target), encoding="utf-8")
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.adapter.with_suffix(".calls").read_text().count("call"), 2)
        data = json.loads(self.target_path.read_text())
        data["segments"][1]["text"] = "Земля"
        self.target_path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.adapter.with_suffix(".calls").read_text().count("call"), 3)

    def test_unreadable_units_retry_after_original_queue_and_recovered_result_replaces_error(self):
        calls = []
        def assess(adapter, request, *args):
            ids = [unit['id'] for unit in request['batch']['items']]
            calls.append(ids)
            if len(calls) == 1:
                return {'status': 'unreadable', 'message': 'LLM answer unreadable', 'detail': 'Malformed JSON'}
            if len(calls) == 2:
                self.assertEqual(self.report()[1]['items'][0]['status'], 'unreadable')
            if len(calls) == 3:
                self.assertEqual(self.report()[1]['completed_batches'], 2)
                self.assertIn('previously returned unreadable JSON', request['instructions'])
            return {'status': 'assessed', 'results': {identifier: {'id': identifier, 'quality': 'good', 'words': []} for identifier in ids}}
        with patch('video_audio_translator.translation_assessment.call_adapter', side_effect=assess):
            code, output = self.invoke()
        self.assertEqual(code, 0, output)
        self.assertEqual(calls, [['assessment-000001'], ['assessment-000002'], ['assessment-000001']])
        report = self.report()[1]
        self.assertEqual([item['status'] for item in report['items']], ['assessed', 'assessed'])
        self.assertEqual(report['items'][0]['attempt_history'][0]['status'], 'unreadable')
        self.assertEqual(report['retry_summary']['recovered_units'], 1)
        self.assertEqual(report['retry_summary']['failed_units'], 0)

    def test_retry_rebatches_failed_group_and_does_not_repeat_second_failure(self):
        calls = []
        def assess(adapter, request, *args):
            calls.append([unit['id'] for unit in request['batch']['items']])
            return {'status': 'unreadable', 'message': 'LLM answer unreadable'}
        with patch('video_audio_translator.translation_assessment.call_adapter', side_effect=assess):
            code, output = self.invoke([*self.flags, '--batch-size', '2'])
        self.assertEqual(code, 1)
        self.assertEqual(calls, [['assessment-000001', 'assessment-000002'], ['assessment-000001'], ['assessment-000002']])
        report = self.report()[1]
        self.assertEqual(report['retry_summary']['queued_units'], 2)
        self.assertEqual(report['retry_summary']['failed_units'], 2)
        self.assertEqual(len(report['batches']), 3)

    def test_process_failures_are_not_retried_as_malformed_json(self):
        with patch('video_audio_translator.translation_assessment.call_adapter', return_value={
                'status': 'adapter_error', 'message': 'Process failed'}) as assess:
            code, output = self.invoke()
        self.assertEqual(code, 1)
        self.assertEqual(assess.call_count, 2)
        self.assertEqual(self.report()[1]['retry_summary']['queued_units'], 0)

    def test_recovered_good_retry_is_cached_and_visible_when_omitted(self):
        self.adapter.write_text(FAKE_ADAPTER.replace("items[0]['target']=='BAD'", "items[0]['target']=='BAD' and counter.read_text().count('call')==1"), encoding='utf-8')
        flags = [*self.flags, '--omit-good']
        code, output = self.invoke(flags)
        self.assertEqual(code, 0, output)
        report = self.report()[1]
        self.assertEqual(report['omitted_good_count'], 2)
        self.assertEqual(report['items'], [])
        self.assertEqual(report['retry_summary']['recovered_units'], 1)
        from video_audio_translator.translation_review import TranslationReviewSession
        self.assertEqual(len(TranslationReviewSession(self.target_path, language_config=self.root / 'movie.language-config.json').filtered('Good')), 2)
        self.assertEqual(self.invoke(flags)[0], 0)
        self.assertEqual(self.adapter.with_suffix('.calls').read_text().count('call'), 3)

    def test_unmatched_visual_prints_before_adapter_call_and_shows_exact_command(self):
        source = visual(target=None, tracks=[segment("a", "Hallo")])
        target = visual(tracks=[segment("new", "Neu", translated_text="Новое"),
                                segment("a", "Hallo", translated_text="Привет")])
        self.source_path.write_text(json.dumps(source), encoding="utf-8")
        self.target_path.write_text(json.dumps(target), encoding="utf-8")
        code, output = self.invoke()
        self.assertEqual(code, 0, output)
        self.assertLess(output.index("Unmatched visual region: new"), output.index("Assessing batch"))
        self.assertIn("might first need to mirror back", output)
        self.assertIn("--mirror-added-deleted-regions", output)
        self.assertIn(str(self.target_path), output)
        self.assertIn(str(self.source_path), output)

    def test_overwrite_refusal_precedes_model_call(self):
        flags = [value if value != "true" else "false" for value in self.flags]
        code, output = self.invoke(flags)
        self.assertEqual(code, 1)
        self.assertIn("overwrite false", output)
        self.assertFalse(self.adapter.with_suffix(".calls").exists())

    def test_external_edit_during_call_is_preserved_and_batch_remains_cached(self):
        def assess(*args):
            changed = {**self.target, "external": "keep this edit"}
            self.target_path.write_text(json.dumps(changed), encoding="utf-8")
            return {"status": "assessed", "results": {
                "assessment-000001": {"id": "assessment-000001", "quality": "good", "words": []}}}
        with patch("video_audio_translator.translation_assessment.call_adapter", side_effect=assess):
            code, output = self.invoke()
        self.assertEqual(code, 1)
        self.assertIn("changed externally", output)
        self.assertEqual(json.loads(self.target_path.read_text())["external"], "keep this edit")
        self.assertTrue(list(self.root.glob("ru.assessment/*/*.result.json")))

    def test_option_listing_and_preliminary_model_defaults(self):
        code, output = self.invoke(["assess-translation", "--list-backend-options", "--pause-on-error", "never"])
        self.assertEqual(code, 0, output)
        self.assertIn('default="gpt-6-luna"', output)
        self.assertIn('default="low"', output)
        with self.assertRaises(ValueError):
            adapter_options(read_config(), "../codex.py")

    def test_omit_good_filters_annotations_without_invalidating_full_batch_cache(self):
        self.target["segments"][0]["text"] = "Привет"
        self.target_path.write_text(json.dumps(self.target), encoding="utf-8")
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.invoke([*self.flags, "--omit-good"])[0], 0)
        data, report = self.report()
        self.assertEqual(report["items"], [])
        self.assertEqual(report["omitted_good_count"], 2)
        self.assertEqual(data["segments"], self.target["segments"])
        self.assertEqual(self.adapter.with_suffix(".calls").read_text().count("call"), 2)
        from video_audio_translator.translation_review import TranslationReviewSession
        session = TranslationReviewSession(self.target_path, language_config=self.root / 'movie.language-config.json')
        self.assertEqual(len(session.filtered('Good')), 2)

    def test_existing_assessments_require_a_choice_and_cancel_preserves_bytes(self):
        self.invoke()
        before = self.target_path.read_bytes()
        without_choice = self.flags[:-2]
        with patch('builtins.input', side_effect=AssertionError('must not read stdin')):
            code, output = self.invoke(without_choice)
        self.assertEqual(code, 1)
        self.assertIn('--existing-assessments', output)
        with patch('video_audio_translator.dependencies.interactive', return_value=True), patch('builtins.input', return_value='3'):
            code, output = self.invoke(without_choice)
        self.assertEqual(code, 1)
        self.assertEqual(self.target_path.read_bytes(), before)
        self.assertEqual(self.adapter.with_suffix('.calls').read_text().count('call'), 3)

    def test_recreate_ignores_caches_and_replaces_assessment_history(self):
        self.target['segments'][0]['text'] = 'Привет'
        self.target_path.write_text(json.dumps(self.target), encoding='utf-8')
        self.assertEqual(self.invoke()[0], 0)
        before = self.target_path.read_bytes()
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.target_path.read_bytes(), before)
        self.assertEqual(self.invoke([*self.flags, '--existing-assessments', 'recreate'])[0], 0)
        self.assertEqual(self.adapter.with_suffix('.calls').read_text().count('call'), 4)
        data, report = self.report()
        self.assertEqual(len(data['translation_assessment']['runs']), 1)
        self.assertEqual(data['segments'], self.target['segments'])

    def test_rewrites_and_deduplicated_terms_saved_in_movie_config(self):
        word = {"source": "Welt", "translated_wrong": "планета", "translated_correctly": "мир"}
        def assess(adapter, request, *args):
            return {"status": "assessed", "results": {item["id"]: {
                "id": item["id"], "quality": "poor", "reason": "Wrong sense", "corrected_text": "мир",
                "words": [word, word]} for item in request["batch"]["items"]}}
        with patch("video_audio_translator.translation_assessment.call_adapter", side_effect=assess):
            self.assertEqual(self.invoke()[0], 0)
            self.assertEqual(self.invoke()[0], 0)
        from video_audio_translator.language_config import load_language_config, remembered_translation
        data, report = self.report()
        self.assertEqual(len(report["terminology"]), 1)
        self.assertEqual(report["items"][0]["corrected_text"], "мир")
        config = load_language_config(self.root / 'movie.language-config.json')
        self.assertEqual(len(config["translation_suggestions"]), 1)
        self.assertEqual(config["translation_suggestions"][0]["status"], "automatic")
        self.assertEqual(remembered_translation({}, "Welt", "de", "ru", config=config), "мир")


class CodexAdapterTests(unittest.TestCase):
    def test_codex_uses_schema_final_message_and_exact_model_effort(self):
        from video_audio_translator.assessment_adapters import codex
        request = dict(protocol_version="1.0", options={"model": "gpt-6-luna", "effort": "low", "executable": "codex"},
                       response_schema={"type": "object"}, instructions="Assess meaning", source_language="de",
                       target_language="ru", documentary_context="galaxies", batch={"items": []})
        def run(command, **kwargs):
            output = Path(command[command.index("--output-last-message")+1])
            output.write_text('{"items":[]}', encoding="utf-8")
            self.assertEqual(command[command.index("--model")+1], "gpt-6-luna")
            self.assertIn('model_reasoning_effort="low"', command)
            self.assertIn("--output-schema", command)
            self.assertIn("--ephemeral", command)
            self.assertNotEqual(Path(kwargs["cwd"]), Path.cwd())
            return subprocess.CompletedProcess(command, 0, "event logs", "")
        with patch.object(codex, "executable_command", return_value=["codex"]), patch.object(codex.subprocess, "run", side_effect=run):
            result = codex.assess(request)
        self.assertEqual(result["raw_response"], '{"items":[]}')


if __name__ == "__main__":
    unittest.main()
