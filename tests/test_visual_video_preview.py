"""Preview ranges, real media decoding, original audio and popup cancellation."""

from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch
import time
import tkinter as tk
import unittest

import av
import numpy as np

from video_audio_translator.visual_video_preview import (
    VideoPreviewDialog, format_time, frame_interval, original_audio, parse_time, play_video, selection_range, still_image, video_images,
)


class PreviewRangeTests(unittest.TestCase):
    def test_streaming_playback_tempo_preserves_pitch_and_stereo(self):
        from video_audio_translator.visual_video_preview import tempo_audio, playback_speed
        for value in (0, -1, .25, 3, float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                playback_speed(value)
        rate = 48000
        time_axis = np.arange(rate * 2) / rate
        samples = np.stack((np.sin(2*np.pi*440*time_axis), np.sin(2*np.pi*880*time_axis)), axis=1).astype(np.float32)
        for speed in (.5, 2.0):
            chunks = (samples[index:index+1024] for index in range(0, len(samples), 1024))
            adjusted = np.concatenate(list(tempo_audio(chunks, speed, Event())))
            self.assertEqual(adjusted.shape[1], 2)
            self.assertLess(abs(len(adjusted) - len(samples) / speed), 2500)
            for channel, expected in ((0, 440), (1, 880)):
                frequencies = np.fft.rfftfreq(len(adjusted), 1/rate)
                peak = frequencies[np.argmax(abs(np.fft.rfft(adjusted[:, channel])))]
                self.assertLess(abs(peak - expected), 4)

    def test_clock_fields_and_signed_jump(self):
        self.assertEqual(format_time(3662.25), "01:01:02.25")
        self.assertEqual(format_time(59.999), "00:00:59.99")
        root = tk.Tcl()
        dialog = VideoPreviewDialog.__new__(VideoPreviewDialog)
        dialog.start = tk.StringVar(root, "00:00:10.25")
        dialog.end = tk.StringVar(root, "00:00:20.25")
        dialog.jump_seconds = tk.StringVar(root, "+5.5")
        dialog.source = {"duration": 60}
        dialog.status, dialog.stop = Mock(), Mock()
        dialog.play = Mock()
        dialog.jump()
        dialog.play.assert_called_once()
        self.assertEqual((dialog.start.get(), dialog.end.get()), ("00:00:15.75", "00:00:25.75"))
        dialog.jump_seconds.set("-10")
        dialog.jump()
        self.assertEqual((dialog.start.get(), dialog.end.get()), ("00:00:05.75", "00:00:15.75"))
        for invalid in ("-20", "100", "nan", "inf", "bad"):
            dialog.jump_seconds.set(invalid)
            dialog.jump()
            self.assertEqual((dialog.start.get(), dialog.end.get()), ("00:00:05.75", "00:00:15.75"))

    def test_frame_interval_has_a_validated_fallback(self):
        self.assertEqual(frame_interval({"processing": {"interval": .5}}), .5)
        for value in (None, True, 0, -1, float("inf"), "2"):
            self.assertEqual(frame_interval({"processing": {"interval": value}}), 1)
    def test_time_formats_and_invalid_inputs(self):
        for text, expected in (("12.5", 12.5), (" 00:01:02.25 ", 62.25), ("123:00:00", 442800)):
            self.assertEqual(parse_time(text), expected)
        for text in ("", "-1", "nan", "inf", "1:60:00", "00:00:60", "1:02", "1e3"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_time(text)

    def test_selection_ranges_include_the_latest_selected_frames_interval(self):
        document = {"source": {"duration": 10}, "processing": {"interval": 1}}
        frames = [{"name": str(i), "timestamp": i} for i in (0, 2, 4, 4.5, 9.5)]
        self.assertEqual(selection_range(document, frames, ["2"]), (0, 5))
        self.assertEqual(selection_range(document, frames, ["9.5"]), (6.5, 10))
        self.assertEqual(selection_range(document, frames, ["2", "4"]), (2, 4.5))
        self.assertEqual(selection_range(document, frames, ["4", "2"]), (2, 4.5))
        self.assertEqual(selection_range(document, frames, ["9.5", "2", "4.5"]), (2, 10))
        with self.assertRaises(ValueError):
            selection_range(document, frames, [])


class SilentOutput:
    """Exercise playback timing without making noise or requiring an audio device."""
    latency = .01
    instances = []

    def __init__(self, **kwargs):
        self.settings = kwargs
        self.samples = []
        self.closed = False
        self.aborted = False
        self.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    @property
    def time(self):
        return time.monotonic()

    def write(self, samples):
        self.samples.append(samples.copy())
        time.sleep(len(samples) / self.settings["samplerate"])

    def abort(self):
        self.aborted = True


class VideoPlaybackTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "preview.mkv"
        with av.open(str(self.path), "w") as output:
            video = output.add_stream("ffv1", rate=10)
            video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
            audio = output.add_stream("pcm_s16le", rate=48000)
            audio.layout = "stereo"
            for i in range(10):
                picture = av.VideoFrame.from_ndarray(np.full((48, 64, 3), i * 20, dtype=np.uint8), format="rgb24")
                picture.pts = i
                picture.time_base = Fraction(1, 10)
                output.mux(video.encode(picture))
            output.mux(video.encode(None))
            samples = np.stack((np.full(48000, .25, np.float32), np.full(48000, -.5, np.float32)))
            frame = av.AudioFrame.from_ndarray(samples, format="fltp", layout="stereo")
            frame.sample_rate, frame.pts, frame.time_base = 48000, 0, Fraction(1, 48000)
            output.mux(audio.encode(frame))
            output.mux(audio.encode(None))
        self.source = {"path": str(self.path), "duration": 1, "time_origin": .2}
        SilentOutput.instances.clear()

    def test_seek_origin_trim_and_preserve_stereo_original_audio(self):
        with av.open(str(self.path)) as media:
            pictures = list(video_images(media, media.streams.video[0], .2, .1, .4, Event()))
        self.assertEqual(len(pictures), 3)
        self.assertAlmostEqual(pictures[0][0], .1)
        self.assertTrue(all(.1 - 1e-9 <= stamp < .4 for stamp, _ in pictures))
        with av.open(str(self.path)) as media:
            samples = np.concatenate(list(original_audio(media, media.streams.audio[0], .2, .1, .4, Event())))
        self.assertEqual(samples.shape, (14400, 2))
        np.testing.assert_allclose(samples[100], [.25, -.5], atol=.0001)

    def test_playback_original_audio_and_video_finish_with_resources_closed(self):
        images = []
        with patch("sounddevice.OutputStream", SilentOutput):
            play_video(self.source, .1, .4, Event(), lambda kind, value: images.append(value))
        self.assertEqual(len(images), 3)
        self.assertTrue(SilentOutput.instances[0].closed)
        self.assertEqual(sum(len(s) for s in SilentOutput.instances[0].samples), 14400)

    def test_faster_playback_writes_shorter_audio_and_keeps_selected_range(self):
        with patch("sounddevice.OutputStream", SilentOutput):
            play_video(self.source, .1, .7, Event(), Mock(), speed=2.0)
        samples = sum(len(chunk) for chunk in SilentOutput.instances[-1].samples)
        self.assertLess(abs(samples - 14400), 2500)
        self.assertTrue(SilentOutput.instances[-1].closed)

    def test_changing_speed_restarts_from_current_position(self):
        dialog = self.transport_dialog()
        dialog.transport_state, dialog.position = "playing", .4
        with patch.object(dialog, "start_request") as request:
            dialog.speed_changed()
        self.assertEqual(request.call_args.args, (.4, (.1, .7)))

    def test_render_callback_runs_on_native_picture_before_preview_scaling(self):
        from PIL import Image
        calls = []

        def render(image, stamp):
            calls.append((image.size, stamp))
            return Image.new("RGB", image.size, "red")

        shown = []
        with patch("sounddevice.OutputStream", SilentOutput):
            play_video(self.source, .1, .4, Event(), lambda kind, image: shown.append(image), render=render)
        self.assertTrue(calls)
        self.assertEqual(calls[0][0], (64, 48))
        self.assertAlmostEqual(calls[0][1], .1)
        self.assertEqual(shown[0].getpixel((0, 0)), (255, 0, 0))

    def test_audio_device_errors_are_reported(self):
        with patch("sounddevice.OutputStream", side_effect=RuntimeError("No audio device")):
            with self.assertRaisesRegex(RuntimeError, "No audio device"):
                play_video(self.source, .1, .4, Event(), Mock())

    def test_audio_pads_end_and_obeys_cancellation(self):
        with av.open(str(self.path)) as media:
            samples = np.concatenate(list(original_audio(media, media.streams.audio[0], 0, .8, 1.2, Event())))
        self.assertEqual(len(samples), 19200)
        np.testing.assert_allclose(samples[-9600:], 0)
        stopped = Event()
        stopped.set()
        with av.open(str(self.path)) as media:
            self.assertEqual(list(original_audio(media, media.streams.audio[0], 0, 0, 1, stopped)), [])

    def test_video_without_audio_plays_using_wall_clock(self):
        silent = self.path.with_name("silent.mkv")
        with av.open(str(self.path)) as source, av.open(str(silent), "w") as output:
            video = output.add_stream_from_template(source.streams.video[0])
            for packet in source.demux(source.streams.video[0]):
                if packet.dts is not None:
                    packet.stream = video
                    output.mux(packet)
        shown = []
        with patch("sounddevice.OutputStream") as audio:
            play_video(dict(self.source, path=str(silent)), .1, .3, Event(), lambda *args: shown.append(args))
        self.assertEqual(len(shown), 2)
        audio.assert_not_called()

    def test_still_seek_renders_and_handles_end_boundary_without_audio(self):
        render = Mock(side_effect=lambda image, stamp: image)
        with patch("sounddevice.OutputStream") as output:
            stamp, image = still_image(self.source, .3, .1, .7, Event(), render)
            end_stamp, _ = still_image(self.source, .7, .1, .7, Event(), render)
        self.assertAlmostEqual(stamp, .3)
        self.assertAlmostEqual(end_stamp, .6)
        self.assertEqual(image.size, (64, 48))
        self.assertEqual(render.call_count, 2)
        output.assert_not_called()

    def transport_dialog(self):
        from concurrent.futures import ThreadPoolExecutor
        from queue import Queue
        dialog = VideoPreviewDialog.__new__(VideoPreviewDialog)
        dialog.source = self.source
        dialog.session = SimpleNamespace(document={"source": self.source, "processing": {"interval": .2}})
        dialog._saved_settings = {"with_text": False, "force_text": False, "language": ""}
        dialog.save_settings = Mock(return_value=True)
        dialog.status, dialog.preview, dialog.window = Mock(), Mock(), Mock()
        dialog.start, dialog.end = Mock(), Mock()
        dialog.start.get.return_value, dialog.end.get.return_value = "0.1", "0.7"
        dialog.position, dialog.transport_state = .1, "stopped"
        dialog.stopped, dialog.serial, dialog.future = Event(), 0, None
        dialog.events, dialog.pictures = Queue(), Queue(maxsize=1)
        dialog.config_path, dialog.auto_install = None, False
        dialog.executor = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(lambda: (dialog.stop(), dialog.executor.shutdown(wait=True)))
        return dialog

    def test_pause_resume_cancels_audio_and_keeps_position_and_range(self):
        dialog = self.transport_dialog()
        with patch("sounddevice.OutputStream", SilentOutput):
            dialog.play()
            deadline = time.monotonic() + 3
            while not dialog.preview.set_image.called and time.monotonic() < deadline:
                dialog.poll()
                time.sleep(.005)
            dialog.pause()
            paused_at = dialog.position
            self.assertEqual(dialog.transport_state, "paused")
            dialog.future.result(timeout=3)
            dialog.poll()  # Discard completion from the cancelled generation.
            self.assertEqual(dialog.transport_state, "paused")
            self.assertTrue(SilentOutput.instances[0].closed)
            self.assertTrue(SilentOutput.instances[0].aborted)
            dialog.resume()
            self.assertAlmostEqual(dialog.position, paused_at)
            dialog.future.result(timeout=3)
            dialog.poll()
        self.assertEqual(dialog.transport_state, "finished")
        self.assertEqual(dialog.start.get(), "0.1")
        self.assertEqual(dialog.end.get(), "0.7")
        self.assertEqual(len(SilentOutput.instances), 2)

    def test_paused_steps_use_sample_interval_and_clamp_to_preview_range(self):
        dialog = self.transport_dialog()
        dialog.transport_state, dialog.position = "paused", .3
        with patch("sounddevice.OutputStream") as audio:
            dialog.step(1)
            dialog.future.result(timeout=3)
            dialog.poll()
            self.assertAlmostEqual(dialog.position, .5)
            self.assertEqual(dialog.transport_state, "paused")
            dialog.step(-1)
            dialog.future.result(timeout=3)
            dialog.poll()
            self.assertAlmostEqual(dialog.position, .3)
            dialog.step(-1)
            dialog.future.result(timeout=3)
            dialog.poll()
            self.assertAlmostEqual(dialog.position, .1)
            dialog.position = .65
            dialog.step(1)
            dialog.future.result(timeout=3)
            dialog.poll()
            self.assertAlmostEqual(dialog.position, .6)
        audio.assert_not_called()

    def test_playing_seek_keeps_playing_and_resume_only_works_when_paused(self):
        dialog = self.transport_dialog()
        dialog.transport_state, dialog.position = "playing", .3
        with patch.object(dialog, "start_request") as request:
            dialog.step(-1)
            self.assertAlmostEqual(request.call_args.args[0], .1)
            self.assertFalse(request.call_args.kwargs["still"])
            request.reset_mock()
            dialog.resume()
            request.assert_not_called()

    def test_rapid_steps_ignore_stale_pictures_and_old_completion(self):
        dialog = self.transport_dialog()
        dialog.transport_state, dialog.position = "paused", .1
        dialog.step(1)
        old_serial = dialog.serial
        dialog.step(1)
        dialog.future.result(timeout=3)
        # Late status from a superseded request cannot change the current state.
        dialog.events.put((old_serial, "finished", "Preview finished."))
        dialog.poll()
        self.assertEqual(dialog.transport_state, "paused")
        self.assertAlmostEqual(dialog.position, .5)

    def test_popup_play_validation_restart_and_destroy(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        source = dict(self.source, duration=.8)
        browser = SimpleNamespace(window=root, owner=SimpleNamespace(config_path=None, _dictionary_auto_install=False),
                                  session=SimpleNamespace(document={"source": source}, save_video_preview_settings=Mock()),
                                  frames={"a": {"name": "a", "timestamp": .2}},
                                  tree=SimpleNamespace(selection=lambda: ["a"]))
        dialog = VideoPreviewDialog(browser)
        dialog.window.withdraw()
        self.assertEqual((parse_time(dialog.start.get()), parse_time(dialog.end.get())), (0, .8))
        dialog.start.set("bad")
        dialog.play()
        self.assertIsNone(dialog.future)
        dialog.start.set("00:00:00.1")
        dialog.end.set("0.4")
        with patch("sounddevice.OutputStream", SilentOutput):
            dialog.play()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and dialog.status.get() != "Preview finished.":
                root.update()
                time.sleep(.01)
            self.assertEqual(dialog.status.get(), "Preview finished.")
            self.assertIsNotNone(dialog.preview._original)
            dialog.play()
            active = dialog.future
            dialog.window.destroy()
            if not active.cancelled():
                active.result(timeout=3)
        self.assertTrue(dialog.closed)
        self.assertTrue(dialog.stopped.is_set())


if __name__ == "__main__":
    unittest.main()
