import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from video_audio_translator.backends.codex import parse_numbered_response
from video_audio_translator.backend_registry import backend_class
from video_audio_translator.models import model_config, ensure_model

class CodexTranslationTests(unittest.TestCase):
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
