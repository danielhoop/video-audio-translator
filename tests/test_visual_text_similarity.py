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
        track["raw_text"] = track["text"]
    data["tracks"][0].update(reviewed=False,review_reasons=["low-confidence"])
    data["tracks"][0].pop("review_status",None)
    return data


class TextSimilarityTests(unittest.TestCase):
    def test_dynamic_family_default_does_not_stop_individual_text_search(self):
        data = document()
        data["tracks"][1].update(text="Unrelated", raw_text="Unrelated")
        data["tracks"][2].update(start=100, end=101, reviewed=False)
        matches = self.find(data, settings=dict(family_builder="dynamic", lookahead_seconds=1))
        self.assertIn("t1", {item["name"] for item in matches})

    def test_reference_action_respects_rejection_and_exclusion(self):
        self.assertEqual(reference_action({"enabled":False}),"rejected")
        self.assertEqual(reference_action({"review_status":"rejected"}),"rejected")
        self.assertEqual(reference_action({"enabled":True,"reviewed":False}),"accepted")
        self.assertEqual(reference_action({"enabled":True,"review_status":"accepted"}),"accepted")

    def find(self,data,**options):
        settings = dict(SIMILARITY_DEFAULTS,rectangles=False,text=True)
        settings.update(options.pop("settings",{}))
        return similar_text_tracks("s1",data["tracks"],[500,200],settings,**options)

    def test_similarity_uses_ocr_text_and_excludes_accepted_by_default(self):
        data = document()
        matches = self.find(data)
        self.assertEqual({item["name"] for item in matches},{"s1","s2"})
        self.assertEqual({item["name"] for item in self.find(data,include_accepted=True)},{"s1","s2","t1"})
        self.assertTrue(matches[0]["reference"])

    def test_exact_ocr_matches_survive_source_corrections_at_one_percent(self):
        data = document()
        data["tracks"][0].update(raw_text=" galaxy \n",text="Galaxie")
        data["tracks"][1].update(raw_text="galaxy",text="galaxy")
        data["tracks"][3].update(raw_text="Galaxie",text="Galaxie",reviewed=False)
        matches = self.find(data,settings=dict(text_percent=1))
        self.assertEqual({item["name"] for item in matches},{"s1","s2"})
        self.assertEqual(next(item for item in matches if item["name"] == "s2")["text_distance_percent"],0)
        self.assertEqual({item["name"] for item in self.find(data,field="final_text",settings=dict(text_percent=1))},
                         {"s1","t2"})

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

    def test_final_text_prefers_corrected_source_and_falls_back_to_ocr(self):
        data = document()
        for track in data["tracks"]:
            track.update(raw_text="Other", translated_text="Unrelated translation")
        data["tracks"][1].update(text="", raw_text="Alpha")
        data["tracks"][2].update(text="Corrected", raw_text="Alpha")
        self.assertEqual({item["name"] for item in self.find(data,field="final_text",include_accepted=True)},
                         {"s1","s2"})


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
        self.owner._text_similarity_include_accepted = False
        self.owner._context_track_id = "s1"
        self.owner.open_similar_texts()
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

    def test_include_accepted_defaults_on_and_remembers_both_choices_when_reopened(self):
        self.viewer.window.destroy()
        del self.owner._text_similarity_include_accepted
        self.owner.open_similar_texts()
        self.viewer = self.owner._text_similarity
        self.wait_search()
        self.assertTrue(self.viewer.include_accepted.get())
        self.assertIn("t1",self.viewer.tables[0].get_children())
        for enabled in (False,True):
            self.viewer.include_accepted.set(enabled)
            self.viewer.window.destroy()
            self.owner.open_similar_texts()
            self.viewer = self.owner._text_similarity
            self.wait_search()
            self.assertEqual(self.viewer.include_accepted.get(),enabled)
            self.assertEqual("t1" in self.viewer.tables[0].get_children(),enabled)

    def test_selected_target_apply_and_one_undo_preserve_reference_and_accepted(self):
        left,right = self.viewer.tables
        self.assertEqual(set(left.get_children()),{"s2"})
        self.assertEqual(right.get_children(),())
        left.selection_set(left.get_children())
        self.viewer.move(0)
        self.assertEqual(set(right.get_children()),{"s2"})
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")),self.data)
        self.viewer.apply_button.invoke()
        self.assertFalse(self.viewer.window.winfo_exists())
        self.assertEqual(self.owner.session.track("s1"), self.data["tracks"][0])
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

    def test_final_text_is_last_and_applies_source_decisions(self):
        viewer = self.viewer
        self.assertEqual(viewer.field_box.cget("values")[-1],"Final text")
        viewer.field.set("Final text")
        self.wait_search()
        self.assertEqual(set(viewer.tables[0].get_children()),{"s2"})
        self.assertEqual(viewer.tables[0].item("s2","values")[1],"Alpha")
        viewer.tables[0].selection_set("s2")
        viewer.move(0)
        viewer.apply()
        self.assertFalse(viewer.window.winfo_exists())
        self.assertTrue(self.owner.session.track("s2")["reviewed"])

    def test_hiding_accepted_removes_them_from_both_lists_and_staged_choices(self):
        viewer = self.viewer
        self.assertEqual(viewer.apply_button.cget("text"), "Copy reference text to selected and save")
        self.assertIn("Copy targets", viewer.titles[1].cget("text"))
        viewer.include_accepted.set(True)
        self.wait_search()
        viewer.tables[0].selection_set(("t1","s2"))
        viewer.move(0)
        viewer.include_accepted.set(False)
        self.wait_search()
        self.assertNotIn("t1",viewer.overrides)
        self.assertNotIn("t1",viewer.tables[0].get_children())
        self.assertNotIn("t1",viewer.tables[1].get_children())
        viewer.apply()
        self.assertEqual(self.owner.session.track("t1"),self.data["tracks"][2])

    def test_context_menus_preserve_multiselection_and_single_click_moves(self):
        viewer = self.viewer
        viewer.include_accepted.set(True)
        self.wait_search()
        left,right = viewer.tables
        left.selection_set(left.get_children())
        menu = Mock()
        with patch.object(left,"identify_row",return_value="s2"):
            viewer.context_menu(Mock(y=1,x_root=0,y_root=0),0,menu)
            self.assertEqual(set(left.selection()),{"s2", "t1"})
            viewer.click(Mock(y=1),0)
        menu.tk_popup.assert_called_once()
        self.assertEqual(set(right.get_children()),{"s2", "t1"})
        viewer.move(1)
        self.assertFalse(viewer.overrides)

    def test_one_mouse_click_moves_each_direction_without_double_click_binding(self):
        viewer = self.viewer
        viewer.window.deiconify()
        self.root.update()
        for side in (0,1):
            table = viewer.tables[side]
            self.assertFalse(table.bind("<Double-Button-1>"))
            self.assertTrue(table.bind("<ButtonRelease-1>"))
            x,y,width,height = table.bbox("s2")
            table.event_generate("<ButtonPress-1>",x=x+10,y=y+height//2)
            table.event_generate("<ButtonRelease-1>",x=x+10,y=y+height//2)
            self.root.update()
            self.assertIn("s2",viewer.tables[1-side].get_children())
            self.assertNotIn("s2",table.get_children())

    def test_select_all_buttons_select_without_moving_on_either_side(self):
        viewer = self.viewer
        for side in (0,1):
            table = viewer.tables[side]
            button = next(child for child in table.master.grid_slaves(row=3)[0].winfo_children()
                          if child.winfo_class() == "TButton" and child.cget("text") == "Select all")
            before = table.get_children()
            self.assertTrue(before)
            button.invoke()
            self.root.update()
            self.assertEqual(set(table.selection()),set(before))
            self.assertEqual(table.get_children(),before)
            viewer.move(side)
            self.assertEqual(table.get_children(),())
            self.assertEqual(set(viewer.tables[1-side].get_children()),set(before))

    def test_move_all_buttons_transfer_entire_lists_in_both_directions(self):
        viewer = self.viewer
        for side,label in ((0,"Move all →"),(1,"← Move all")):
            table = viewer.tables[side]
            before = table.get_children()
            button = next(child for child in table.master.grid_slaves(row=3)[0].winfo_children()
                          if child.winfo_class() == "TButton" and child.cget("text") == label)
            button.invoke()
            self.assertEqual(table.get_children(),())
            self.assertEqual(set(viewer.tables[1-side].get_children()),set(before))
        self.assertFalse(viewer.overrides)

    def test_save_and_apply_uses_saved_current_text_despite_stale_context_row(self):
        self.viewer.window.destroy()
        owner = self.owner
        owner.identifier = "s1"
        owner.show_current()
        owner._context_track_id = "t2"
        owner.editor.delete("1.0","end")
        owner.editor.insert("1.0","Corrected source")
        owner.save_similar_button.invoke()
        self.viewer = owner._text_similarity
        self.wait_search()
        self.assertEqual(self.viewer.source_id,"s1")
        self.assertEqual(self.viewer.action,"accepted")
        self.assertEqual(owner.session.track("s1")["text"],"Corrected source")
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["tracks"][0]["text"],"Corrected source")
        self.assertEqual(self.viewer.reference_signatures["s1"][0],"Corrected source")
        self.assertEqual(self.viewer.field.get(),"Source text")

    def test_save_and_apply_does_not_open_dialog_when_saving_fails(self):
        self.viewer.window.destroy()
        self.owner.identifier = "s1"
        self.owner.show_current()
        with patch.object(self.owner.session,"decide_editors",side_effect=OSError("save failed")), \
                patch("tkinter.messagebox.showerror") as error, \
                patch.object(self.owner,"open_similar_texts") as opened:
            self.owner.save_similar_button.invoke()
        error.assert_called_once()
        opened.assert_not_called()

    def test_invalid_settings_and_external_in_memory_edits_do_not_apply(self):
        viewer = self.viewer
        viewer.text.set(False)
        viewer.find()
        self.assertIn("at least one",viewer.status.cget("text"))
        self.assertTrue(viewer.apply_button.instate(["disabled"]))
        viewer.text.set(True)
        self.wait_search()
        viewer.tables[0].selection_set("s2")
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
        viewer.tables[0].selection_set("s2")
        viewer.move(0)
        original = copy.deepcopy(self.owner.session.document)
        with patch.object(self.owner.session,"_commit",side_effect=OSError("save failed")), \
                patch("tkinter.messagebox.showerror"):
            viewer.apply()
        self.assertTrue(viewer.window.winfo_exists())
        self.assertIn("s2",viewer.tables[1].get_children())
        self.assertEqual(self.owner.session.document,original)
        self.assertFalse(self.owner.session.undo_stack)

    def test_enter_binding_moves_rows_in_both_directions(self):
        left,right = self.viewer.tables
        self.viewer.window.deiconify()
        self.root.update()
        left.selection_set("s2")
        left.focus_force()
        left.event_generate("<Return>")
        self.root.update()
        self.assertIn("s2",right.get_children())
        right.focus_force()
        right.event_generate("<Return>")
        self.root.update()
        self.assertIn("s2",left.get_children())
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
        self.assertEqual(viewer.apply_button.cget("text"),"Copy reference text to selected and save")
        self.assertIn("Copy targets",viewer.titles[1].cget("text"))
        self.assertEqual(set(viewer.tables[0].get_children()),{"s2"})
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
