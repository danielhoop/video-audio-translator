"""Engine-level visual selection and deduplication checks without live inference."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from video_audio_translator.cli import build_parser
from video_audio_translator.models import model_config
from video_audio_translator.video_translation import translate_tracks
from video_audio_translator.backends.codex import CodexBackend

class VisualQueueTests(unittest.TestCase):
    def test_rejected_opt_in_and_duplicate_inference_once(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
            folder = Path(tmp)
            for include in (False, True):
                args = build_parser().parse_args(['translate-video-text','--input',str(folder/'video.mp4'),
                    '--source-language','de','--target-language','en','--translation-backend','codex',
                    '--translation-backend-option', 'context=none',
                    '--translate-rejected', str(include).lower()])
                args.invocation = []
                args.translation_threads = 4
                model = model_config('translate',source_language='de',target_language='en',backend='codex')
                texts = [('Sonne',True,None),('Sonne',True,None),('Abgelehnt',False,'rejected'),
                         ('Wolke',True,'rejected')]
                doc = {'source':{'path':str(folder/'video.mp4')},'source_language':'de','processing':{},
                       'tracks':[{'id':str(i),'text':text,'enabled':enabled,'review_status':status,
                                  'reviewed':True,'review_reasons':[],'start':i,'end':i+1}
                                 for i,(text,enabled,status) in enumerate(texts)]}
                calls=[]
                def infer(engine, values):
                    calls.extend(values)
                    return ['Translated '+value for value in values]
                with patch('video_audio_translator.backends.codex.executable_command',return_value=['codex']), \
                     patch.object(CodexBackend,'_translate',infer):
                    result=translate_tracks(args,doc,folder/f'visual-{include}.en.json',model,folder/'model')
                self.assertEqual(calls.count('Sonne'),1)
                self.assertEqual(set(calls), {'Sonne','Abgelehnt','Wolke'} if include else {'Sonne'})
                self.assertEqual(result['tracks'][0]['translated_text'], result['tracks'][1]['translated_text'])
                for track in result['tracks'][2:]:
                    self.assertEqual('translated_text' in track,include)
                self.assertFalse(result['tracks'][2]['enabled'])

    def test_cli_default(self):
        parser=build_parser()
        for command in ('translate-video-text','run'):
            args=parser.parse_args([command,'--input','video.mp4','--target-language','en'])
            self.assertFalse(args.translate_rejected)

if __name__=='__main__': unittest.main()
