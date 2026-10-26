import unittest
from fractions import Fraction
from multiprocessing import shared_memory
from unittest.mock import Mock, patch

from video_audio_translator.render_processes import process_render_frames
from video_audio_translator.visual_motion import TextMotion


class RenderProcessTests(unittest.TestCase):
    def context(self):
        return dict(tracks={}, layouts={}, patches={}, dimensions=(16, 16), settings={}, font=None,
                    motion=TextMotion({"tracks": [], "source": {"width": 16, "height": 16}}), workers=2)

    def jobs(self, active=False):
        import av
        import numpy as np
        for index in range(20):
            frame = av.VideoFrame.from_ndarray(np.zeros((16, 16, 3), dtype=np.uint8), format="rgb24")
            frame.pts, frame.time_base = index, Fraction(1, 25)
            yield frame, index / 25, [(0, 1, None, None, "missing")] if active else []

    def test_worker_failure_releases_shared_memory(self):
        factory = shared_memory.SharedMemory
        names = []
        def allocate(*args, **kwargs):
            memory = factory(*args, **kwargs)
            names.append(memory.name)
            return memory
        with patch("video_audio_translator.render_processes.shared_memory.SharedMemory", side_effect=allocate):
            with self.assertRaises(KeyError):
                list(process_render_frames(self.jobs(active=True), self.context(), 2, Mock(), Fraction(0), False, 25))
        self.assertEqual(len(names), 1)
        with self.assertRaises(FileNotFoundError):
            factory(name=names[0])

    def test_early_close_stops_prefetch_and_releases_resources(self):
        consumed = []
        def jobs():
            for job in self.jobs():
                consumed.append(job)
                yield job
        iterator = process_render_frames(jobs(), self.context(), 2, Mock(), Fraction(0), False, 25)
        frame, _, _, _ = next(iterator)
        self.assertEqual(frame.pts, 0)
        self.assertEqual(len(consumed), 4)
        iterator.close()
        self.assertEqual(len(consumed), 4)
