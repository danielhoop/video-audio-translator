"""Frame thumbnails include samples without saved JPEGs and ignore stale work."""

from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from threading import Event, get_ident
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

from PIL import Image

from video_audio_translator.visual_review import FrameReviewWindow
from video_audio_translator.visual_review_frames import load_frame_thumbnail, review_frame_path
from video_audio_translator.visual_transfer_ui import frame_image, original_frame_image


class FrameThumbnailTests(unittest.TestCase):
    def test_explicit_original_load_bypasses_saved_picture_and_uses_source_timeline(self):
        document = {"source": {"path": "video.mp4", "video_stream": 1, "time_origin": 10}}
        frame = {"name": "sample.jpg", "image": "sample.jpg", "timestamp": 2}
        stream = SimpleNamespace(time_base=.5)
        container = MagicMock()
        container.__enter__.return_value = container
        container.streams.video = [None, stream]
        before, selected = Mock(pts=23, time_base=.5), Mock(pts=24, time_base=.5)
        selected.to_image.return_value = Image.new("RGB", (500, 200), "blue")
        container.decode.return_value = [before, selected]
        with patch.object(Path, "is_file", return_value=True), \
             patch("PIL.Image.open") as disk_open, \
             patch.dict("sys.modules", {"av": SimpleNamespace(open=Mock(return_value=container))}):
            image = original_frame_image(document, frame)
        self.assertEqual(image.getpixel((0, 0)), (0, 0, 255))
        disk_open.assert_not_called()
        before.to_image.assert_not_called()
        container.seek.assert_called_once_with(24, stream=stream, backward=True)
        container.decode.assert_called_once_with(stream)

    def test_recorded_policy_controls_disk_or_video_loading(self):
        for mode in ("all", "parent", "none", None):
            with self.subTest(mode=mode):
                processing = {} if mode is None else {"ocr_save_review_frames": mode}
                session = SimpleNamespace(path=Path("review.json"), review_directory=Path("review"),
                                          document={"source": {"path": "video.mp4"}, "processing": processing})
                frame = {"name": "child.jpg", "image": "child.jpg", "timestamp": 2}
                disk = MagicMock()
                disk.__enter__.return_value = Image.new("RGB", (90, 55), "red")
                container = MagicMock()
                container.__enter__.return_value = container
                container.streams.video = [SimpleNamespace(time_base=1)]
                picture = Mock(pts=2, time_base=1)
                picture.to_image.return_value = Image.new("RGB", (90, 55), "blue")
                container.decode.return_value = [picture]
                video_open = Mock(return_value=container)
                with patch.object(Path, "is_file", return_value=True), \
                        patch("PIL.Image.open", return_value=disk) as disk_open, \
                        patch.dict("sys.modules", {"av": SimpleNamespace(open=video_open)}):
                    image = frame_image(session, frame)
                if mode in ("all", None):
                    self.assertEqual(image.getpixel((0, 0)), (255, 0, 0))
                    disk_open.assert_called_once()
                    self.assertEqual(disk_open.call_args.args[0], Path('review/child.jpg'))
                    video_open.assert_not_called()
                else:
                    self.assertEqual(image.getpixel((0, 0)), (0, 0, 255))
                    disk_open.assert_not_called()
                    video_open.assert_called_once()

    def test_null_reference_never_searches_disk_even_in_all_mode(self):
        session = SimpleNamespace(document={"processing": {"ocr_save_review_frames": "all"}})
        with patch.object(Path, "is_file") as exists:
            self.assertIsNone(review_frame_path(session, {"name": "child.jpg", "image": None}))
        exists.assert_not_called()

    def test_missing_saved_jpeg_falls_back_to_source_video(self):
        session = SimpleNamespace(path=Path("review.json"), review_directory=Path("review"),
                                  document={"source": {"path": "video.mp4"},
                                            "processing": {"ocr_save_review_frames": "all"}})
        frame = {"name": "child.jpg", "image": "child.jpg", "timestamp": 2}
        container = MagicMock()
        container.__enter__.return_value = container
        container.streams.video = [SimpleNamespace(time_base=1)]
        picture = Mock(pts=2, time_base=1)
        picture.to_image.return_value = Image.new("RGB", (90, 55), "blue")
        container.decode.return_value = [picture]
        with patch.object(Path, "is_file", autospec=True, side_effect=lambda path: path == Path("video.mp4")), \
                patch("PIL.Image.open") as disk_open, \
                patch.dict("sys.modules", {"av": SimpleNamespace(open=Mock(return_value=container))}):
            self.assertEqual(frame_image(session, frame).getpixel((0, 0)), (0, 0, 255))
        disk_open.assert_not_called()

    def browser(self):
        browser = FrameReviewWindow.__new__(FrameReviewWindow)
        browser.window = Mock()
        browser.tree = Mock()
        browser.tree.winfo_height.return_value = 60
        browser.tree.identify_row.return_value = "child.jpg"
        browser.tree.prev.return_value = ""
        browser.tree.next.return_value = ""
        browser.frames = {"child.jpg": {"name": "child.jpg", "image": None, "timestamp": 1}}
        browser.session = SimpleNamespace(path=Path("review.json"), review_directory=Path("review"),
                                          document={"source": {"path": "video.mp4"}})
        browser._thumbnails = {}
        browser._thumbnail_job = None
        browser._thumbnail_futures = {}
        browser._thumbnail_failed = set()
        browser._thumbnail_executor = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(browser._thumbnail_executor.shutdown)
        return browser

    def test_no_jpeg_uses_same_source_frame_loader_as_large_preview(self):
        frame = {"name": "child.jpg", "image": None, "timestamp": 2}
        session = object()
        with patch("video_audio_translator.visual_transfer_ui.frame_image",
                   return_value=Image.new("RGB", (640, 360))) as loader:
            image = load_frame_thumbnail(session, frame)
        loader.assert_called_once_with(session, frame)
        self.assertEqual(image.size, (90, 51))

    def test_decode_runs_off_tk_thread_and_publishes_on_later_poll(self):
        browser = self.browser()
        browser.session.document["processing"] = {"ocr_save_review_frames": "none"}
        release = Event()
        self.addCleanup(release.set)
        threads = []

        def decode(session, frame):
            self.assertEqual(session.document["processing"]["ocr_save_review_frames"], "none")
            threads.append(get_ident())
            release.wait(3)
            return Image.new("RGB", (90, 51))

        with patch("video_audio_translator.visual_transfer_ui.frame_image", side_effect=decode), \
                patch("PIL.ImageTk.PhotoImage", return_value="photo") as photo:
            browser.load_thumbnails()
            photo.assert_not_called()
            self.assertIn("child.jpg", browser._thumbnail_futures)
            release.set()
            browser._thumbnail_futures["child.jpg"].result(timeout=3)
            browser.load_thumbnails()
            self.assertNotEqual(threads, [get_ident()])
            photo.assert_called_once()
            browser.tree.item.assert_called_with("child.jpg", image="photo")

    def test_prefetches_fifteen_displayed_neighbors_and_keeps_visible_first(self):
        browser = self.browser()
        names = [f"frame-{i}.jpg" for i in range(60)]
        browser.frames = {name: {"name": name, "timestamp": i} for i, name in enumerate(names)}
        browser.tree.identify_row.side_effect = [names[25], names[26], names[27]]
        browser.tree.prev.side_effect = lambda name: names[names.index(name)-1] if name != names[0] else ""
        browser.tree.next.side_effect = lambda name: names[names.index(name)+1] if name != names[-1] else ""
        executor = Mock()
        executor.submit.side_effect = lambda *args: Future()
        browser._thumbnail_executor = executor
        browser.load_thumbnails()
        submitted = [call.args[2]["name"] for call in executor.submit.call_args_list]
        self.assertEqual(submitted[:3], names[25:28])
        self.assertEqual(submitted[3:7], [names[24], names[28], names[23], names[29]])
        self.assertEqual(set(submitted), set(names[10:43]))
        # Completed prefetch remains cached as it enters the viewport; waiting
        # prefetch is reordered behind the new visible rows.
        cached = browser._thumbnail_futures[names[28]]
        cached.set_result(Image.new("RGB", (90, 51)))
        old_pending = browser._thumbnail_futures[names[42]]
        browser.tree.identify_row.side_effect = [names[26], names[27], names[28]]
        executor.submit.reset_mock()
        with patch("PIL.ImageTk.PhotoImage", return_value="prefetched"):
            browser.load_thumbnails()
        self.assertIn(names[28], browser._thumbnails)
        self.assertTrue(old_pending.cancelled())
        self.assertNotIn(names[10], browser._thumbnail_futures)
        self.assertIn(names[43], browser._thumbnail_futures)
        self.assertNotIn(names[28], [call.args[2]["name"] for call in executor.submit.call_args_list])

    def test_offscreen_and_refresh_results_cannot_publish_stale_images(self):
        browser = self.browser()
        stale = Future()
        stale.set_running_or_notify_cancel()
        browser._thumbnail_futures["old.jpg"] = stale
        browser.tree.identify_row.return_value = ""
        with patch("PIL.ImageTk.PhotoImage") as photo:
            browser.load_thumbnails()
            stale.set_result(Image.new("RGB", (90, 51)))
            browser.load_thumbnails()
            photo.assert_not_called()
        pending = Future()
        browser._thumbnail_futures["child.jpg"] = pending
        browser.clear_thumbnail_requests()
        self.assertTrue(pending.cancelled())
        self.assertFalse(browser._thumbnail_futures)


if __name__ == "__main__":
    unittest.main()
