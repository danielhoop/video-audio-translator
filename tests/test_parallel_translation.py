import tempfile
import io
from contextlib import redirect_stderr
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from video_audio_translator.parallel_translation import recover_visual_journals, translate_blocks, validate_threads
from video_audio_translator.translation_cleanup import TranslationCleanup

class FakeEngine:
    terminology = (('a', 'b'),)
    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()
        self.fail = {'4'}
    def set_translation_contexts(self, contexts):
        self.contexts = contexts
    def translate_batch(self, texts):
        with self.lock:
            self.calls.append((list(texts), self.contexts[0].get('before')))
        if self.fail.intersection(texts):
            raise ValueError('simulated failure')
        return ['translated '+text for text in texts]

class ParallelTests(unittest.TestCase):
    def test_recover_visual_worker_results_from_an_earlier_plan(self):
        units = [{'source_text': str(i)} for i in range(9)]
        engine = FakeEngine()
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            path = Path(folder) / 'visual.translation-cache.jsonl'
            with self.assertRaisesRegex(ValueError, 'simulated failure'):
                translate_blocks(engine, units, threads=4, batch_size=2, checkpoint_path=path,
                                 signature={'model': 'test'}, resume=True, visual=True)
            recovered = recover_visual_journals(path, {'model': 'test'})
            self.assertTrue(recovered)
            self.assertTrue(all(value == 'translated ' + text for text, value in recovered.items()))
            self.assertEqual(recover_visual_journals(path, {'model': 'other'}), {})

    def test_block_order_boundary_and_failure_resume(self):
        units = [{'source_text':str(i)} for i in range(9)]
        engine = FakeEngine()
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
            kwargs = dict(threads=4,batch_size=2,checkpoint_path=Path(tmp)/'out.partial.jsonl',
                          signature={'batch_size':2},resume=True)
            with self.assertRaisesRegex(ValueError,'simulated failure'):
                translate_blocks(engine,units,**kwargs)
            first = list(engine.calls)
            self.assertTrue(any('8' in texts for texts,_ in first))
            engine.fail.clear()
            engine.calls.clear()
            progress = io.StringIO()
            with redirect_stderr(progress):
                result, paths = translate_blocks(engine,units,**kwargs)
            lines = progress.getvalue().splitlines()
            self.assertIn('77%', lines[0])
            self.assertIn('ETA ----s', lines[0])
            self.assertIn('100%', lines[-1])
            self.assertIn('ETA    0s', lines[-1])
            self.assertTrue(all(' | elapsed ' in line and ' | ETA ' in line for line in lines))
            self.assertEqual([result[i] for i in range(9)], ['translated '+str(i) for i in range(9)])
            self.assertEqual(sorted(text for texts, _ in engine.calls for text in texts), ['3', '4'])
            self.assertTrue(paths)
            self.assertTrue(all(path.is_file() for path in paths))

    def test_speech_worker_count_changes_reuse_matching_units(self):
        units = [{'source_text': str(i)} for i in range(9)]
        engine = FakeEngine()
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            path = Path(folder) / 'speech.partial.jsonl'
            with self.assertRaisesRegex(ValueError, 'simulated failure'):
                translate_blocks(engine, units, threads=4, batch_size=2, checkpoint_path=path,
                                 signature={'units_sha256': 'unchanged'}, resume=True)
            completed = {text for texts, _ in engine.calls for text in texts if text != '4' and text != '3'}
            engine.calls.clear()
            engine.fail.clear()
            values, _ = translate_blocks(engine, units, threads=1, batch_size=2, checkpoint_path=path,
                                         signature={'units_sha256': 'unchanged'}, resume=True)
            self.assertEqual([values[i] for i in range(9)], ['translated ' + str(i) for i in range(9)])
            self.assertFalse(completed.intersection(text for texts, _ in engine.calls for text in texts))

    def test_thread_validation(self):
        for count in [0,-1]:
            with self.assertRaises(ValueError): validate_threads(SimpleNamespace(translation_threads=count),'codex')
        self.assertEqual(validate_threads(SimpleNamespace(translation_threads=4), 'marian'), 1)

    def test_shared_config_default_and_explicit_override(self):
        import json
        from video_audio_translator.cli import build_parser

        flag = '--text-correction-translation-threads'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'config.json'
            path.write_text(json.dumps({'defaults': {'translate': {flag[2:]: '50%'}}}), encoding='utf-8')
            parser = build_parser(path)
            for command in ('translate', 'translate-video-text', 'correct-visual-text', 'run',
                            'review-video-text', 'sync-srt-to-json'):
                invocation = [command, '--input', 'input.json']
                if command == 'run':
                    invocation += ['--target-language', 'en']
                self.assertEqual(parser.parse_args(invocation).translation_threads, '50%')
                self.assertEqual(parser.parse_args([*invocation, flag, '2']).translation_threads, 2)
            with patch('os.process_cpu_count', return_value=10, create=True):
                args = parser.parse_args(['translate', '--input', 'input.json', flag, '75%'])
                self.assertEqual(validate_threads(args, 'codex'), 8)
                self.assertEqual(validate_threads(args, 'marian'), 1)

    def test_conditional_model_text(self):
        cleanup = TranslationCleanup({'fixed':[{'search':'bad','replace':'good'}]})
        values = cleanup.segments([{'text':'same'},{'text':'bad'}])
        self.assertNotIn('translation_model_text',values[0])
        self.assertEqual(values[1]['translation_model_text'],'bad')
        self.assertEqual(values[1]['text'],'good')

    def test_cli_export_plain_and_language_tagged(self):
        import json
        from unittest.mock import patch
        from video_audio_translator.cli import build_parser
        from video_audio_translator.translation import run_translation
        from video_audio_translator.backends.codex import CodexBackend
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
            folder = Path(tmp)
            for tagged in (False, True):
                source = folder / 'source.json'
                output = folder / ('tagged.en.json' if tagged else 'plain.en.json')
                segments = [{'id': str(i), 'text': f'Satz {i}.', 'start': i*3, 'end': i*3+2,
                             **({'language':'de'} if tagged else {})} for i in range(9)]
                source.write_text(json.dumps({'schema_version':'1.0','language':'de','segments':segments}), encoding='utf-8')
                args = build_parser().parse_args(['translate','--input',str(source),'--output',str(output),
                         '--backend','codex','--backend-option','context=none','--target-language','en',
                         '--text-correction-translation-threads','4','--batch-size','2'])
                with patch('video_audio_translator.backends.codex.executable_command', return_value=['codex']), \
                     patch.object(CodexBackend, '_translate', lambda self,texts: ['English '+text for text in texts]):
                    self.assertEqual(run_translation(args),0)
                result = json.loads(output.read_text(encoding='utf-8'))
                self.assertEqual([segment['text'] for segment in result['segments']], ['English Satz '+str(i)+'.' for i in range(9)])
                self.assertTrue(all('translation_model_text' not in segment for segment in result['segments']))
                self.assertFalse(list(folder.glob('*.threads-*.jsonl')))

    def test_success_cleanup_includes_previous_worker_plans_only(self):
        from video_audio_translator.parallel_translation import remove_translation_journals
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
            folder = Path(tmp)
            checkpoint = folder / 'movie.ru.partial.de.jsonl'
            old_worker = folder / (checkpoint.name + '.threads-' + 'a'*20 + '-0.jsonl')
            another_plan = folder / (checkpoint.name + '.threads-' + 'b'*20 + '-10.jsonl')
            unrelated = folder / ('other.partial.jsonl.threads-' + 'a'*20 + '-0.jsonl')
            final = folder / 'movie.ru.json'
            for path in (checkpoint,old_worker,another_plan,unrelated,final):
                path.write_text('preserve unless owned',encoding='utf-8')
            remove_translation_journals([checkpoint])
            self.assertFalse(any(path.exists() for path in (checkpoint,old_worker,another_plan)))
            self.assertTrue(unrelated.exists())
            self.assertTrue(final.exists())

if __name__ == '__main__': unittest.main()
