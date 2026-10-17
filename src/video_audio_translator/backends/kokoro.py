"""Kokoro voice generation via a local ONNX model and bundled phonemizer."""

from pathlib import Path

from ..options import BackendOption


class KokoroBackend:
    sample_rate = 24000
    runtime_distributions = ("kokoro-onnx", "onnxruntime", "espeakng-loader", "phonemizer")
    dependencies = {
        "av": ("av", "av>=11"),
        "kokoro-onnx": ("kokoro_onnx", "kokoro-onnx==0.6.1"),
        "onnxruntime": ("onnxruntime", "onnxruntime>=1.20.1"),
        "numpy": ("numpy", "numpy>=2.0.2"),
        "espeakng-loader": ("espeakng_loader", "espeakng-loader>=0.2.4"),
        "phonemizer": ("phonemizer", "phonemizer>=3.4.0"),
    }
    options = {
        "trim": BackendOption("create", bool, True),
        "sentence_pause": BackendOption("create", float, 0.25),
        "clause_pause": BackendOption("create", float, 0.1),
        "continuous": BackendOption("create", bool, False),
    }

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
        self.language = language["phonemizer"]
        if self.language == "en-us" and voice.startswith(("bm_", "bf_")):
            self.language = "en-gb"
        self.speed = speed
        self.settings = settings

    def synthesize(self, text: str):
        audio, sample_rate = self.engine.create(text, voice=self.voice, speed=self.speed,
                                                lang=self.language, **self.settings)
        if sample_rate != self.sample_rate:
            raise ValueError(f"Unexpected Kokoro sample rate: {sample_rate}")
        return audio


# Register future synthesis backends here; model config selects the adapter.
SYNTHESIS_BACKENDS = {"kokoro-onnx": KokoroBackend}
