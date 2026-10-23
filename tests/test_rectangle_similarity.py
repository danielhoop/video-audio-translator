import unittest

from video_audio_translator.visual_transfer import similar_rectangle_frames, frames_for_transfer
from test_visual_transfer import fixture


def frame(name, boxes, size=(1000,500)):
    return dict(name=name, rectangles=boxes, image_size=size, timestamp=0)


class RectangleSimilarityTests(unittest.TestCase):
    def test_single_uses_mean_and_normalized_image_axes(self):
        source = frame("source", [[100,100,200,200]])
        candidate = frame("candidate", [[140,100,240,200]])
        self.assertEqual(len(similar_rectangle_frames(source,[candidate])),1)
        self.assertEqual(similar_rectangle_frames(source,[candidate],2),[])
        scaled = frame("scaled", [[200,200,400,400]], (2000,1000))
        self.assertEqual(len(similar_rectangle_frames(source,[scaled])),1)

    def test_eight_corner_axis_average_with_unequal_offsets(self):
        # Corner-axis percentages: (1,2), (3,2), (3,6), (1,6); mean = 3.
        source = frame("source", [[0,0,100,100]])
        target = frame("target", [[10,10,130,130]])
        self.assertEqual(similar_rectangle_frames(source,[target],3),[])
        result = similar_rectangle_frames(source,[target],3.01)
        self.assertAlmostEqual(result[0]["distance_percent"],3)
        # The same rectangle has the same result in a multi-rectangle layout.
        source["rectangles"].append([700,300,800,400])
        target["rectangles"].append([700,300,800,400])
        self.assertEqual(similar_rectangle_frames(source,[target],3,count_threshold=0),[])
        result = similar_rectangle_frames(source,[target],3.01,count_threshold=0)
        self.assertAlmostEqual(result[0]["distance_percent"],1.5)

    def test_count_tolerance_includes_twenty_percent_and_requires_eighty_percent_matches(self):
        boxes = [[i*150,20,i*150+50,60] for i in range(5)]
        source = frame("source",boxes)
        self.assertEqual(len(similar_rectangle_frames(source,[frame("four",boxes[:4])])),1)
        self.assertEqual(similar_rectangle_frames(source,[frame("three",boxes[:3])]),[])
        bad = boxes[:3]+[[900,400,950,450]]
        self.assertEqual(similar_rectangle_frames(source,[frame("bad",bad)]),[])

    def test_multiple_uses_mean_corner_difference_and_unique_matches(self):
        source = frame("source",[[0,0,100,100],[0,0,100,100]])
        target = frame("target",[[0,0,100,100],[500,0,600,100]])
        self.assertEqual(similar_rectangle_frames(source,[target]),[])
        source = frame("source",[[100,100,200,200],[400,100,500,200]])
        target = frame("target",[[140,100,200,200],[440,100,500,200]])
        self.assertEqual(similar_rectangle_frames(source,[target],1),[])
        matches = similar_rectangle_frames(source,[target])
        self.assertEqual(len(matches),1)
        self.assertAlmostEqual(matches[0]["distance_percent"],1)

    def test_reordered_rectangles_match_and_source_or_empty_does_not(self):
        boxes = [[100,100,200,200],[400,100,500,200]]
        source = frame("source", boxes)
        self.assertEqual(len(similar_rectangle_frames(source,[source,frame("reverse",boxes[::-1])])),1)
        self.assertEqual(similar_rectangle_frames(frame("empty",[]),[source]),[])

    def test_observation_geometry_includes_disabled_regions(self):
        data = fixture()
        data["tracks"][0]["observations"][0]["bbox"] = [1,2,3,4]
        source = frames_for_transfer(data)[0]
        self.assertEqual(source["rectangles"][0],[1,2,3,4])
        self.assertEqual(len(source["rectangles"]),2)

    def test_invalid_thresholds(self):
        for value in (-1,101,float("nan"),float("inf")):
            with self.assertRaises(ValueError):
                similar_rectangle_frames(frame("empty",[]),[],value)


class SynthesisNamingTests(unittest.TestCase):
    def test_default_audio_report_and_clip_stems_exclude_voice(self):
        from pathlib import Path
        from video_audio_translator.synthesis import synthesis_paths
        source = Path("media/movie.en.json")
        for voice in ("am_liam","am_liam+am_michael"):
            audio,report = synthesis_paths(source,None,"kokoro",voice,False)
            self.assertEqual(audio,Path("media/movie.en.voices.m4a"))
            self.assertEqual(report,Path("media/movie.en.voices.json"))
            self.assertEqual(audio.stem+".clips","movie.en.voices.clips")
        self.assertEqual(synthesis_paths(source,None,"kokoro","liam",True)[0].name,
                         "movie.en.voices.preview.m4a")
