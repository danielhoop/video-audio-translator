"""Overlapping-frame review uses visible geometry and keeps contextual elements."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_visual_family_selection import family_document, name
from video_audio_translator.visual_review import ReviewSession, ReviewWindow, frame_index
from video_audio_translator.visual_review_overlap import overlapping_frames


def overlapping_document():
    data = family_document()
    data['processing']['visual_review'] = {'hide_children': False}
    for index, track in enumerate(data['tracks']):
        track.update(text=f'Element {index}', raw_text=f'Element {index}', reviewed=False)
        for observation in track.get('observations', []):
            observation['raw_text'] = track['raw_text']
    data['tracks'][0]['end'] = 2
    # A third, separate element belongs to the overlapping sample for context.
    track = data['tracks'][3]
    track.update(start=1, end=2, bbox=[300, 100, 400, 130],
                 polygon=[[300, 100], [400, 100], [400, 130], [300, 130]], review_image=name(2),
                 review_frame={'image': name(2), 'timestamp': 1}, observations=[])
    return data


class OverlappingFramesTests(unittest.TestCase):
    def test_only_positive_frames_and_all_context_elements_are_returned(self):
        data = overlapping_document()
        before = copy.deepcopy(data)
        names, identifiers = overlapping_frames(data, frame_index(data))
        self.assertEqual(names, {name(2)})
        self.assertEqual(identifiers, {'text-1', 'text-2', 'text-4'})
        self.assertEqual(data, before)

    def test_disabled_hidden_and_edge_touching_elements_do_not_trigger_filter(self):
        for edits in ({'enabled': False}, {'hidden_spans': [{'start': 1, 'end': 2}]},
                      {'bbox': [90, 20, 170, 50]}):
            data = overlapping_document()
            data['tracks'][1].update(edits)
            names, _ = overlapping_frames(data, frame_index(data))
            self.assertEqual(names, set(), edits)


class OverlapReviewWindowTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.root.destroy)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'visual.json'
        self.path.write_text(json.dumps(overlapping_document()), encoding='utf-8')
        self.owner = ReviewWindow(self.root, self.path)
        self.owner.hide_similar.set(False)

    def test_both_filters_show_overlapping_frames_and_update_after_hiding(self):
        owner = self.owner
        owner.filter_var.set('Overlapping elements')
        owner.refresh_list(force=True)
        self.assertEqual(set(owner.tree.get_children()), {'text-1', 'text-2', 'text-4'})
        self.assertEqual(owner.selected_frame_name('text-1'), name(2))
        owner.open_frames(name(2))
        browser = owner._frame_browser
        browser.filter.set('Overlapping elements')
        browser.refresh()
        self.assertEqual(browser.tree.get_children(), (name(2),))
        owner.identifier = 'text-1'
        owner.show_current()
        owner.hidden_in_frame_box.invoke()
        self.assertEqual(owner.tree.get_children(), ())
        self.assertEqual(browser.tree.get_children(), ())

    def test_framed_saves_restores_and_rolls_back_after_save_failure(self):
        owner = self.owner
        owner.open_frames(name(2))
        owner._frame_browser.framed_box.invoke()
        self.assertTrue(owner.framed.get())
        self.assertTrue(ReviewSession(self.path).document['processing']['visual_review']['framed'])
        owner.load(self.path)
        self.assertTrue(owner.framed.get())
        with patch.object(owner.session, '_commit', side_effect=OSError('failed')), \
                patch('tkinter.messagebox.showerror') as error:
            owner.framed_box.invoke()
        self.assertTrue(owner.framed.get())
        error.assert_called_once()


if __name__ == '__main__':
    unittest.main()
