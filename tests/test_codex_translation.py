import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from video_audio_translator.backends.codex import parse_numbered_response
from video_audio_translator.backend_registry import backend_class
from video_audio_translator.models import model_config, ensure_model

class CodexTranslationTests(unittest.TestCase):
    def test_multiline_correction_and_translation_requests(self):
        model = model_config('translate', source_language='de', target_language='en', backend='codex')
        with patch('video_audio_translator.backends.codex.executable_command', return_value=['codex']):
            translator = backend_class('translate', 'codex', model=model)(Path('.'), {'context': 'none', 'text_kind': 'visual'})
            corrector = backend_class('ocr-correction', 'codex')(Path('.'), {'context': 'none'})
        source = 'Die Geschichte\nEine Erzählung von Markus\nAugust 1989'
        answers = iter([
            '1: %$%original%$%',
            '1: The history. A story by Markus. August 1989',
            '1: This is one continuous sentence.',
            '1: A label with <br>. Author',
        ])
        prompts = []

        def run(command, **kwargs):
            prompts.append(kwargs['input'])
            Path(command[command.index('--output-last-message') + 1]).write_text(next(answers), encoding='utf-8')
            return SimpleNamespace(returncode=0, stderr='', stdout='')

        with patch('video_audio_translator.backends.codex.subprocess.run', side_effect=run):
            self.assertEqual(corrector.correct_batch([source], 'de'),
                             ['Die Geschichte. Eine Erz\u00e4hlung von Markus. August 1989'])
            self.assertEqual(translator.translate_batch([source]), ['The history. A story by Markus. August 1989'])
            self.assertEqual(translator.translate_batch(['Dies ist ein\nfortlaufender Satz.']),
                             ['This is one continuous sentence.'])
            self.assertEqual(translator.translate_batch(['Ein Titel mit <br>\nAutor']),
                             ['A label with <br>. Author'])
        self.assertEqual(len(prompts), 4)
        self.assertIn('Die Geschichte. Eine Erz\u00e4hlung', prompts[0].split('\nInput:\n')[1])
        self.assertIn('Dies ist ein. fortlaufender Satz.', prompts[2].split('\nInput:\n')[1])
        self.assertIn('Ein Titel mit <br>. Autor', prompts[3].split('\nInput:\n')[1])

    def test_policy_rejection_stops_without_format_retries_for_translation_and_correction(self):
        from video_audio_translator.backends.codex import CodexPromptRejected

        model = model_config('translate', source_language='de', target_language='en', backend='codex')
        adapters = (backend_class('translate', 'codex', model=model),
                    backend_class('ocr-correction', 'codex'))
        message = ('ERROR: Invalid prompt: your prompt was flagged as potentially violating '
                   'our usage policy. Please try again with a different prompt.')
        for adapter in adapters:
            with self.subTest(operation=adapter.operation), \
                    patch('video_audio_translator.backends.codex.executable_command', return_value=['codex']):
                engine = adapter(Path('.'), {'context': 'none'})
                for returncode, channel in ((1, 'stderr'), (0, 'stdout'), (0, 'answer')):
                    def run(command, **kwargs):
                        if channel == 'answer':
                            Path(command[command.index('--output-last-message') + 1]).write_text(message, encoding='utf-8')
                        return SimpleNamespace(returncode=returncode,
                                               stderr=message if channel == 'stderr' else '',
                                               stdout=message if channel == 'stdout' else '')
                    with patch('video_audio_translator.backends.codex.subprocess.run', side_effect=run) as process:
                        with self.assertRaises(CodexPromptRejected) as caught:
                            if adapter.operation == 'translation':
                                engine.translate_batch(['Beispiel'])
                            else:
                                engine.correct_batch(['Beispiel'], 'de')
                    self.assertIn('1: Beispiel', str(caught.exception))
                    process.assert_called_once()

    def test_partial_prefix_continues_as_new_block_and_saves(self):
        model = model_config('translate', source_language='de', target_language='en', backend='codex')
        adapter = backend_class('translate', 'codex', model=model)
        with patch('video_audio_translator.backends.codex.executable_command', return_value=['codex']):
            engine = adapter(Path('missing'), {'context': 'none'})
        prompts, saved = [], []
        answers = iter(['1: First\n2: Second', '2: wrong', '1: Third'])
        engine.prefix_callback = lambda values: saved.extend(values)
        def run(command, **kwargs):
            prompts.append(kwargs['input'])
            Path(command[command.index('--output-last-message') + 1]).write_text(next(answers), encoding='utf-8')
            return SimpleNamespace(returncode=0)
        with patch('video_audio_translator.backends.codex.subprocess.run', side_effect=run):
            self.assertEqual(engine.translate_batch(['eins', 'zwei', 'drei']), ['First', 'Second', 'Third'])
        self.assertEqual(saved, ['First', 'Second'])
        self.assertIn('1: drei', prompts[1])
        self.assertNotIn('previous response', prompts[1])
        self.assertIn('first required ID is 1', prompts[2])

    def test_prefix_rejects_ambiguous_and_duplicate_lines(self):
        from video_audio_translator.backends.codex import valid_response_prefix
        self.assertEqual(valid_response_prefix('1: ok\n2: yes\nunfinished', 3), ['ok'])
        self.assertEqual(valid_response_prefix('1: ok\n1: duplicate', 2), [])

    def test_context_is_not_saved_and_prefix_survives_later_failure(self):
        from video_audio_translator.checkpoints import TranslationCheckpoint
        model = model_config('translate', source_language='de', target_language='en', backend='codex')
        adapter = backend_class('translate', 'codex', model=model)
        with tempfile.TemporaryDirectory() as directory, \
                patch('video_audio_translator.backends.codex.executable_command', return_value=['codex']):
            engine = adapter(Path('missing'), {'context': 'none'})
            engine.set_translation_contexts([{'before': 'context'}])
            units = [{'source_text': text} for text in ('eins', 'zwei')]
            path = Path(directory) / 'checkpoint.jsonl'
            checkpoint = TranslationCheckpoint(path, {'batch_size': 2}, units, resume=False)
            def save(values):
                offset = len(checkpoint.segments)
                checkpoint.add_batch([{'id': f'translation-{offset+i+1:06d}', **units[offset+i],
                                       'text': value, 'words': []} for i, value in enumerate(values)])
                checkpoint.flush(force=True)
            engine.prefix_callback = save
            answers = iter(['1: Context\n2: First', '', '', ''])
            prompts = []
            def run(command, **kwargs):
                prompts.append(kwargs['input'])
                Path(command[command.index('--output-last-message')+1]).write_text(next(answers), encoding='utf-8')
                return SimpleNamespace(returncode=0)
            with patch('video_audio_translator.backends.codex.subprocess.run', side_effect=run):
                with self.assertRaisesRegex(ValueError, 'all 3 attempts'):
                    engine.translate_batch(['eins', 'zwei'])
            restored = TranslationCheckpoint(path, {'batch_size': 2}, units, resume=True)
            self.assertEqual([item['text'] for item in restored.segments], ['First'])
            self.assertIn('1: context\n2: eins\n3: zwei', prompts[0])
            self.assertIn('\nInput:\n1: zwei', prompts[1])
            self.assertNotIn('context', prompts[1].split('\nInput:\n', 1)[1])
            self.assertNotIn('previous response', prompts[1])

    def test_invalid_response_retries_and_does_not_suggest_cpu(self):
        from video_audio_translator.gpu_errors import gpu_call, cpu_fallback_option
        model = model_config('translate', source_language='de', target_language='en', backend='codex')
        adapter = backend_class('translate', 'codex', model=model)
        with patch('video_audio_translator.backends.codex.executable_command', return_value=['codex']):
            engine = adapter(Path('missing'), {'context': 'none'})
        responses = iter(['not numbered', '1: Weather'])
        def run(command, **kwargs):
            if 'previous response' in kwargs['input']:
                self.assertIn('Validation error: Codex must return only nonempty numbered translation lines', kwargs['input'])
                self.assertIn('Include every ID exactly once.', kwargs['input'])
            Path(command[command.index('--output-last-message') + 1]).write_text(next(responses), encoding='utf-8')
            return SimpleNamespace(returncode=0)
        with patch('video_audio_translator.backends.codex.subprocess.run', side_effect=run):
            self.assertEqual(engine.translate_batch(['Wetter']), ['Weather'])
        args = SimpleNamespace(command='translate', device='cuda')
        with patch('video_audio_translator.backends.codex.subprocess.run', side_effect=lambda *a, **k: SimpleNamespace(returncode=0)):
            with self.assertRaises(ValueError) as caught:
                gpu_call(args, engine.translate_batch, ['Wetter'])
        self.assertIsNone(cpu_fallback_option(args, caught.exception))

    def test_pipeline_preflight_validates_adapter_and_threads_before_model_setup(self):
        from video_audio_translator.pipeline_preflight import check_translation_plan
        args = SimpleNamespace(backend='codex', config_path=None, backend_option=[],
                               model_path=None, translation_threads=1)
        with patch('video_audio_translator.backends.codex.executable_command', side_effect=AssertionError('started')):
            with self.assertRaisesRegex(ValueError, 'translation-backend-option.*context'):
                check_translation_plan(args, 'auto', 'ru')
            args.backend_option = ['context=none']
            check_translation_plan(args, 'auto', 'ru')
        args.backend = 'marian'
        args.backend_option = ['num_beams=0']
        with self.assertRaises(ValueError):
            check_translation_plan(args, 'auto', 'ru')
        args.backend_option = []
        args.translation_threads = 2
        with self.assertRaisesRegex(ValueError, 'requires the codex'):
            check_translation_plan(args, 'auto', 'ru')

    def test_protocol(self):
        self.assertEqual(parse_numbered_response('2: Nice weather.\n1: The first sentence!',2), ['The first sentence!','Nice weather.'])
        for raw in ['1: ok','1: ok\n1: duplicate','1: ok\n3: extra','Here you go\n1: ok\n2: yes','1: \n2: yes']:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_numbered_response(raw,2)

    def test_context_is_required_unless_explicitly_disabled(self):
        model = model_config('translate', source_language='de', target_language='en', backend='codex')
        adapter = backend_class('translate', 'codex', model=model)
        with patch('video_audio_translator.backends.codex.executable_command', return_value=['codex']):
            with self.assertRaisesRegex(ValueError, 'requires documentary context'):
                adapter(Path('missing'), {})
            for value in ('none', ''):
                engine = adapter(Path('missing'), {'context': value})
                self.assertEqual(engine.settings['context'], '')
            engine = adapter(Path('missing'), {'context': 'A wildlife documentary.'})
            self.assertEqual(engine.settings['context'], 'A wildlife documentary.')

    def test_external_setup_and_exchange(self):
        model=model_config('translate',source_language='de',target_language='en',backend='codex')
        ensure_model(SimpleNamespace(command='translate',resolved_model=model))
        adapter=backend_class('translate','codex',model=model)
        with patch('video_audio_translator.backends.codex.executable_command',return_value=['codex']):
            engine=adapter(Path('missing'), {'context':'A nature documentary','text_kind':'visual'})
        def run(command,**kwargs):
            self.assertIn('1: Wetter',kwargs['input'])
            self.assertIn('A nature documentary',kwargs['input'])
            self.assertIn('single words',kwargs['input'])
            self.assertNotIn('--output-schema',command)
            Path(command[command.index('--output-last-message')+1]).write_text('1: Weather',encoding='utf-8')
            return SimpleNamespace(returncode=0)
        with patch('video_audio_translator.backends.codex.subprocess.run',side_effect=run):
            self.assertEqual(engine.translate_batch(['Wetter']),['Weather'])

    def test_overlap_and_filtered_terminology(self):
        model = model_config('translate', source_language='de', target_language='en', backend='codex')
        adapter = backend_class('translate', 'codex', model=model)
        with patch('video_audio_translator.backends.codex.executable_command', return_value=['codex']):
            engine = adapter(Path('missing'), {'context': 'none'})
        config = {'translation_extension': [{'de': 'Birkeland-Ströme', 'en': 'Birkeland currents'},
                                            {'de': 'Wetter', 'en': 'weather'}],
                  'translation_suggestions': []}
        engine.set_document({}, config=config)
        config['translation_extension'].clear()  # engine owns an immutable snapshot
        prompts = []
        answers = ['1: First.\n2: Birkeland currents.', '1: Ignored repeat.\n2: The weather.']
        def run(command, **kwargs):
            prompts.append(kwargs['input'])
            Path(command[command.index('--output-last-message')+1]).write_text(answers.pop(0), encoding='utf-8')
            return SimpleNamespace(returncode=0)
        with patch('video_audio_translator.backends.codex.subprocess.run', side_effect=run):
            self.assertEqual(engine.translate_batch(['Der erste Satz.', 'Birkeland-Ströme.']), ['First.', 'Birkeland currents.'])
            self.assertEqual(engine.translate_batch(['Das Wetter.']), ['The weather.'])
        self.assertIn('Birkeland-Ströme >>> Birkeland currents', prompts[0])
        self.assertNotIn('Wetter >>> weather', prompts[0])
        self.assertIn('1: Birkeland-Ströme.\n2: Das Wetter.', prompts[1])
        self.assertIn('Wetter >>> weather', prompts[1])
        self.assertNotIn('Before:', prompts[1])
        self.assertNotIn('Batch metadata:', prompts[1])
        self.assertEqual(len(engine.terminology), 2)

    def test_cyrillic_instruction_in_speech_and_visual_prompts(self):
        from video_audio_translator.backends.codex import CYRILLIC_TRANSLITERATION_INSTRUCTION, cyrillic_target
        for language in ('ru', 'uk', 'bg', 'sr-cyrl'):
            self.assertTrue(cyrillic_target(language))
        for language in ('en', 'de', 'sr-latn'):
            self.assertFalse(cyrillic_target(language))
        for target in ('ru', 'uk', 'en'):
            for kind in ('speech', 'visual'):
                model = model_config('translate', source_language='de', target_language=target, backend='codex')
                adapter = backend_class('translate', 'codex', model=model)
                with patch('video_audio_translator.backends.codex.executable_command', return_value=['codex']):
                    engine = adapter(Path('missing'), {'text_kind': kind, 'context': 'none'})
                def run(command, **kwargs):
                    self.assertEqual(CYRILLIC_TRANSLITERATION_INSTRUCTION in kwargs['input'], target != 'en')
                    self.assertEqual('speech synthesis engines' in kwargs['input'], kind == 'speech')
                    self.assertEqual('kilometers' in kwargs['input'] and 'instead of' in kwargs['input'], kind == 'speech')
                    Path(command[command.index('--output-last-message')+1]).write_text('1: Result', encoding='utf-8')
                    return SimpleNamespace(returncode=0)
                with patch('video_audio_translator.backends.codex.subprocess.run', side_effect=run):
                    engine.translate_batch(['Birkeland'])

if __name__ == '__main__':
    unittest.main()
