"""Translate a reviewed source sentence using the registered local translation adapter."""

import copy
import json
from pathlib import Path


class SentenceTranslator:
    def __init__(self):
        self.engine = None
        self.identity = None

    def translate(self, defaults, document, text, source, target, before, after, consent, progress, stopped):
        from .models import model_config, ensure_model, model_filenames
        from .backend_registry import backend_class
        from .dependencies import operation_packages, ensure_dependencies
        from .speech_review_preview import ensure_packages
        from .options import parse_options
        from .gpu_errors import gpu_call
        from .translation import source_pieces
        from .translation_cleanup import TranslationCleanup
        cleanup = TranslationCleanup.from_config(defaults.config_path)

        if not text.strip():
            raise ValueError("Enter a source sentence before translating.")
        setup = copy.copy(defaults)
        recorded = document.get("processing", {})
        if isinstance(recorded.get("models"), list):
            recorded = next((model for model in recorded["models"] if model.get("source_language") == source
                             and model.get("target_language") == target), {})
        setup.backend = recorded.get("backend", setup.backend)
        setup.source_language, setup.target_language = source, target
        setup.resolved_model = model_config("translate", setup.config_path, source, target, backend=setup.backend)
        model = setup.resolved_model
        setup.model_path = Path(recorded.get("model_path") or setup.model_path or model["directory"]).expanduser().resolve()
        # Review translation uses CPU independently of CLI or recorded defaults.
        setup.device = "cpu"
        adapter = backend_class("translate", setup.backend, setup.config_path, model=model)
        raw_options = recorded.get("backend_options")
        options = parse_options([f"{key}={json.dumps(value)}" for key, value in raw_options.items()]
                                if isinstance(raw_options, dict) else setup.backend_option, adapter.options)
        target_prefix = recorded.get('target_prefix', model.get('target_prefix', ''))
        identity = json.dumps([model, str(setup.model_path), setup.device, options, target_prefix, source, target], sort_keys=True, default=str)
        if self.engine is None or self.identity != identity:
            self.close()
            progress("Checking translation dependencies…")
            ensure_packages(operation_packages("translate", setup.backend, setup.config_path), setup.auto_install, consent)
            approved = setup.auto_install
            setup.auto_install = False
            ensure_dependencies(setup)
            missing = [name for name in model_filenames(model) if not name.lower().endswith('.md')
                       and (not (setup.model_path / name).is_file() or not (setup.model_path / name).stat().st_size)
                       and not (name == 'pytorch_model.bin' and (setup.model_path / 'model.safetensors').is_file()
                                and (setup.model_path / 'model.safetensors').stat().st_size)]
            if missing:
                if approved is False or approved is not True and not consent(
                        f"Download missing translation model files to {setup.model_path}?\n\n" + '\n'.join(missing)):
                    raise ValueError("The translation model is missing. Authorize setup or use translate --auto-install true.")
                setup.auto_install = True
            ensure_model(setup)
            adapter.validate_model(setup.model_path)
            if stopped.is_set():
                return None
            progress("Loading the translation model…")
            self.engine = gpu_call(setup, adapter, setup.model_path, options,
                                   target_prefix=target_prefix, device=setup.device)
            if hasattr(self.engine, "set_document"):
                self.engine.set_document(document)
            self.identity = identity
        if stopped.is_set():
            return None
        progress(f"Translating source sentence: {json.dumps(text, ensure_ascii=False)}")
        contextual = getattr(self.engine, 'translate_with_context', None)
        if contextual:
            result = gpu_call(setup, contextual, text, before=before, after=after)
            context_used = True
        else:
            # Sentence-only adapters cannot reliably separate the center sentence
            # from translated neighboring text, so do not concatenate context.
            pieces = source_pieces({'id': 'review', 'text': text, 'start': 0, 'end': 1}, self.engine)
            result_parts = []
            for piece in pieces:
                values = gpu_call(setup, self.engine.translate_batch, [piece['source_text']])
                if len(values) != 1 or not isinstance(values[0], str) or not values[0].strip():
                    raise ValueError("The translation engine returned an invalid sentence.")
                result_parts.append(values[0].strip())
            result = ' '.join(result_parts)
            context_used = False
        if not isinstance(result, str) or not result.strip():
            raise ValueError("The translation engine returned no text.")
        return {'text': cleanup.apply(result.strip(), target),
                **({'translation_model_text': result.strip()} if cleanup.apply(result.strip(), target) != result.strip() else {}),
                'translation_cleanup': cleanup.configuration, 'source': text, 'before': before, 'after': after,
                'context_used': context_used, 'backend': setup.backend}

    def close(self):
        self.engine = None
        self.identity = None
