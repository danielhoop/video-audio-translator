"""A surviving fragment must not extend the rest of a merged label."""

import copy
import unittest
from types import SimpleNamespace

from test_visual_transfer import fixture
from video_audio_translator.visual_merge_cli import auto_merge_document
from video_audio_translator.visual_merge import split_region
from video_audio_translator.visual_merge_timing import partition_merge_timing
from video_audio_translator.visual_timeline import active_at


def changing_labels():
    data = fixture()
    template = data["tracks"][0]
    tracks = []
    for identifier, text, start, end, box in (
        ("first", "First caption", 0, 1, [0, 25, 160, 50]),
        ("shared", "10,000", 0, 3, [40, 0, 100, 20]),
        ("second", "Second caption", 1, 2, [0, 25, 160, 50])):
        track = copy.deepcopy(template)
        track.update(id=identifier, text=text, raw_text=text, start=start, end=end, bbox=box,
                     reviewed=False,
                     polygon=[[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]],
                     observations=[{"timestamp": stamp, "sample_image": f"sample-{stamp+1:06d}.jpg",
                                    "raw_text": text, "bbox": box} for stamp in range(start, end)],
                     review_image=f"sample-{start+1:06d}.jpg",
                     review_frame={"timestamp": start, "image": f"sample-{start+1:06d}.jpg"})
        tracks.append(track)
        track.pop("review_status", None)
    data["tracks"] = tracks
    return data


class MergeTimingTests(unittest.TestCase):
    def args(self):
        return SimpleNamespace(config_path=None, auto_merge=True, merge_horizontal_overlap="20px",
                               merge_vertical_overlap="-5px", merge_dictionary_check=False)

    def visible(self, data, stamp):
        return [track for track in data["tracks"] if track.get("enabled", True) and active_at(track, stamp)]

    def test_long_lived_fragment_joins_each_caption_without_duplicate_or_text_loss(self):
        data = changing_labels()
        original = copy.deepcopy(data)
        result = auto_merge_document(data, self.args())
        for stamp, caption in ((.5, "First caption"), (1.5, "Second caption")):
            visible = self.visible(result, stamp)
            self.assertEqual(len(visible), 1)
            self.assertIn(caption, visible[0]["text"])
            self.assertIn("10,000", visible[0]["text"])
        self.assertEqual([track["text"] for track in self.visible(result, 2.5)], ["10,000"])
        self.assertEqual(data, original)
        self.assertEqual(auto_merge_document(result, self.args())["tracks"], result["tracks"])

    def test_splitting_one_merge_does_not_resurrect_another_windows_fragments(self):
        result = auto_merge_document(changing_labels(), self.args())
        first = self.visible(result, .5)[0]
        second = copy.deepcopy(self.visible(result, 1.5))
        split, _, _ = split_region(result, first["id"])
        self.assertEqual({track["text"] for track in self.visible(split, .5)}, {"First caption", "10,000"})
        self.assertEqual(self.visible(split, 1.5), second)
        self.assertEqual([track["text"] for track in self.visible(split, 2.5)], ["10,000"])

    def test_fragment_uses_its_own_sample_geometry_for_adjacent_merges(self):
        data = changing_labels()
        # Like the reported sample: the common number moved down three pixels,
        # so its earlier box no longer reaches the following caption's gap limit.
        shared, following = data["tracks"][1:]
        shared["observations"][1]["bbox"] = [40, 3, 100, 23]
        following.update(bbox=[0, 28, 160, 53], polygon=[[0, 28], [160, 28], [160, 53], [0, 53]])
        following["observations"][0]["bbox"] = following["bbox"]
        result = auto_merge_document(data, self.args())
        visible = self.visible(result, 1.5)
        self.assertEqual(len(visible), 1)
        self.assertIn("10,000", visible[0]["text"])
        self.assertIn("Second caption", visible[0]["text"])

    def test_spatially_unrelated_long_track_is_not_partitioned(self):
        data = changing_labels()
        unrelated = copy.deepcopy(data["tracks"][1])
        unrelated.update(id="unrelated", bbox=[300, 100, 380, 130],
                         polygon=[[300, 100], [380, 100], [380, 130], [300, 130]])
        for observation in unrelated["observations"]:
            observation["bbox"] = unrelated["bbox"]
        data["tracks"].append(unrelated)
        result = partition_merge_timing(data)
        self.assertIs(next(track for track in result["tracks"] if track["id"] == "unrelated"), unrelated)

    def test_matching_lifetimes_need_no_partition_and_hidden_gaps_are_preserved(self):
        data = changing_labels()
        data["tracks"] = data["tracks"][:2]
        data["tracks"][1]["end"] = 1
        self.assertIs(partition_merge_timing(data), data)
        data = changing_labels()
        data["tracks"][1]["hidden_spans"] = [{"start": 1, "end": 2}]
        result = auto_merge_document(data, self.args())
        self.assertEqual([track["text"] for track in self.visible(result, 1.5)], ["Second caption"])
        self.assertEqual([track["text"] for track in self.visible(result, 2.5)], ["10,000"])


if __name__ == "__main__":
    unittest.main()
