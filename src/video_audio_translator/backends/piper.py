"""Local Piper ONNX speech with native text or bundled espeak-ng processing."""

import json
import sys
from pathlib import Path

from ..backend_registry import native_call
from ..synthesis_audio import configured_model_file
from ..piper_text import prepare_text, pronunciation_overrides, validate_profile, validate_replacements


class PiperBackend:
    harmonizes_numbers = True
    number_settings = None
    number_language = "uk"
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
        if "text_normalization" in model:
            validate_profile(model["text_normalization"])

    @staticmethod
    def validate_options(settings: dict) -> None:
        validate_replacements(settings.get("pronunciation_overrides", {}), "pronunciation_overrides")

    @classmethod
    def pronunciation_configuration(cls) -> dict:
        return cls.model_configuration.get("text_normalization", {}).get("pronunciation_overrides", {})

    @classmethod
    def prepare_texts(cls, directory: Path, texts: list[str], settings: dict,
                      *, pronunciations_applied: bool = False) -> list[str]:
        """Check all character-based passages before loading ONNX weights."""
        native = configured_model_file(directory, cls.model_configuration)
        config = json.loads(Path(str(native) + ".json").read_text(encoding="utf-8"))
        if config.get("phoneme_type", "espeak") != "text":
            from ..number_harmonization import harmonize_numbers
            return [harmonize_numbers(text if pronunciations_applied else pronunciation_overrides(
                        text, settings.get("pronunciation_overrides", {})), cls.number_language, cls.number_settings)
                    for text in texts]
        prepared, spelled = [], set()
        for index, text in enumerate(texts, 1):
            try:
                result, tokens = prepare_text(text, cls.model_configuration.get("text_normalization"),
                                              config["phoneme_id_map"], settings.get("pronunciation_overrides"),
                                              pronunciations_applied=pronunciations_applied,
                                              number_settings=cls.number_settings)
            except ValueError as error:
                raise ValueError(f"Piper passage {index}: {error}") from error
            prepared.append(result)
            spelled.update(tokens)
        if spelled:
            preview = ", ".join(sorted(spelled)[:12])
            print(f"Piper: spelling {len(spelled)} distinct Latin tokens with Ukrainian letter names "
                  f"({preview}). Configure pronunciation_overrides for natural name pronunciations.",
                  file=sys.stderr, flush=True)
        return prepared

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
        self.pronunciations = settings.get("pronunciation_overrides", {})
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
        if self.engine.config.phoneme_type.value == "text":
            text, _ = prepare_text(text, self.model_configuration.get("text_normalization"),
                                   self.engine.config.phoneme_id_map, self.pronunciations,
                                   number_settings=self.number_settings)
        else:
            text = pronunciation_overrides(text, self.pronunciations)
        return self.synthesize_prepared(text, voice=voice, speed=speed)

    def synthesize_prepared(self, text: str, *, voice: str | None = None, speed: float | None = None):
        """Consume already prepared text without another pronunciation pass."""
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
