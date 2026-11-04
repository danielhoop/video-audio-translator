"""Navigate from a text element to only its enabled, non-hidden occurrences."""

import json
import tempfile
import unittest
from pathlib import Path

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewWindow, frame_index
from video_audio_translator.visual_review_frames import frames_showing_element, frames_containing_element


def sample_document():
    data = family_document()
    for index, track in enumerate(data['tracks']):
        track.update(text=f'Unique {index}', raw_text=f'Unique {index}')
        for observation in track['observations']:
            observation['raw_text'] = track['text']
    data['tracks'][0].update(end=4, hidden_spans=[{'start': 1, 'end': 2}])
    return data


class ElementFrameTests(unittest.TestCase):
    def test_containing_includes_rejected_hidden_and_excluded_display_windows(self):
        data = sample_document()
        track = data['tracks'][0]
        self.assertEqual(frames_containing_element(data, frame_index(data), 'text-1'),
                         {name(1), name(2), name(3), name(4)})
        track.update(enabled=False, display_spans=[{'start': 0, 'end': 1}])
        self.assertEqual(frames_showing_element(data, frame_index(data), 'text-1'), set())
        self.assertEqual(frames_containing_element(data, frame_index(data), 'text-1'),
                         {name(1), name(2), name(3), name(4)})
        # Completed movie OCR retains its independent inventory even when all
        # tracks in a sample later become dormant constituents.
        data['frame_ocr'] = {'frames': [dict(id=Path(frame['name']).stem, image=frame['name'], timestamp=frame['timestamp'])
                                       for frame in frame_index(data)]}
        track['merge_hidden'] = True
        self.assertEqual(frames_containing_element(data, frame_index(data), 'text-1'),
                         {name(1), name(2), name(3), name(4)})
    def test_unobserved_visible_samples_are_included_and_hidden_samples_are_excluded(self):
        data = sample_document()
        self.assertEqual(frames_showing_element(data, frame_index(data), 'text-1'),
                         {name(1), name(3), name(4)})
        data['tracks'][0]['enabled'] = False
        self.assertEqual(frames_showing_element(data, frame_index(data), 'text-1'), set())

    def test_context_action_order_scope_clear_and_live_visibility(self):
        import tkinter as tk
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'visual.json'
            path.write_text(json.dumps(sample_document()), encoding='utf-8')
            owner = ReviewWindow(root, path)
            owner.identifier = owner._context_track_id = 'text-1'
            owner.show_current()
            owner.hide_similar.set(True)
            index = owner.menu.index('Show all in this frame')
            self.assertEqual(owner.menu.entrycget(index + 1, 'label'), 'Show frames displaying element')
            owner.menu.invoke(index + 1)
            browser = owner._frame_browser
            self.assertEqual(set(browser.tree.get_children()), {name(1), name(3), name(4)})
            self.assertTrue(owner.hide_similar.get())
            self.assertEqual(browser.element_filter, 'text-1')
            self.assertIn('text-1', browser.element_filter_label.cget('text'))
            owner.session.set_hidden_in_frame('text-1', name(3), True)
            browser.refresh()
            self.assertEqual(set(browser.tree.get_children()), {name(1), name(4)})
            owner.session.decide('text-1', 'rejected')
            browser.refresh()
            self.assertEqual(browser.tree.get_children(), ())
            owner.menu.invoke('Show frames containing element')
            self.assertEqual(set(browser.tree.get_children()), {name(1), name(2), name(3), name(4)})
            self.assertTrue(browser.element_filter_include_hidden)
            browser.clear_element_filter()
            self.assertIsNone(browser.element_filter)
            self.assertTrue(browser.tree.get_children())
            browser.close()


if __name__ == '__main__':
    unittest.main()
