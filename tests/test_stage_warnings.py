import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from video_audio_translator.stage_warnings import (
    warning_record, warning_stage, warn, merge_warnings, file_warnings, document_warnings, attach_warnings)


class StageWarningTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.record = warning_record('transcribe', 'LOW_CONFIDENCE', 'Recognition needs review.', source_segment_ids=['s1'])

    def write(self, name, warnings=None):
        path = self.root / name
        path.write_text(json.dumps({'schema_version': '1.0', 'processing': {'warnings': warnings or {}},
                                    'language': 'en', 'segments': []}), encoding='utf-8')
        return path

    def command(self, stage):
        @warning_stage(stage)
        def run(args):
            if getattr(args, 'code', None):
                warn(args.code, f'{stage} finding.', emit=False, source_segment_ids=['s2'])
            args.output.write_text(json.dumps(attach_warnings({'schema_version': '1.0', 'processing': {'task': stage}})), encoding='utf-8')
            args.result_json = args.output
            if getattr(args, 'late_code', None):
                warn(args.late_code, 'Warning after the result was published.', emit=False)
            return 0
        return run

    def test_chain_propagates_structured_warnings_with_originating_stage(self):
        first = self.write('source.json', {'transcribe': [self.record]})
        translation = SimpleNamespace(input=first, output=self.root / 'translated.json', code='TRANSLATION_REVIEW')
        speech = SimpleNamespace(input=translation.output, output=self.root / 'speech.json', code='UNSPOKEN_DIGITS')
        with redirect_stderr(io.StringIO()):
            self.command('translate')(translation)
            self.command('synthesize')(speech)
        warnings = file_warnings(speech.output)
        self.assertEqual(set(warnings), {'transcribe', 'translate', 'synthesize'})
        self.assertEqual(warnings['transcribe'], [self.record])
        self.assertEqual(warnings['translate'][0]['code'], 'TRANSLATION_REVIEW')
        self.assertEqual(warnings['synthesize'][0]['source_segment_ids'], ['s2'])
        self.assertIn('transcribe:', speech.warning_summary)
        self.assertIn('translate:', speech.warning_summary)
        self.assertIn('UNSPOKEN_DIGITS', speech.output.with_suffix('.warnings.log').read_text(encoding='utf-8'))

    def test_rerun_replaces_only_own_bucket_and_resolved_warning_disappears(self):
        old = warning_record('translate', 'OLD_WARNING', 'Now resolved.')
        source = self.write('source.json', {'transcribe': [self.record], 'translate': [old]})
        args = SimpleNamespace(input=source, output=self.root / 'new.json', code='NEW_WARNING')
        with redirect_stderr(io.StringIO()): self.command('translate')(args)
        self.assertEqual([r['code'] for r in file_warnings(args.output)['translate']], ['NEW_WARNING'])
        clean = SimpleNamespace(input=args.output, output=self.root / 'clean.json')
        with redirect_stderr(io.StringIO()): self.command('translate')(clean)
        self.assertEqual(file_warnings(clean.output)['translate'], [])
        self.assertEqual(file_warnings(clean.output)['transcribe'], [self.record])

    def test_identical_findings_deduplicate_but_other_segments_do_not(self):
        second = warning_record('transcribe', 'LOW_CONFIDENCE', 'Recognition needs review.', source_segment_ids=['s2'])
        result = merge_warnings({'transcribe': [self.record]}, {'transcribe': [self.record, second]})
        self.assertEqual(len(result['transcribe']), 2)

    def test_embedded_source_is_recovered_without_resurrecting_resolved_warnings(self):
        document = {'original_transcription': {'processing': {'warnings': {'transcribe': [self.record]}}}}
        self.assertEqual(document_warnings(document)['transcribe'], [self.record])
        document['processing'] = {'warnings': {'transcribe': []}}
        self.assertEqual(document_warnings(document)['transcribe'], [])

    def test_late_cleanup_warning_is_saved_in_published_result(self):
        args = SimpleNamespace(input=self.write('source.json'), output=self.root / 'output.json', late_code='CHECKPOINT_CLEANUP_FAILED')
        with redirect_stderr(io.StringIO()): self.command('translate')(args)
        self.assertEqual(file_warnings(args.output)['translate'][0]['code'], 'CHECKPOINT_CLEANUP_FAILED')

    def test_media_only_final_stage_merges_inputs_without_creating_a_json(self):
        video = self.root / 'video.mp4'
        audio = self.root / 'audio.m4a'
        self.write('video.render.json', {'transcribe': [self.record], 'translate-video-text': [warning_record('translate-video-text', 'VISUAL_REVIEW', 'Check overlay.')]})
        self.write('audio.json', {'transcribe': [self.record], 'synthesize': [warning_record('synthesize', 'UNSPOKEN_DIGITS', 'Check digits.')]})
        @warning_stage('mux')
        def mux(args):
            warn('NARRATION_PAST_PICTURE', 'Audio extends past the video.', emit=False)
            args.result_video = self.root / 'final.mp4'
            args.result_video.write_bytes(b'video')
            return 0
        args = SimpleNamespace(input=video, audio=audio)
        errors = io.StringIO()
        with redirect_stderr(errors): mux(args)
        self.assertEqual(len(args.result_warnings['transcribe']), 1)
        self.assertEqual(set(args.result_warnings), {'transcribe', 'translate-video-text', 'synthesize', 'mux'})
        self.assertIn('NARRATION_PAST_PICTURE', errors.getvalue())
        self.assertFalse((self.root / 'final.json').exists())
        self.assertTrue((self.root / 'final.warnings.log').is_file())

    def test_failed_stage_preserves_last_good_output_and_does_not_publish_findings(self):
        output = self.write('good.json', {'transcribe': [self.record]})
        original = output.read_bytes()
        @warning_stage('translate')
        def fail(args):
            warn('PARTIAL_WARNING', 'Not a completed result.', emit=False)
            raise ValueError('translation failed')
        args = SimpleNamespace(input=output, output=output)
        with self.assertRaisesRegex(ValueError, 'translation failed'): fail(args)
        self.assertEqual(output.read_bytes(), original)
        self.assertFalse(hasattr(args, 'result_warnings'))

    def test_only_structured_warning_records_are_accepted(self):
        result = merge_warnings({'transcribe': ['plain warning text', None, self.record]})
        self.assertEqual(result['transcribe'], [self.record])

    def test_external_edit_during_metadata_publication_is_preserved(self):
        args = SimpleNamespace(input=self.write('input.json'), output=self.root / 'output.json', code='NEW_WARNING')
        original_read = Path.read_bytes
        reads = 0
        def read(path):
            nonlocal reads
            if path == args.output:
                reads += 1
                if reads == 2:
                    path.write_text('{"external_edit":true}', encoding='utf-8')
            return original_read(path)
        # Force a late warning, so finalization actually needs a metadata update.
        args.late_code = 'LATE_WARNING'
        with patch.object(Path, 'read_bytes', read), redirect_stderr(io.StringIO()):
            self.command('translate')(args)
        self.assertEqual(json.loads(args.output.read_text()), {'external_edit': True})
        self.assertTrue(any(record['code'] == 'WARNING_METADATA_SAVE_FAILED' for record in args.result_warnings['translate']))

    def test_empty_success_does_not_invent_warning_metadata_or_logs(self):
        args = SimpleNamespace(input=self.write('input.json'), output=self.root / 'empty.json')
        with redirect_stderr(io.StringIO()): self.command('translate')(args)
        self.assertNotIn('warnings', json.loads(args.output.read_text())['processing'])
        self.assertFalse(args.output.with_suffix('.warnings.log').exists())

    def test_prevention_rerun_keeps_unreviewed_fallback_then_clears_accepted_finding(self):
        from video_audio_translator.cli import build_parser
        from video_audio_translator.pronunciation import run_prevent_sync_problems, save_pronunciation_candidates
        from video_audio_translator.language_config import load_language_config
        source = self.root / 'film.ru.json'
        source.write_text(json.dumps({'schema_version': '1.0', 'language': 'ru', 'source_language': 'de',
            'segments': [{'id': 's1', 'start': 0, 'end': 2, 'text': 'NASA.'}]}), encoding='utf-8')
        config = self.root / 'language-config.json'
        args = build_parser(use_config_defaults=False).parse_args([
            'prevent-sync-problems', '--input', str(source), '--pronunciation-map', str(config), '--use-gui=false'])
        from contextlib import redirect_stdout
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run_prevent_sync_problems(args)
            first = file_warnings(source)['prevent-sync-problems']
            run_prevent_sync_problems(args)
            self.assertEqual(file_warnings(source)['prevent-sync-problems'], first)
            candidates = load_language_config(config)['pronunciation_candidates']
            candidates[0]['accepted'] = True
            save_pronunciation_candidates(config, 'ru', candidates)
            run_prevent_sync_problems(args)
        self.assertEqual(file_warnings(source)['prevent-sync-problems'], [])
