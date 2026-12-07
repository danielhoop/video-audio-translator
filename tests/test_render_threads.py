import threading
import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor

from video_audio_translator.render_threads import ordered_render_map, render_thread_count, default_render_threads
from video_audio_translator.cli import build_parser


class RenderThreadsTests(unittest.TestCase):
    def test_text_measurement_cache_is_thread_local(self):
        from video_audio_translator.visual_render import text_bounds
        font = SimpleNamespace(_vat_metric_key=("test-font", id(self)))
        draw = Mock(textbbox=Mock(return_value=(0, 0, 20, 10)))
        self.assertEqual(text_bounds(draw, "A word", font), (0, 0, 20, 10))
        self.assertEqual(text_bounds(draw, "A word", font), (0, 0, 20, 10))
        draw.textbbox.assert_called_once()
        other = Mock(textbbox=Mock(return_value=(0, 0, 20, 10)))
        with ThreadPoolExecutor(max_workers=1) as executor:
            self.assertEqual(executor.submit(text_bounds, other, "A word", font).result(), (0, 0, 20, 10))
        other.textbbox.assert_called_once()

    def test_hardware_default_uses_available_logical_cpus_and_rounds_down(self):
        for cores, expected in ((1, 1), (2, 1), (4, 3), (8, 6), (20, 15)):
            with self.subTest(cores=cores), patch("os.process_cpu_count", return_value=cores, create=True):
                self.assertEqual(default_render_threads(), expected)
                self.assertEqual(render_thread_count(None), expected)
                parser = build_parser()
                for command, flags in (("mux", ["--input", "x.mp4", "--audio", "x.m4a"]),
                                       ("translate-video-text", ["--input", "x.mp4"]),
                                       ("run", ["--input", "x.mp4", "--target-language", "ru"])):
                    self.assertEqual(parser.parse_args([command, *flags]).render_threads, expected)
                    self.assertEqual(parser.parse_args([command, *flags, "--render-threads", "4"]).render_threads, 4)
        with patch("os.process_cpu_count", return_value=None, create=True), \
                patch("os.sched_getaffinity", return_value={0, 1, 2, 3}, create=True), \
                patch("os.cpu_count", return_value=20):
            self.assertEqual(default_render_threads(), 3)
        with patch("os.process_cpu_count", return_value=None, create=True), \
                patch("os.sched_getaffinity", side_effect=OSError, create=True), \
                patch("os.cpu_count", return_value=None):
            self.assertEqual(default_render_threads(), 1)
    def test_concurrent_jobs_keep_input_order_and_bounded_lookahead(self):
        barrier = threading.Barrier(4, timeout=5)
        workers = set()
        produced, consumed = [], []

        def jobs():
            for index in range(30):
                produced.append(index)
                self.assertLessEqual(len(produced) - len(consumed), 8)
                yield index

        def render(index):
            if index < 4:
                workers.add(threading.get_ident())
                barrier.wait()
            return index

        for result in ordered_render_map(render, jobs(), 4):
            consumed.append(result)
        self.assertEqual(consumed, list(range(30)))
        self.assertEqual(len(workers), 4)

    def test_single_worker_and_failures(self):
        current = threading.get_ident()
        self.assertEqual(list(ordered_render_map(lambda _: threading.get_ident(), range(3), 1)), [current]*3)
        def fail(_):
            raise RuntimeError("render failed")
        for threads in (1, 4):
            with self.assertRaisesRegex(RuntimeError, "render failed"):
                list(ordered_render_map(fail, range(20), threads))
        for value in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                render_thread_count(value)

    def test_cli_routes_and_rejects_invalid_before_inference(self):
        parser = build_parser()
        for command, arguments in (
                ("mux", ["--input", "movie.mp4", "--audio", "voices.m4a", "--with-text", "text.json"]),
                ("translate-video-text", ["--input", "movie.mp4", "--target-language", "ru"]),
                ("run", ["--input", "movie.mp4", "--target-language", "ru"])):
            self.assertEqual(parser.parse_args([command, *arguments, "--render-threads", "8"]).render_threads, 8)
            with self.assertRaises(SystemExit):
                parser.parse_args([command, *arguments, "--render-threads", "0"])

    def test_configured_defaults_inherit_and_explicit_values_win(self):
        from video_audio_translator.backend_registry import read_config
        from video_audio_translator.cli_defaults import command_parsers
        from video_audio_translator.config_validation import validate_defaults
        config = read_config()
        config["defaults"]["translate-video-text"]["render-threads"] = "75%"
        config["defaults"]["mux"]["render-threads"] = 8
        validate_defaults(config)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            parser = build_parser(path)
            children = command_parsers(parser)
            self.assertEqual(children["run"].get_default("render_threads"), "75%")
            with patch("os.process_cpu_count", return_value=6, create=True):
                self.assertEqual(render_thread_count(children["run"].get_default("render_threads")), 5)
                self.assertEqual(render_thread_count("100%"), 6)
                self.assertEqual(render_thread_count("0%"), 1)
            self.assertEqual(children["mux"].get_default("render_threads"), 8)
            args = parser.parse_args(["run", "--input", "movie.mp4", "--target-language", "ru", "--render-threads", "6"])
            self.assertEqual(args.render_threads, 6)
            config["defaults"]["translate-video-text"]["render-threads"] = 0
            with self.assertRaises(ValueError):
                validate_defaults(config)
            path.write_text(json.dumps(config), encoding="utf-8")
            self.assertEqual(command_parsers(build_parser(path))["run"].get_default("render_threads"), default_render_threads())
