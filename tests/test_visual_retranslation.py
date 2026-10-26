"""Recorded-backend retranslation, source table and transactional GUI saves."""

import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from video_audio_translator.options import BackendOption
from video_audio_translator.visual_retranslation import translation_recipe,translate_again
from video_audio_translator.visual_review import ReviewSession,reference_preview
from test_visual_review import document


def translated_document(folder):
    data = document()
    data.update(stage="translated",target_language="en")
    data["tracks"][0]["translated_text"] = "Old English"
    configuration = {"name":"marian","adapter":"registered:Translator","options":{},
                     "model":{"backend":"marian","directory":"unused","target_prefix":">>en<< "}}
    metadata = {"identity":{"source":"de","target":"en","configuration":configuration,
                            "options":{"num_beams":5},"device":"cpu",
                            "files":[{"path":str(folder/"config.json")},{"path":str(folder/"nested"/"data.bin")} ]}}
    data["processing"]["translation"] = {"language_groups":{"de":metadata}}
    return data


class RetranslationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.data = translated_document(self.folder)
        self.path = self.folder/"visual.en.json"
        self.path.write_text(json.dumps(self.data),encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_legacy_group_metadata_recovers_actual_model_path_options_and_pair(self):
        recipe = translation_recipe(self.data,"de")
        self.assertEqual(recipe["model_path"],str(self.folder))
        self.assertEqual(recipe["backend"],"marian")
        self.assertEqual(recipe["options"],{"num_beams":5})
        self.assertEqual(recipe["target_prefix"],">>en<< ")
        with self.assertRaises(ValueError):
            translation_recipe(self.data,"fr")

    def test_real_backend_api_is_called_again_with_recorded_settings_without_cache(self):
        self.data["processing"]["translation"]["language_groups"]["de"]["identity"]["device"] = "cuda"
        class Backend:
            configuration = {"adapter":"registered:Translator"}
            options = {"num_beams":BackendOption("generate",int,4)}
            calls = []
            @classmethod
            def validate_model(cls,path):
                self.assertEqual(path,self.folder)
            def __init__(backend,path,options,target_prefix,device):
                Backend.calls.append((path,options,target_prefix,device))
                backend.settings = {"max_input_tokens":2}
            def token_count(backend,text):
                return len(text.split())
            def translate_batch(backend,texts):
                Backend.calls.append(list(texts))
                return ["English "+text for text in texts]
        with patch("video_audio_translator.backend_registry.backend_class",return_value=Backend), \
             patch("video_audio_translator.dependencies.ensure_dependencies") as dependencies:
            for _ in range(2):
                text,provenance = translate_again(self.data,"Die schöne Sonne scheint","de")
            self.assertEqual(text,"English Die schöne English Sonne scheint")
            self.assertEqual(provenance['translation_model_text'], text)
            self.assertEqual(sum(isinstance(value,list) for value in Backend.calls),2)
            self.assertEqual(Backend.calls[0][1],{"num_beams":5})
            self.assertEqual(Backend.calls[0][3], "cpu")
            self.assertEqual(provenance["device"],"cpu")
            self.assertFalse(dependencies.call_args.args[0].auto_install)

    def test_save_preserves_raw_timing_and_rejection_and_can_be_undone(self):
        session = ReviewSession(self.path)
        track = session.track("text-000001")
        track["enabled"] = False
        session._commit()
        original = copy.deepcopy(session.document)
        session.save_retranslation(track["id"],"Sonne","de","Sun",{"backend":"marian"},copy.deepcopy(track))
        updated = session.track(track["id"])
        self.assertFalse(updated["enabled"])
        self.assertEqual(updated["raw_text"],"S0nne")
        self.assertEqual(updated["text"],"Sonne")
        self.assertEqual(updated["translated_text"],"Sun")
        self.assertEqual(updated["bbox"],track["bbox"])
        session.undo()
        self.assertEqual(session.document,original)

    def test_save_failure_and_stale_result_do_not_overwrite_the_item(self):
        session = ReviewSession(self.path)
        expected = copy.deepcopy(session.track("text-000001"))
        with patch.object(session,"_commit",side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                session.save_retranslation("text-000001","Sonne","de","Sun",{},expected)
        self.assertEqual(session.document,self.data)
        session.track("text-000001")["text"] = "New manual edit"
        with self.assertRaises(ValueError):
            session.save_retranslation("text-000001","Sonne","de","Sun",{},expected)

    def test_gui_shows_source_translation_reference_and_saves_fresh_inference(self):
        import tkinter as tk
        from video_audio_translator.visual_review import ReviewWindow
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("No desktop display available")
        try:
            data = copy.deepcopy(self.data)
            data["tracks"][0]["translated_text"] = "English "*40
            self.path.write_text(json.dumps(data),encoding="utf-8")
            window = ReviewWindow(root,self.path)
            self.assertEqual(window.tree.set("text-000001","text"),"S0nne")
            self.assertEqual(window.tree.set("text-000001","characters"),"5")
            self.assertEqual(window.references["Translated"][1].cget("text"),reference_preview(data["tracks"][0]["translated_text"]))
            with patch.object(window,"text_dialog") as dialog:
                window.show_reference("Translated")
                self.assertEqual(dialog.call_args.args[1],data["tracks"][0]["translated_text"])
            window.editor.delete("1.0","end")
            window.editor.insert("1.0","Sonne")
            with patch("video_audio_translator.visual_retranslation.translate_again",return_value=("Sun",{"backend":"marian"})) as inference:
                window.retranslate_button.invoke()
                deadline = time.monotonic() + 3
                def wait_for_translation():
                    if (window.translation_editor.get("1.0", "end-1c") == "Sun"
                            or time.monotonic() >= deadline):
                        root.quit()
                    else:
                        root.after(20, wait_for_translation)
                root.after(20, wait_for_translation)
                root.mainloop()
                self.assertEqual(inference.call_args.args[1:3],("Sonne","de"))
            self.assertEqual(window.translation_editor.get("1.0", "end-1c"), "Sun")
            self.assertEqual(window.session.track("text-000001")["translated_text"], "English "*40)
            window.accept()
            self.assertEqual(window.session.track("text-000001")["translated_text"],"Sun")
            self.assertEqual(window.session.track("text-000001")["text"],"Sonne")
            window.undo()
            self.assertEqual(window.session.document,data)
        finally:
            if 'window' in locals() and window.session and window.session.save_queue:
                window.session.save_queue.shutdown()
            root.destroy()
