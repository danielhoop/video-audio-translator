import copy
import io
import json
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from video_audio_translator.translation_cleanup import TranslationCleanup


class CleanupRulesTests(unittest.TestCase):
    def test_optional_language_filters_fixed_and_regex_in_order(self):
        cleanup = TranslationCleanup({'fixed': [
            {'search': 'x', 'replace': 'y'},
            {'search': 'y', 'replace': 'z', 'language': 'en'}],
            'regex': [{'search': 'z', 'replace': 'English', 'language': 'en'},
                      {'search': 'y', 'replace': 'Ukrainian', 'language': 'uk'}]})
        self.assertEqual(cleanup.apply('x', 'en'), 'English')
        self.assertEqual(cleanup.apply('x', 'uk'), 'Ukrainian')
        self.assertEqual(cleanup.apply('x', 'fr'), 'y')
        self.assertEqual(cleanup.apply('x'), 'y')
        self.assertEqual(cleanup.segments([{'text': 'x', 'language': 'de'}], 'en')[0]['text'], 'English')
        for language in ('', None):
            self.assertEqual(TranslationCleanup({'fixed': [{'search': 'x', 'replace': 'all',
                                                          'language': language}]}).apply('x', 'de'), 'all')
        for language in ('EN', 'all languages', ['en'], True, 42):
            with self.subTest(language=language), self.assertRaises(ValueError):
                TranslationCleanup({'regex': [{'search': 'x', 'replace': 'y', 'language': language}]})

    def test_config_defaults_fixed_and_variable_spacing(self):
        cleanup = TranslationCleanup.from_config()
        for left, right in (('&lt; &lt;', '&gt; &gt;'), ('&lt;&lt;', '&gt;&gt;'), ('&lt;   &lt;', '&gt;    &gt;')):
            self.assertEqual(cleanup.apply(f'Термин {left} скорость {right}.'), 'Термин « скорость ».')
        self.assertEqual(cleanup.configuration['fixed'], [{'search': '&quot;', 'replace': '"'}])
        self.assertEqual(cleanup.apply('&quot;Термин&quot;'), '"Термин"')
        self.assertEqual(len(cleanup.configuration['regex']), 2)

    def test_fixed_then_regex_in_declared_order_and_regex_backreferences(self):
        cleanup = TranslationCleanup({'fixed': [{'search': 'name', 'replace': 'ID42'}],
                                      'regex': [{'search': r'ID(\d+)', 'replace': r'number-\1'}]})
        self.assertEqual(cleanup.apply('name'), 'number-42')

    def test_unrelated_entities_and_source_timing_are_preserved(self):
        cleanup = TranslationCleanup.from_config()
        original = {'id': 't1', 'text': '&lt; &lt; term &gt; &gt; &amp; x &lt; y', 'source_text': 'Original.',
                    'source_segment_ids': ['s1'], 'start': 1, 'end': 4, 'words': []}
        before = copy.deepcopy(original)
        cleaned = cleanup.segments([original])[0]
        self.assertEqual(original, before)
        self.assertEqual(cleaned['translation_model_text'], before['text'])
        self.assertEqual(cleaned['text'], '« term » &amp; x &lt; y')
        self.assertEqual(cleaned['source_text'], 'Original.')
        self.assertEqual((cleaned['start'], cleaned['end']), (1, 4))

    def test_pass_through_text_is_not_presented_as_a_model_response(self):
        segment = {'text': '&lt; &lt; Curated &gt; &gt;', 'translation_skipped': True}
        self.assertEqual(TranslationCleanup.from_config().segments([segment]), [segment])

    def test_invalid_rules_fail_without_optional_packages(self):
        for config in (None, [], {'fixed': 'x'}, {'unknown': []}, {'fixed': [{'search': '', 'replace': 'x'}]},
                       {'regex': [{'search': '[', 'replace': 'x'}]}, {'regex': [{'search': '(a)', 'replace': r'\9'}]}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                TranslationCleanup(config)

    def test_empty_results_are_rejected_and_empty_maps_disable_cleanup(self):
        self.assertEqual(TranslationCleanup({'fixed': [], 'regex': []}).apply('&lt; &lt;'), '&lt; &lt;')
        with self.assertRaisesRegex(ValueError, 'empty text'):
            TranslationCleanup({'fixed': [{'search': 'all', 'replace': ''}]}).apply('all')

    def test_project_config_can_override_mappings(self):
        from video_audio_translator.backend_registry import set_config_sources, reset_config_sources
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            project = Path(directory) / 'project.json'
            project.write_text(json.dumps({'translation-cleanup': {'fixed': [], 'regex': []}}), encoding='utf-8')
            token = set_config_sources(None, project, ('arguments', 'metadata', 'project', 'global'))
            try:
                self.assertEqual(TranslationCleanup.from_config().apply('&lt; &lt;'), '&lt; &lt;')
            finally:
                reset_config_sources(token)

    def test_validate_config_reports_invalid_cleanup_regex(self):
        from video_audio_translator.config_validation import run_config_validation
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            path = Path(directory) / 'config.json'
            path.write_text(json.dumps({'translation-cleanup': {'regex': [{'search': '[', 'replace': 'x'}]}}), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'translation-cleanup.regex'):
                run_config_validation(path)

    def test_review_save_worker_keeps_raw_response_and_cleanup_provenance(self):
        from video_audio_translator.visual_review_translation import ReviewTranslations
        document = {'source_language': 'de', 'target_language': 'ru', 'tracks': [
            {'id': 't1', 'text': 'Source.', '_translation_request': 'r1'}]}
        provenance = {'translation_model_text': '&lt; &lt; Model &gt; &gt;',
                      'translation_cleanup': TranslationCleanup.from_config().configuration}
        with patch('video_audio_translator.visual_retranslation.translate_again', return_value=('« Model »', provenance)):
            result, errors = ReviewTranslations().apply(document)
        self.assertEqual(errors, [])
        self.assertEqual(result['tracks'][0]['translation_model_text'], provenance['translation_model_text'])
        self.assertEqual(result['tracks'][0]['translated_text'], '« Model »')

    def test_visual_editor_save_preserves_raw_backup_and_undo_snapshot(self):
        from video_audio_translator.visual_review import ReviewSession
        session = ReviewSession.__new__(ReviewSession)
        track = {'id': 't1', 'text': 'Source.', 'translated_text': 'Old.', 'language': 'de'}
        before = copy.deepcopy(track)
        session.document = {'stage': 'translated', 'source_language': 'de'}
        session.track = lambda identifier: track
        session._begin_edit, session._commit = Mock(), Mock()
        session.propagate_parent_edits = Mock(return_value=[])
        session.undo_stack = []
        session._apply_decision = lambda identifier, action, text, field, *args, preserve_decision=False: track.update({field: text})
        session.decide_editors('t1', 'accepted', 'Source.', '« Clean »', 'de',
                               translation_provenance={'translation_model_text': '&lt; &lt; Clean &gt; &gt;'})
        self.assertEqual(track['translation_model_text'], '&lt; &lt; Clean &gt; &gt;')
        self.assertEqual(track['translated_text'], '« Clean »')
        self.assertEqual(session.undo_stack[-1][0][1], before)

    def test_visual_gui_provenance_cannot_leak_to_another_source_or_session(self):
        from video_audio_translator.visual_review import ReviewWindow
        window = ReviewWindow.__new__(ReviewWindow)
        window.session = object()
        provenance = {'translation_model_text': 'Raw.'}
        window._translation_model_result = (window.session, 't1', 'Source.', 'de', provenance)
        self.assertEqual(window.current_translation_provenance('t1', 'Source.', 'de'), {'translation_provenance': provenance})
        self.assertEqual(window.current_translation_provenance('t1', 'Changed.', 'de'), {})
        window.session = object()
        self.assertEqual(window.current_translation_provenance('t1', 'Source.', 'de'), {})


class TranslationCleanupIntegrationTests(unittest.TestCase):
    def setUp(self):
        from video_audio_translator import translation
        from video_audio_translator.cli import build_parser
        self.translation = translation
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir=Path.cwd())))
        self.input, self.output = self.root / 'source.en.json', self.root / 'target.ru.json'
        self.document = {'schema_version': '1.0', 'language': 'en', 'segments': [
            {'id': 's1', 'start': 1, 'end': 4, 'text': 'Apparent speed.'}]}
        self.input.write_text(json.dumps(self.document), encoding='utf-8')
        self.calls = []
        owner = self
        class Backend:
            name = 'fake'
            options = {}
            runtime_distributions = []
            configuration = {}
            @staticmethod
            def validate_model(path): pass
            def __init__(self, *args, **kwargs):
                self.target_prefix = ''
                self.settings = {'max_input_tokens': 448}
            def token_count(self, text): return len(text.split())
            def translate_batch(self, texts):
                owner.calls.append(list(texts))
                return [f'&lt; &lt; {text} &gt; &gt;' for text in texts]
        self.model_path = self.root / 'model'
        self.model_path.mkdir()
        model = {'backend': 'fake', 'directory': str(self.model_path)}
        self.stack.enter_context(patch('video_audio_translator.models.model_config', return_value=model))
        self.stack.enter_context(patch.object(translation, 'backend_class', return_value=Backend))
        self.stack.enter_context(patch('video_audio_translator.models.ensure_model'))
        self.stack.enter_context(patch('video_audio_translator.dependencies.ensure_dependencies'))
        self.stack.enter_context(patch('video_audio_translator.multilingual_translation.model_config', return_value=model))
        self.stack.enter_context(patch('video_audio_translator.multilingual_translation.backend_class', return_value=Backend))
        self.stack.enter_context(patch('video_audio_translator.multilingual_translation.ensure_model'))
        self.stack.enter_context(patch('video_audio_translator.multilingual_translation.ensure_dependencies'))
        self.args = build_parser(use_config_defaults=False).parse_args([
            'translate', '--input', str(self.input), '--output', str(self.output), '--target-language', 'ru', '--overwrite'])

    def run_translation(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(self.translation.run_translation(self.args), 0)
        return json.loads(self.output.read_text(encoding='utf-8'))

    def test_normal_translation_saves_model_backup_cleaned_json_and_srt(self):
        source = self.input.read_bytes()
        result = self.run_translation()
        segment = result['segments'][0]
        self.assertEqual(segment['text'], '« Apparent speed. »')
        self.assertEqual(segment['translation_model_text'], '&lt; &lt; Apparent speed. &gt; &gt;')
        self.assertEqual(segment['source_text'], 'Apparent speed.')
        self.assertIn('« Apparent speed. »', self.output.with_suffix('.srt').read_text(encoding='utf-8'))
        self.assertEqual(self.input.read_bytes(), source)
        self.assertEqual(result['processing']['translation_cleanup'], TranslationCleanup.from_config().configuration)

    def test_resumed_raw_checkpoint_uses_current_cleanup_without_regenerating_model_output(self):
        with patch.object(self.translation, 'write_outputs', side_effect=OSError('save failed')):
            with self.assertRaisesRegex(OSError, 'save failed'), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.translation.run_translation(self.args)
        self.assertEqual(len(self.calls), 1)
        checkpoint = self.output.with_suffix('.partial.jsonl')
        self.assertIn('&lt; &lt;', checkpoint.read_text(encoding='utf-8'))
        config = self.root / 'config.json'
        config.write_text(json.dumps({'translation-cleanup': {'fixed': [
            {'search': '&lt; &lt;', 'replace': '['}, {'search': '&gt; &gt;', 'replace': ']'}], 'regex': []}}), encoding='utf-8')
        self.args.config_path = config
        result = self.run_translation()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(result['segments'][0]['text'], '[ Apparent speed. ]')
        self.assertEqual(result['segments'][0]['translation_model_text'], '&lt; &lt; Apparent speed. &gt; &gt;')

    def test_multilingual_translation_cleans_only_model_output_and_retains_target_pass_through(self):
        self.document['segments'][0]['language'] = 'en'
        self.document['segments'].append({'id': 's2', 'start': 6, 'end': 8, 'language': 'ru', 'text': 'Готовый текст.'})
        self.input.write_text(json.dumps(self.document), encoding='utf-8')
        result = self.run_translation()
        self.assertEqual(result['segments'][0]['text'], '« Apparent speed. »')
        self.assertIn('translation_model_text', result['segments'][0])
        self.assertEqual(result['segments'][1]['text'], 'Готовый текст.')
        self.assertNotIn('translation_model_text', result['segments'][1])
