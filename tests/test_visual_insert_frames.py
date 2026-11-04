import copy
import json
import tempfile
import unittest
from pathlib import Path
from fractions import Fraction

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_insert_frames import add_midpoints, between_frame, finish_insertion
from video_audio_translator.visual_review import ReviewSession, frame_index
from video_audio_translator.visual_timeline import frame_window, active_at


def locate(document, left, right, existing):
    timestamp = (left["timestamp"] + right["timestamp"]) / 2
    return dict(timestamp=timestamp, pts=round(timestamp*1000), time_base="1/1000")


def fresh_for(expanded, additions):
    fresh = copy.deepcopy(expanded)
    frames = frame_index(expanded)
    chosen = [frame for frame in frames if frame["name"] in additions]
    fresh["tracks"] = []
    fresh["processing"]["visual_review"] = {}
    fresh["frame_ocr"]["frames"] = [frame for frame in fresh["frame_ocr"]["frames"] if frame["image"] in additions]
    for index, frame in enumerate(chosen):
        track = copy.deepcopy(expanded["tracks"][0])
        start, end = frame_window(expanded, frames, frame["name"])
        track.update(id=f"t-{index+1:06d}", start=start, end=end, text="Fresh intermediate", raw_text="Fresh intermediate",
                     reviewed=False, review_image=frame["name"], review_frame=dict(timestamp=start, image=frame["name"]),
                     observations=[dict(timestamp=start, sample_image=frame["name"], raw_text="Fresh intermediate", bbox=track["bbox"])])
        fresh["tracks"].append(track)
    return fresh


class InsertFramesTests(unittest.TestCase):
    def test_midpoints_preserve_endpoints_and_undo_removes_whole_insertion(self):
        original = family_document()
        snapshot = copy.deepcopy(original)
        selected = [name(1), name(2), name(3)]
        expanded, additions = add_midpoints(original, selected, locate=locate)
        self.assertEqual(len(additions), 2)
        self.assertEqual([frame["timestamp"] for frame in frame_index(expanded) if frame["name"] in additions], [.5, 1.5])
        result, undo = finish_insertion(original, expanded, selected, additions, fresh_for(expanded, additions))
        self.assertEqual(original, snapshot)
        for before in original["tracks"]:
            after = next(track for track in result["tracks"] if track["id"] == before["id"])
            self.assertEqual(after["text"], before["text"])
            self.assertEqual(after["bbox"], before["bbox"])
            if before["start"] >= 3:
                self.assertEqual(after, before)
        self.assertFalse(active_at(result["tracks"][0], .75))
        self.assertTrue(any(active_at(track, .75) for track in result["tracks"] if track.get("rerun_ocr")))
        for record in result["frame_ocr"]["frames"]:
            if record["image"] in additions:
                self.assertIn("inserted_between", record)
        groups = result["processing"]["visual_review"]["similar_frame_groups"]
        members = [{group["parent_frame"], *group["child_frames"]} for group in groups]
        # New OCR reads different text at identical coordinates. It must form
        # its own family rather than join the unchanged endpoint labels.
        self.assertIn(set(selected), members)
        self.assertIn(set(additions), members)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "visual.json"
            path.write_text(json.dumps(original), encoding="utf-8")
            session = ReviewSession(path)
            session.commit_family_update(result, undo)
            session.undo()
            self.assertEqual(session.document, original)

    def test_insufficient_selection_and_no_available_samples(self):
        original = family_document()
        with self.assertRaisesRegex(ValueError, "at least two"):
            add_midpoints(original, [name(1)], locate=locate)
        with self.assertRaisesRegex(ValueError, "No unused"):
            add_midpoints(original, [name(1), name(2)], locate=lambda *args: None)

    def test_real_video_midpoint_is_an_unused_native_frame(self):
        import av
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            media = Path(folder) / "source.mkv"
            with av.open(str(media), "w") as output:
                stream = output.add_stream("ffv1", rate=2)
                stream.width, stream.height, stream.pix_fmt = 500, 200, "yuv420p"
                for index in range(6):
                    picture = av.VideoFrame.from_image(Image.new("RGB", (500, 200), "gray"))
                    picture.pts, picture.time_base = index, Fraction(1, 2)
                    output.mux(stream.encode(picture))
                output.mux(stream.encode())
            document = family_document()
            document["source"]["path"] = str(media)
            frames = frame_index(document)
            record = between_frame(document, frames[0], frames[1], {0, 1})
            self.assertEqual(record["timestamp"], .5)
            self.assertIsNone(between_frame(document, frames[0], frames[1], {0, .5, 1}))


if __name__ == "__main__":
    unittest.main()
