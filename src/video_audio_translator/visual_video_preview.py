"""Bounded, cancellable original-video playback inside the frame review window."""

import copy
import math
import queue
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def preview_languages(document):
    """Include untranslated documents and every recorded OCR language."""
    return tuple(dict.fromkeys(language for language in (
        document.get("source_language"), document.get("secondary_source_language"), document.get("target_language"),
        *(track.get("language") for track in document.get("tracks", []))) if language))


def validate_preview_settings(document, values):
    if (not isinstance(values, dict) or not {"with_text", "force_text", "language"} <= set(values)
            or set(values) - {"with_text", "force_text", "language", "jump_seconds", "playback_speed"}
            or type(values["with_text"]) is not bool or type(values["force_text"]) is not bool
            or values["language"] not in (preview_languages(document) or ("",))):
        raise ValueError("Choose valid video preview text settings and a language recorded in this JSON.")
    if "jump_seconds" in values and (type(values["jump_seconds"]) not in (int, float)
                                        or not math.isfinite(values["jump_seconds"])):
        raise ValueError("Enter a finite positive or negative number of seconds for Jump.")
    if "playback_speed" in values:
        playback_speed(values["playback_speed"])


def playback_speed(value):
    if type(value) not in (int, float) or not math.isfinite(value) or not .5 <= value <= 2:
        raise ValueError("Playback speed must be between 0.5 and 2.0.")
    return float(value)


def preview_settings(document):
    languages = preview_languages(document)
    saved = document.get("processing", {}).get("visual_review", {}).get("video_preview", {})
    if not isinstance(saved, dict):
        saved = {}
    language = saved.get("language")
    if language not in languages:
        language = document.get("target_language") or next(iter(languages), "")
    return {"with_text": saved.get("with_text") if type(saved.get("with_text")) is bool else True,
            "force_text": saved.get("force_text") if type(saved.get("force_text")) is bool else False,
            "language": language,
            "jump_seconds": saved.get("jump_seconds") if type(saved.get("jump_seconds")) in (int, float)
            and math.isfinite(saved["jump_seconds"]) else 10,
            "playback_speed": saved.get("playback_speed") if type(saved.get("playback_speed")) in (int, float)
            and math.isfinite(saved["playback_speed"]) and .5 <= saved["playback_speed"] <= 2 else 1.0}


def text_tracks(document, language, force_text):
    """Choose existing text only; never translate or alter the source document."""
    result = []
    for original in document.get("tracks", []):
        native = original.get("language", document.get("source_language"))
        if native == language and not force_text:
            continue
        track = dict(original)
        if language == document.get("target_language"):
            text = track.get("translated_text")
            if native == language:
                text = text or track.get("text")
        else:
            text = track.get("text") if native == language else None
            track.pop("_translation_request", None)
        if not text:
            continue
        track["translated_text"] = text
        # The export compositor otherwise preserves already-target original pixels.
        if force_text and native == language:
            track.pop("translation_status", None)
        result.append(track)
    return result


class VideoTextRenderer:
    """Reuse final-text layout, motion and per-frame color sampling, without Tk."""

    def __init__(self, document, config, language, force_text):
        from .visual_review_render import FinalTextPreview
        from .visual_review_settings import target_font
        from .visual_motion import TextMotion

        self.preview = FinalTextPreview(None, config)
        self.settings = dict(self.preview.settings)
        self.settings["font"] = target_font(document) or self.settings["font"]
        self.dimensions = (document["source"]["width"], document["source"]["height"])
        self.motion = TextMotion(document, self.settings.get("text_motion_distance_percent", 3.0),
                                 max_position_percent=self.settings.get("text_motion_max_position_percent", 15.0))
        self.tracks = [self.motion.timeline(track) for track in text_tracks(document, language, force_text)]

    def __call__(self, image, timestamp):
        tracks = [self.motion.move(track, timestamp) for track in self.tracks]
        image, note = self.preview._render(image, tracks, self.dimensions, self.settings, None, timestamp)
        if " · Unrendered:" in note:
            raise ValueError(note)
        return image


def format_time(seconds):
    """Format preview fields as hours:minutes:seconds.hundredths."""
    # Never round an end field beyond the video's actual duration.
    hundredths = math.floor(seconds * 100 + 1e-7)
    hours, remainder = divmod(hundredths, 360000)
    minutes, remainder = divmod(remainder, 6000)
    seconds, fraction = divmod(remainder, 100)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{fraction:02d}"


def parse_time(value):
    value = value.strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        seconds = float(value)
    elif re.fullmatch(r"\d+:[0-5]\d:[0-5]\d(?:\.\d+)?", value):
        hours, minutes, seconds = map(float, value.split(":"))
        seconds += hours * 3600 + minutes * 60
    else:
        raise ValueError("Enter seconds or hh:mm:ss (fractional seconds are allowed).")
    if not math.isfinite(seconds):
        raise ValueError("Time must be finite.")
    return seconds


def selection_range(document, frames, selected):
    from .visual_timeline import frame_window

    chosen = [frame for frame in frames if frame["name"] in selected]
    if not chosen:
        raise ValueError("Select one or more frames first.")
    duration = document["source"]["duration"]
    if len(chosen) == 1:
        stamp = chosen[0]["timestamp"]
        return max(0, stamp - 3), min(duration, stamp + 3)
    return (min(frame["timestamp"] for frame in chosen),
            max(frame_window(document, frames, frame["name"])[1] for frame in chosen))


def frame_interval(document):
    interval = document.get("processing", {}).get("interval", 1)
    return interval if type(interval) in (int, float) and math.isfinite(interval) and interval > 0 else 1


def still_image(source, position, start, end, stopped, render=None):
    """Decode one sought picture, including the last picture at the end boundary."""
    import av

    origin = source.get("time_origin", 0)
    with av.open(str(Path(source["path"]).expanduser().resolve())) as container:
        stream = container.streams.video[source.get("video_stream", 0)]
        seek_position = position if position < end else max(start, end - 1 / float(stream.average_rate or 25))
        container.seek(int((origin + seek_position) / stream.time_base), stream=stream, backward=True)
        chosen = None
        for frame in container.decode(stream):
            if stopped.is_set():
                return None
            if frame.pts is None:
                continue
            stamp = float(frame.pts * frame.time_base) - origin
            if stamp >= end - 1e-9:
                break
            if stamp + 1e-9 >= start:
                chosen = stamp, frame
                if stamp + 1e-9 >= position:
                    break
        if chosen is None:
            raise ValueError("No video frames are available at this position.")
        stamp, frame = chosen
        image = frame.to_image()
        if render is not None:
            image = render(image, stamp)
        image.thumbnail((1280, 720))
        return stamp, image


def video_images(container, stream, origin, start, end, stopped, render=None, playback_position=None):
    """Seek locally, using the same source time origin as the review pictures."""
    container.seek(int((origin + start) / stream.time_base), stream=stream, backward=True)
    for frame in container.decode(stream):
        if stopped.is_set():
            return
        if frame.pts is None:
            continue
        stamp = float(frame.pts * frame.time_base) - origin
        if stamp >= end - 1e-9:
            return
        if stamp + 1e-9 >= start:
            # Expensive overlays must not accumulate a silent video backlog
            # after original audio has already advanced past these pictures.
            if playback_position is not None and stamp < playback_position() - .1:
                continue
            image = frame.to_image()
            if render is not None:
                image = render(image, stamp)
            image.thumbnail((1280, 720))
            yield stamp, image


def original_audio(container, stream, origin, start, end, stopped, rate=48000):
    """Trim and pad on the video timeline; retain stereo when available."""
    import av
    import numpy as np

    channels = min(2, len(stream.codec_context.layout.channels))
    channels = max(1, channels)
    container.seek(int((origin + start) / stream.time_base), stream=stream, backward=True)
    resampler = av.AudioResampler(format="fltp", layout="mono" if channels == 1 else "stereo", rate=rate)
    cursor, total = 0, round((end - start) * rate)

    def silence(count):
        while count > 0 and not stopped.is_set():
            size = min(1024, count)
            yield np.zeros((size, channels), dtype=np.float32)
            count -= size

    def converted_frames():
        for frame in container.decode(stream):
            if stopped.is_set():
                return
            yield from resampler.resample(frame)
        yield from resampler.resample(None)

    for frame in converted_frames():
        if stopped.is_set():
            return
        if frame.pts is None:
            raise ValueError("Cannot preview original audio without timestamps.")
        position = round((float(frame.pts * frame.time_base) - origin - start) * rate)
        if position >= total:
            break
        samples = frame.to_ndarray().T
        first = max(0, cursor - position)
        last = min(len(samples), total - position)
        if last <= first:
            continue
        gap = max(0, position - cursor)
        yield from silence(gap)
        cursor += gap
        for offset in range(first, last, 1024):
            if stopped.is_set():
                return
            chunk = np.ascontiguousarray(samples[offset:min(offset + 1024, last)], dtype=np.float32)
            yield chunk
            cursor += len(chunk)
    yield from silence(total - cursor)


def tempo_audio(chunks, speed, stopped, rate=48000):
    """Stream pitch-preserving tempo changes without buffering the preview."""
    if speed == 1:
        yield from chunks
        return
    import av
    import numpy as np
    from fractions import Fraction
    graph = source = sink = None
    cursor = 0

    def drain():
        while not stopped.is_set():
            try:
                yield np.ascontiguousarray(sink.pull().to_ndarray().reshape(-1, channels))
            except (av.error.BlockingIOError, av.error.EOFError):
                break
    try:
        for chunk in chunks:
            if stopped.is_set():
                return
            channels = chunk.shape[1]
            layout = "mono" if channels == 1 else "stereo"
            if graph is None:
                graph = av.filter.Graph()
                source = graph.add_abuffer(sample_rate=rate, format="flt", layout=layout, time_base=Fraction(1, rate))
                tempo = graph.add("atempo", args=str(speed))
                sink = graph.add("abuffersink")
                source.link_to(tempo)
                tempo.link_to(sink)
                graph.configure()
            frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(chunk.reshape(1, -1)), format="flt", layout=layout)
            frame.sample_rate, frame.time_base, frame.pts = rate, Fraction(1, rate), cursor
            cursor += len(chunk)
            source.push(frame)
            yield from drain()
        if source is not None and not stopped.is_set():
            source.push(None)
            yield from drain()
    finally:
        chunks.close()


def play_video(source, start, end, stopped, publish, *, render=None, with_timestamps=False, speed=1.0):
    """Decode away from Tk, with a shared audio-device playback clock."""
    import av
    speed = playback_speed(speed)

    path = Path(source["path"]).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"Original video is unavailable: {path}")
    origin = source.get("time_origin", 0)
    ready = threading.Event()
    clock = {}
    audio_errors = []
    audio_thread = None

    def play_audio():
        try:
            import sounddevice as sd
            with av.open(str(path)) as audio:
                stream = audio.streams.audio[source.get("audio_stream", 0)]
                chunks = tempo_audio(original_audio(audio, stream, origin, start, end, stopped), speed, stopped)
                try:
                    first = next(chunks, None)
                    if first is None or stopped.is_set():
                        return
                    with sd.OutputStream(samplerate=48000, channels=first.shape[1], dtype="float32",
                                         latency="low") as output:
                        # The first queued sample reaches the speakers after device latency.
                        clock["read"] = lambda: (output.time - clock["device_start"]) * speed
                        clock["device_start"] = output.time + output.latency
                        ready.set()
                        output.write(first)
                        for samples in chunks:
                            if stopped.is_set():
                                output.abort()
                                return
                            output.write(samples)
                        while clock["read"]() < end - start and not stopped.wait(.005):
                            pass
                        if stopped.is_set():
                            output.abort()
                        # Keep the clock valid after the stream has closed.
                        elapsed = clock["read"]()
                        finished = time.monotonic()
                        clock["read"] = lambda: elapsed + (time.monotonic() - finished) * speed
                finally:
                    chunks.close()
        except Exception as error:
            audio_errors.append(error)
            stopped.set()
        finally:
            ready.set()

    try:
        with av.open(str(path)) as video:
            stream = video.streams.video[source.get("video_stream", 0)]
            images = video_images(video, stream, origin, start, end, stopped, render,
                                  lambda: start + clock["read"]() if "read" in clock else start)
            first = next(images, None)
            if first is None:
                raise ValueError("No video frames are available in this time range.")
            if video.streams.audio:
                audio_thread = threading.Thread(target=play_audio, name="video-preview-audio", daemon=True)
                audio_thread.start()
                while not ready.wait(.02):
                    if stopped.is_set():
                        return
                if audio_errors:
                    raise audio_errors[0]
            else:
                began = time.monotonic()
                clock["read"] = lambda: (time.monotonic() - began) * speed
            if "read" not in clock:
                return

            def show(stamp, image):
                while not stopped.is_set() and stamp - start > clock["read"]():
                    if stopped.wait(.005):
                        return
                if not stopped.is_set():
                    publish("image", (stamp, image) if with_timestamps else image)

            show(*first)
            for stamp, image in images:
                show(stamp, image)
                if stopped.is_set():
                    break
            while not stopped.is_set() and clock["read"]() < end - start and not stopped.wait(.01):
                pass
    finally:
        stopped.set()
        if audio_thread:
            audio_thread.join()
    if audio_errors:
        raise audio_errors[0]


class VideoPreviewDialog:
    def __init__(self, browser):
        import tkinter as tk
        from tkinter import ttk
        from .visual_review_preview import ImagePreview

        self.session = browser.session
        self.source = dict(browser.session.document["source"])
        self.config_path = browser.owner.config_path
        self.auto_install = browser.owner._dictionary_auto_install
        start, end = selection_range(browser.session.document, list(browser.frames.values()), browser.tree.selection())
        self.window = tk.Toplevel(browser.window)
        self.window.title("Video preview — original audio")
        self.window.transient(browser.window)
        self.window.geometry("900x650")
        self.window.minsize(560, 360)
        self.preview = ImagePreview(self.window, width=800, height=450, text="Press Play to preview the original video")
        self.preview.pack(fill="both", expand=True, padx=10, pady=10)
        self._saved_settings = preview_settings(self.session.document)
        self.with_text = tk.BooleanVar(value=self._saved_settings["with_text"])
        self.force_text = tk.BooleanVar(value=self._saved_settings["force_text"])
        self.language = tk.StringVar(value=self._saved_settings["language"])
        text_controls = ttk.Frame(self.window, padding=(10, 0))
        text_controls.pack(fill="x")
        self.with_text_button = ttk.Checkbutton(text_controls, text="With text", variable=self.with_text,
                                                command=self.settings_changed)
        self.with_text_button.pack(side="left")
        self.force_text_button = ttk.Checkbutton(text_controls, text="Force text", variable=self.force_text,
                                                 command=self.settings_changed)
        self.force_text_button.pack(side="left", padx=12)
        languages = preview_languages(self.session.document)
        if len(languages) > 1:
            ttk.Label(text_controls, text="Language").pack(side="left", padx=(8, 5))
            self.language_box = ttk.Combobox(text_controls, textvariable=self.language, values=languages,
                                             state="readonly", width=12)
            self.language_box.pack(side="left")
            self.language_box.bind("<<ComboboxSelected>>", self.settings_changed)
        elif languages:
            ttk.Label(text_controls, text=languages[0]).pack(side="left", padx=8)
        controls = ttk.Frame(self.window, padding=10)
        controls.pack(fill="x")
        self.start = tk.StringVar(value=format_time(start))
        self.end = tk.StringVar(value=format_time(end))
        for label, value in (("Start", self.start), ("End", self.end)):
            ttk.Label(controls, text=label).pack(side="left", padx=(0, 5))
            ttk.Entry(controls, textvariable=value, width=16).pack(side="left", padx=(0, 12))
        self.jump_seconds = tk.StringVar(value=str(self._saved_settings["jump_seconds"]))
        ttk.Label(controls, text="Jump (s)").pack(side="left", padx=(0, 5))
        jump_entry = ttk.Entry(controls, textvariable=self.jump_seconds, width=10)
        jump_entry.pack(side="left", padx=(0, 6))
        jump_entry.bind("<Return>", lambda event: self.jump())
        jump_entry.bind("<FocusOut>", lambda event: self.save_settings())
        ttk.Button(controls, text="Jump", command=self.jump).pack(side="left")
        transport = ttk.Frame(self.window, padding=(10, 0, 10, 5))
        transport.pack(fill="x")
        ttk.Button(transport, text="Play", command=self.play).pack(side="left", padx=(0, 6))
        ttk.Button(transport, text="<<", width=5, command=lambda: self.step(-1)).pack(side="left", padx=(0, 6))
        self.play_pause_button = ttk.Button(transport, text="▶", width=5, command=self.toggle_playback)
        self.play_pause_button.pack(side="left", padx=(0, 6))
        ttk.Button(transport, text=">>", width=5, command=lambda: self.step(1)).pack(side="left", padx=(0, 6))
        ttk.Button(transport, text="Stop", command=self.stop).pack(side="left")
        ttk.Label(transport, text="Speed").pack(side="left", padx=(16, 5))
        self.playback_speed = tk.StringVar(value=str(self._saved_settings["playback_speed"]))
        ttk.Button(transport, text="−", width=3, command=lambda: self.adjust_speed(-.25)).pack(side="left")
        speed_box = ttk.Combobox(transport, textvariable=self.playback_speed, width=5, state="readonly",
                                values=(.5, .75, 1.0, 1.25, 1.5, 1.75, 2.0))
        speed_box.pack(side="left", padx=4)
        speed_box.bind("<<ComboboxSelected>>", self.speed_changed)
        ttk.Button(transport, text="+", width=3, command=lambda: self.adjust_speed(.25)).pack(side="left")
        ttk.Button(transport, text="Close", command=self.window.destroy).pack(side="right")
        self.status = tk.StringVar(value="Enter seconds or hh:mm:ss. Playback uses the original video and audio.")
        ttk.Label(self.window, textvariable=self.status, wraplength=820, padding=10).pack(fill="x")
        selected = set(browser.tree.selection())
        if len(selected) > 1 and any(start <= f["timestamp"] < end and f["name"] not in selected
                                     for f in browser.frames.values()):
            self.status.set("This continuous range also includes unselected frames between your selections.")
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="video-preview")
        self.events = queue.Queue()
        self.pictures = queue.Queue(maxsize=1)
        self.stopped = threading.Event()
        self.serial = 0
        self.closed = False
        self.future = None
        self.position = start
        self.transport_state = "stopped"
        self.poll_id = self.window.after(20, self.poll)
        self.window.bind("<Destroy>", self.destroyed, add="+")
        self.window.bind("<Escape>", lambda event: self.window.destroy())

    @property
    def transport_state(self):
        return self._transport_state

    @transport_state.setter
    def transport_state(self, value):
        self._transport_state = value
        button = getattr(self, "play_pause_button", None)
        if button is not None:
            button.configure(text="||" if value in ("playing", "loading") else "▶")

    def toggle_playback(self):
        if self.transport_state in ("playing", "loading"):
            self.pause()
        elif self.transport_state == "paused":
            self.resume()
        else:
            self.play()

    def save_settings(self):
        values = {"with_text": self.with_text.get(), "force_text": self.force_text.get(),
                  "language": self.language.get()}
        try:
            values["jump_seconds"] = float(self.jump_seconds.get())
            values["playback_speed"] = playback_speed(float(self.playback_speed.get()))
            if not math.isfinite(values["jump_seconds"]):
                raise ValueError("Jump seconds must be finite.")
            self.session.save_video_preview_settings(values)
        except Exception as error:
            self.with_text.set(self._saved_settings["with_text"])
            self.force_text.set(self._saved_settings["force_text"])
            self.language.set(self._saved_settings["language"])
            self.playback_speed.set(str(self._saved_settings.get("playback_speed", 1.0)))
            self.status.set(f"Could not save preview settings: {error}")
            return False
        self._saved_settings = values
        return True

    def adjust_speed(self, delta):
        self.playback_speed.set(str(min(2.0, max(.5, float(self.playback_speed.get()) + delta))))
        self.speed_changed()

    def speed_changed(self, event=None):
        playing = self.transport_state in ("playing", "loading")
        self.take_picture()
        if playing:
            window = self.time_range()
            if window is not None:
                self.start_request(min(window[1], max(window[0], self.position)), window)
        else:
            self.save_settings()

    def settings_changed(self, event=None):
        self.stop()
        if self.save_settings():
            self.status.set("Press Play to preview with these text settings.")

    def stop(self):
        self.stopped.set()
        self.serial += 1
        if self.future:
            self.future.cancel()
        self.transport_state = "stopped"
        self.status.set("Stopped.")

    def time_range(self):
        try:
            start, end = parse_time(self.start.get()), parse_time(self.end.get())
            if not 0 <= start < end <= self.source["duration"]:
                raise ValueError(f"Choose 0 ≤ start < end ≤ {self.source['duration']:g} seconds.")
        except ValueError as error:
            self.status.set(str(error))
            return None
        return start, end

    def jump(self):
        window = self.time_range()
        if window is None:
            return
        try:
            offset = float(self.jump_seconds.get())
            if not math.isfinite(offset):
                raise ValueError
        except ValueError:
            self.status.set("Enter a finite positive or negative number of seconds for Jump.")
            return
        start, end = (value + offset for value in window)
        if not 0 <= start < end <= self.source["duration"]:
            self.status.set("Jump would move the range outside the video. Choose a smaller jump.")
            return
        self.stop()
        self.start.set(format_time(start))
        self.end.set(format_time(end))
        self.position = start
        self.play()

    def play(self):
        window = self.time_range()
        if window is not None:
            self.start_request(window[0], window)

    def pause(self):
        if self.transport_state not in ("playing", "loading"):
            return
        self.take_picture()
        self.stop()
        self.transport_state = "paused"
        self.status.set(f"Paused at {format_time(self.position)}.")

    def resume(self):
        if self.transport_state != "paused":
            return
        window = self.time_range()
        if window is not None:
            self.start_request(min(window[1], max(window[0], self.position)), window)

    def step(self, direction):
        window = self.time_range()
        if window is None:
            return
        self.take_picture()
        playing = self.transport_state in ("playing", "loading")
        position = min(window[1], max(window[0], self.position + direction * frame_interval(self.session.document)))
        self.start_request(position, window, still=not playing or position >= window[1])

    def start_request(self, position, window, *, still=False):
        if not self.save_settings():
            return
        start, end = window
        if position >= end and not still:
            self.stop()
            self.transport_state = "finished"
            self.status.set("Preview finished.")
            return
        document = copy.deepcopy(self.session.document)
        preferences = dict(self._saved_settings)
        self.stop()
        self.stopped = stopped = threading.Event()
        serial = self.serial
        self.position = position
        self._last_timestamp_update = 0.0
        self.transport_state = "paused" if still else "loading"
        self.status.set("Loading preview frame…" if still else "Loading original video and audio…")
        first_picture = True

        def publish(kind, value):
            nonlocal first_picture
            if kind == "image":
                if first_picture:
                    first_picture = False
                    if not still:
                        self.events.put((serial, "playing", "Playing original video and audio…"))
                try:
                    self.pictures.get_nowait()
                except queue.Empty:
                    pass
                self.pictures.put_nowait((serial, value))
            else:
                self.events.put((serial, kind, value))

        def work():
            try:
                if not stopped.is_set():
                    from .backend_registry import backend_dependencies
                    from .speech_review_preview import ensure_packages, review_settings

                    def consent(message):
                        request = {"message": message, "event": threading.Event(), "allowed": False}
                        publish("consent", request)
                        while not request["event"].wait(.05):
                            if stopped.is_set():
                                return False
                        return request["allowed"] and not stopped.is_set()

                    ensure_packages(backend_dependencies(review_settings(self.config_path)), self.auto_install, consent)
                    if stopped.is_set():
                        return
                    render = None
                    if preferences["with_text"] and document.get("tracks"):
                        from .backend_registry import read_config
                        render = VideoTextRenderer(document, read_config(self.config_path), preferences["language"],
                                                   preferences["force_text"])
                    if still:
                        picture = still_image(self.source, position, start, end, stopped, render)
                        if picture is not None and not stopped.is_set():
                            publish("image", picture)
                            publish("paused", f"Paused at {format_time(picture[0])}.")
                    else:
                        play_video(self.source, position, end, stopped, publish, render=render, with_timestamps=True,
                                   speed=preferences.get("playback_speed", 1.0))
                        publish("finished", "Preview finished.")
            except Exception as error:
                publish("error", str(error))
        self.future = self.executor.submit(work)

    def take_picture(self):
        try:
            serial, picture = self.pictures.get_nowait()
            if serial == self.serial:
                self.position, image = picture
                self.preview.set_image(image)
        except queue.Empty:
            pass

    def poll(self):
        self.take_picture()
        while True:
            try:
                serial, kind, message = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "consent":
                from tkinter import messagebox
                message["allowed"] = serial == self.serial and messagebox.askyesno(
                    "Install preview dependencies?", message["message"], parent=self.window)
                message["event"].set()
            elif serial == self.serial:
                if kind in ("playing", "paused", "finished", "error"):
                    self.transport_state = "stopped" if kind == "error" else kind
                self.status.set(message)
        if self.transport_state == "playing":
            now = time.monotonic()
            if now - getattr(self, "_last_timestamp_update", 0.0) >= .1:
                self.status.set(f"Playing original video and audio… {format_time(self.position)}")
                self._last_timestamp_update = now
        self.poll_id = self.window.after(20, self.poll)

    def destroyed(self, event):
        if event.widget is self.window and not self.closed:
            self.closed = True
            self.stopped.set()
            self.serial += 1
            self.window.after_cancel(self.poll_id)
            self.executor.shutdown(wait=False, cancel_futures=True)
