"""Optional bounded white noise for digital silence in replacement narration."""

import json
import math
from contextlib import contextmanager
from fractions import Fraction
from tempfile import TemporaryDirectory
from pathlib import Path


def noise_volume(value):
    if isinstance(value, bool):
        raise ValueError("White noise volume must be a finite number from 0 to 1.")
    result = float(value)
    if not math.isfinite(result) or not 0 <= result <= 1:
        raise ValueError("White noise volume must be a finite number from 0 to 1.")
    return result


class PauseNoise:
    """Treat 10 ms blocks below -100 dBFS as digital silence, across frames."""

    def __init__(self, rate, volume):
        import numpy as np
        self.sample = np.random.default_rng(0).uniform(-volume, volume, rate * 300).astype('float32')
        self.position = 0
        self.block = max(1, rate // 100)

    def apply(self, samples):
        import numpy as np
        result = samples.copy()
        for start in range(0, result.shape[1], self.block):
            end = min(start + self.block, result.shape[1])
            if np.max(np.abs(samples[:, start:end])) > 0.00001:
                self.position = 0
                continue
            count = min(end - start, len(self.sample) - self.position)
            if count:
                result[:, start:start + count] += self.sample[self.position:self.position + count]
                self.position += count
        return result


@contextmanager
def noisy_narration(path, volume):
    """Encode a temporary AAC track; clean up on success and on any failure."""
    import av

    with TemporaryDirectory(prefix='vat-noise-') as directory:
        target = Path(directory) / 'narration.m4a'
        with av.open(str(path)) as source, av.open(str(target), 'w') as output:
            if len(source.streams.audio) != 1 or source.streams.audio[0].codec_context.name != 'aac':
                raise ValueError('Replacement audio must contain exactly one AAC track.')
            original = source.streams.audio[0]
            rate = original.codec_context.sample_rate
            layout = original.codec_context.layout.name
            stream = output.add_stream('aac', rate=rate)
            stream.layout = layout
            stream.bit_rate = original.codec_context.bit_rate or 128000
            resampler = av.AudioResampler(format='fltp', layout=layout, rate=rate)
            noise = PauseNoise(rate, volume)
            position = 0

            def encode(frame):
                nonlocal position
                values = noise.apply(frame.to_ndarray())
                prepared = av.AudioFrame.from_ndarray(values, format='fltp', layout=layout)
                prepared.sample_rate = rate
                prepared.time_base = Fraction(1, rate)
                prepared.pts = position
                position += prepared.samples
                for packet in stream.encode(prepared):
                    output.mux(packet)

            for decoded in source.decode(original):
                for frame in resampler.resample(decoded):
                    encode(frame)
            for frame in resampler.resample(None):
                encode(frame)
            for packet in stream.encode(None):
                output.mux(packet)
        report_path = path.with_suffix('.json')
        if report_path.is_file():
            report = json.loads(report_path.read_text(encoding='utf-8'))
            report['audio_path'] = str(target)
            target.with_suffix('.json').write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')
        yield target
