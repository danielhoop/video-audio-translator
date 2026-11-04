import unittest
from video_audio_translator.synthesis import window_overrun_summary

class WindowOverrunTests(unittest.TestCase):
    def record(self, ident, start, end, initial, final):
        return dict(id=ident, source_segment_ids=[ident], source_start=start,
                    source_end=end, initial_audio_duration_seconds=initial,
                    start=start+20, end=start+20+final)

    def test_individual_windows_and_initial_final_statistics(self):
        records=[self.record('a',0,3,10,7),self.record('b',8,12,6,5)]
        result=window_overrun_summary(records)
        self.assertEqual(result['count'],2)
        self.assertEqual(result['passages'][0]['original_window_seconds'],8)
        self.assertEqual(result['passages'][0]['final_overrun_seconds'],0)
        self.assertEqual(result['initial_mean_speed_factor'],1.375)
        self.assertEqual(result['initial_median_speed_factor'],1.375)
        self.assertEqual(result['final_mean_speed_factor'],1.25)

    def test_zero_window_and_no_overruns(self):
        result=window_overrun_summary([self.record('a',0,0,2,2)])
        self.assertEqual(result['zero_window_count'],1)
        self.assertIsNone(result['initial_mean_speed_factor'])
        self.assertEqual(window_overrun_summary([])['count'],0)
        self.assertEqual(window_overrun_summary([self.record('a',0,3,2,2)])['count'],0)
