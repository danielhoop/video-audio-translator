import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

from test_visual_transfer import fixture
from video_audio_translator.visual_transfer import SIMILARITY_DEFAULTS
from video_audio_translator.visual_text_similarity import similar_text_tracks,reference_action
from video_audio_translator.visual_review import ReviewWindow


def document():
    data = fixture()
    for track in data["tracks"]:
        track["text"] = "Other" if track["id"] == "t2" else "Alpha"
    data["tracks"][0].update(reviewed=False,review_reasons=["low-confidence"])
    data["tracks"][0].pop("review_status",None)
    return data


class TextSimilarityTests(unittest.TestCase):
    def test_reference_action_respects_rejection_and_exclusion(self):
        self.assertEqual(reference_action({"enabled":False}),"rejected")
        self.assertEqual(reference_action({"review_status":"rejected"}),"rejected")
        self.assertEqual(reference_action({"enabled":True,"reviewed":False}),"accepted")
        self.assertEqual(reference_action({"enabled":True,"review_status":"accepted"}),"accepted")

    def find(self,data,**options):
        settings = dict(SIMILARITY_DEFAULTS,rectangles=False,text=True)
        settings.update(options.pop("settings",{}))
        return similar_text_tracks("s1",data["tracks"],[500,200],settings,**options)

    def test_similarity_uses_corrected_text_and_excludes_accepted_by_default(self):
        data = document()
        matches = self.find(data)
        self.assertEqual({item["name"] for item in matches},{"s1","s2"})
        self.assertEqual({item["name"] for item in self.find(data,include_accepted=True)},{"s1","s2","t1"})
        self.assertTrue(matches[0]["reference"])

    def test_rectangle_and_or_text_metrics(self):
        data = document()
        self.assertEqual({item["name"] for item in self.find(data,settings=dict(rectangles=True,operator="And"))},{"s1"})
        self.assertEqual({item["name"] for item in self.find(data,settings=dict(rectangles=True,operator="Or"))},{"s1","s2"})
        self.assertEqual({item["name"] for item in self.find(data,settings=dict(rectangles=True,text=False),include_accepted=True)},{"s1","t1"})

    def test_accepted_reference_is_hidden_and_translations_can_be_compared(self):
        data = document()
        data["tracks"][0].update(reviewed=True,review_status="accepted")
        self.assertNotIn("s1",{item["name"] for item in self.find(data)})
        for track in data["tracks"]:
            track["translated_text"] = "Sun" if track["id"] in ("s1","t2") else "Moon"
        self.assertEqual({item["name"] for item in self.find(data,field="translated_text",include_accepted=True)},{"s1","t2"})

    def test_all_accepted_yields_an_empty_review_unless_explicitly_included(self):
        data = document()
        for track in data["tracks"]:
            track.update(enabled=True,reviewed=True,review_status="accepted")
        self.assertEqual(self.find(data),[])
        self.assertEqual(len(self.find(data,include_accepted=True)),3)


class TextSimilarityDesktopTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        self.errors = []
        self.root.report_callback_exception = lambda *args:self.errors.append(args)
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name)/"visual.json"
        self.data = document()
        self.path.write_text(json.dumps(self.data),encoding="utf-8")
        self.owner = ReviewWindow(self.root,self.path)
        self.owner._context_track_id = "s1"
        self.owner.menu.invoke(self.owner.menu.index("end"))
        self.viewer = self.owner._text_similarity
        self.wait_search()

    def tearDown(self):
        self.root.destroy()
        self.folder.cleanup()
        self.assertEqual(self.errors,[])

    def wait_search(self):
        self.viewer.find()
        deadline = time.monotonic()+5
        while self.viewer.searching and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.005)
        self.assertFalse(self.viewer.searching)

    def test_multiselect_move_apply_and_one_undo_preserve_unselected_and_accepted(self):
        left,right = self.viewer.tables
        self.assertEqual(set(left.get_children()),{"s1","s2"})
        self.assertEqual(right.get_children(),())
        left.selection_set(left.get_children())
        self.viewer.move(0)
        self.assertEqual(set(right.get_children()),{"s1","s2"})
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")),self.data)
        self.viewer.apply_button.invoke()
        self.assertFalse(self.viewer.window.winfo_exists())
        self.assertTrue(self.owner.session.track("s1")["reviewed"])
        self.assertTrue(self.owner.session.track("s2")["enabled"])
        self.assertEqual(self.owner.session.track("t1"),self.data["tracks"][2])
        self.assertEqual(self.owner.session.track("t2"),self.data["tracks"][3])
        self.assertEqual(len(self.owner.session.undo_stack),1)
        self.owner.undo()
        self.assertEqual(self.owner.session.document,self.data)

    def test_include_accepted_starts_left_remove_never_unaccepts(self):
        viewer = self.viewer
        viewer.include_accepted.set(True)
        self.wait_search()
        left,right = viewer.tables
        self.assertIn("t1",left.get_children())
        self.assertEqual(right.get_children(),())
        left.selection_set("t1")
        viewer.move(0)
        right.selection_set("t1")
        viewer.move(1)
        self.assertIn("t1",left.get_children())
        self.assertFalse(viewer.overrides)
        viewer.window.destroy()
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")),self.data)

    def test_hiding_accepted_removes_them_from_both_lists_and_staged_choices(self):
        viewer = self.viewer
        self.assertEqual(viewer.apply_button.cget("text"), "Copy to selected and save")
        self.assertIn("Copy targets", viewer.titles[1].cget("text"))
        viewer.include_accepted.set(True)
        self.wait_search()
        viewer.tables[0].selection_set(("t1","s1"))
        viewer.move(0)
        viewer.include_accepted.set(False)
        self.wait_search()
        self.assertNotIn("t1",viewer.overrides)
        self.assertNotIn("t1",viewer.tables[0].get_children())
        self.assertNotIn("t1",viewer.tables[1].get_children())
        viewer.apply()
        self.assertEqual(self.owner.session.track("t1"),self.data["tracks"][2])

    def test_context_menus_preserve_multiselection_and_double_click_moves(self):
        viewer = self.viewer
        left,right = viewer.tables
        left.selection_set(left.get_children())
        menu = Mock()
        with patch.object(left,"identify_row",return_value="s1"):
            viewer.context_menu(Mock(y=1,x_root=0,y_root=0),0,menu)
            self.assertEqual(set(left.selection()),{"s1","s2"})
            viewer.double_click(Mock(y=1),0)
        menu.tk_popup.assert_called_once()
        self.assertEqual(set(right.get_children()),{"s1","s2"})
        viewer.move(1)
        self.assertFalse(viewer.overrides)

    def test_invalid_settings_and_external_in_memory_edits_do_not_apply(self):
        viewer = self.viewer
        viewer.text.set(False)
        viewer.find()
        self.assertIn("at least one",viewer.status.cget("text"))
        self.assertTrue(viewer.apply_button.instate(["disabled"]))
        viewer.text.set(True)
        self.wait_search()
        viewer.tables[0].selection_set("s1")
        viewer.move(0)
        self.owner.session.track("s1")["text"] = "A newer edit"
        with patch("tkinter.messagebox.showerror") as error:
            viewer.apply()
        error.assert_called_once()
        self.assertTrue(viewer.window.winfo_exists())
        self.assertEqual(self.owner.session.track("s1")["text"],"A newer edit")

    def test_changing_metrics_preserves_choices_and_removal_of_hidden_choice_is_safe(self):
        viewer = self.viewer
        viewer.tables[0].selection_set("s2")
        viewer.move(0)
        viewer.rectangles.set(True)
        self.wait_search()
        self.assertIn("s2",viewer.tables[1].get_children())
        viewer.tables[1].selection_set("s2")
        viewer.move(1)
        self.assertFalse(viewer.overrides)
        self.assertNotIn("s2",viewer.tables[0].get_children())

    def test_failed_save_keeps_choices_and_restores_decisions(self):
        viewer = self.viewer
        viewer.tables[0].selection_set("s1")
        viewer.move(0)
        original = copy.deepcopy(self.owner.session.document)
        with patch.object(self.owner.session,"_commit",side_effect=OSError("save failed")), \
                patch("tkinter.messagebox.showerror"):
            viewer.apply()
        self.assertTrue(viewer.window.winfo_exists())
        self.assertIn("s1",viewer.tables[1].get_children())
        self.assertEqual(self.owner.session.document,original)
        self.assertFalse(self.owner.session.undo_stack)

    def test_enter_binding_moves_rows_in_both_directions(self):
        left,right = self.viewer.tables
        self.viewer.window.deiconify()
        self.root.update()
        left.selection_set("s1")
        left.focus_force()
        left.event_generate("<Return>")
        self.root.update()
        self.assertIn("s1",right.get_children())
        right.focus_force()
        right.event_generate("<Return>")
        self.root.update()
        self.assertIn("s1",left.get_children())
        self.assertFalse(self.viewer.overrides)

    def rejected_reference(self):
        self.viewer.window.destroy()
        candidate = self.owner.session.track("s2")
        candidate.update(enabled=True,reviewed=False,review_reasons=["low-confidence"])
        candidate.pop("review_status",None)
        self.owner.session.decide("s1","rejected")
        self.owner.refresh_list(force=True)
        self.owner._context_track_id = "s1"
        self.owner.open_similar_texts()
        self.viewer = self.owner._text_similarity
        self.wait_search()

    def test_rejected_reference_rejects_selected_texts_and_preserves_hidden_accepted(self):
        self.rejected_reference()
        viewer = self.viewer
        before = copy.deepcopy(self.owner.session.document)
        self.assertEqual(viewer.action,"rejected")
        self.assertEqual(viewer.apply_button.cget("text"),"Copy to selected and save")
        self.assertIn("Copy targets",viewer.titles[1].cget("text"))
        self.assertEqual(set(viewer.tables[0].get_children()),{"s1","s2"})
        viewer.tables[0].selection_set(viewer.tables[0].get_children())
        viewer.move(0)
        with patch.object(self.owner.session,"_request_translation") as translation:
            viewer.apply()
        translation.assert_not_called()
        self.assertEqual(self.owner.session.track("s1"),before["tracks"][0])
        self.assertFalse(self.owner.session.track("s2")["enabled"])
        self.assertEqual(self.owner.session.track("s2")["review_status"],"rejected")
        self.assertEqual(self.owner.session.track("t1"),before["tracks"][2])
        self.assertEqual(self.owner.session.track("t2"),before["tracks"][3])
        self.owner.undo()
        self.assertEqual(self.owner.session.document,before)

    def test_rejection_can_include_accepted_items_without_changing_their_texts(self):
        self.rejected_reference()
        viewer = self.viewer
        viewer.include_accepted.set(True)
        self.wait_search()
        before = copy.deepcopy(self.owner.session.document)
        viewer.tables[0].selection_set(viewer.tables[0].get_children())
        viewer.move(0)
        self.owner.session.document.update(stage="translated",target_language="en")
        with patch.object(self.owner,"async_saves",True), \
                patch.object(self.owner.session,"_request_translation") as translation:
            viewer.apply()
        translation.assert_not_called()
        for identifier in ("s1","s2","t1"):
            track = self.owner.session.track(identifier)
            self.assertFalse(track["enabled"])
            self.assertEqual(track["review_status"],"rejected")
            original = next(item for item in before["tracks"] if item["id"] == identifier)
            self.assertEqual(track["text"],original["text"])
        self.assertEqual(self.owner.session.track("t2"),before["tracks"][3])

    def test_reference_decision_change_blocks_stale_application_even_if_not_selected(self):
        viewer = self.viewer
        viewer.tables[0].selection_set("s2")
        viewer.move(0)
        self.owner.session.decide("s1","rejected")
        before = copy.deepcopy(self.owner.session.document)
        with patch("tkinter.messagebox.showerror") as error:
            viewer.apply()
        self.assertIn("reference",error.call_args.args[1])
        self.assertEqual(self.owner.session.document,before)
        self.assertTrue(viewer.window.winfo_exists())
