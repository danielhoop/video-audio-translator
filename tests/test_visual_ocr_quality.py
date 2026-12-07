"""OCR quality decisions, correction protocol and standalone publication."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_visual_family_selection import family_document
from video_audio_translator.backend_registry import backend_class
from video_audio_translator.backends.codex_correction import CodexCorrectionBackend, JUNK, ORIGINAL
from video_audio_translator.cli import build_parser, main
from video_audio_translator.visual_ocr_quality import auto_reject, auto_correct
from video_audio_translator.visual_review import needs_review


class QualityTests(unittest.TestCase):
    def test_strict_thresholds_and_pending_rejection_review(self):
        for confidence, coverage, rejected, pending in (
                (.79, 0, True, False), (.79, 9.99, True, False), (.79, 10, True, True),
                (.79, 19.99, True, True), (.79, 20, False, False), (.8, 0, False, False)):
            with self.subTest(confidence=confidence, coverage=coverage):
                data = family_document()
                track = data['tracks'][0]
                track.update(confidence=confidence, reviewed=False, enabled=True, done=False, review_reasons=[])
                track['dictionary_review'] = dict(status='assessed', coverage_percent=coverage)
                before = copy.deepcopy(data)
                result = auto_reject(data, {})['tracks'][0]
                self.assertEqual(result['enabled'], not rejected)
                self.assertEqual(needs_review(result), pending)
                self.assertEqual(result['raw_text'], before['tracks'][0]['raw_text'])
                self.assertEqual(data, before)

    def test_missing_dictionary_and_prior_decisions_are_preserved(self):
        data = family_document()
        for status in ('disabled', 'unsupported-language', 'numeric-text', 'no-words'):
            data['tracks'][0].update(confidence=.1, reviewed=False, enabled=True,
                                     dictionary_review=dict(status=status, coverage_percent=None))
            self.assertEqual(auto_reject(data, {})['tracks'][0], data['tracks'][0])
        for flags in (dict(reviewed=True), dict(enabled=False), dict(merge_hidden=True), dict(copy_backup=True)):
            track = dict(data['tracks'][0], confidence=.1, reviewed=False, enabled=True,
                         dictionary_review=dict(status='assessed', coverage_percent=0))
            track.update(flags)
            data['tracks'][0] = track
            self.assertEqual(auto_reject(data, {})['tracks'][0], track)

    def test_flags_accept_bare_blank_true_and_false_and_standalone_parser(self):
        parser = build_parser(use_config_defaults=False)
        for flag in ('--ocr-auto-reject', '--ocr-auto-correct'):
            for value, expected in (([], True), ([''], True), (['true'], True), (['false'], False)):
                args = parser.parse_args(['translate-video-text', flag, *value])
                self.assertEqual(getattr(args, flag[2:].replace('-', '_')), expected)
        args = parser.parse_args(['correct-visual-text', '--input', 'visual.json', '--backend-option', 'context=none'])
        self.assertEqual(args.ocr_correction_backend_option, ['context=none'])


class FakeCorrection:
    name = 'fake'
    configuration = {'adapter': 'fake', 'options': {}}
    options, dependencies = {}, {}
    calls = []
    def __init__(self, *args): pass
    def token_count(self, text): return len(text)
    def correct_batch(self, texts, language):
        self.calls.append((list(texts), language))
        return [JUNK if text == 'junk' else ORIGINAL if text == 'original' else 'Corrected text' for text in texts]


class CorrectionTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'visual.json'
        self.data = family_document()
        self.data['tracks'] = self.data['tracks'][:3]
        for track, text in zip(self.data['tracks'], ('original', 'junk', 'mistake')):
            track.update(text=text, raw_text=text, enabled=True, reviewed=False, done=False, review_reasons=[])
        self.args = SimpleNamespace(config_path=None, ocr_correction_backend='fake',
                                    ocr_correction_backend_option=[], resume=True, auto_install=False)
        FakeCorrection.calls = []
        patcher = patch('video_audio_translator.backend_registry.backend_class', return_value=FakeCorrection)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_restore_correction_input_uses_saved_layout_and_preserves_manual_edits(self):
        from video_audio_translator.visual_ocr_quality import restore_correction_input

        record = dict(backend='codex', outcome='corrected', original_text='Title\nAuthor', result='Title Author')
        self.data['tracks'][0].update(text=record['result'], ocr_correction=record)
        self.data['tracks'][1].update(text='My edit', ocr_correction=record)
        self.data['tracks'][2].update(text=record['result'], ocr_correction=record, reviewed=True)
        restored = restore_correction_input(self.data)
        self.assertEqual(restored['tracks'][0]['text'], 'Title\nAuthor')
        self.assertNotIn('ocr_correction', restored['tracks'][0])
        self.assertEqual(restored['tracks'][1:], self.data['tracks'][1:])
        self.assertEqual(self.data['tracks'][0]['text'], 'Title Author')

    def test_codex_reprocesses_legacy_multiline_corrections_only_once(self):
        from video_audio_translator.video_translation import digest
        from video_audio_translator.visual_ocr_quality import (
            correction_cache, correction_key, matches_legacy_correction_checkpoint,
        )

        source = "Title\nAuthor"
        self.data['tracks'] = self.data['tracks'][:2]
        self.data['tracks'][0]['text'] = source
        self.args.ocr_auto_reject = False
        self.path.touch()
        with patch.object(FakeCorrection, 'name', 'codex'):
            cache = correction_cache(self.path, self.data, FakeCorrection, {}, False)
            cache.put(correction_key('de', source, None), 'Title Author')
            cache.put(correction_key('de', 'junk', None), JUNK)
            cache.put(digest(['de', source, 'line-break-protocol']), 'Title\nAuthor')
            cache.finish()
            with patch.object(FakeCorrection, 'correct_batch', return_value=['Title\nBy the author']) as correct:
                for _ in range(2):
                    self.assertTrue(matches_legacy_correction_checkpoint(self.data, self.args, self.path, {}))
                    result = auto_correct(self.data, self.args, self.path, {})
                    self.assertEqual(result['tracks'][0]['text'], 'Title\nBy the author')
                    self.assertFalse(result['tracks'][1]['enabled'])
                correct.assert_called_once_with([source], 'de')

    def test_oversized_passage_is_split_and_cached_as_one_result(self):
        text = ("large OCR passage\n" * 400).strip()
        self.data['tracks'] = self.data['tracks'][:1]
        self.data['tracks'][0].update(text=text, raw_text=text)
        with patch.object(FakeCorrection, 'correct_batch', return_value=[ORIGINAL]) as correct:
            result = auto_correct(self.data, self.args, self.path, {})
            self.assertEqual(result['tracks'][0]['text'], text)
            self.assertGreater(correct.call_count, 1)
            self.assertTrue(all(len(call.args[0][0]) <= 4096 for call in correct.call_args_list))
            count = correct.call_count
            auto_correct(self.data, self.args, self.path, {})
            self.assertEqual(correct.call_count, count)

    def test_results_use_manual_text_preserve_raw_geometry_and_resume(self):
        before = copy.deepcopy(self.data)
        result = auto_correct(self.data, self.args, self.path, {})
        original, junk, corrected = result['tracks']
        self.assertEqual(original['text'], 'original')
        self.assertFalse(junk['enabled'])
        self.assertFalse(needs_review(junk))
        self.assertTrue(junk['reviewed'])
        self.assertTrue(junk['done'])
        self.assertEqual(junk['review_status'], 'rejected')
        self.assertEqual(junk['review_reasons'], [])
        self.assertFalse(junk['auto_rejection_review'])
        self.assertEqual(corrected['text'], 'Corrected text')
        self.assertTrue(needs_review(corrected))
        for old, new in zip(before['tracks'], result['tracks']):
            for key in ('id', 'raw_text', 'start', 'end', 'bbox', 'polygon', 'review_frame'):
                self.assertEqual(new[key], old[key])
        self.assertEqual(self.data, before)
        auto_correct(self.data, self.args, self.path, {})
        repeated = auto_correct(result, self.args, self.path, {})
        self.assertEqual(repeated, result)
        self.assertEqual(len(FakeCorrection.calls), 1)

    def test_existing_rejected_and_user_accepted_text_never_sent(self):
        self.data['tracks'][0]['enabled'] = False
        self.data['tracks'][1]['reviewed'] = True
        result = auto_correct(self.data, self.args, self.path, {})
        self.assertEqual(FakeCorrection.calls[0][0], ['mistake'])
        self.assertEqual(result['tracks'][:2], self.data['tracks'][:2])

    def test_failed_batch_preserves_successful_requests_for_resume(self):
        config = {'ocr-correction': {'batch_size': 1}}
        normal = FakeCorrection.correct_batch
        def fail(engine, texts, language):
            if texts == ['junk']:
                raise ValueError('temporary failure')
            return normal(engine, texts, language)
        with patch.object(FakeCorrection, 'correct_batch', fail):
            with self.assertRaisesRegex(ValueError, 'temporary failure'):
                auto_correct(self.data, self.args, self.path, config)
        result = auto_correct(self.data, self.args, self.path, config)
        self.assertEqual(FakeCorrection.calls.count((['original'], 'de')), 1)
        self.assertFalse(result['tracks'][1]['enabled'])

    def test_correction_requests_overlap_and_keep_source_order(self):
        from threading import Barrier

        config = {'ocr-correction': {'batch_size': 1}}
        self.args.translation_threads = 2
        ready = Barrier(2, timeout=5)
        normal = FakeCorrection.correct_batch

        def correct(engine, texts, language):
            if texts != ['mistake']:
                ready.wait()
            return normal(engine, texts, language)

        with patch.object(FakeCorrection, 'correct_batch', correct):
            result = auto_correct(self.data, self.args, self.path, config)
        self.assertEqual([track['ocr_correction']['outcome'] for track in result['tracks']],
                         ['original', 'junk', 'corrected'])
        self.args.translation_threads = 1
        auto_correct(self.data, self.args, self.path, config)
        self.assertEqual(len(FakeCorrection.calls), 3)

    def test_standalone_updates_only_json_with_explicit_overwrite(self):
        self.path.write_text(json.dumps(self.data), encoding='utf-8')
        with patch('video_audio_translator.visual_dictionary.DictionaryReview.assess_document', side_effect=lambda d: d):
            self.assertEqual(main(['correct-visual-text', '--input', str(self.path), '--backend', 'fake',
                                   '--overwrite', '--pause-on-error', 'never']), 0)
        saved = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(saved['tracks'][2]['text'], 'Corrected text')
        self.assertEqual(saved['tracks'][2]['raw_text'], 'mistake')

    def test_standalone_declined_overwrite_does_not_send_requests(self):
        self.path.write_text(json.dumps(self.data), encoding='utf-8')
        before = self.path.read_bytes()
        self.assertEqual(main(['correct-visual-text', '--input', str(self.path), '--backend', 'fake',
                               '--overwrite', 'false', '--pause-on-error', 'never']), 1)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(FakeCorrection.calls, [])

    def test_standalone_failure_preserves_existing_json(self):
        self.path.write_text(json.dumps(self.data), encoding='utf-8')
        before = self.path.read_bytes()
        with patch.object(FakeCorrection, 'correct_batch', side_effect=ValueError('backend failure')):
            self.assertEqual(main(['correct-visual-text', '--input', str(self.path), '--backend', 'fake',
                                   '--overwrite', '--pause-on-error', 'never']), 1)
        self.assertEqual(self.path.read_bytes(), before)

    def test_same_text_in_different_languages_is_assessed_separately(self):
        for track in self.data['tracks']:
            track['text'] = 'original'
        self.data['tracks'][1]['language'] = 'en'
        auto_correct(self.data, self.args, self.path, {})
        self.assertEqual(FakeCorrection.calls, [(['original'], 'de'), (['original'], 'en')])

    def test_user_can_explicitly_restore_completed_junk_rejection(self):
        from video_audio_translator.visual_review import ReviewSession
        result = auto_correct(self.data, self.args, self.path, {})
        self.path.write_text(json.dumps(result), encoding='utf-8')
        session = ReviewSession(self.path)
        junk = session.track(self.data['tracks'][1]['id'])
        self.assertFalse(needs_review(junk))
        session._apply_decision(junk['id'], 'accepted', 'Real text')
        self.assertTrue(junk['enabled'])
        self.assertFalse(needs_review(junk))
        self.assertNotIn('auto_rejection_review', junk)
        self.assertEqual(junk['raw_text'], 'junk')

    def test_bulk_actions_include_pending_corrections_and_rejections(self):
        from video_audio_translator.visual_review import ReviewWindow
        result = auto_correct(self.data, self.args, self.path, {})
        tracks = {track['id']: track for track in result['tracks']}
        owner = ReviewWindow.__new__(ReviewWindow)
        owner.session = Mock(document=result, save_queue=None, undo_stack=[list(tracks.items())])
        owner.session.track.side_effect = tracks.__getitem__
        owner.tree = Mock()
        owner.tree.selection.return_value = tuple(tracks)
        owner.discard_allowed = Mock(return_value=True)
        owner.rejection_choice = Mock(return_value='reject')
        owner.refresh_after_decision = Mock()
        owner.status = Mock()
        owner.status.get.return_value = ''
        owner.async_saves = False
        for action in ('accepted', 'rejected'):
            with self.subTest(action=action):
                owner.bulk_decide(action)
                expected = set(tracks) if action == 'accepted' else {
                    track['id'] for track in result['tracks'] if track['enabled']}
                self.assertEqual(set(owner.session.decide_many.call_args.args[0]), expected)

    def test_source_correction_marks_retained_translation_outdated(self):
        self.data.update(stage='translated', target_language='ru')
        for track in self.data['tracks']:
            track['translated_text'] = 'Saved translation'
        result = auto_correct(self.data, self.args, self.path, {})
        corrected = result['tracks'][2]
        self.assertEqual(corrected['translated_text'], 'Saved translation')
        self.assertTrue(corrected['translation_outdated'])
        self.assertEqual(corrected['translation_status'], 'needs-translation')
        self.assertEqual(corrected['raw_text'], 'mistake')

    def test_codex_batch_count_scales_with_passage_characters(self):
        for length, total, expected in ((8, 40, [32, 8]), (90, 24, [12, 12]), (400, 10, [2, 2, 2, 2, 2])):
            with self.subTest(length=length):
                prototype = self.data['tracks'][0]
                self.data['tracks'] = [dict(copy.deepcopy(prototype), id=f't-{i:06d}',
                                            text=str(i).zfill(3) + 'x' * (length - 3))
                                       for i in range(total)]
                FakeCorrection.calls = []
                path = self.path.with_name(f'length-{length}.json')
                with patch.object(FakeCorrection, 'name', 'codex'):
                    auto_correct(self.data, self.args, path, {})
                self.assertEqual([len(texts) for texts, _ in FakeCorrection.calls], expected)

    def test_codex_batch_size_changes_within_document(self):
        prototype = self.data['tracks'][0]
        lengths = [10] * 32 + [600] * 3 + [10] * 32
        self.data['tracks'] = [dict(copy.deepcopy(prototype), id=f't-{i:06d}',
                                    text=str(i).zfill(3) + 'x' * (length - 3))
                               for i, length in enumerate(lengths)]
        FakeCorrection.calls = []
        with patch.object(FakeCorrection, 'name', 'codex'):
            auto_correct(self.data, self.args, self.path, {})
        batches = [len(texts) for texts, _ in FakeCorrection.calls]
        self.assertEqual(batches[0], 32)
        self.assertEqual(batches[1:3], [1, 1])
        self.assertEqual(sum(batches), len(lengths))

    def test_codex_adaptive_batches_still_obey_input_byte_limit(self):
        from video_audio_translator.options import BackendOption
        prototype = self.data['tracks'][0]
        self.data['tracks'] = [dict(copy.deepcopy(prototype), id=f't-{i:06d}', text='Ж' * 20 + str(i))
                               for i in range(6)]
        self.args.ocr_correction_backend_option = ['max_input_tokens=80']
        with patch.object(FakeCorrection, 'name', 'codex'), \
                patch.object(FakeCorrection, 'options', {'max_input_tokens': BackendOption('correct', int, 4096, 1)}), \
                patch.object(FakeCorrection, 'token_count', lambda engine, text: len(text.encode('utf-8'))):
            auto_correct(self.data, self.args, self.path, {})
        self.assertEqual([len(texts) for texts, _ in FakeCorrection.calls], [1] * 6)

    def test_rejection_checkpoint_survives_correction_failure(self):
        from video_audio_translator.visual_ocr_quality import process_ocr_quality
        track = self.data['tracks'][0]
        track.update(confidence=.5, dictionary_review={'status': 'assessed', 'coverage_percent': 15})
        saved = []
        self.args.ocr_auto_reject = self.args.ocr_auto_correct = True
        with patch('video_audio_translator.visual_dictionary.DictionaryReview.assess_document', side_effect=lambda d: d), \
                patch('video_audio_translator.visual_ocr_quality.auto_correct', side_effect=ValueError('backend failed')):
            with self.assertRaisesRegex(ValueError, 'backend failed'):
                process_ocr_quality(self.data, self.args, self.path, {}, checkpoint=lambda d: saved.append(copy.deepcopy(d)))
        self.assertEqual(len(saved), 1)
        self.assertFalse(saved[0]['tracks'][0]['enabled'])
        self.assertTrue(needs_review(saved[0]['tracks'][0]))


class CodexCorrectionTests(unittest.TestCase):
    def test_strict_markers_and_numbered_protocol(self):
        values = CodexCorrectionBackend.parse_response(f'3: corrected\n1: {JUNK}\n2: {ORIGINAL}', 3)
        self.assertEqual(values, [JUNK, ORIGINAL, 'corrected'])
        for raw in (f'1: {JUNK} explanation', '1: good\n1: duplicate', '1: good', 'Markdown\n1: good\n2: good'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                CodexCorrectionBackend.parse_response(raw, 2)

    def test_shared_cli_retries_bad_response_with_source_language_and_context(self):
        adapter = backend_class('ocr-correction', 'codex')
        with patch('video_audio_translator.backends.codex.executable_command', return_value=['codex']):
            engine = adapter(Path('.'), {'context': 'Ancient history documentary'})
        prompts = []
        efforts = []
        answers = iter([
            f'1: First corrected\n2: {ORIGINAL} trailing text\n3: Third\ncorrected',
            '3: Third. Corrected',
            f'2: {ORIGINAL} trailing text',
        ])
        def run(command, **kwargs):
            prompts.append(kwargs['input'])
            efforts.append(next(value for value in command if value.startswith('model_reasoning_effort=')))
            Path(command[command.index('--output-last-message') + 1]).write_text(next(answers), encoding='utf-8')
            return SimpleNamespace(returncode=0)
        with patch('video_audio_translator.backends.codex.subprocess.run', side_effect=run):
            self.assertEqual(engine.correct_batch(['First source', 'Err0r', 'Third\nsource'], 'de'),
                             ['First corrected', ORIGINAL, 'Third. Corrected'])
        self.assertIn('source language de', prompts[0])
        self.assertIn('Ancient history documentary', prompts[0])
        self.assertIn('ID 2: Use a status marker on its own', prompts[1])
        self.assertIn('ID 3: Return this result on one physical line', prompts[1])
        self.assertEqual(prompts[1].split('\nInput:\n')[1], '2: Err0r\n3: Third. source')
        self.assertIn('ID 2: Return a nonempty numbered result', prompts[2])
        self.assertEqual(prompts[2].split('\nInput:\n')[1], '2: Err0r')
        self.assertEqual(efforts, ['model_reasoning_effort="low"', 'model_reasoning_effort="medium"',
                                   'model_reasoning_effort="high"'])
