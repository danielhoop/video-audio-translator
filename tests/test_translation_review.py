import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from video_audio_translator.language_config import load_language_config, remembered_translation
from video_audio_translator.output import render_srt
from video_audio_translator.translation_review import TranslationReviewSession, integrate_terms


class ReviewTests(unittest.TestCase):
    def test_quoted_term_updates_sentence_suggestion_and_keeps_auditable_user_choice(self):
        item = self.document['translation_assessment']['runs']['run']['items'][0]
        item.update(source='"Birkeland"-Ströme fließen.', target='Birkeland flows are visible.',
                    corrected_text='Birkeland currents are visible.', words=[{
                        'source': '"Birkeland"-Ströme', 'translated_wrong': 'Birkeland flows', 'translated_correctly': 'Birkeland currents'}])
        self.document['segments'][0]['text'] = item['target']
        self.write()
        session = self.session()
        term = session.terms[0]
        session.decide_term(term['key'], '"Birkeland" currents', action='save_current')
        sentence, evidence = session.model_sentence(session.row('0'))
        self.assertEqual(sentence, '"Birkeland" currents are visible.')
        self.assertEqual(evidence[0]['status'], 'applied')
        self.assertEqual(session.current_texts(session.row('0'))['t1'], 'Birkeland flows are visible.')
        session.save(session.snapshot(), update_srt=False)
        reloaded = self.session()
        term = next(value for value in reloaded.terms if value['target_text'] == '"Birkeland" currents')
        self.assertEqual(term['model_text'], 'Birkeland currents')
        self.assertEqual(term['original_text'], 'Birkeland flows')
        self.assertEqual(term['review']['user_text'], '"Birkeland" currents')
        self.assertTrue(term['review']['done'])
        sentence = reloaded.model_sentence(reloaded.row('0'))[0]
        reloaded.decide('0', {'t1': sentence}, action='accept_model', user_input_texts={'t1': 'My draft before accepting'})
        reloaded.save(reloaded.snapshot(), update_srt=False)
        review = self.session().row('0')['review']
        self.assertEqual(review['action'], 'accept_model')
        self.assertEqual(review['user_texts']['t1'], sentence)
        self.assertEqual(review['user_input_texts']['t1'], 'My draft before accepting')
        self.assertEqual(review['model_text'], 'Birkeland currents are visible.')

    def test_term_integration_uses_boundaries_literal_matching_and_no_recursive_pass(self):
        def term(model, value, original=None, key='term'):
            return {'key': key, 'source_text': 'Quelle', 'target_text': value, 'model_text': model,
                    'wrong_translations': [original or model]}
        text, evidence = integrate_terms('The art of the Earth.', [term('art', 'craft')])
        self.assertEqual(text, 'The craft of the Earth.')
        self.assertEqual(evidence[0]['status'], 'applied')
        self.assertEqual(integrate_terms('Earth', [term('art', 'craft')])[1][0]['status'], 'not_found')
        text, evidence = integrate_terms('art and art', [term('art', 'craft')])
        self.assertEqual(text, 'art and art')
        self.assertEqual(evidence[0]['status'], 'ambiguous')
        text, evidence = integrate_terms('C++ works.', [term('C++', 'C plus plus')])
        self.assertEqual(text, 'C plus plus works.')
        text, evidence = integrate_terms('alpha beta', [term('alpha', 'beta', key='a'), term('beta', 'gamma', key='b')])
        self.assertEqual(text, 'alpha gamma')  # alpha→beta was already present and is ambiguous, not recursively replaced.
        self.assertEqual(evidence[0]['status'], 'ambiguous')

    def test_ambiguous_term_keeps_phrase_needing_review_after_manual_approval(self):
        session = self.session()
        session.decide('0')
        session.row('0')['corrected_text'] = 'Milky Way and Milky Way.'
        session.decide_term(session.terms[0]['key'], '"Milky Way"')
        self.assertEqual(session.model_sentence(session.row('0'))[0], 'Milky Way and Milky Way.')
        self.assertEqual(len(session.filtered('Needs review')), 1)
        session.save(session.snapshot(), update_srt=False)
        self.assertTrue(self.session().row('0')['review']['term_review_needed'])

    def test_term_corrections_stack_and_survive_save_reopen_with_context_and_blue_action(self):
        item = self.document['translation_assessment']['runs']['run']['items'][0]
        item.update(source='Die Milchstraße enthält braune Zwerge.', target='The milk road contains brown dwarfs.',
                    corrected_text='The Milky Way contains brown dwarfs.', words=[self.word, {
                        'source': 'braune Zwerge', 'translated_wrong': 'brown dwarfs', 'translated_correctly': 'brown dwarfs'}])
        self.document['segments'][0]['text'] = item['target']
        self.write()
        session = self.session()
        galaxy = next(term for term in session.terms if term['source_text'] == 'Milchstraße')
        stars = next(term for term in session.terms if term['source_text'] == 'braune Zwerge')
        session.decide_term(galaxy['key'], '"Milky Way"')
        session.decide_term(stars['key'], 'substellar objects')
        session.decide_term(galaxy['key'], '"Milky Way" galaxy')
        expected = 'The "Milky Way" galaxy contains substellar objects.'
        self.assertEqual(session.row('0')['review']['user_corrected_text'], expected)
        self.assertEqual(len(session.row('0')['review']['user_corrected_history']), 3)
        session.save(session.snapshot(), update_srt=False)
        session = self.session()
        self.assertEqual(session.row('0')['review']['user_corrected_text'], expected)
        context = session.term_context(next(term for term in session.terms if term['target_text'] == '"Milky Way" galaxy')['key'])[0]
        self.assertEqual(context['source'], item['source'])
        self.assertEqual(context['recorded'], item['target'])
        self.assertEqual(context['model'], item['corrected_text'])
        self.assertEqual(context['user_corrected'], expected)
        import tkinter as tk
        from video_audio_translator.translation_review_ui import TranslationReviewWindow
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window = TranslationReviewWindow(root, SimpleNamespace(input=self.path, language_config=self.config,
                    run_key=None, filter='All', update_srt=False))
        def wait():
            deadline = time.monotonic()+5
            while window.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            root.update()
            self.assertFalse(window.busy)
        wait()
        self.assertEqual(window.target_editor.get('1.0', 'end-1c'), expected)
        self.assertEqual(window.phrase_buttons[0].cget('style'), 'UserCorrection.TButton')
        self.assertEqual(window.review_style.lookup('UserCorrection.TButton', 'foreground'), '#07559b')
        colored = window.review_style.layout('UserCorrection.TButton')
        normal = window.review_style.layout('TButton')
        self.assertEqual(colored[0][0], 'UserCorrection.background')
        self.assertEqual(colored[0][1], normal[0][1])
        self.assertEqual(root._translation_review_button_images[0].get(4, 4), (184, 216, 248))
        self.assertEqual(window.review_style.lookup('UserCorrection.TButton', 'background'), '#b8d8f8')
        self.assertEqual(window.suggested.get('1.0', 'end-1c'), item['corrected_text'])
        galaxy = next(term for term in window.session.terms if term['target_text'] == '"Milky Way" galaxy')
        window.refresh_terms(galaxy['key'])
        self.assertIn(item['source'], window.term_context_widgets['source'].get('1.0', 'end-1c'))
        self.assertEqual([button.cget('text') for button in window.term_buttons], [button.cget('text') for button in window.phrase_buttons])
        root.clipboard_clear()
        root.clipboard_append('keep clipboard')
        window.transfer_term_model()
        self.assertEqual(root.clipboard_get(), 'keep clipboard')
        window.recover_term_original()
        self.assertEqual(window.term_target_var.get(), 'milk road')
        before = self.path.read_bytes()
        window.transfer_term_model()
        self.assertEqual(window.term_target_var.get(), 'Milky Way')
        self.assertEqual(window.word_var.get(), 'Milky Way')
        self.assertEqual(root.clipboard_get(), 'keep clipboard')
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(window.term()['target_text'], '"Milky Way" galaxy')
        window.term_save_done('accept_model')
        wait()
        self.assertEqual(window.session.row('0')['review']['user_corrected_text'], 'The Milky Way contains substellar objects.')
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], item['target'])
        window.save_current_done()
        wait()
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'The Milky Way contains substellar objects.')
        window.term_save_done('reject_model')
        wait()
        self.assertEqual(window.session.row('0')['review']['user_corrected_text'], 'The milk road contains substellar objects.')
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'The Milky Way contains substellar objects.')
        self.assertEqual(window.term()['review']['action'], 'reject_model')
        window.accept_model_done()
        wait()
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], item['corrected_text'])
        root.after_cancel(window.poll_id)
        window.closed = True
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.path = self.root / 'movie.en.json'
        self.config = self.root / 'movie.language-config.json'
        self.word = {'source': 'Milchstraße', 'translated_wrong': 'milk road', 'translated_correctly': 'Milky Way'}
        self.document = {'schema_version': '1.0', 'language': 'en', 'source_language': 'de',
                         'source': {'path': str(self.root / 'movie.mp4')}, 'text': 'The milk road. Correct.',
                         'segments': [{'id': 't1', 'start': 0, 'end': 3, 'text': 'The milk road.',
                                       'source_text': 'Die Milchstraße.', 'synthesis_text': 'old speech'},
                                      {'id': 't2', 'start': 4, 'end': 5, 'text': 'Correct.', 'source_text': 'Richtig.'}],
                         'translation_assessment': {'schema_version': '1.0', 'latest_run': 'run', 'runs': {
                             'run': {'source_language': 'de', 'target_language': 'en', 'items': [
                                 {'id': 'a1', 'target_ids': ['t1'], 'source': 'Die Milchstraße.', 'target': 'The milk road.',
                                  'status': 'assessed', 'quality': 'poor', 'reason': 'Literal astronomical name',
                                  'corrected_text': 'The Milky Way.', 'words': [self.word]},
                                 {'id': 'a2', 'target_ids': ['t2'], 'source': 'Richtig.', 'target': 'Correct.',
                                  'status': 'assessed', 'quality': 'good', 'words': []}], 'skipped': []}}}}
        self.write()
        self.path.with_suffix('.srt').write_text(render_srt(self.document['segments']), encoding='utf-8')

    def write(self):
        self.path.write_text(json.dumps(self.document, ensure_ascii=False), encoding='utf-8')

    def session(self):
        return TranslationReviewSession(self.path, language_config=self.config)

    def test_filters_and_phrase_edits_preserve_ids_timings_and_source(self):
        session = self.session()
        self.assertEqual(len(session.filtered('Needs review')), 1)
        self.assertEqual(len(session.filtered('Good')), 1)
        session.decide('0', {'t1': 'The Milky Way.'})
        self.assertEqual(len(session.filtered('Needs review')), 0)
        self.assertEqual(len(session.filtered('Reviewed')), 1)
        session.save(session.snapshot())
        result = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(result['segments'][0]['id'], 't1')
        self.assertEqual(result['segments'][0]['start'], 0)
        self.assertEqual(result['segments'][0]['source_text'], 'Die Milchstraße.')
        self.assertNotIn('synthesis_text', result['segments'][0])
        self.assertIn('The Milky Way.', self.path.with_suffix('.srt').read_text())
        self.assertEqual(json.loads(session.backup_path.read_text(encoding='utf-8')), self.document)
        self.assertEqual(len(self.session().filtered('Reviewed')), 1)

    def test_second_save_edits_the_saved_document_and_srt_can_be_preserved(self):
        session = self.session()
        old_srt = self.path.with_suffix('.srt').read_bytes()
        session.decide('0', {'t1': 'First edit.'})
        session.save(session.snapshot(), update_srt=False)
        session.decide('0', {'t1': 'Second edit.'})
        session.save(session.snapshot(), update_srt=False)
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'Second edit.')
        self.assertEqual(self.path.with_suffix('.srt').read_bytes(), old_srt)

    def test_word_approval_edit_rejection_updates_shared_movie_config(self):
        session = self.session()
        session.decide_word('0', 0, 'Milky Way galaxy')
        session.save(session.snapshot(), update_srt=False)
        config = load_language_config(self.config)
        self.assertEqual(remembered_translation({}, 'Milchstraße', 'de', 'en', config=config), 'Milky Way galaxy')
        self.assertEqual(config['translation_suggestions'][0]['status'], 'approved')
        session.decide_word('0', 0, 'Milky Way galaxy', approved=False)
        session.save(session.snapshot(), update_srt=False)
        self.assertIsNone(remembered_translation({}, 'Milchstraße', 'de', 'en', config=load_language_config(self.config)))
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'The milk road.')

    def test_accept_model_phrase_accepts_all_its_terms_and_persists_them(self):
        words = [self.word, {'source': 'Welt', 'translated_wrong': 'planet', 'translated_correctly': 'world'}]
        self.document['translation_assessment']['runs']['run']['items'][0]['words'] = words
        self.write()
        session = self.session()
        session.decide_word('0', 0, '"Milky Way"')
        session.decide_word('0', 1, 'planet', approved=False)
        session.decide('0', {'t1': 'The Milky Way.'}, action='accept_model')
        for index, word in enumerate(words):
            term = next(term for term in session.terms if ('0', index) in term['references'])
            self.assertEqual(term['target_text'], word['translated_correctly'])
            self.assertEqual(term['status'], 'approved')
            self.assertTrue(term['review']['done'])
            self.assertEqual(term['review']['action'], 'accept_model')
        self.assertFalse(session.row('0')['review']['term_review_needed'])
        session.save(session.snapshot(), update_srt=False)
        config = load_language_config(self.config)
        for word in words:
            self.assertEqual(remembered_translation({}, word['source'], 'de', 'en', config=config), word['translated_correctly'])
        self.assertEqual(self.session().filtered('Needs review'), [])

    def test_gui_accept_phrase_does_not_restore_stale_term_editor_value(self):
        import tkinter as tk
        from video_audio_translator.translation_review_ui import TranslationReviewWindow
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window = TranslationReviewWindow(root, SimpleNamespace(input=self.path, language_config=self.config,
                    run_key=None, filter='Needs review', update_srt=False))
        def wait():
            deadline = time.monotonic()+5
            while window.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            root.update()
            self.assertFalse(window.busy)
        wait()
        window.term_target_var.set('"Milky Way"')
        window.accept_model_done()
        wait()
        self.assertEqual(window.table.get_children(), ())
        config = load_language_config(self.config)
        self.assertEqual(remembered_translation({}, 'Milchstraße', 'de', 'en', config=config), 'Milky Way')
        approved = [entry for entry in config['translation_suggestions'] if entry['status'] == 'approved']
        self.assertEqual(len(approved), 1)
        self.assertTrue(approved[0]['review']['done'])
        self.assertEqual(approved[0]['review']['action'], 'accept_model')
        root.after_cancel(window.poll_id)
        window.closed = True

    def test_external_edits_do_not_get_overwritten(self):
        session = self.session()
        session.decide('0', {'t1': 'The Milky Way.'})
        self.path.write_text('{"external":"keep"}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'externally'):
            session.save(session.snapshot())
        self.assertTrue(session.dirty)
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')), {'external': 'keep'})

    def test_external_srt_edit_can_be_preserved_by_disabling_update(self):
        session = self.session()
        session.decide('0', {'t1': 'The Milky Way.'})
        self.path.with_suffix('.srt').write_text('user edited subtitles', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Subtitles changed'):
            session.save(session.snapshot())
        session.save(session.snapshot(), update_srt=False)
        self.assertEqual(self.path.with_suffix('.srt').read_text(), 'user edited subtitles')

    def test_stale_review_reappears_and_multisegment_edit_requires_each_owner(self):
        session = self.session()
        session.decide('0')
        session.save(session.snapshot(), update_srt=False)
        data = json.loads(self.path.read_text(encoding='utf-8'))
        data['segments'][0]['text'] = 'External new text.'
        self.path.write_text(json.dumps(data), encoding='utf-8')
        self.assertTrue(self.session().filtered('Needs review')[0]['stale'])
        session = self.session()
        session.rows[0]['target_ids'] = ['t1', 't2']
        with self.assertRaisesRegex(ValueError, 'every segment'):
            session.decide('0', {'t1': 'Only half'})

    def test_unassessed_translation_is_reviewable(self):
        del self.document['translation_assessment']
        self.write()
        session = self.session()
        self.assertEqual(len(session.filtered('Unassessed')), 2)
        session.decide('0')
        session.save(session.snapshot(), update_srt=False)
        self.assertEqual(len(self.session().filtered('Reviewed')), 1)

    def add_config_term(self):
        from video_audio_translator.language_config import save_translation_suggestions
        save_translation_suggestions(self.config, [{'source_language': 'de', 'target_language': 'en',
            'source_text': 'Welt', 'target_text': 'world', 'wrong_translations': ['planet'], 'assessment_ids': ['outside']}], 'other-run')

    def test_terms_are_searchable_and_reviewable_without_an_associated_phrase(self):
        self.add_config_term()
        session = self.session()
        terms = session.filtered_terms(search='PLANET')
        self.assertEqual(len(terms), 1)
        self.assertEqual(terms[0]['references'], [])
        self.assertEqual(len(session.filtered_terms(search='Milchstraße')), 1)
        self.assertEqual(len(session.filtered_terms(search='Milky Way')), 1)
        session.decide_term(terms[0]['key'], 'Earth')
        self.assertEqual(len(session.filtered_terms('Approved')), 1)
        session.save(session.snapshot(), update_srt=False)
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'], self.document['segments'])
        self.assertEqual(remembered_translation({}, 'Welt', 'de', 'en', config=load_language_config(self.config)), 'Earth')
        self.assertEqual(len(self.session().filtered_terms('Approved', 'Earth')), 1)

    def test_replaced_rejected_term_is_done_and_cannot_overwrite_approved_translation(self):
        from video_audio_translator.language_config import save_translation_suggestions
        save_translation_suggestions(self.config, [{'source_language': 'de', 'target_language': 'en',
            'source_text': self.word['source'], 'target_text': self.word['translated_correctly'],
            'wrong_translations': [self.word['translated_wrong']], 'assessment_ids': ['a1']}], 'run')
        session = self.session()
        session.decide_word('0', 0, '"Milky Way"')
        session.save(session.snapshot(), update_srt=False)
        session = self.session()
        rejected = session.filtered_terms('Rejected')[0]
        self.assertTrue(rejected['review']['done'])
        self.assertEqual(rejected['review']['action'], 'superseded')
        self.assertEqual(session.filtered_terms('Needs review'), [])
        self.assertEqual(len(session.filtered_terms('Done')), 2)
        before = self.config.read_bytes()
        with self.assertRaisesRegex(ValueError, 'superseded'):
            session.decide_term(rejected['key'], 'Milky Way', action='accept_model')
        self.assertEqual(self.config.read_bytes(), before)
        self.assertFalse(session.dirty)
        self.assertEqual(remembered_translation({}, self.word['source'], 'de', 'en', config=load_language_config(self.config)), '"Milky Way"')
        import tkinter as tk
        from video_audio_translator.translation_review_ui import TranslationReviewWindow
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window = TranslationReviewWindow(root, SimpleNamespace(input=self.path, language_config=self.config,
                    run_key=None, filter='All', update_srt=False))
        deadline = time.monotonic()+5
        while window.busy and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        root.update()
        window.refresh_terms(rejected['key'])
        self.assertTrue(window.term_buttons[0].instate(['disabled']))
        self.assertTrue(window.term_buttons[1].instate(['disabled']))
        self.assertTrue(window.term_buttons[2].instate(['disabled']))
        self.assertFalse(window.term_buttons[3].instate(['disabled']))
        self.assertIn('Historical rejected', window.term_model_var.get())
        self.assertEqual(str(window.term_entry.cget('state')), 'readonly')
        root.after_cancel(window.poll_id)
        window.closed = True

    def test_term_decisions_are_deduplicated_and_shared_across_phrases(self):
        self.document['translation_assessment']['runs']['run']['items'][1]['words'] = [copy.deepcopy(self.word)]
        self.write()
        session = self.session()
        self.assertEqual(len(session.terms), 1)
        self.assertEqual(len(session.terms[0]['references']), 2)
        session.decide_term(session.terms[0]['key'], 'Milky Way galaxy')
        for row in session.rows:
            self.assertEqual(row['review']['word_decisions'][-1]['target_text'], 'Milky Way galaxy')
        session.save(session.snapshot(), update_srt=False)
        self.assertEqual(len(load_language_config(self.config)['translation_extension']), 1)

    def test_editing_term_into_an_existing_translation_merges_duplicate_rows(self):
        from video_audio_translator.language_config import save_translation_suggestions
        save_translation_suggestions(self.config, [{'source_language': 'de', 'target_language': 'en',
            'source_text': self.word['source'], 'target_text': 'Milky Way galaxy',
            'wrong_translations': ['milky road'], 'assessment_ids': ['outside']}], 'other-run')
        session = self.session()
        self.assertEqual(len(session.terms), 2)
        term = next(term for term in session.terms if term['target_text'] == 'Milky Way')
        session.decide_term(term['key'], 'Milky Way galaxy')
        self.assertEqual(len(session.terms), 1)
        self.assertEqual(set(session.terms[0]['wrong_translations']), {'milk road', 'milky road'})
        self.assertEqual(session.terms[0]['references'], [('0', 0)])

    def test_gui_terms_tab_saves_without_sentence_navigation(self):
        import tkinter as tk
        from video_audio_translator.translation_review_ui import TranslationReviewWindow
        self.add_config_term()
        root = tk.Tk()
        root.withdraw()
        args = SimpleNamespace(input=self.path, language_config=self.config, run_key=None,
                               filter='Needs review', update_srt=False)
        window = TranslationReviewWindow(root, args)
        self.addCleanup(root.destroy)
        def wait():
            deadline = time.monotonic()+5
            while window.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            root.update()
            self.assertFalse(window.busy)
        wait()
        self.assertEqual([window.notebook.tab(tab, 'text') for tab in window.notebook.tabs()], ['Phrases', 'Terms'])
        window.notebook.select(window.terms_tab)
        window.term_search_var.set('planet')
        window.refresh_terms()
        root.update()
        self.assertEqual(len(window.term_table.get_children()), 1)
        self.assertEqual(window.term()['source_text'], 'Welt')
        window.current_key = None
        window.term_target_var.set('Earth')
        window.term_decision(True)
        window.save()
        wait()
        self.assertEqual(remembered_translation({}, 'Welt', 'de', 'en', config=load_language_config(self.config)), 'Earth')
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'], self.document['segments'])
        root.after_cancel(window.poll_id)
        window.closed = True

    def test_good_rows_are_recovered_from_cache_without_becoming_findings(self):
        cache = self.root / 'cache'
        cache.mkdir()
        report = self.document['translation_assessment']['runs']['run']
        good = report['items'].pop()
        base = cache / 'batch-000001-attempt-test'
        from video_audio_translator.translation_assessment import digest
        request = {'batch': {'items': [good]}}
        request_key = digest(request)
        base.with_suffix('.request.json').write_text(json.dumps(request), encoding='utf-8')
        (cache / 'batch-000001.result.json').write_text(json.dumps({'request_key': request_key, 'outcome': {'results': {
            'a2': {'id': 'a2', 'quality': 'good', 'words': []}}}}), encoding='utf-8')
        report.update(omit_good=True, artifact_directory=str(cache), batches=[
            {'number': 1, 'status': 'assessed', 'artifacts': str(base), 'request_key': request_key}])
        self.write()
        session = self.session()
        self.assertEqual(len(session.filtered('Good')), 1)
        self.assertEqual(len(session.filtered('Needs review')), 1)
        session.decide('1')
        session.save(session.snapshot(), update_srt=False)
        report = json.loads(self.path.read_text(encoding='utf-8'))['translation_assessment']['runs']['run']
        self.assertEqual(len(report['items']), 1)

    def test_failed_terminology_save_retains_phrase_and_word_drafts(self):
        session = self.session()
        before = self.path.read_bytes()
        session.decide('0', {'t1': 'The Milky Way.'})
        session.decide_word('0', 0, 'Milky Way')
        with patch('video_audio_translator.translation_review.save_translation_reviews', side_effect=ValueError('External config edit')):
            with self.assertRaisesRegex(ValueError, 'External config'):
                session.save(session.snapshot())
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(session.dirty)
        self.assertEqual(len(session.pending_words), 1)
        self.assertEqual(session.current_texts(session.row('0')), {'t1': 'The Milky Way.'})

    def test_gui_load_edit_word_and_save_without_inference(self):
        import tkinter as tk
        from video_audio_translator.translation_review_ui import TranslationReviewWindow
        root = tk.Tk()
        root.withdraw()
        args = SimpleNamespace(input=self.path, language_config=self.config, run_key=None,
                               filter='Needs review', update_srt=True)
        window = TranslationReviewWindow(root, args)
        self.addCleanup(lambda: root.destroy() if root.winfo_exists() else None)
        def wait():
            deadline = time.monotonic()+5
            while window.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            root.update()
            self.assertFalse(window.busy)
        wait()
        self.assertEqual(window.table.get_children(), ('0',))
        self.assertEqual(window.target_editor.get('1.0', 'end-1c'), 'The milk road.')
        self.assertFalse(window.correction_button.instate(['disabled']))
        window.use_correction()
        self.assertEqual(window.target_editor.get('1.0', 'end-1c'), 'The Milky Way.')
        self.assertFalse(window.correction_button.instate(['disabled']))
        window.target_editor.insert('end', ' Changed')
        root.update()
        self.assertFalse(window.correction_button.instate(['disabled']))
        window.use_correction()
        row = window.session.row('0')
        correction = row.pop('corrected_text')
        window.update_correction_button()
        self.assertTrue(window.correction_button.instate(['disabled']))
        row['corrected_text'] = correction
        window.stage_phrase()
        window.filter_var.set('All')
        window.refresh('0')
        window.words.selection_set('0')
        window.select_word()
        window.word_decision(True)
        window.save()
        wait()
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'The Milky Way.')
        self.assertEqual(load_language_config(self.config)['translation_suggestions'][0]['status'], 'approved')
        root.after_cancel(window.poll_id)
        window.closed = True

    def test_phrase_actions_share_one_row_and_save_done_shortcuts_immediately(self):
        import tkinter as tk
        from video_audio_translator.translation_review_ui import TranslationReviewWindow
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window = TranslationReviewWindow(root, SimpleNamespace(input=self.path, language_config=self.config,
                    run_key=None, filter='All', update_srt=False))
        def wait():
            deadline = time.monotonic()+5
            while window.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            root.update()
            self.assertFalse(window.busy)
        wait()
        self.assertEqual([button.cget('text') for button in window.phrase_buttons], [
            'Save current & mark done', 'Accept model suggestion / save / done',
            'Reject model suggestion / save / done', 'Transfer model text', 'Recover original'])
        self.assertEqual(len({str(button.master) for button in window.phrase_buttons}), 1)
        self.assertEqual({button.winfo_class() for button in window.phrase_buttons}, {'TButton'})
        self.assertEqual(window.phrase_buttons[0].cget('style'), 'TButton')
        window.target_editor.delete('1.0', 'end')
        window.target_editor.insert('1.0', 'My edited wording.')
        window.save_current_done()
        wait()
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'My edited wording.')
        before = self.path.read_bytes()
        root.clipboard_clear()
        root.clipboard_append('keep clipboard')
        window.transfer_model_text()
        self.assertEqual(root.clipboard_get(), 'keep clipboard')
        self.assertEqual(window.target_editor.get('1.0', 'end-1c'), 'The Milky Way.')
        self.assertEqual(self.path.read_bytes(), before)
        window.recover_original()
        self.assertEqual(window.target_editor.get('1.0', 'end-1c'), 'The milk road.')
        self.assertEqual(self.path.read_bytes(), before)
        window.accept_model_done()
        wait()
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'The Milky Way.')
        window.reject_model_done()
        wait()
        result = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(result['segments'][0]['text'], 'The milk road.')
        self.assertEqual(result['translation_assessment']['runs']['run']['items'][0]['review']['status'], 'dismissed')
        self.assertEqual(self.session().original_texts['t1'], 'The milk road.')
        root.after_cancel(window.poll_id)
        window.closed = True

    def test_accept_model_removes_phrase_from_needs_review_after_save(self):
        import tkinter as tk
        from video_audio_translator.translation_review_ui import TranslationReviewWindow
        item = self.document['translation_assessment']['runs']['run']['items'][0]
        item['source'] = 'Auf der Sonne sehen wir solche Bogenentladungen, die Magnetfeldern folgen.'
        item['review'] = {'term_review_needed': True, 'term_integration': [
            {'source': 'hier', 'status': 'not_found', 'term_key': 'old-hier'}]}
        self.write()
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window = TranslationReviewWindow(root, SimpleNamespace(input=self.path, language_config=self.config,
                    run_key=None, filter='Needs review', update_srt=False))
        def wait():
            deadline = time.monotonic()+5
            while window.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            root.update()
            self.assertFalse(window.busy)
        wait()
        window.search_var.set('Bogenentladungen,')
        window.refresh()
        self.assertEqual(window.table.get_children(), ('0',))
        window.correction_button.invoke()
        window.target_editor.event_generate('<<Modified>>', when='tail')
        wait()
        self.assertFalse(window.unstaged)
        self.assertEqual(window.table.get_children(), ())
        self.assertEqual(self.session().filtered('Needs review', 'Bogenentladungen,'), [])
        self.assertTrue(self.session().row('0')['review']['done'])
        root.after_cancel(window.poll_id)
        window.closed = True

    def test_done_advances_to_next_filtered_sorted_phrase_and_term(self):
        import tkinter as tk
        from video_audio_translator.translation_review_ui import TranslationReviewWindow
        for descending in (False, True):
            with self.subTest(descending=descending):
                self.config.unlink(missing_ok=True)
                self.document['segments'] = [dict(id=f't{i}', start=i*2, end=i*2+1,
                    text=f'Original {i}.', source_text=f'Quelle {i}.') for i in range(4)]
                self.document['translation_assessment']['runs']['run']['items'] = [dict(
                    id=f'a{i}', target_ids=[f't{i}'], source=f'Quelle {i}.', target=f'Original {i}.',
                    corrected_text=f'Model correction {i}.', status='assessed', quality='poor', reason='Check translation',
                    words=[dict(source=f'Term {i}', translated_wrong=f'old {i}', translated_correctly=f'new {i}')]) for i in range(4)]
                self.write()
                root = tk.Tk()
                root.withdraw()
                window = TranslationReviewWindow(root, SimpleNamespace(input=self.path, language_config=self.config,
                            run_key=None, filter='Needs review', update_srt=False))
                def cleanup(root=root, window=window):
                    if not window.closed:
                        window.closed = True
                        root.after_cancel(window.poll_id)
                        root.destroy()
                self.addCleanup(cleanup)
                def wait():
                    deadline = time.monotonic()+5
                    while window.busy and time.monotonic() < deadline:
                        root.update()
                        time.sleep(0.01)
                    root.update()
                    self.assertFalse(window.busy)
                wait()
                window.sort_column(window.table, 'time')
                if descending:
                    window.sort_column(window.table, 'time')
                before = window.table.get_children()
                window.refresh(before[1])
                window.accept_model_done()
                wait()
                self.assertEqual(window.current_key, before[2])
                self.assertEqual(window.table.focus(), before[2])
                before = window.table.get_children()
                window.refresh(before[-1])
                window.reject_model_done()
                wait()
                self.assertEqual(window.current_key, before[-2])
                window.notebook.select(window.terms_tab)
                window.term_filter_var.set('Needs review')
                window.refresh_terms()
                window.sort_column(window.term_table, 'source')
                if descending:
                    window.sort_column(window.term_table, 'source')
                before = window.term_table.get_children()
                window.refresh_terms(before[1])
                window.term_save_done('accept_model')
                wait()
                self.assertEqual(window.current_term_key, before[2])
                self.assertEqual(window.term_table.focus(), before[2])
                before = window.term_table.get_children()
                window.refresh_terms(before[-1])
                window.term_save_done('reject_model')
                wait()
                self.assertEqual(window.current_term_key, before[-2])
                cleanup()

    def test_close_yes_waits_for_save_then_closes_and_failure_keeps_edits_open(self):
        import tkinter as tk
        from video_audio_translator.translation_review_ui import TranslationReviewWindow
        for fail in (False, True):
            with self.subTest(save_fails=fail):
                self.write()
                root = tk.Tk()
                root.withdraw()
                window = TranslationReviewWindow(root, SimpleNamespace(input=self.path, language_config=self.config,
                            run_key=None, filter='All', update_srt=False))
                def cleanup(root=root, window=window):
                    if not window.closed:
                        window.closed = True
                        root.after_cancel(window.poll_id)
                        root.destroy()
                self.addCleanup(cleanup)
                deadline = time.monotonic()+5
                while window.busy and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                root.update()
                window.target_editor.delete('1.0', 'end')
                window.target_editor.insert('1.0', 'Saved while closing.')
                root.update()
                save = window.session.save
                with patch('tkinter.messagebox.askyesnocancel', return_value=True), patch(
                        'tkinter.messagebox.showerror'), patch.object(window.session, 'save',
                            side_effect=ValueError('Cannot publish') if fail else save):
                    window.close()
                    deadline = time.monotonic()+5
                    while window.busy and not window.closed and time.monotonic() < deadline:
                        root.update()
                        time.sleep(0.01)
                if fail:
                    self.assertFalse(window.closed)
                    self.assertFalse(window.close_after_save)
                    self.assertTrue(window.session.dirty)
                    self.assertEqual(window.session.segments['t1']['text'], 'Saved while closing.')
                else:
                    self.assertTrue(window.closed)
                    self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'Saved while closing.')

    def test_all_column_headers_toggle_sort_without_changing_drafts_or_selection(self):
        import tkinter as tk
        from video_audio_translator.translation_review_ui import TranslationReviewWindow
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window = TranslationReviewWindow(root, SimpleNamespace(input=self.path, language_config=self.config,
                    run_key=None, filter='All', update_srt=False))
        deadline = time.monotonic()+5
        while window.busy and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        root.update()
        self.assertFalse(window.busy)
        for table in (window.table, window.term_table, window.words):
            for column in table['columns']:
                callback = table.heading(column, 'command')
                self.assertTrue(callback)
                root.tk.call(callback)
                self.assertEqual(window.sort_orders[table], (column, False))
                self.assertTrue(table.heading(column, 'text').endswith('▲'))
                root.tk.call(callback)
                self.assertEqual(window.sort_orders[table], (column, True))
                self.assertTrue(table.heading(column, 'text').endswith('▼'))
        window.session.rows[0]['start'], window.session.rows[1]['start'] = 10.0, 2.0
        window.table.set('0', 'time', '10.0s')
        window.table.set('1', 'time', '2.0s')
        window.target_editor.insert('end', ' Draft')
        root.update()
        selected = window.table.selection()
        window.sort_column(window.table, 'time')
        self.assertEqual(window.table.get_children(), ('1', '0'))
        self.assertEqual(window.table.selection(), selected)
        self.assertTrue(window.target_editor.get('1.0', 'end-1c').endswith(' Draft'))
        self.assertFalse(window.session.dirty)
        window.term_table.insert('', 'end', iid='ten', values=('z', '', 'ten', 'automatic', 10))
        window.term_table.insert('', 'end', iid='two', values=('y', '', 'two', 'automatic', 2))
        window.sort_column(window.term_table, 'uses')
        self.assertEqual([int(window.term_table.set(key, 'uses')) for key in window.term_table.get_children()], [1, 2, 10])
        window.refresh_terms()
        self.assertEqual(window.sort_orders[window.term_table], ('uses', False))
        root.after_cancel(window.poll_id)
        window.closed = True

    def test_home_end_keys_navigate_visible_sorted_rows_without_buttons(self):
        import tkinter as tk
        from video_audio_translator.translation_review_ui import TranslationReviewWindow
        self.document['translation_assessment']['runs']['run']['items'][0]['words'].append({
            'source': 'Welt', 'translated_wrong': 'planet', 'translated_correctly': 'world'})
        self.write()
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window = TranslationReviewWindow(root, SimpleNamespace(input=self.path, language_config=self.config,
                    run_key=None, filter='All', update_srt=False))
        deadline = time.monotonic()+5
        while window.busy and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        root.update()
        window.sort_column(window.table, 'time')
        window.sort_column(window.table, 'time')
        window.navigate_table(window.table)
        self.assertEqual(window.current_key, '1')
        window.navigate_table(window.table, True)
        self.assertEqual(window.current_key, '0')
        window.target_editor.insert('end', ' Draft')
        root.update()
        window.navigate_table(window.table)
        self.assertEqual(window.current_key, '1')
        self.assertTrue(window.session.segments['t1']['text'].endswith(' Draft'))
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['segments'][0]['text'], 'The milk road.')
        window.navigate_table(window.table, True)
        for table in (window.words, window.term_table):
            window.sort_column(table, 'source')
            window.sort_column(table, 'source')
            for last in (False, True):
                window.navigate_table(table, last)
                target = table.get_children()[-1 if last else 0]
                self.assertEqual(table.selection(), (target,))
                self.assertEqual(table.focus(), target)
            self.assertTrue(table.bind('<Home>'))
            self.assertTrue(table.bind('<End>'))
        window.search_var.set('no matching phrase')
        window.refresh()
        self.assertEqual(window.navigate_table(window.table), 'break')
        self.assertEqual(window.table.selection(), ())
        root.after_cancel(window.poll_id)
        window.closed = True


if __name__ == '__main__':
    unittest.main()
