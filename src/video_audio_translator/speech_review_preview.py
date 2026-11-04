"""Streaming original audio and reusable in-memory TTS for speech review."""

import copy
import math
import threading
from pathlib import Path


def validate_review_settings(settings):
    if not isinstance(settings, dict) or set(settings) - {"audio-padding", "sample-rate", "dependencies"}:
        raise ValueError("speech-review must contain audio-padding, sample-rate and dependencies settings.")
    padding = settings.get("audio-padding", 0.35)
    if type(padding) not in (int, float) or not math.isfinite(padding) or not 0 <= padding <= 5:
        raise ValueError("speech-review.audio-padding must be between 0 and 5 seconds.")
    if type(settings.get("sample-rate", 24000)) is not int or not 8000 <= settings.get("sample-rate", 24000) <= 192000:
        raise ValueError("speech-review.sample-rate must be an integer between 8000 and 192000.")
    from .backend_registry import backend_dependencies
    backend_dependencies(settings)


def review_settings(config_path=None):
    from .backend_registry import read_config
    settings = read_config(config_path).get("speech-review", {})
    validate_review_settings(settings)
    return settings


def ensure_packages(packages, auto_install, consent):
    from .dependencies import missing_packages, install_packages, format_command
    import sys

    missing = missing_packages(packages)
    if not missing:
        return
    command = format_command([sys.executable, "-m", "pip", "install", *missing])
    if auto_install is not True and (auto_install is False or not consent(
            "Install the packages needed for this preview?\n\n" + command)):
        raise ValueError("Preview dependencies are missing. Install them with:\n" + command)
    install_packages(missing, True)


def original_audio_range(document, context, padding=0.35):
    """Use linked original segment timings, including any original-media range offset."""
    original = document.get("original_transcription") or document
    translated = next((item for item in document.get("segments", []) if item.get("id") == context.get("segment_id")), {})
    ids = translated.get("source_segment_ids", [])
    linked = [item for item in original.get("segments", []) if item.get("id") in ids]
    timeline = original if linked else document
    source = timeline.get("source") or document.get("source") or {}
    path = source.get("path")
    if not path:
        raise ValueError("This JSON does not record the original media path.")
    start = min(item["start"] for item in linked) if linked else context.get("start", 0)
    end = max(item["end"] for item in linked) if linked else context.get("end", translated.get("end"))
    if end is None or end <= start:
        raise ValueError("Sentence timing is unavailable. Identify problems again to refresh the contexts.")
    offset = (source.get("time_range") or {}).get("start", 0)
    return Path(path).expanduser().resolve(), source.get("audio_stream", 0), max(0, start + offset - padding), end + offset + padding


def audio_chunks(path, audio_stream, start, end, rate, stopped):
    """Seek and decode only the requested interval; never create an audio file."""
    import av
    import numpy as np

    if stopped.is_set():
        return
    with av.open(str(path)) as container:
        if not 0 <= audio_stream < len(container.streams.audio):
            raise ValueError("The recorded original audio stream is unavailable.")
        stream = container.streams.audio[audio_stream]
        origin = float(stream.start_time * stream.time_base) if stream.start_time is not None else 0.0
        container.seek(int((origin + start) / stream.time_base), stream=stream, backward=True)
        resampler = av.AudioResampler(format="flt", layout="mono", rate=rate)

        def trim(frame):
            if frame.pts is None:
                raise ValueError("Cannot preview original audio without frame timestamps.")
            timestamp = float(frame.pts * frame.time_base) - origin
            samples = frame.to_ndarray().reshape(-1)
            first = max(0, math.ceil((start - timestamp) * rate - 1e-6))
            last = min(len(samples), math.ceil((end - timestamp) * rate - 1e-6))
            return np.ascontiguousarray(samples[first:last], dtype=np.float32), timestamp

        for frame in container.decode(audio=audio_stream):
            if stopped.is_set():
                return
            for converted in resampler.resample(frame):
                samples, timestamp = trim(converted)
                if timestamp >= end:
                    return
                if len(samples):
                    yield samples
        for converted in resampler.resample(None):
            if stopped.is_set():
                return
            samples, _ = trim(converted)
            if len(samples):
                yield samples


def play_chunks(chunks, rate, stopped):
    import numpy as np
    import sounddevice as sd

    iterator = iter(chunks)
    try:
        with sd.OutputStream(samplerate=rate, channels=1, dtype="float32", latency="low") as output:
            for samples in iterator:
                for offset in range(0, len(samples), 1024):
                    if stopped.is_set():
                        output.abort()
                        return
                    output.write(np.ascontiguousarray(samples[offset:offset + 1024], dtype=np.float32).reshape(-1, 1))
    finally:
        close = getattr(iterator, "close", None)
        if close:
            close()


class SpeechPreviewSession:
    """One backend instance retained across sentence edits and preview requests."""

    def __init__(self, args):
        self.defaults = args
        self.engine = None
        self.identity = None
        self.backend = None
        self.translator = None

    def synthesize(self, sentence, candidates, movie_path, target, selection, consent, progress, stopped):
        import json
        import numpy as np
        from .synthesis import resolve_synthesis, synthesis_options, voice_configuration
        from .models import ensure_model, model_filenames
        from .dependencies import ensure_dependencies, operation_packages
        from .gpu_errors import gpu_call
        from .language_config import load_language_config
        from .number_harmonization import settings_from_config
        from .pronunciation import candidate_configuration, prepare_speech_text

        setup = copy.copy(self.defaults)
        for key, value in selection.items():
            setattr(setup, key, value)
        if setup.device not in ("cpu", "cuda") or not math.isfinite(setup.speed) or not 0.5 <= setup.speed <= 2:
            raise ValueError("Choose CPU/CUDA and a speed between 0.5 and 2.0.")
        config, backend, _, language = resolve_synthesis(setup, target)
        options = synthesis_options(backend, setup.backend_option)
        pool, speaker_voices = voice_configuration(setup, config, language)
        speaker = str(selection.get("speaker_id", 0))
        speaker = int(speaker) if speaker.isdecimal() else 0
        voice = speaker_voices.get(speaker, pool[speaker % len(pool)])
        model_path = (setup.model_path or Path(config["directory"])).expanduser().resolve()
        identity = json.dumps([config, str(model_path), setup.device, options, target], sort_keys=True, default=str)
        movie = candidate_configuration(load_language_config(movie_path, missing_ok=True), target, candidates)
        numbers = settings_from_config(setup.config_path, movie)
        if self.engine is None or self.identity != identity:
            self.close()
            progress("Checking synthesis dependencies…")
            ensure_packages(operation_packages("synthesize", config["backend"], setup.config_path), setup.auto_install, consent)
            setup.resolved_model, setup.model_path = config, model_path
            # Runtime checks must not restart the review window from its worker.
            setup.auto_install = False
            ensure_dependencies(setup)
            missing = [name for name in model_filenames(config) if not name.lower().endswith(".md")
                       and (not (model_path / name).is_file() or not (model_path / name).stat().st_size)]
            if missing:
                if self.defaults.auto_install is False or self.defaults.auto_install is not True and not consent(
                        f"Download missing files for {config['name']} to {model_path}?\n\n" + "\n".join(missing)):
                    raise ValueError("Synthesis model files are missing; download them using synthesize --auto-install true.")
                setup.auto_install = True
            ensure_model(setup)
            if stopped.is_set():
                return None
            backend.number_settings, backend.number_language = numbers, target
            # Character-map validation happens before allocating inference weights.
            prepared = prepare_speech_text(sentence, movie.get("languages", {}).get(target, {}), backend, options,
                                          language=target, config_path=setup.config_path)
            prepared = self.prepare(backend, model_path, prepared, options, target, numbers)
            progress(f"Loading {config['name']} on {setup.device}…")
            self.engine = gpu_call(setup, backend, model_path, voice, language, setup.speed, options, device=setup.device)
            self.backend, self.identity, self.model_path, self.options = backend, identity, model_path, options
        else:
            self.backend.number_settings, self.backend.number_language = numbers, target
            prepared = prepare_speech_text(sentence, movie.get("languages", {}).get(target, {}), self.backend, self.options,
                                          language=target, config_path=setup.config_path)
            prepared = self.prepare(self.backend, self.model_path, prepared, self.options, target, numbers)
        if stopped.is_set():
            return None
        progress("Synthesizing the prepared sentence…")
        speak = getattr(self.engine, "synthesize_prepared", self.engine.synthesize)
        audio = np.asarray(gpu_call(setup, speak, prepared, voice=voice, speed=setup.speed), dtype=np.float32)
        if audio.ndim != 1 or not len(audio) or not np.isfinite(audio).all():
            raise ValueError("The synthesis model returned invalid audio.")
        return audio, self.backend.sample_rate, prepared

    @staticmethod
    def prepare(backend, path, text, options, target, numbers):
        from .number_harmonization import harmonize_numbers
        if not getattr(backend, "harmonizes_numbers", False):
            text = harmonize_numbers(text, target, numbers)
        prepare = getattr(backend, "prepare_texts", None)
        if prepare:
            kwargs = {"pronunciations_applied": True} if hasattr(backend, "pronunciation_configuration") else {}
            text = prepare(path, [text], options, **kwargs)[0]
        return text

    def close(self):
        engine, self.engine = self.engine, None
        self.backend = self.identity = None
        if self.translator is not None:
            self.translator.close()
            self.translator = None
        if engine is not None:
            close = getattr(engine, "close", None)
            if close:
                close()
            del engine


class PreviewWorker:
    """Serialize playback/inference and deliver UI updates through a queue."""

    def __init__(self, defaults, auto_install):
        from concurrent.futures import ThreadPoolExecutor
        from queue import Queue
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="speech-review")
        self.events = Queue()
        self.session = SpeechPreviewSession(defaults)
        self.auto_install = auto_install
        self.stopped = threading.Event()
        self.serial = 0
        self.future = None

    def stop(self):
        self.stopped.set()
        self.serial += 1
        if self.future:
            self.future.cancel()

    def submit(self, job):
        import contextvars
        self.stop()
        self.stopped = threading.Event()
        stopped, serial = self.stopped, self.serial

        def progress(message, *, kind="status"):
            self.events.put((serial, kind, message))

        def consent(message):
            request = {"message": message, "event": threading.Event(), "allowed": False}
            self.events.put((serial, "consent", request))
            while not request["event"].wait(0.1):
                if stopped.is_set():
                    return False
            return request["allowed"] and not stopped.is_set()

        def work():
            try:
                job(self.session, stopped, consent, progress)
                if not stopped.is_set():
                    self.events.put((serial, "done", "Preview finished." +
                                     (" The synthesis model remains loaded." if self.session.engine is not None else "")))
            except BaseException as error:
                if not stopped.is_set():
                    self.events.put((serial, "error", str(error) or type(error).__name__))
        self.future = self.executor.submit(contextvars.copy_context().run, work)

    def close(self):
        self.stop()
        self.executor.submit(self.session.close)
        self.executor.shutdown(wait=False, cancel_futures=False)
