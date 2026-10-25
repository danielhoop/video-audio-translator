"""Local Russian Silero Torch package, with internal stress/homograph handling."""

import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..backend_registry import native_call
from ..synthesis_audio import change_tempo, configured_model_file


class SileroBackend:
    harmonizes_numbers = True
    number_settings = None
    sample_rate = 24000
    options = {}  # Typed native settings and defaults are declared in config.json.

    @classmethod
    def prepare_text(cls, text: str) -> str:
        """Verbalize numerals into Russian words before Silero's phonemizer."""
        from num2words import num2words

        def replace(normalized, percent):
            token = normalized
            try:
                if len(normalized.lstrip("+-")) > 1 and normalized.lstrip("+-").startswith("0") and "." not in normalized:
                    spoken = " ".join(num2words(int(digit), lang="ru") for digit in normalized.lstrip("+-"))
                    if normalized.startswith("-"):
                        spoken = "минус " + spoken
                else:
                    spoken = num2words(Decimal(normalized), lang="ru")
            except (InvalidOperation, ValueError, OverflowError, NotImplementedError) as error:
                raise ValueError(f"Cannot verbalize Russian synthesis number {token!r}.") from error
            return spoken + (" процентов" if percent else "")

        from ..number_harmonization import harmonize_numbers
        return harmonize_numbers(text, "ru", cls.number_settings, render=replace)

    @classmethod
    def prepare_texts(cls, directory, texts, settings, **kwargs):
        return [cls.prepare_text(text) for text in texts]

    @classmethod
    def cache_configuration(cls) -> dict:
        return cls.model_configuration

    @classmethod
    def validate_configuration(cls) -> None:
        if not cls.model_configuration.get("model_file"):
            raise ValueError("Silero requires model_file in its model manifest.")
        limit = cls.model_configuration.get("max_text_characters", 800)
        if type(limit) is not int or limit < 1:
            raise ValueError("Silero max_text_characters must be a positive integer.")
        if cls.sample_rate not in (8000, 24000, 48000):
            raise ValueError("Silero sample_rate must be 8000, 24000 or 48000.")

    def __init__(self, directory: Path, voice: str, language: dict, speed: float, settings: dict,
                 device: str = "cpu"):
        if device == "cuda":
            from ..runtime_setup import prepare_torch_cuda

            prepare_torch_cuda()
        import torch
        from torch.package import PackageImporter

        self.torch = torch
        self.speed = speed
        self.voice = voice
        self.settings = {name: value for name, value in settings.items()
                         if self.options[name].target == "apply_tts"}
        self.catalog = language["voice_ids"]
        self.limit = self.model_configuration.get("max_text_characters", 800)
        # Load the approved local artifact directly: no torch.hub repository fetch,
        # implicit model download, or extra accentuation service.
        self.importer = PackageImporter(str(configured_model_file(directory, self.model_configuration)))
        self.engine = self.importer.load_pickle("tts_models", "model")
        self.engine.to(torch.device(device))
        self._validate_voice(voice)

    def _validate_voice(self, voice: str) -> None:
        if voice not in self.catalog or voice not in self.engine.speakers:
            raise ValueError(f"Voice {voice!r} is not available in the local Silero model.")

    def _chunks(self, text: str):
        # Bound native input without truncating words or losing any source text.
        # Prefer whole sentences so homograph resolution retains context.
        current = ""
        for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
            for piece in ([sentence] if len(sentence) <= self.limit else sentence.split()):
                if len(piece) > self.limit:
                    raise ValueError("A word exceeds Silero max_text_characters; correct the input or model limit.")
                if current and len(current) + 1 + len(piece) > self.limit:
                    yield current
                    current = ""
                current = current + " " + piece if current else piece
        if current:
            yield current

    def synthesize(self, text: str, *, voice: str | None = None, speed: float | None = None):
        return self.synthesize_prepared(self.prepare_text(text), voice=voice, speed=speed)

    def synthesize_prepared(self, text: str, *, voice: str | None = None, speed: float | None = None):
        """Render the already checked in-memory text without preparing it again."""
        import numpy as np

        selected = voice or self.voice
        self._validate_voice(selected)
        chunks = []
        with self.torch.inference_mode():
            for piece in self._chunks(text):
                parameters = native_call(self.configuration, "apply_tts",
                                         {"text": piece, "voice": selected, "sample_rate": self.sample_rate},
                                         self.settings)
                audio = self.engine.apply_tts(**parameters)
                samples = audio.detach().cpu().numpy()
                if samples.ndim != 1 or not len(samples) or not np.isfinite(samples).all():
                    raise ValueError("Silero returned empty or invalid mono audio.")
                chunks.append(samples)
        if not chunks:
            raise ValueError("Silero requires nonempty text.")
        # Silero exposes named SSML rates, not the CLI's continuous multiplier.
        # Apply a pitch-preserving numeric tempo after generation instead.
        return change_tempo(np.concatenate(chunks), self.sample_rate, self.speed if speed is None else speed)
