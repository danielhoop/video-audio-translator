"""Family edges require position and text on the same one-to-one pairing."""

import copy
import unittest

from test_visual_family_selection import family_document
from video_audio_translator.visual_frame_similarity import group_similar_frames
from video_audio_translator.visual_transfer import similar_rectangle_frames


class FamilyTextMatchingTests(unittest.TestCase):
    def frames(self, count):
        boxes = [[i * 100, 10, i * 100 + 40, 30] for i in range(count)]
        source = dict(name='a', rectangles=boxes, rectangle_texts=['abcdefghij'] * count,
                      image_size=[1000, 200], timestamp=0)
        return source, dict(copy.deepcopy(source), name='b', timestamp=1)

    def test_text_limit_uses_average_length_and_100_disables_it(self):
        a, b = self.frames(1)
        b['rectangle_texts'] = ['abcdefghiX']  # Exactly 10%.
        self.assertTrue(similar_rectangle_frames(a, [b], text_threshold=10))
        b['rectangle_texts'] = ['abcdefghXY']
        self.assertFalse(similar_rectangle_frames(a, [b], text_threshold=10))
        b['rectangle_texts'] = ['abcdefghijk']
        self.assertFalse(similar_rectangle_frames(a, [b], text_threshold=9.2))
        self.assertTrue(similar_rectangle_frames(a, [b], text_threshold=10))
        b['rectangle_texts'] = ['']
        self.assertFalse(similar_rectangle_frames(a, [b], text_threshold=10))
        self.assertTrue(similar_rectangle_frames(a, [b], text_threshold=100))
        b['rectangles'][0] = [500, 10, 540, 30]
        self.assertFalse(similar_rectangle_frames(a, [b], text_threshold=100))

    def test_more_than_80_percent_and_perfect_zero_tolerance(self):
        for count, expected in ((5, False), (6, True)):
            a, b = self.frames(count)
            b['rectangle_texts'][-1] = 'different'
            self.assertEqual(bool(similar_rectangle_frames(a, [b], text_threshold=10)), expected)
        a, b = self.frames(5)
        self.assertTrue(similar_rectangle_frames(a, [b], count_threshold=0, text_threshold=10))

    def test_text_participates_in_unique_pairing_not_a_separate_frame_check(self):
        a, b = self.frames(2)
        b['rectangle_texts'] = ['different', 'abcdefghij']
        self.assertFalse(similar_rectangle_frames(a, [b], text_threshold=10))
        # Even identical positions cannot reuse one matching destination twice.
        a['rectangles'][1] = a['rectangles'][0]
        b['rectangles'][1] = b['rectangles'][0]
        self.assertFalse(similar_rectangle_frames(a, [b], text_threshold=10))

    def test_dynamic_stops_at_text_change_static_can_find_later_match(self):
        data = family_document()
        data['tracks'] = data['tracks'][:3]
        data['processing']['visual_review'] = {}
        for track in data['tracks']:
            track['observations'][0]['raw_text'] = 'abcdefghij'
        data['tracks'][1]['observations'][0]['raw_text'] = 'different'
        before = copy.deepcopy(data)
        groups = lambda result: result['processing']['visual_review']['similar_frame_groups']
        self.assertEqual(groups(group_similar_frames(data)), [])
        static = groups(group_similar_frames(data, family_builder='static'))
        self.assertEqual(static[0]['similar_frames'], ['sample-000001.jpg', 'sample-000003.jpg'])
        disabled = groups(group_similar_frames(data, text_percent=100))
        self.assertEqual(len(disabled[0]['similar_frames']), 3)
        self.assertEqual(disabled[0]['settings']['text_percent'], 100)
        self.assertEqual(data, before)

    def test_invalid_text_thresholds_fail(self):
        for value in (-1, 101, float('nan'), float('inf')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                group_similar_frames(family_document(), text_percent=value)

    def test_configuration_cli_and_regroup_preserve_independent_thresholds(self):
        from video_audio_translator.cli import build_parser
        from video_audio_translator.visual_text import settings_from_config
        from video_audio_translator.visual_harmonization import settings_for
        from video_audio_translator.visual_regroup_ui import regroup_defaults, parse_regroup_fields
        config = {'video-translation': {'similar_frame_text_percent': 100,
                                       'similar_frame_position_percent': 4},
                  'text-harmonization': {'position_percent': 2}}
        data = family_document()
        data['processing']['visual_review'] = {}
        defaults = regroup_defaults(data, config)
        self.assertEqual(defaults['text_percent'], 100)
        self.assertEqual(defaults['position_percent'], 4)
        self.assertEqual(settings_for(config=config)['position_percent'], 2)
        self.assertEqual(settings_for()['position_percent'], 3)
        values = {key: '' if value is None else str(value) for key, value in defaults.items()}
        self.assertEqual(parse_regroup_fields(values)['text_percent'], 100)
        parser = build_parser(use_config_defaults=False)
        for command in ('translate-video-text', 'group-similar-frames'):
            args = parser.parse_args([command, '--input', 'input.json', '--family-text-threshold', '100'])
            self.assertEqual(args.family_text_threshold, 100)
        with self.assertRaises(ValueError):
            settings_from_config({'video-translation': {'similar_frame_text_percent': 101}})

    def test_harmonization_rebuild_preserves_saved_family_text_threshold(self):
        from video_audio_translator.visual_harmonization import rebuild_families
        data = family_document()
        data['processing']['visual_review']['regroup_settings'] = {'text_percent': 100}
        result = rebuild_families(data, {})
        groups = result['processing']['visual_review']['similar_frame_groups']
        self.assertEqual(groups[0]['settings']['text_percent'], 100)
