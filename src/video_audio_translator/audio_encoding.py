"""Stream PCM to compressed audio using PyAV's bundled FFmpeg libraries."""

from fractions import Fraction


DEFAULT_AUDIO_BIT_RATE_BPS = 125_000


def narration_bit_rate(document: dict, override: int | None = None) -> tuple[int, str]:
    if override is not None:
        return override, "--audio-bitrate"
    value = (document.get("source") or {}).get("audio_bit_rate_bps")
    if type(value) is int and value > 0:
        return value, "source.audio_bit_rate_bps"
    return DEFAULT_AUDIO_BIT_RATE_BPS, "default"


class AudioWriter:
    """Accept mono signed 16-bit PCM without an uncompressed temporary track."""

    def __init__(self, path, sample_rate: int, *, codec: str, bit_rate: int | None = None):
        import av

        self.container = av.open(str(path), mode="w", format="mp4" if codec == "aac" else "flac")
        try:
            self.stream = self.container.add_stream(codec, rate=sample_rate)
            self.stream.layout = "mono"
            if bit_rate is not None:
                self.stream.bit_rate = bit_rate
            self.sample_rate = sample_rate
            self.position = 0
        except BaseException:
            self.container.close()
            raise

    def __enter__(self):
        return self

    def writeframesraw(self, pcm: bytes) -> None:
        import av
        import numpy as np

        if len(pcm) % 2:
            raise ValueError("PCM data must contain complete 16-bit samples.")
        # Bound memory use for long clips, including encoder conversion buffers.
        for offset in range(0, len(pcm), self.sample_rate * 2):
            samples = np.frombuffer(pcm[offset:offset + self.sample_rate * 2], dtype="<i2")
            frame = av.AudioFrame.from_ndarray(samples.reshape(1, -1), format="s16", layout="mono")
            frame.sample_rate = self.sample_rate
            frame.time_base = Fraction(1, self.sample_rate)
            frame.pts = self.position
            self.position += len(samples)
            for packet in self.stream.encode(frame):
                self.container.mux(packet)

    def __exit__(self, exc_type, exc, traceback):
        try:
            if exc_type is None:
                for packet in self.stream.encode(None):
                    self.container.mux(packet)
        finally:
            self.container.close()
