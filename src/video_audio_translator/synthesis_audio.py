"""Audio operations shared by synthesis adapters; no engine dependencies."""

import math
from fractions import Fraction
from pathlib import Path


def configured_model_file(directory: Path, model: dict) -> Path:
    """Require the native model file to belong to the validated download manifest."""
    name = model.get("model_file")
    names = [entry["name"] for entry in model.get("files", [])]
    if not isinstance(name, str) or name not in names:
        raise ValueError("Synthesis model_file must name a file in the model's files manifest.")
    path = (directory / name).resolve()
    if not path.is_relative_to(directory.resolve()) or not path.is_file():
        raise ValueError(f"Synthesis model file is missing or outside its directory: {name!r}")
    return path


def change_tempo(audio, sample_rate: int, speed: float):
    """Change duration without changing pitch using bundled FFmpeg's atempo filter."""
    if not math.isfinite(speed) or not 0.5 <= speed <= 2.0:
        raise ValueError("Synthesis speed must be between 0.5 and 2.0.")
    if speed == 1.0:
        return audio
    import av
    import numpy as np

    samples = np.asarray(audio, dtype=np.float32)
    if samples.ndim != 1 or not len(samples) or not np.isfinite(samples).all():
        raise ValueError("Cannot change tempo of empty or invalid mono audio.")
    graph = av.filter.Graph()
    source = graph.add_abuffer(sample_rate=sample_rate, format="flt", layout="mono",
                               time_base=Fraction(1, sample_rate))
    tempo = graph.add("atempo", args=str(speed))
    sink = graph.add("abuffersink")
    source.link_to(tempo)
    tempo.link_to(sink)
    graph.configure()
    chunks = []

    def drain():
        while True:
            try:
                chunks.append(sink.pull().to_ndarray().reshape(-1))
            except (av.error.BlockingIOError, av.error.EOFError):
                break

    for offset in range(0, len(samples), sample_rate):
        frame = av.AudioFrame.from_ndarray(samples[offset:offset + sample_rate].reshape(1, -1),
                                           format="flt", layout="mono")
        frame.sample_rate = sample_rate
        frame.time_base = Fraction(1, sample_rate)
        frame.pts = offset
        source.push(frame)
        drain()
    source.push(None)
    drain()
    if not chunks:
        raise ValueError("Tempo adjustment returned no audio.")
    return np.concatenate(chunks)
