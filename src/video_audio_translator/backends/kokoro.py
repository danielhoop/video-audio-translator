"""Kokoro voice generation via a local ONNX model and bundled phonemizer."""

from pathlib import Path

from ..backend_registry import native_call
from ..options import BackendOption


class KokoroBackend:
    sample_rate = 24000
    # Compiled fallbacks; valid config.json entries override these defaults.
    options = {
        "trim": BackendOption("create", bool, True),
        "sentence_pause": BackendOption("create", float, 0.25),
        "clause_pause": BackendOption("create", float, 0.1),
        "continuous": BackendOption("create", bool, False),
    }

    @classmethod
    def validate_configuration(cls) -> None:
        files = {entry["name"] for entry in cls.model_configuration["files"]}
        if not {"kokoro-v1.0.onnx", "voices-v1.0.bin"} <= files:
            raise ValueError("Kokoro requires kokoro-v1.0.onnx and voices-v1.0.bin in its files manifest.")
        if cls.sample_rate != 24000:
            raise ValueError("The Kokoro adapter requires sample_rate 24000.")

    @staticmethod
    def validate_options(settings: dict) -> None:
        if any(settings.get(key, 0) < 0 for key in ("sentence_pause", "clause_pause")):
            raise ValueError("Pause lengths must be nonnegative.")

    def __init__(self, directory: Path, voice: str, language: dict, speed: float, settings: dict,
                 device: str = "cpu"):
        if device == "cuda":
            from ..runtime_setup import prepare_onnx_cuda

            prepare_onnx_cuda()
        import onnxruntime as ort
        from kokoro_onnx import Kokoro

        providers = ([('CUDAExecutionProvider', {"device_id": 0, "cudnn_conv_use_max_workspace": "0"}),
                      "CPUExecutionProvider"] if device == "cuda" else ["CPUExecutionProvider"])
        session = ort.InferenceSession(str(directory / "kokoro-v1.0.onnx"),
                                       providers=providers)
        if device == "cuda" and "CUDAExecutionProvider" not in session.get_providers():
            raise RuntimeError("CUDA provider initialization failed; refusing to run synthesis entirely on CPU. "
                               "Check the CUDA/cuDNN libraries or explicitly use --device cpu.")
        session.disable_fallback()
        self.engine = Kokoro.from_session(session, str(directory / "voices-v1.0.bin"))
        if voice not in self.engine.voices:
            raise ValueError(f"Voice {voice!r} is not in the local Kokoro voice pack.")
        self.voice = voice
        self.base_language = language["phonemizer"]
        self.speed = speed
        self.settings = settings

    def synthesize(self, text: str, *, voice: str | None = None, speed: float | None = None):
        selected = voice or self.voice
        if selected not in self.engine.voices:
            raise ValueError(f"Voice {selected!r} is not in the local Kokoro voice pack.")
        language = ("en-gb" if self.base_language == "en-us" and selected.startswith(("bm_", "bf_"))
                    else self.base_language)
        parameters = native_call(self.configuration, "create",
                                 {"text": text, "voice": selected, "speed": self.speed if speed is None else speed,
                                  "language": language}, self.settings)
        audio, sample_rate = self.engine.create(**parameters)
        if sample_rate != self.sample_rate:
            raise ValueError(f"Unexpected Kokoro sample rate: {sample_rate}")
        return audio


