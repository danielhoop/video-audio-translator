import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from video_audio_translator.output import output_in_directory, default_transcription_output
from video_audio_translator.synthesis import synthesis_paths
from video_audio_translator.muxing import video_output_path
from video_audio_translator.video_translation import visual_output_paths


class OutputDirectoryTests(unittest.TestCase):
    def test_directory_preserves_conventional_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            media = directory / 'film.mp4'
            transcript = directory / 'film.de.transcript.json'
            destination = directory / 'destination'
            destination.mkdir()
            conventional = default_transcription_output(media, 'de')
            self.assertEqual(output_in_directory(destination, conventional), destination / conventional.name)
            normal = synthesis_paths(transcript, None, 'model', 'voice', False, language='de')
            selected = synthesis_paths(transcript, destination, 'model', 'voice', False, language='de')
            self.assertEqual(selected, tuple(destination / path.name for path in normal))
            normal_video = video_output_path(media, directory, 'en')
            self.assertEqual(video_output_path(media, directory, 'en', destination), destination / normal_video.name)
            args = SimpleNamespace(output=destination, ocr_output=None, translation_output=None,
                                   source_language='de', target_language='en', start=None, end=None)
            output = visual_output_paths(args, media)[2]
            self.assertEqual(output.parent, destination)
            self.assertTrue(output.name.endswith('.mp4'))

    def test_non_directory_is_explicit_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'new-name'
            self.assertEqual(output_in_directory(path, Path('default.json')), path)


if __name__ == '__main__':
    unittest.main()
