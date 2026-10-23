"""Translation attention filters exclude rejected and target-language regions."""

import copy
import json
from pathlib import Path
import tempfile
import unittest

from test_visual_review import document
from video_audio_translator.visual_review import ReviewWindow, matches_translation_filter


def translated_document():
    data = document()
    data.update(stage="translated", target_language="en", secondary_source_language="en")
    template = data["tracks"][0]
    data["tracks"] = []
    cases = ({}, {"translated_text": " \n"}, {"language": "en"}, {"enabled": False},
             {"translated_text": "Old target", "translation_outdated": True},
             {"translated_text": "Current target"}, {"reviewed": True},
             {"language": "en", "translated_text": "English", "translation_outdated": True})
    for index, values in enumerate(cases):
        track = copy.deepcopy(template)
        track.update(id=f"text-{index}", language="de")
        track.update(values)
        data["tracks"].append(track)
    return data


class TranslationFilterTests(unittest.TestCase):
    def test_missing_and_outdated_are_independent_of_review_acceptance(self):
        data = translated_document()
        for mode, expected in (("Missing translation", {"text-0", "text-1", "text-6"}),
                               ("Outdated translation", {"text-4"})):
            self.assertEqual({track["id"] for track in data["tracks"]
                              if matches_translation_filter(data, track, mode)}, expected)

    def test_missing_track_language_defaults_to_document_source(self):
        data = translated_document()
        track = data["tracks"][0]
        track.pop("language")
        self.assertTrue(matches_translation_filter(data, track, "Missing translation"))
        data.pop("target_language")
        self.assertFalse(matches_translation_filter(data, track, "Missing translation"))

    def test_gui_filters_and_source_only_file_switch(self):
        import tkinter as tk
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError as error:
            self.skipTest(str(error))
        try:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder)/"translated.json"
                data = translated_document()
                data["tracks"][1].pop("translated_text")  # Empty fields are omitted in valid JSON.
                path.write_text(json.dumps(data), encoding="utf-8")
                owner = ReviewWindow(root, path)
                owner.hide_similar.set(False)
                self.assertGreaterEqual(int(owner.filter_box.cget("height")), len(owner.filter_box.cget("values")))
                for mode, expected in (("Missing translation", {"text-0", "text-1", "text-6"}),
                                       ("Outdated translation", {"text-4"})):
                    self.assertIn(mode, owner.filter_box.cget("values"))
                    owner.filter_var.set(mode)
                    owner.refresh_list(force=True)
                    self.assertEqual(set(owner.tree.get_children()), expected)
                source_path = Path(folder)/"source.json"
                source_path.write_text(json.dumps(document()), encoding="utf-8")
                owner.load(source_path)
                self.assertNotIn("Missing translation", owner.filter_box.cget("values"))
                self.assertNotIn("Outdated translation", owner.filter_box.cget("values"))
                self.assertEqual(owner.filter_var.get(), "Needs review")
        finally:
            root.destroy()
