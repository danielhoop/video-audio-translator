import copy
import math
import unittest
from collections import OrderedDict
from unittest.mock import patch

from PIL import Image

from test_visual_transfer import fixture
from video_audio_translator.visual_motion import TextMotion
from video_audio_translator.visual_render import FramePainter, frame_sampled_tracks
from video_audio_translator.visual_overlap import compose_patches, arrange_boxes
from video_audio_translator.visual_text import DEFAULTS


class StaticFrameReuseTests(unittest.TestCase):
    def motion_document(self):
        data = fixture()
        data["source"]["duration"] = 4
        data["tracks"] = [data["tracks"][0]]
        track = data["tracks"][0]
        track.update(text="Label", raw_text="Label", translated_text="Label", end=4, sample_background=True)
        track["review_frame"], track["review_image"] = {"timestamp": 0, "image": "f-0.jpg"}, "f-0.jpg"
        track["observations"] = [dict(timestamp=t, sample_image=f"f-{t}.jpg", raw_text="Label", bbox=[x,20,x+80,50])
                                 for t, x in ((0,10), (1,10), (2,20), (3,20))]
        return data

    def test_static_positions_reused_until_motion_starts_and_after_it_ends(self):
        document = self.motion_document()
        track = document["tracks"][0]
        motion = TextMotion(document)
        self.assertEqual(motion.static_until(track, .2), 1)
        self.assertEqual(motion.static_until(track, 1.2), 1.2)
        self.assertEqual(motion.static_until(track, 2.2), math.inf)
        layout = dict(bbox=[10,20,90,50], font_size=12, background=[0,0,0])
        painter = FramePainter({track["id"]: track}, {track["id"]: layout},
                               {track["id"]: (Image.new("RGB", (80,30)), (10,20))},
                               (500,200), DEFAULTS, None, motion, 1)
        with patch.object(motion, "move", wraps=motion.move) as move, \
                patch("video_audio_translator.visual_render.make_patch", return_value=(Image.new("RGB", (80,30)), (10,20), layout)), \
                patch("video_audio_translator.visual_render.frame_sampled_tracks", wraps=frame_sampled_tracks) as sample:
            for timestamp in (.2, .4, 1.2, 1.3, 2.2, 2.4):
                painter.paint(Image.new("RGB", (500,200), "white"), timestamp, [track["id"]])
            self.assertEqual(move.call_count, 4)
            self.assertEqual(sample.call_count, 6)
            self.assertEqual(painter.geometry_reuses, 2)

    def test_identical_geometry_reuses_layout_across_new_region_ids(self):
        prepared = [{"id": identifier, "patch": Image.new("RGB", (30,20), "white"),
                     "layout": {"bbox": box, "font_size": 12, "background": [0,0,0]}}
                    for identifier, box in (("a", [10,10,40,30]), ("b", [20,15,50,35]))]
        cache = OrderedDict()
        with patch("video_audio_translator.visual_overlap.arrange_boxes", wraps=arrange_boxes) as arrange:
            first, _ = compose_patches(Image.new("RGB", (100,100)), prepared, (100,100), 5, layout_cache=cache)
            renamed = [dict(item, id="new-"+item["id"]) for item in prepared]
            second, diagnostics = compose_patches(Image.new("RGB", (100,100)), renamed, (100,100), 5, layout_cache=cache)
            self.assertEqual(arrange.call_count, 1)
            self.assertEqual(first.tobytes(), second.tobytes())
            self.assertEqual([item["id"] for item in diagnostics["placements"]], ["new-a", "new-b"])

    def test_group_cache_reuses_geometry_but_resamples_backgrounds(self):
        document = self.motion_document()
        a = document["tracks"][0]
        b = dict(copy.deepcopy(a), id="b", bbox=[20,20,100,50], polygon=[[20,20],[100,20],[100,50],[20,50]])
        cache = OrderedDict()
        first = frame_sampled_tracks([a,b], Image.new("RGB", (500,200), "white"), (500,200), DEFAULTS, group_cache=cache)
        changed = [dict(a, id="new-a"), dict(b, id="new-b")]
        second = frame_sampled_tracks(changed, Image.new("RGB", (500,200), "black"), (500,200), DEFAULTS, group_cache=cache)
        self.assertEqual(len(cache), 1)
        self.assertEqual(first["s1"]["style"]["background"], [255,255,255])
        self.assertEqual(second["new-a"]["style"]["background"], [0,0,0])
