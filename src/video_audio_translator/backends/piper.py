"""Local Piper ONNX speech with native text or bundled espeak-ng processing."""

from pathlib import Path

from ..backend_registry import native_call
from ..synthesis_audio import configured_model_file


class PiperBackend:
    sample_rate = 22050
    options = {}  # Typed native settings and defaults are declared in config.json.

    @classmethod
    def cache_configuration(cls) -> dict:
        return cls.model_configuration

    @classmethod
    def validate_configuration(cls) -> None:
        model = cls.model_configuration
        native = model.get("model_file")
        files = {entry["name"] for entry in model["files"]}
        if not isinstance(native, str) or native + ".json" not in files:
            raise ValueError("Piper requires model_file and its .json companion in the model files manifest.")
        ids = model.get("speaker_ids")
        if (not isinstance(ids, dict) or set(ids) != set(model["voice_ids"])
                or any(type(value) is not int or value < 0 for value in ids.values())):
            raise ValueError("Piper speaker_ids must map every catalog voice to a nonnegative native speaker index.")

    def __init__(self, directory: Path, voice: str, language: dict, speed: float, settings: dict,
                 device: str = "cpu"):
        if device == "cuda":
            from ..runtime_setup import prepare_onnx_cuda

            prepare_onnx_cuda()
        from piper import PiperVoice

        self.voice = voice
        self.speed = speed
        self.settings = {name: value for name, value in settings.items()
                         if self.options[name].target == "synthesis_config"}
        self.catalog = language["voice_ids"]
        self.speaker_ids = self.model_configuration.get("speaker_ids", {})
        self.engine = PiperVoice.load(configured_model_file(directory, self.model_configuration),
                                      use_cuda=device == "cuda")
        if device == "cuda" and "CUDAExecutionProvider" not in self.engine.session.get_providers():
            raise RuntimeError("Piper CUDA provider initialization failed; explicitly use --device cpu to run on CPU.")
        self.engine.session.disable_fallback()
        if self.engine.config.sample_rate != self.sample_rate:
            raise ValueError("Piper native sample rate differs from the model sample_rate in config.json.")
        for selected in self.catalog:
            self._speaker_id(selected)

    def _speaker_id(self, voice: str) -> int:
        speaker = self.speaker_ids.get(voice)
        if (voice not in self.catalog or type(speaker) is not int
                or not 0 <= speaker < self.engine.config.num_speakers):
            raise ValueError(f"Configure a valid native speaker_ids entry for Piper voice {voice!r}.")
        native = self.engine.config.speaker_id_map.get(voice)
        if native is not None and native != speaker:
            raise ValueError(f"Configured Piper speaker ID for {voice!r} differs from the native voice file.")
        return speaker

    def synthesize(self, text: str, *, voice: str | None = None, speed: float | None = None):
        import numpy as np
        from piper import SynthesisConfig

        parameters = native_call(self.configuration, "synthesis_config",
                                 {"speed": self.speed if speed is None else speed,
                                  "voice": self._speaker_id(voice or self.voice)}, self.settings)
        chunks = []
        for chunk in self.engine.synthesize(text, syn_config=SynthesisConfig(**parameters)):
            if chunk.sample_rate != self.sample_rate or chunk.sample_channels != 1:
                raise ValueError("Piper returned an unexpected sample rate or channel count.")
            samples = chunk.audio_float_array
            if samples.ndim != 1 or not len(samples) or not np.isfinite(samples).all():
                raise ValueError("Piper returned empty or invalid mono audio.")
            chunks.append(samples)
        if not chunks:
            raise ValueError("Piper returned no speech for the supplied text.")
        return np.concatenate(chunks)
