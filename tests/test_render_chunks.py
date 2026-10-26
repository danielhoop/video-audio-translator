"""Real independent-encoder boundary checks, including lossless picture parity."""

import copy
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import test_video_translation as samples
from video_audio_translator.visual_text import DEFAULTS
from video_audio_translator.render_chunks import chunk_plan


class ChunkPlanTests(unittest.TestCase):
    def test_balance_long_movies_and_limit_preview_workers(self):
        self.assertEqual(chunk_plan(10212.8, 4), (4, 86))
        self.assertEqual(chunk_plan(30, 4), (4, 12))
        self.assertEqual(chunk_plan(4, 15), (2, 2))
        self.assertEqual(chunk_plan(.01, 15), (1, 1))
        self.assertEqual(chunk_plan(4, 4, 7), (4, 7))

    def test_invalid_plans_fail_before_spawning(self):
        for duration, workers, count in ((0, 4, None), (float("inf"), 4, None),
                                         (4, 0, None), (4, 4, 0), (4, 4, True)):
            with self.subTest(duration=duration, workers=workers, count=count), self.assertRaises(ValueError):
                chunk_plan(duration, workers, count)


@unittest.skipUnless(samples.MEDIA_AVAILABLE, "Media dependencies unavailable")
class ChunkRenderTests(unittest.TestCase):
    def setUp(self):
        self.sample = samples.MediaTests()
        self.sample.setUp()
        self.addCleanup(self.sample.doCleanups)
        self.addCleanup(self.sample.tearDown)
        self.sample.create_media()

    def render(self, document, chunks, ranged=False):
        import av
        from video_audio_translator.visual_render import render_video
        args = self.sample.args
        args.translated_audio, args.audio_stream = self.sample.audio, 0
        args.render_threads = 2 if chunks else 1
        args._render_chunk_count = getattr(self, "chunk_count", 7)
        if getattr(self, "default_route", False):
            vars(args).pop("_render_chunks", None)
        else:
            args._render_chunks = chunks
        selection = document["source"].get("time_range", {"start": .137, "end": 2.971})
        args.range_from, args.range_to = (selection["start"], selection["end"]) if ranged else (0, None)
        destination = self.sample.root / f"{chunks}-{ranged}.mp4"
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            render_video(args, self.sample.media, destination, document, {**DEFAULTS, "crf": getattr(self, "crf", 0)})
        with av.open(str(destination)) as container:
            frames = [(frame.pts * frame.time_base, frame.to_ndarray(format="rgb24"))
                      for frame in container.decode(video=0)]
        with av.open(str(destination)) as container:
            audio = [(packet.stream.index, packet.pts * packet.time_base,
                      packet.dts * packet.time_base, bytes(packet))
                     for packet in container.demux(audio=0) if packet.size]
        with av.open(str(destination)) as container:
            retained = [(packet.pts * packet.time_base, bytes(packet))
                        for packet in container.demux(audio=1) if packet.size]
        report = json.loads(destination.with_suffix(".render.json").read_text())
        self.assertFalse(list(self.sample.root.glob("visual-chunks-*")))
        return frames, audio, retained, report

    def assert_parity(self, document, ranged=False):
        import numpy as np
        before = copy.deepcopy(document)
        serial, chunks = self.render(document, False, ranged), self.render(document, True, ranged)
        self.assertEqual(len(serial[0]), len(chunks[0]))
        for (timestamp, picture), (expected_time, expected_picture) in zip(chunks[0], serial[0]):
            self.assertEqual(timestamp, expected_time)
            np.testing.assert_array_equal(picture, expected_picture)
        self.assertEqual(chunks[1:3], serial[1:3])
        for field in ("tracks", "text_motion", "overlap_layouts", "frames"):
            self.assertEqual(chunks[3][field], serial[3][field], field)
        self.assertEqual(chunks[3]["render_parallelism"], "chunks")
        self.assertEqual(document, before)
        return chunks[3]

    def test_chunk_boundaries_preserve_sampled_colors_hidden_spans_and_manual_geometry(self):
        document = self.sample.document()
        track = document["tracks"][0]
        track.update(sample_background=True, end=4, hidden_spans=[{"start": 1.03, "end": 1.91}])
        manual = copy.deepcopy(track)
        manual.update(id="manual", manual_created=True, bbox=[100, 100, 250, 145],
                      polygon=[[100,100],[250,100],[250,145],[100,145]], translated_text="Manual label",
                      hidden_spans=[], display_spans=[{"start": .37, "end": 3.53}])
        disabled = copy.deepcopy(track)
        disabled.update(id="excluded", enabled=False)
        document["tracks"].extend([manual, disabled])
        self.assert_parity(document)

    def test_non_frame_aligned_range_keeps_original_frame_ownership_and_audio(self):
        document = self.sample.document()
        document["source"].update(time_origin=2.137, duration=2.834,
                                  time_range={"start": .137, "end": 2.971})
        document["tracks"][0].update(start=0, end=2.834)
        self.assert_parity(document, ranged=True)

    def test_motion_across_chunk_boundaries_keeps_the_global_timeline(self):
        document = self.sample.document()
        track = document["tracks"][0]
        track.update(end=4, observations=[
            {"timestamp": timestamp, "sample_image": f"f-{index}.jpg", "raw_text": track["raw_text"],
             "bbox": [x, 58, x + 178, 98]}
            for index, (timestamp, x) in enumerate(((0, 32), (.91, 55), (2.13, 105), (3.57, 60)))])
        report = self.assert_parity(document)
        self.assertTrue(report["text_motion"])

    def test_worker_encoder_failure_cleans_chunks_without_publishing(self):
        from video_audio_translator.visual_render import render_video
        args = self.sample.args
        args._render_chunks, args.render_threads = True, 2
        destination = self.sample.root / "failed.mp4"
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(ValueError):
            render_video(args, self.sample.media, destination, self.sample.document(),
                         {**DEFAULTS, "preset": "invalid-preset"})
        self.assertFalse(destination.exists())
        self.assertFalse(destination.with_suffix(".render.json").exists())
        self.assertFalse(list(self.sample.root.glob("visual-chunks-*")))
        self.assertEqual(sorted(path.name for path in self.sample.root.iterdir()), ["narration.m4a", "source.mp4"])

    def test_default_multiworker_route_and_empty_first_chunk_match_serial(self):
        document = self.sample.document()
        document["tracks"][0]["start"] = 2.1
        self.default_route = True
        report = self.assert_parity(document)
        self.assertEqual(report["frames"], 100)
        self.assertEqual(sum(chunk["frames"] for chunk in report["chunks"]), 100)

    def test_range_with_anchors_outside_window_matches_full_movie_pictures(self):
        import numpy as np
        from video_audio_translator.text_mux import select_visual_range
        document = self.sample.document()
        track = document["tracks"][0]
        track.update(end=4, hidden_spans=[{"start": 1.5, "end": 1.9}], observations=[
            {"timestamp": timestamp, "sample_image": f"f-{index}.jpg", "raw_text": track["raw_text"],
             "bbox": [x, 58, x + 178, 98]}
            for index, (timestamp, x) in enumerate(((0, 32), (1, 60), (3.5, 105)))])
        full = self.render(document, False)[0]
        args = self.sample.args
        args.range_from, args.range_to = 1.137, 2.971
        selected = select_visual_range(document, args, 4)
        self.assert_parity(selected, ranged=True)
        pictures = self.render(selected, True, ranged=True)[0]
        expected = [pixels for stamp, pixels in full if 3.137 <= float(stamp) < 4.971]
        self.assertEqual(len(pictures), len(expected))
        for (_, actual), reference in zip(pictures, expected):
            np.testing.assert_array_equal(actual, reference)

    def test_coarse_input_clock_uses_same_range_rounding_as_serial(self):
        self.sample.media = self.sample.root / "coarse.mkv"
        self.sample.create_media()
        document = self.sample.document()
        document["source"].update(time_origin=2.13737, duration=2.834,
                                  time_range={"start": .13737, "end": 2.97137})
        document["tracks"][0].update(start=0, end=2.834)
        self.assert_parity(document, ranged=True)

    def test_cancellation_stops_workers_and_removes_staged_files(self):
        from video_audio_translator.visual_render import render_video
        args = self.sample.args
        args.render_threads = 2
        destination = self.sample.root / "cancelled.mp4"
        with patch("video_audio_translator.visual_render.VideoProgress.update", side_effect=KeyboardInterrupt), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            render_video(args, self.sample.media, destination, self.sample.document(), DEFAULTS)
        self.assertEqual(sorted(path.name for path in self.sample.root.iterdir()), ["narration.m4a", "source.mp4"])

    def test_final_mux_failure_preserves_existing_outputs_and_removes_chunks(self):
        from video_audio_translator.visual_render import render_video
        args = self.sample.args
        args.render_threads = 2
        destination = self.sample.root / "existing.mp4"
        report = destination.with_suffix(".render.json")
        destination.write_bytes(b"existing video")
        report.write_bytes(b"existing report")
        with patch("video_audio_translator.render_chunks.chunk_packets", side_effect=OSError("simulated mux failure")), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaisesRegex(OSError, "simulated mux failure"):
            render_video(args, self.sample.media, destination, self.sample.document(), DEFAULTS)
        self.assertEqual(destination.read_bytes(), b"existing video")
        self.assertEqual(report.read_bytes(), b"existing report")
        self.assertFalse(list(self.sample.root.glob("visual-chunks-*")))
        self.assertEqual(len(list(self.sample.root.iterdir())), 4)

    def assert_b_frame_timestamps(self, path, expected_frames):
        import av
        with av.open(str(path)) as container:
            frames = list(container.decode(video=0))
            self.assertEqual(len(frames), expected_frames)
            self.assertIn(av.video.frame.PictureType.B, [frame.pict_type for frame in frames])
        with av.open(str(path)) as container:
            packets = [packet for packet in container.demux(video=0) if packet.size]
            self.assertEqual(len(packets), expected_frames)
            dts = [packet.dts * packet.time_base for packet in packets]
            self.assertTrue(all(a < b for a, b in zip(dts, dts[1:])))
            self.assertTrue(all(packet.dts <= packet.pts for packet in packets))
            self.assertTrue(any(packet.dts != packet.pts for packet in packets))
            return {packet.pts * packet.time_base for packet in packets if packet.is_keyframe}

    def test_real_b_frames_preserve_boundary_frames_and_both_audio_tracks(self):
        from pathlib import Path
        self.crf = 20  # x264 lossless mode does not exercise B-frame reordering.
        document = self.sample.document()
        serial, chunks = self.render(document, False), self.render(document, True)
        self.assertEqual([stamp for stamp, _ in serial[0]], [stamp for stamp, _ in chunks[0]])
        self.assertEqual(serial[1:3], chunks[1:3])
        report = chunks[3]
        self.assertTrue(report["b_frames_enabled"])
        self.assertGreater(report["decode_reorder_frames"], 0)
        keyframes = self.assert_b_frame_timestamps(Path(report["video"]), 100)
        for chunk in report["chunks"]:
            first = next(stamp for stamp, _ in chunks[0] if float(stamp) >= 2 + chunk["start"] - 1e-9)
            self.assertIn(first, keyframes)

    def test_b_frames_with_single_frame_final_chunk_keep_decode_clock_monotonic(self):
        from pathlib import Path
        self.crf, self.chunk_count = 20, 33
        document = self.sample.document()
        document["source"]["duration"] = 4.08
        serial, chunks = self.render(document, False), self.render(document, True)
        self.assertEqual([stamp for stamp, _ in serial[0]], [stamp for stamp, _ in chunks[0]])
        self.assertEqual(serial[1:3], chunks[1:3])
        nonempty = [chunk for chunk in chunks[3]["chunks"] if chunk["frames"]]
        self.assertEqual(nonempty[-1]["frames"], 1)
        self.assertEqual(nonempty[-1]["decode_reorder_frames"], 0)
        self.assertGreater(chunks[3]["decode_reorder_frames"], 0)
        self.assert_b_frame_timestamps(Path(chunks[3]["video"]), 100)

    def test_variable_frame_rate_b_frames_preserve_presentation_clock(self):
        import av
        import numpy as np
        from fractions import Fraction
        from video_audio_translator.visual_render import render_video
        self.sample.media = self.sample.root / "vfr.mkv"
        timestamps = [2000]
        for index in range(1, 80):
            timestamps.append(timestamps[-1] + (20, 40, 80, 120)[index % 4])
        with av.open(str(self.sample.media), "w") as output:
            stream = output.add_stream("libx264", rate=25)
            stream.width, stream.height, stream.pix_fmt = 320, 180, "yuv420p"
            stream.time_base = stream.codec_context.time_base = Fraction(1, 1000)
            stream.options = {"crf": "0"}
            for index, stamp in enumerate(timestamps):
                frame = av.VideoFrame.from_ndarray(np.full((180, 320, 3), 200+index % 30, dtype=np.uint8), format="rgb24")
                frame.pts, frame.time_base = stamp, Fraction(1, 1000)
                for packet in stream.encode(frame):
                    output.mux(packet)
            for packet in stream.encode():
                output.mux(packet)
        document = self.sample.document()
        document["source"]["duration"] = (timestamps[-1]-2000+40)/1000
        args = self.sample.args
        args.translated_audio, args._render_chunk_count = None, 11
        results = []
        for workers in (1, 2):
            args.render_threads = workers
            destination = self.sample.root / f"vfr-{workers}.mp4"
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                render_video(args, self.sample.media, destination, document, {**DEFAULTS, "crf": 20})
            with av.open(str(destination)) as container:
                results.append([frame.pts * frame.time_base for frame in container.decode(video=0)])
        self.assertEqual(results[0], results[1])
        self.assert_b_frame_timestamps(destination, 80)


if __name__ == "__main__":
    unittest.main()
