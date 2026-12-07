"""A surviving fragment must not extend the rest of a merged label."""

import copy
import io
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest.mock import patch

from test_visual_transfer import fixture
from video_audio_translator.visual_merge_cli import auto_merge_document
from video_audio_translator.visual_merge import split_region
from video_audio_translator.visual_merge_timing import partition_merge_timing, suppress_unsampled_fragments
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
    def test_six_stable_samples_plan_one_layout_and_use_earliest_matching_crop(self):
        from video_audio_translator.visual_auto_merge import AutoMergePlan

        data = changing_labels()
        data['tracks'] = data['tracks'][:2]
        data['source']['duration'] = 16
        for track in data['tracks']:
            track.update(start=10, end=16, review_image='sample-10.jpg',
                         review_frame={'timestamp': 10, 'image': 'sample-10.jpg'})
            track['observations'] = [dict(track['observations'][0], timestamp=t, sample_image=f'sample-{t}.jpg')
                                     for t in range(10, 16)]
        box = (0, 0, 160, 50)
        evidence = {(None, 'None', t, box): {'text': f'Crop at {t}', 'confidence': .98} for t in (15, 12)}
        evidence[None, 'None', 10, (1, 0, 160, 50)] = {'text': 'Wrong rectangle'}
        with patch('video_audio_translator.visual_merge_workers.AutoMergePlan', wraps=AutoMergePlan) as plan, \
                patch('video_audio_translator.visual_transfer_ui.original_frame_image',
                      side_effect=AssertionError('Fresh merge opened the video')):
            result = auto_merge_document(data, self.args(), merge_results=evidence)
        plan.assert_called_once()
        self.assertEqual([frame['timestamp'] for frame in plan.call_args.kwargs['frames']], [10])
        merged, = [track for track in result['tracks'] if track.get('merged_from')]
        self.assertEqual(merged['display_spans'], [{'start': 10, 'end': 16}])
        self.assertEqual(merged['text'], 'Crop at 12')
        self.assertEqual(merged['review_frame']['timestamp'], 12)
        self.assertFalse({'track_ids', 'raw_texts'} & merged['review_frame'].keys())
        for t, observation in zip(range(10, 16), merged['observations'], strict=True):
            self.assertEqual((observation['timestamp'], observation['sample_image']), (t, f'sample-{t}.jpg'))
            self.assertEqual(observation['raw_text'], '10,000 First caption')

    def test_earliest_matching_crop_can_come_from_a_different_layout(self):
        from video_audio_translator.visual_merge_workers import merge_fresh_tracks

        data = changing_labels()
        data['processing']['visual_review'] = {'merge_overlap': {
            'horizontal': {'value': 20, 'unit': 'px'}, 'vertical': {'value': -5, 'unit': 'px'}}}
        first, shared, third = data['tracks']
        first['end'] = shared['end'] = 4
        third['start'], third['end'] = 1, 2
        data['source']['duration'] = 4
        data['frame_ocr'] = {'frames': [{'id': f'sample-{t+1:06d}', 'timestamp': t} for t in range(4)]}
        # The pair is selected at 0. Its crop is captured first at 1 with the
        # third track present, then again at 2 after the first layout returns.
        box = (0, 0, 160, 50)
        evidence = {(None, 'None', t, box): {'text': f'Crop at {t}', 'confidence': .98} for t in (2, 1)}
        result, count, _ = merge_fresh_tracks(data, data['tracks'], evidence, {}, 1, progress=lambda *_: None)
        self.assertEqual(count, 1)
        merged = result['tracks'][-1]
        self.assertEqual(set(merged['merged_from']), {first['id'], shared['id']})
        self.assertEqual((merged['text'], merged['review_frame']['timestamp']), ('Crop at 1', 1))

    def test_fresh_merges_agree_with_four_workers_without_reopening_video(self):
        from video_audio_translator.visual_frame_similarity import group_similar_frames

        data = changing_labels()
        template = data['tracks']
        data['source']['duration'] = 12
        data['tracks'] = []
        evidence = {}
        for offset in range(0, 12, 3):
            for original in template:
                track = copy.deepcopy(original)
                track.update(id=f"{original['id']}-{offset}", start=original['start'] + offset,
                             end=original['end'] + offset)
                for record, image_key in [(track['review_frame'], 'image'), *(
                        (item, 'sample_image') for item in track['observations'])]:
                    record['timestamp'] += offset
                    record[image_key] = f"sample-{record['timestamp']+1:06d}.jpg"
                track['review_image'] = track['review_frame']['image']
                data['tracks'].append(track)
            evidence[(None, 'None', offset, (0, 0, 160, 50))] = {
                'text': 'First label read from the crop', 'raw_text': 'First label read from the crop',
                'confidence': .99, 'line_count': 1, 'lines': []}

        def snapshot(result):
            grouped = group_similar_frames(result, minimum_frames=2)
            for track in grouped['tracks']:
                track.pop('last_manual_ocr_request', None)
                for event in track.get('review_history', []):
                    event.pop('time', None)
            return grouped

        args = self.args()
        with patch('video_audio_translator.visual_transfer_ui.original_frame_image',
                   side_effect=AssertionError('Fresh merges must use captured OCR only')), \
                patch('video_audio_translator.visual_merge_workers.available_logical_cpus', return_value=8):
            args.ocr_merge_workers = 1
            with redirect_stderr(io.StringIO()) as serial_progress:
                serial = auto_merge_document(data, args, merge_results=evidence)
            args.ocr_merge_workers = '50%'
            with redirect_stderr(io.StringIO()) as parallel_progress:
                parallel = auto_merge_document(data, args, merge_results=evidence)
        for workers, output in ((1, serial_progress), (4, parallel_progress)):
            lines = output.getvalue().splitlines()
            self.assertIn('Visual merge | Preparing track groups', lines[0])
            self.assertRegex(lines[1], rf'^  0% \| \d\d:\d\d \| elapsed +\d+s \| ETA +----s, --:-- '
                             rf'\| Visual merge \| 0/16 candidate tracks checked \| {workers} worker')
            self.assertTrue(any('Finalizing merges' in line for line in lines))
            self.assertRegex(lines[-1], r'^100% \| \d\d:\d\d \| elapsed +\d+s \| ETA +0s, \d\d:\d\d \| Visual merge \| 8 merged elements')
        self.assertEqual(snapshot(serial), snapshot(parallel))
        for offset in range(0, 12, 3):
            self.assertEqual([t['text'] for t in self.visible(parallel, offset + .5)],
                             ['First label read from the crop'])
            self.assertEqual([t['text'] for t in self.visible(parallel, offset + 1.5)],
                             ['10,000 Second caption'])
            self.assertEqual([t['text'] for t in self.visible(parallel, offset + 2.5)], ['10,000'])

    def test_partition_does_not_leave_independent_between_sample_tail(self):
        data = changing_labels()
        data['tracks'] = data['tracks'][:2]
        data['tracks'][0]['end'] = 1.1
        data['tracks'][1]['end'] = 2
        result = partition_merge_timing(data)
        tails = [t for t in result['tracks'] if t.get('merge_timing_source') and t['start'] == 1.1]
        self.assertEqual(tails, [])
        original = next(t for t in result['tracks'] if t['id'] == 'shared')
        self.assertEqual(original['observations'], data['tracks'][1]['observations'])

    def test_repair_preserves_sampled_fragments_originals_and_explicit_decisions(self):
        data = changing_labels()
        template = data['tracks'][0]
        data['tracks'] = []
        for identifier, flags in (
                ('artifact', {}), ('original', {'merge_timing_source': None}),
                ('approved', {'reviewed': True}), ('manual', {'manual_created': True}),
                ('shown', {'review_history': [{'action': 'show-in-frame'}]})):
            track = dict(copy.deepcopy(template), id=identifier, start=.1, end=.9,
                         display_spans=[{'start': .1, 'end': .9}], merge_timing_source='source')
            track.update(flags)
            data['tracks'].append(track)
        data['frame_ocr'] = {'frames': [{'id': 'f-1', 'timestamp': 0}, {'id': 'f-2', 'timestamp': 1}]}
        # Use authoritative sample names for the retained review references.
        for track in data['tracks']:
            track['review_image'] = 'f-1.jpg'
            track['review_frame'] = {'timestamp': 0, 'image': 'f-1.jpg'}
            track['observations'] = []
        before = copy.deepcopy(data)
        repaired = suppress_unsampled_fragments(data)
        self.assertFalse(repaired['tracks'][0]['enabled'])
        self.assertEqual(repaired['tracks'][1:], before['tracks'][1:])
        self.assertEqual(data, before)
        self.assertEqual(suppress_unsampled_fragments(repaired), repaired)

    def args(self):
        return SimpleNamespace(config_path=None, auto_merge=True, ocr_auto_merge_horizontal_overlap="20px",
                               ocr_auto_merge_vertical_overlap="-5px", merge_dictionary_check=False)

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
