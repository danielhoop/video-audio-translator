import base64
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from video_audio_translator.video_translation import digest
from video_audio_translator.visual_scan_workers import choose_saved_plan, join_scans, plan_ranges


def scan_part(start, text, *, scene_cuts=()):
    box = [10, 10, 40, 30]
    frame_times = (0, 29)
    track = {"id": "t-000001", "start": 0, "end": 30, "text": text, "language": "de",
             "bbox": box, "polygon": [[10, 10], [40, 10], [40, 30], [10, 30]],
             "confidence": .99, "line_count": 1, "rotation": 0, "enabled": True,
             "reviewed": False, "review_reasons": [], "suggestions": [],
             "review_frame": {"timestamp": 0},
             "observations": [{"timestamp": t, "bbox": box} for t in frame_times]}
    document = {"schema_version": "1.0", "kind": "visual-text", "stage": "ocr", "source_language": "de",
                "source": {"width": 1920, "height": 1080, "duration": 30,
                           "media_duration_seconds": 92, "time_origin": start + 2},
                "tracks": [track], "processing": {"stats": {"samples": 2}, "scene_cuts": list(scene_cuts), "interval": 1},
                "frame_ocr": {"frames": [{"id": f"f-{i}", "timestamp": t} for i, t in enumerate(frame_times, 1)]}}
    return document, {(start * 25, "1/25", 0, tuple(box)): {"text": text}}


class ScanBoundaryTests(unittest.TestCase):
    def test_resumes_later_worker_checkpoint_with_fewer_cpus(self):
        timeline = (0, 0, 60, 1, 60)
        saved_plan = plan_ranges(timeline, 4)
        requested_plan = plan_ranges(timeline, 2)
        part_key = digest(saved_plan[1])[:12]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            parts = root / "visuals.ocr-parts" / part_key
            parts.mkdir(parents=True)
            (parts / "part-1.ocr-scan.json.gz").write_text("broken", encoding="utf-8")
            document, _ = scan_part(15, "Worms")
            document["source"]["range_request"] = {"start": 15, "end": 30}
            identity = digest({"ocr": {"time_range": [15, 30]}, "scan_part": f"p{part_key}-002-", "scan_version": 1})
            from video_audio_translator.video_translation import save_ocr_scan
            save_ocr_scan(parts / "part-2.ocr-scan.json.gz", identity, document, {})
            with patch("video_audio_translator.visual_scan_workers.scan_timeline", return_value=timeline), \
                 patch("video_audio_translator.visual_scan_workers.available_logical_cpus", return_value=2), \
                 patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value="resume"):
                chosen = choose_saved_plan(SimpleNamespace(), None, root / "visuals.json",
                                           requested_plan, digest, {}, {}, root)
            self.assertEqual(chosen, saved_plan)

    def test_resume_prompt_selects_a_compatible_serial_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "visuals.json"
            checkpoint = Path(folder) / "visuals.ocr-scan.json.gz"
            checkpoint.touch()
            document, _ = scan_part(0, "Worms")
            document["source"]["time_range"] = {"start": 0}
            saved = {"identity": "serial", "document": document}
            plan = (0, [(0, 30), (30, 60)])
            args = SimpleNamespace(resume=True)
            identity = lambda candidate: "serial" if candidate is None else "parallel"
            with patch("video_audio_translator.video_translation.load_json", return_value=saved), \
                 patch("sys.stdin.isatty", return_value=True), \
                 patch("builtins.input", return_value="resume"):
                selected = choose_saved_plan(args, None, output, plan, identity, {}, {}, Path(folder))
            self.assertIsNone(selected)
            with patch("video_audio_translator.video_translation.load_json", return_value=saved), \
                 patch("sys.stdin.isatty", return_value=True), \
                 patch("builtins.input", return_value="start"):
                selected = choose_saved_plan(args, None, output, plan, identity, {}, {}, Path(folder))
            self.assertEqual(selected, plan)

    def test_labels_can_continue_across_several_parts_with_global_time_and_ids(self):
        document, evidence = join_scans(SimpleNamespace(range_from=2),
                                         [(2, 32), (32, 62), (62, 92)],
                                         [scan_part(start, "Worms") for start in (2, 32, 62)],
                                         {"probe_interval": .1, "max_geometry_drift": 10})
        self.assertEqual(document["source"]["time_origin"], 4)
        self.assertEqual(document["source"]["range_request"], {"start": 2, "end": None})
        self.assertEqual(document["source"]["duration"], 90)
        track, = document["tracks"]
        self.assertEqual((track["start"], track["end"]), (0, 90))
        self.assertEqual([o["timestamp"] for o in track["observations"]], [0, 29, 30, 59, 60, 89])
        self.assertEqual([f["id"] for f in document["frame_ocr"]["frames"]],
                         [f"f-{i:06d}" for i in range(1, 7)])
        self.assertEqual([key[2] for key in evidence], [0, 30, 60])
        self.assertEqual([b["joined_tracks"] for b in document["processing"]["ocr_scan"]["boundaries"]], [1, 1])

    def test_scene_cut_and_different_text_keep_their_tracks_separate(self):
        settings = {"probe_interval": .1, "max_geometry_drift": 10}
        for text, cuts in (("Mainz", ()), ("Worms", (0,))):
            with self.subTest(text=text, cuts=cuts):
                document, _ = join_scans(SimpleNamespace(), [(0, 30), (30, 60)],
                                         [scan_part(0, "Worms"), scan_part(30, text, scene_cuts=cuts)], settings)
                self.assertEqual([(t["id"], t["start"], t["end"]) for t in document["tracks"]],
                                 [("t-000001", 0, 30), ("t-000002", 30, 60)])

    def test_boundary_probes_detect_a_cut_between_workers(self):
        left, right = scan_part(0, "Worms"), scan_part(30, "Worms")
        left[0]["processing"]["edge_probes"] = [None, [29.92, [[2, 2], base64.b64encode(bytes(4))]]]
        right[0]["processing"]["edge_probes"] = [[0, [[2, 2], base64.b64encode(bytes([255]) * 4)]], None]
        document, _ = join_scans(SimpleNamespace(), [(0, 30), (30, 60)], [left, right],
                                 {"probe_interval": .1, "max_geometry_drift": 10, "scene_threshold": .25})
        self.assertEqual(document["processing"]["scene_cuts"], [30])
        self.assertEqual(len(document["tracks"]), 2)
        self.assertNotIn("edge_probes", document["processing"])
