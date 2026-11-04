import contextvars
import io
import json
import tempfile
import threading
import unittest
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from video_audio_translator.speech_review_preview import (
    PreviewWorker, SpeechPreviewSession, audio_chunks, original_audio_range, play_chunks,
)


class OriginalAudioTests(unittest.TestCase):
    def test_linked_source_sentence_uses_its_range_offset_and_audio_track(self):
        document = {'source': {'path': 'media/movie.mp4', 'audio_stream': 1},
            'segments': [{'id': 't1', 'start': 1, 'end': 3, 'source_segment_ids': ['s1', 's2']}],
            'original_transcription': {'source': {'path': 'media/movie.mp4', 'audio_stream': 2,
                                                'time_range': {'start': 100}},
                                       'segments': [{'id': 's1', 'start': 2, 'end': 4},
                                                    {'id': 's2', 'start': 4, 'end': 6}]}}
        path, track, start, end = original_audio_range(document, {'segment_id': 't1', 'start': 1, 'end': 3}, 0.5)
        self.assertEqual(path, Path('media/movie.mp4').resolve())
        self.assertEqual((track, start, end), (2, 101.5, 106.5))

    def test_excerpt_is_decoded_directly_from_media_without_an_output_file(self):
        import av
        import numpy as np

        data = io.BytesIO()
        with av.open(data, mode='w', format='wav') as output:
            stream = output.add_stream('pcm_s16le', rate=24000)
            stream.layout = 'mono'
            values = (np.sin(np.arange(24000) * 0.1) * 12000).astype(np.int16).reshape(1, -1)
            frame = av.AudioFrame.from_ndarray(values, format='s16', layout='mono')
            frame.sample_rate, frame.pts, frame.time_base = 24000, 0, Fraction(1, 24000)
            for packet in stream.encode(frame):
                output.mux(packet)
            for packet in stream.encode(None):
                output.mux(packet)
        payload, open_media = data.getvalue(), av.open
        with patch('av.open', side_effect=lambda path: open_media(io.BytesIO(payload), mode='r')) as opened:
            chunks = list(audio_chunks('original.wav', 0, 0.2, 0.4, 24000, threading.Event()))
        opened.assert_called_once_with('original.wav')
        result = np.concatenate(chunks)
        self.assertEqual(len(result), 4800)
        self.assertGreater(float(np.max(np.abs(result))), 0.3)

    def test_stop_aborts_output_and_closes_the_decoder_iterator(self):
        import numpy as np

        stopped, closed = threading.Event(), []
        def chunks():
            try:
                yield np.zeros(6000, dtype=np.float32)
            finally:
                closed.append(True)
        output = Mock()
        output.write.side_effect = lambda data: stopped.set()
        factory = Mock()
        factory.return_value.__enter__ = Mock(return_value=output)
        factory.return_value.__exit__ = Mock(return_value=False)
        with patch.dict('sys.modules', {'sounddevice': SimpleNamespace(OutputStream=factory)}):
            play_chunks(chunks(), 24000, stopped)
        output.write.assert_called_once()
        output.abort.assert_called_once()
        self.assertEqual(closed, [True])


class SpeechPreviewSessionTests(unittest.TestCase):
    def test_model_is_reused_and_unsaved_edits_are_prepared_without_writing_outputs(self):
        import numpy as np
        from video_audio_translator.language_config import empty_language_config
        from video_audio_translator.number_harmonization import harmonize_numbers

        calls, loaded = [], []
        class Backend:
            sample_rate = 24000
            harmonizes_numbers = True
            @classmethod
            def prepare_texts(cls, path, texts, options):
                return [harmonize_numbers(text, 'ru', cls.number_settings) for text in texts]
            def __init__(self, path, voice, language, speed, options, device):
                loaded.append(device)
            def synthesize(self, text, *, voice, speed):
                calls.append((text, voice, speed))
                return np.zeros(24, dtype=np.float32)

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory, ExitStack() as stack:
            root = Path(directory)
            path = root / 'language-config.json'
            path.write_text(json.dumps(empty_language_config()), encoding='utf-8')
            before = path.read_bytes()
            model = {'name': 'fake', 'backend': 'fake', 'directory': str(root), 'files': []}
            defaults = SimpleNamespace(command='synthesize', config_path=None, synth_model='fake', model_path=None,
                device='cpu', speed=1.0, voice=None, speaker_voice=[], backend_option=[], auto_install=False)
            session = SpeechPreviewSession(defaults)
            stack.enter_context(patch('video_audio_translator.synthesis.resolve_synthesis', return_value=(model, Backend, 'v1', {})))
            stack.enter_context(patch('video_audio_translator.synthesis.voice_configuration', side_effect=lambda args, *rest: ([args.voice or 'v1'], {})))
            stack.enter_context(patch('video_audio_translator.synthesis.synthesis_options', return_value={}))
            stack.enter_context(patch('video_audio_translator.dependencies.ensure_dependencies'))
            stack.enter_context(patch('video_audio_translator.dependencies.operation_packages', return_value={}))
            stack.enter_context(patch('video_audio_translator.speech_review_preview.ensure_packages'))
            stack.enter_context(patch('video_audio_translator.models.ensure_model'))
            stack.enter_context(patch('video_audio_translator.models.model_filenames', return_value=[]))
            stack.enter_context(patch('video_audio_translator.gpu_errors.gpu_call', side_effect=lambda args, fn, *a, **kw: fn(*a, **kw)))
            candidates = [dict(word='Hubble', first_start=0, pronunciation='Хаббл', transliteration_status='manual'),
                          dict(word='100.345', kind='number', first_start=0, pronunciation='100,345',
                               latin_pronunciation='100.345', transliteration_status='manual')]
            selection = {'synth_model': 'fake', 'voice': 'v1', 'device': 'cpu', 'speed': 1.0, 'speaker_id': 0}
            first = session.synthesize('Hubble 100.345', candidates, path, 'ru', selection, Mock(), Mock(), threading.Event())
            candidates[0]['pronunciation'] = 'Хабл'
            selection.update(voice='v2', speed=1.2)
            second = session.synthesize('Hubble 100.345', candidates, path, 'ru', selection, Mock(), Mock(), threading.Event())
            self.assertEqual(loaded, ['cpu'])
            self.assertEqual(calls, [('Хаббл 100,345', 'v1', 1.0), ('Хабл 100,345', 'v2', 1.2)])
            self.assertEqual((first[1], second[1]), (24000, 24000))
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(root.iterdir()), [path])
            selection['device'] = 'cuda'
            session.synthesize('Hubble 100.345', candidates, path, 'ru', selection, Mock(), Mock(), threading.Event())
            self.assertEqual(loaded, ['cpu', 'cuda'])
            session.close()
            self.assertIsNone(session.engine)

    def test_worker_preserves_configuration_context_and_closes_cleanly(self):
        value = contextvars.ContextVar('review_test', default='missing')
        token = value.set('project-config')
        worker, seen = PreviewWorker(SimpleNamespace(), False), []
        try:
            worker.submit(lambda session, stopped, consent, progress: seen.append(value.get()))
            worker.future.result(timeout=2)
            self.assertEqual(seen, ['project-config'])
        finally:
            worker.close()
            worker.executor.shutdown(wait=True)
            value.reset(token)


class ReviewWindowLayoutTests(unittest.TestCase):
    def test_preview_fallback_uses_a_snapshot_without_changing_review_rows(self):
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow

        window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
        window.commit_editor = Mock()
        window.selected_context = Mock(return_value={'segment_id': 't1', 'target_sentence': 'Hubble.'})
        window.document = {'segments': [{'id': 't1', 'speaker_id': 0}]}
        for name, value in (('model_value', 'fake'), ('voice_value', ''), ('device_value', 'cpu'), ('speed_value', '1.0')):
            setattr(window, name, SimpleNamespace(get=lambda value=value: value))
        window.preview_defaults = SimpleNamespace(model_path=None)
        window.initial_preview_model, window.target_language = 'fake', 'ru'
        window.movie_config_path = Path('not-written.json')
        window.mapping, window.pair = {'Hubble': 'Хаббл'}, 'de-ru'
        window.candidates = [{'word': 'Hubble', 'first_start': 0, 'pronunciation': None, 'transliteration_status': 'pending'}]
        window.preview_worker, window.preview_activity, window.status = Mock(), Mock(), Mock()
        window.ensure_playback = Mock()
        window.synthesize_sentence()
        job = window.preview_worker.submit.call_args.args[0]
        session = Mock()
        session.synthesize.return_value = None
        job(session, threading.Event(), Mock(), Mock())
        snapshot = session.synthesize.call_args.args[1]
        self.assertEqual(snapshot[0]['pronunciation'], 'Хаббл')
        self.assertEqual(snapshot[0]['transliteration_status'], 'fallback')
        self.assertIsNone(window.candidates[0]['pronunciation'])

    def test_number_only_review_builds_both_tabs_and_shared_controls_without_loading_tts(self):
        from video_audio_translator.pronunciation import update_pronunciation_candidates
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow

        class Variable:
            def __init__(self, value=''):
                self.value, self.callbacks = value, []
            def get(self):
                return self.value
            def set(self, value):
                self.value = value
                for callback in self.callbacks:
                    callback()
            def trace_add(self, event, callback):
                self.callbacks.append(callback)

        class Widget:
            def __init__(self, *args, **kwargs):
                self.options, self.children, self.selected, self.pages = kwargs, {}, (), []
                self.visible = False
            def pack(self, **kwargs):
                self.visible = True
            def pack_forget(self):
                self.visible = False
            grid_remove = pack_forget
            grid = pack
            def columnconfigure(self, *args, **kwargs):
                pass
            def configure(self, **kwargs):
                self.options.update(kwargs)
            def bind(self, *args):
                pass
            def add(self, page, **kwargs):
                self.pages.append(page)
            def select(self, index=None):
                if index is not None:
                    self.selected = index
                return str(self.pages[self.selected if isinstance(self.selected, int) else 0])
            def get_children(self):
                return tuple(self.children)
            def move(self, iid, parent, position):
                items = list(self.children.items())
                value = self.children[iid]
                items = [(key, item) for key, item in items if key != iid]
                items.insert(position, (iid, value))
                self.children = dict(items)
            def insert(self, parent, position, *, iid=None, values=None):
                if iid is not None:
                    self.children[iid] = values
            def delete(self, *args):
                if len(args) == 1:
                    self.children.pop(args[0], None)
            def selection(self):
                return self.selected if isinstance(self.selected, tuple) else ()
            def selection_set(self, iid):
                self.selected = (iid,)
            def heading(self, *args, **kwargs):
                pass
            column = heading
            tag_configure = heading
            tag_add = heading
            item = heading
            def focus(self, iid):
                pass
            see = focus
            def yview(self, *args):
                pass
            set = yview
            def start(self, *args):
                pass
            stop = start

        ttk = SimpleNamespace(**{name: Widget for name in ('Frame', 'Label', 'Notebook', 'Checkbutton', 'Treeview',
            'Scrollbar', 'LabelFrame', 'Entry', 'Button', 'Combobox', 'Spinbox', 'Progressbar')})
        tk = SimpleNamespace(StringVar=Variable, BooleanVar=Variable, Text=Widget, ttk=ttk, messagebox=Mock())
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root_path = Path(directory)
            transcript, config = root_path / 'film.ru.json', root_path / 'language-config.json'
            transcript.write_text(json.dumps({'schema_version': '1.0', 'language': 'ru', 'source_language': 'de',
                'source': {'path': str(root_path / 'film.mp4')}, 'segments': [
                    {'id': 't1', 'start': 0, 'end': 1, 'source_text': '100 und 0,125.', 'text': '100 и 0.125.'}]}), encoding='utf-8')
            candidates = update_pronunciation_candidates(transcript, config)
            args = SimpleNamespace(input=transcript, config_path=None, auto_install=False)
            root = Mock()
            root.winfo_screenheight.return_value = 1080
            with patch.dict('sys.modules', {'tkinter': tk}), patch(
                    'video_audio_translator.speech_review_preview.PreviewWorker') as worker:
                window = PronunciationReviewWindow(root, args, candidates, config, 'de', 'ru', {'a': 'а'}, 'de-ru')
                self.assertEqual(set(window.trees), {'word', 'number'})
                self.assertEqual(window.trees['word'].get_children(), ())
                self.assertEqual(len(window.trees['number'].get_children()), 2)
                # Translation terminology is now the initial tab; explicitly
                # enter the numbers tab before exercising synthesis controls.
                window.notebook.select(2)
                window.switch_tab()
                self.assertIs(window.tree, window.trees['number'])
                self.assertFalse(window.preview_activity.visible)
                window.set_preview_busy(True)
                self.assertTrue(window.preview_activity.visible)
                window.set_preview_busy(False)
                self.assertFalse(window.preview_activity.visible)
                window.changed_only.set(True)
                window.filter_candidates()
                self.assertEqual(len(window.tree.get_children()), 1)
                self.assertEqual(window.candidates[int(window.tree.get_children()[0])]['word'], '0.125')
                window.changed_only.set(False)
                window.filter_candidates()
                window.select_candidate()
                self.assertEqual(window.latin_value.get(), '0.125')
                self.assertTrue(window.number_buttons.visible)
                window.accept_next()
                self.assertTrue(candidates[0]['accepted'])
                self.assertTrue(window.saved)
                self.assertTrue(json.loads(config.read_text(encoding='utf-8'))['number_candidates'][0]['accepted'])
                window.unchecked_only.set(True)
                window.filter_candidates()
                self.assertEqual(len(window.tree.get_children()), 1)
                window.notebook.select(1)
                window.switch_tab()
                self.assertIs(window.tree, window.trees['word'])
                self.assertFalse(window.number_buttons.visible)
                window.destroy()
                worker.return_value.close.assert_called_once()

    def test_prepared_text_remains_after_completion_stop_and_other_status_messages(self):
        from queue import Queue
        from video_audio_translator.pronunciation_review import PronunciationReviewWindow

        window = PronunciationReviewWindow.__new__(PronunciationReviewWindow)
        events = Queue()
        window.preview_worker = SimpleNamespace(serial=4, events=events, future=None, stop=Mock())
        window.last_synthesis_serial = 4
        window.closed = False
        window.root, window.status, window.preview_activity = Mock(), Mock(), Mock()
        window.prepared_sentence_text = Mock()
        events.put((4, 'prepared', 'Хаббл и десять тысяч.'))
        events.put((4, 'done', 'Preview finished.'))
        window.poll_preview()
        window.prepared_sentence_text.insert.assert_called_once_with('1.0', 'Хаббл и десять тысяч.')
        window.preview_activity.pack_forget.assert_called()
        window.stop_preview()
        events.put((4, 'error', 'Another status message'))
        window.poll_preview()
        window.prepared_sentence_text.delete.assert_called_once()
        # A prepared event queued just before Stop still belongs to the last synthesis.
        window.preview_worker.serial = 5
        events.put((4, 'prepared', 'Последняя подготовленная фраза.'))
        events.put((4, 'done', 'Stale playback completed.'))
        window.poll_preview()
        window.prepared_sentence_text.insert.assert_called_with('1.0', 'Последняя подготовленная фраза.')
        self.assertEqual(window.prepared_sentence_text.delete.call_count, 2)
