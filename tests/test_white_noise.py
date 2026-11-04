import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from video_audio_translator.white_noise import PauseNoise, noise_volume, noisy_narration


class WhiteNoiseTests(unittest.TestCase):
    def test_config_controls_default_and_bare_flag(self):
        import json
        from video_audio_translator.cli import build_parser
        from video_audio_translator.backend_registry import read_global_config
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            config = read_global_config(None)
            config['defaults']['mux']['white-noise'] = 0.00002
            path.write_text(json.dumps(config), encoding='utf-8')
            parser = build_parser(path)
            for command, required in [('mux', ['--audio', 'speech.m4a']),
                                      ('run', ['--target-language', 'en'])]:
                base = [command, '--input', 'video.mp4', *required]
                self.assertEqual(parser.parse_args(base).white_noise, 0.00002)
                self.assertEqual(parser.parse_args([*base, '--white-noise']).white_noise, 0.00002)
                self.assertEqual(parser.parse_args([*base, '--white-noise', '0']).white_noise, 0)
                self.assertEqual(parser.parse_args([*base, '--white-noise', '0.0001']).white_noise, 0.0001)

    def test_mux_full_and_selected_range(self):
        import test_video_translation as samples
        from video_audio_translator.cli import build_parser
        from video_audio_translator.muxing import run_mux
        sample = samples.MediaTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.addCleanup(sample.tearDown)
        sample.create_media()
        for selection in ([], ['--from', '0.5', '--to', '1.5']):
            args = build_parser().parse_args(['mux', '--input', str(sample.media),
                '--audio', str(sample.audio), '--white-noise', '--overwrite', *selection])
            self.assertEqual(args.white_noise, 0.00001)
            run_mux(args)
            self.assertTrue(args.result_video.is_file())

    def test_pause_limit_and_reset_preserve_speech(self):
        noise = PauseNoise(100, 0.001)
        silence = np.zeros((1, 30100), dtype='float32')
        filled = noise.apply(silence)
        self.assertTrue(np.any(filled[:, :30000]))
        self.assertFalse(np.any(filled[:, 30000:]))
        speech = np.full((1, 100), 0.1, dtype='float32')
        np.testing.assert_array_equal(noise.apply(speech), speech)
        self.assertTrue(np.any(noise.apply(silence[:, :100])))

    def test_invalid_levels(self):
        for value in (-1, 1.1, 'nan', 'inf', True):
            with self.assertRaises(ValueError):
                noise_volume(value)

    def test_aac_roundtrip_and_cleanup(self):
        import av
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'source.m4a'
            with av.open(str(source), 'w') as container:
                stream = container.add_stream('aac', rate=24000)
                stream.layout = 'mono'
                frame = av.AudioFrame.from_ndarray(np.zeros((1, 24000), dtype='float32'), format='fltp', layout='mono')
                frame.sample_rate = 24000
                for packet in stream.encode(frame):
                    container.mux(packet)
                for packet in stream.encode(None):
                    container.mux(packet)
            with noisy_narration(source, 0.001) as target:
                with av.open(str(target)) as result:
                    data = np.concatenate([f.to_ndarray() for f in result.decode(audio=0)], axis=1)
                self.assertGreater(float(np.sqrt(np.mean(data * data))), 0.0001)
            self.assertFalse(target.exists())
            self.assertTrue(source.exists())
