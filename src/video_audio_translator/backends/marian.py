"""Local Marian model adapter; no network model loading."""

import json
from pathlib import Path

from ..backend_registry import native_call
from ..options import BackendOption
from ..models import model_filenames


class MarianBackend:
    name = "marian"
    options = {
        "num_beams": BackendOption("generate", int, 4),
        "max_new_tokens": BackendOption("generate", int, 256),
        "length_penalty": BackendOption("generate", float, 1.0),
        "no_repeat_ngram_size": BackendOption("generate", int, 0),
        "early_stopping": BackendOption("generate", bool, True),
        "max_input_tokens": BackendOption("tokenizer", int, 448),
    }

    @classmethod
    def validate_model(cls, path: Path) -> None:
        required = [name for name in model_filenames(cls.configuration["model"]) if not name.lower().endswith(".md")]
        if (path / "model.safetensors").is_file():
            required = [name for name in required if name != "pytorch_model.bin"]
        missing = [name for name in required if not (path / name).is_file()]
        if not any((path / name).is_file() for name in ("model.safetensors", "pytorch_model.bin")):
            missing.append("model.safetensors or pytorch_model.bin")
        if missing:
            raise ValueError(
                f"Translation model missing from {path}: {', '.join(missing)}.\n\n"
                "Rerun your translation command with --auto-install true.\n\n"
                "The selected model is determined by your source/target language pair.\n\n"
                "Place config.json, generation_config.json, source.spm, target.spm, vocab.json, tokenizer_config.json "
                "and the PyTorch weights together in that folder.\n"
                "The Whisper model cannot be used for this text translation backend."
            )
        config = json.loads((path / "config.json").read_text(encoding="utf-8"))
        if config.get("model_type") != "marian":
            raise ValueError("This backend requires a Marian translation model, not a Whisper or LLM model.")

    @classmethod
    def validate_options(cls, options: dict) -> None:
        settings = {name: spec.default for name, spec in cls.options.items()}
        settings.update(options)
        for key in ("num_beams", "max_new_tokens", "max_input_tokens"):
            if settings[key] <= 0:
                raise ValueError(f"{key} must be greater than zero.")
        if settings["no_repeat_ngram_size"] < 0:
            raise ValueError("no_repeat_ngram_size must be nonnegative.")

    def __init__(self, path: Path, options: dict, target_prefix: str = "", device: str = "cpu"):
        self.validate_options(options)
        if device == "cuda":
            from ..runtime_setup import prepare_torch_cuda

            prepare_torch_cuda()
        import torch
        from transformers import MarianMTModel, MarianTokenizer

        self.torch = torch
        self.device = device
        self.target_prefix = target_prefix
        self.settings = {name: spec.default for name, spec in self.options.items()}
        self.settings.update(options)
        self.tokenizer = MarianTokenizer.from_pretrained(str(path), local_files_only=True)
        language_codes = getattr(self.tokenizer, "supported_language_codes", [])
        if language_codes and target_prefix.strip() not in language_codes:
            raise ValueError("This multilingual model needs a supported target_prefix. "
                             "Configure it in language_pairs before translating.")
        self.model = MarianMTModel.from_pretrained(str(path), local_files_only=True).to(device).eval()
        model_limit = self.model.config.max_position_embeddings
        if self.settings["max_input_tokens"] > model_limit:
            raise ValueError(f"max_input_tokens exceeds the model's {model_limit}-token input limit.")
        if self.settings["max_new_tokens"] >= model_limit:
            raise ValueError(f"max_new_tokens must be less than the model's {model_limit}-token limit.")

    def token_count(self, text: str) -> int:
        return len(self.tokenizer.encode(self.target_prefix + " ".join(text.split()), add_special_tokens=True))

    def set_translation_contexts(self, contexts):
        self._translation_contexts = contexts

    def translate_batch(self, texts: list[str]) -> list[str]:
        texts = [" ".join(text.split()) for text in texts]
        self.last_translation_splits = []
        contexts = getattr(self, "_translation_contexts", [])
        self._translation_contexts = []
        if not texts:
            return []
        translations, incomplete = self._translate_once(texts)
        for index in incomplete:
            chunks = []
            translations[index] = self._translate_shorter(texts[index], chunks)
            details = {"source_text": texts[index], "source_chunks": chunks,
                       "chunk_count": len(chunks),
                       "max_new_tokens": getattr(self, "settings", {}).get("max_new_tokens"),
                       **(contexts[index] if index < len(contexts) else {})}
            self.last_translation_splits.append(details)
            from ..translation_diagnostics import report_translation_split
            report_translation_split(details)
        return translations

    def _translate_shorter(self, text: str, completed_chunks=None) -> str:
        words = text.split()
        if len(words) < 2:
            raise ValueError("Translation hit its output token limit even for a single source word "
                             f"({text[:100]!r}). Check the source text or increase max_new_tokens "
                             "within the model's supported limit.")
        middle = len(words) // 2
        boundaries = [i for i in range(max(1, len(words)//4), min(len(words), 3*len(words)//4+1))
                      if words[i-1].endswith((".", "!", "?", ";"))]
        split = min(boundaries, key=lambda i: abs(i-middle)) if boundaries else middle
        pieces = [" ".join(words[:split]), " ".join(words[split:])]
        values, incomplete = self._translate_once(pieces)
        for index, piece in enumerate(pieces):
            if index in incomplete:
                values[index] = self._translate_shorter(piece, completed_chunks)
            elif completed_chunks is not None:
                completed_chunks.append(piece)
        return " ".join(values)

    def _translate_once(self, texts: list[str]) -> tuple[list[str], list[int]]:
        encoded = self.tokenizer([self.target_prefix + text for text in texts],
                                 return_tensors="pt", padding=True, truncation=False).to(self.device)
        generate = {name: value for name, value in self.settings.items()
                    if self.options[name].target == "generate"}
        with self.torch.inference_mode():
            parameters = native_call(self.configuration, "generate", {"sampling": False}, generate)
            output = self.model.generate(**encoded, **parameters)
        # A generation reaching its limit without EOS must not silently lose text.
        eos = self.model.config.eos_token_id
        incomplete = []
        for index, row in enumerate(output):
            generated = row.tolist()[1:]
            if eos not in generated or generated.index(eos) + 1 >= self.settings["max_new_tokens"]:
                incomplete.append(index)
        translations = self.tokenizer.batch_decode(output, skip_special_tokens=True)
        if any(not text.strip() for index, text in enumerate(translations) if index not in incomplete):
            raise ValueError("The model returned an empty translation for nonempty source text.")
        return [text.strip() for text in translations], incomplete
