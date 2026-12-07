from dataclasses import asdict, replace
from pathlib import Path
from typing import Callable

from ..options import BackendOption, discover_options, matches_type
from ..backend_registry import configured_options, native_call
from ..models import model_filenames
from ..thread_settings import ThreadCount


class FasterWhisperBackend:
    name = "faster-whisper"

    def __init__(self):
        from faster_whisper import WhisperModel
        from faster_whisper.tokenizer import _LANGUAGE_CODES
        from faster_whisper.vad import VadOptions

        self.model_class = WhisperModel
        self.languages = set(_LANGUAGE_CODES)
        self.vad_class = VadOptions
        self.options = discover_options(
            WhisperModel.transcribe,
            "transcribe",
            {"self", "audio", "language", "task", "vad_filter", "initial_prompt",
             "log_progress", "without_timestamps", "multilingual", "clip_timestamps",
             "vad_parameters"},
        )
        # Only expose loading knobs that cannot trigger downloads or replace input paths.
        load_options = discover_options(WhisperModel.__init__, "model", set())
        self.options["device_index"] = load_options["device_index"]
        for key in ("cpu_threads", "num_workers"):
            self.options[key] = replace(load_options[key], annotation=ThreadCount)
        self.options["vad_parameters"] = BackendOption("transcribe", dict, None)
        self.options.update(configured_options(self.configuration, self.options))
        self.vad_options = discover_options(VadOptions, "vad", set())

    def validate(self, model_path: Path, language: str, options: dict) -> None:
        required = [name for name in model_filenames(self.configuration["model"]) if not name.lower().endswith(".md")]
        missing = [name for name in required if not (model_path / name).is_file()]
        if missing:
            raise ValueError(f"Model directory is missing: {', '.join(missing)}.")
        if language != "auto" and language not in self.languages:
            raise ValueError(f"Unsupported language code {language!r}; use 'de', 'en', or 'auto'.")
        for key in ("beam_size", "best_of", "num_workers", "language_detection_segments",
                    "max_new_tokens", "chunk_length"):
            if key in options and options[key] is not None and options[key] <= 0:
                raise ValueError(f"Backend option {key!r} must be greater than zero.")
        for key in ("cpu_threads", "no_repeat_ngram_size", "device_index"):
            if key in options:
                values = options[key] if isinstance(options[key], list) else [options[key]]
                if not values or any(value < 0 for value in values):
                    raise ValueError(f"Backend option {key!r} must contain nonnegative values.")
        if "temperature" in options:
            values = options["temperature"]
            values = values if isinstance(values, list) else [values]
            if not values or any(value < 0 for value in values):
                raise ValueError("temperature must be a nonnegative number or nonempty list.")
        for key, value in options.get("vad_parameters", {}).items():
            spec = self.vad_options.get(key)
            if spec is None or not matches_type(value, spec.annotation):
                raise ValueError(f"Unknown or incorrectly typed VAD parameter {key!r}.")
        import ctranslate2

        # No model weights are loaded during validation.
        if self.device == "cuda":
            from ..gpu import prepare_gpu

            self.gpu_info = prepare_gpu(options.get("device_index", 0))
            supported = set(self.gpu_info["compute_types"])
        else:
            supported = ctranslate2.get_supported_compute_types(self.device)
        if self.compute_type not in supported:
            raise ValueError(
                f"Compute type {self.compute_type!r} is unavailable on {self.device}. "
                f"Supported: {', '.join(sorted(supported))}."
            )

    def configure(self, device: str, compute_type: str) -> None:
        self.device = device
        self.compute_type = (
            "int8" if device == "cpu" else "int8_float16"
        ) if compute_type == "auto" else compute_type

    def transcribe(
        self, audio, model_path: Path, language: str, vad: bool,
        initial_prompt: str | None, options: dict, progress: Callable[[float, float], None], *,
        start_seconds: float = 0.0, initial_segments: list[dict] | None = None,
        context_text: str = "", detected_language: str | None = None,
        on_info: Callable[[dict], None] | None = None,
        on_segment: Callable[[dict], None] | None = None,
        multilingual_source: bool = False,
    ) -> tuple[list[dict], dict]:
        load_options = {key: value for key, value in options.items()
                        if self.options[key].target == "model"}
        transcription_options = {key: value for key, value in options.items()
                                 if self.options[key].target == "transcribe"}
        word_timestamps = transcription_options.pop("word_timestamps", True)
        model = self.model_class(
            str(model_path), device=self.device, compute_type=self.compute_type,
            local_files_only=True, **load_options,
        )
        context_tokens = None
        if context_text:
            context_tokens = model.hf_tokenizer.encode(" " + context_text.strip(), add_special_tokens=False).ids[-223:]
        sample_offset = round(start_seconds * 16000)
        start_seconds = sample_offset / 16000
        if not 0 <= sample_offset < len(audio):
            raise ValueError("Transcription restart position is outside the decoded audio.")
        parameters = native_call(self.configuration, "transcribe", {
            "language": detected_language if language == "auto" else language, "task": "transcribe",
            "vad": vad, "initial_prompt": context_tokens if context_tokens is not None else initial_prompt,
            "word_timestamps": word_timestamps, "without_timestamps": False,
            "multilingual_source": multilingual_source}, transcription_options)
        segments, info = model.transcribe(audio[sample_offset:], **parameters)
        metadata = {
            "language": info.language,
            "language_probability": info.language_probability,
            "duration_seconds": len(audio) / 16000,
            "duration_after_vad_seconds": info.duration_after_vad if not sample_offset else None,
            "effective_transcription_options": asdict(info.transcription_options),
            "effective_vad_options": asdict(info.vad_options) if info.vad_options else None,
            "resume_start_seconds": start_seconds,
            "resume_context_tokens": len(context_tokens) if context_tokens is not None else 0,
        }
        if sample_offset:
            metadata["resumed_audio_duration_after_vad_seconds"] = info.duration_after_vad
        if on_info is not None:
            on_info(metadata)
        result = list(initial_segments or [])
        for segment in segments:
            if segment.text.strip():
                result.append({
                    "id": f"segment-{len(result) + 1:06d}",
                    "start": float(segment.start + start_seconds), "end": float(segment.end + start_seconds),
                    "text": segment.text.strip(), "speaker_id": 0,
                    "words": [
                        {"start": float(word.start + start_seconds), "end": float(word.end + start_seconds),
                         "text": word.word, "probability": float(word.probability)}
                        for word in (segment.words or [])
                    ],
                    "metrics": {
                        "avg_logprob": segment.avg_logprob,
                        "no_speech_probability": segment.no_speech_prob,
                        "compression_ratio": segment.compression_ratio,
                    },
                })
                if on_segment is not None:
                    on_segment(result[-1])
            progress(segment.end + start_seconds, len(audio) / 16000)
        return result, metadata
