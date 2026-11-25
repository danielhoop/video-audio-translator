"""Re-run one visual source label with its recorded translation backend."""

import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace


def translation_recipe(document, source):
    metadata = document.get("processing", {}).get("translation", {})
    if "language_groups" in metadata:
        metadata = metadata["language_groups"].get(source,{})
    identity = metadata.get("identity",{})
    configuration = identity.get("configuration",{})
    model = configuration.get("model",{})
    target = document.get("target_language")
    if not identity or identity.get("source") != source or identity.get("target") != target:
        raise ValueError("The original translation settings for this language pair are missing. Run visual translation once to record them.")
    saved = metadata.get("retranslation",{})
    backend = saved.get("backend") or configuration.get("name") or model.get("backend")
    if not backend or not model:
        raise ValueError("The original translation backend/model was not recorded.")
    path = saved.get("model_path")
    if not path:
        paths = [str(Path(item["path"]).parent) for item in identity.get("files",[]) if item.get("path")]
        path = os.path.commonpath(paths) if paths else model.get("directory")
    if not path:
        raise ValueError("The original translation model directory was not recorded.")
    return {"backend":backend,"model_path":str(Path(path).expanduser().resolve()),
            "source":source,"target":target,"configuration":copy.deepcopy(configuration),
            "options":copy.deepcopy(saved.get("options",identity.get("options",{}))),
            "device":saved.get("device",identity.get("device","cpu")),
            "target_prefix":saved.get("target_prefix",model.get("target_prefix","")),
            "batch_size":saved.get("batch_size",4)}


def translate_again(document, source_text, source_language, config_path=None, auto_install=False, *, progress=None,
                   backend_cache=None, threads=1):
    from .backend_registry import backend_class, configured_options
    from .dependencies import ensure_dependencies
    from .gpu_errors import gpu_call
    from .options import parse_options
    from .parallel_translation import ordered_requests
    from .translation import source_pieces

    if not isinstance(source_text,str) or not source_text.strip():
        raise ValueError("Enter nonempty source text before translating.")
    if source_language == document.get("target_language"):
        return source_text, {"source": source_language, "target": source_language, "passthrough": True}
    from .language_config import remembered_translation, language_config_path, apply_translation_suggestions
    remembered = remembered_translation(document, source_text, source_language, document.get("target_language"))
    if remembered is not None:
        if progress:
            progress("Using the movie's remembered translation…")
        return remembered, {"backend": "language-config", "path": str(language_config_path(document)),
                            "source": source_language, "target": document.get("target_language"), "remembered": True}
    recipe = translation_recipe(document,source_language)
    # Interactive review stays on CPU even when the original CLI run used CUDA.
    recipe["device"] = "cpu"
    from .translation_cleanup import TranslationCleanup
    cleanup = TranslationCleanup.from_config(config_path)
    if progress:
        progress("Checking the recorded model and translation dependencies…")
    configuration = recipe["configuration"]
    model = configuration["model"]
    # Resolve imports only through the application's registered adapter. Saved
    # JSON may restore its parameters, but cannot select arbitrary Python code.
    registered = backend_class("translate",recipe["backend"],config_path,model=model)
    if configuration.get("adapter") != registered.configuration.get("adapter"):
        raise ValueError("The registered translation adapter differs from the original. Restore its configuration before translating again.")
    adapter = type("RecordedVisualTranslation",(registered,),{
        "configuration":configuration,
        "options":configured_options(configuration,registered.options)})
    options = parse_options([f"{name}={json.dumps(value,ensure_ascii=False,allow_nan=False)}"
                             for name,value in recipe["options"].items()],adapter.options)
    model_path = Path(recipe["model_path"])
    adapter.validate_model(model_path)
    if recipe["device"] not in ("cpu","cuda"):
        raise ValueError("Recorded translation device must be cpu or cuda.")
    setup = SimpleNamespace(command="translate",config_path=config_path,backend=recipe["backend"],
                            resolved_model=model,model_path=model_path,device=recipe["device"],
                            auto_install=auto_install is True,list_backend_options=False,invocation=[])
    ensure_dependencies(setup)
    cache_key = (str(model_path), recipe["backend"], recipe["source"], recipe["target"],
                 recipe["device"], recipe["target_prefix"],
                 json.dumps(recipe["options"], sort_keys=True, ensure_ascii=False))
    backend = backend_cache.get(cache_key) if backend_cache is not None else None
    if backend is None:
        if progress:
            progress("Loading the recorded translation model…")
        backend = gpu_call(setup,adapter,model_path,options,target_prefix=recipe["target_prefix"],device=recipe["device"])
        if hasattr(backend, "set_document"):
            backend.set_document(document)
        if backend_cache is not None:
            backend_cache[cache_key] = backend
    try:
        pieces = [piece["source_text"] for piece in source_pieces({"id":"review","text":source_text.strip(),"start":0,"end":1},backend)]
        size = recipe["batch_size"]
        if type(size) is not int or size < 1:
            raise ValueError("Recorded translation batch size must be a positive integer.")
        if hasattr(backend, "settings") and recipe["backend"] == "codex":
            backend.settings["text_kind"] = "visual"
        translations = []
        requests = ((offset, pieces[offset:offset+size]) for offset in range(0, len(pieces), size))

        def translate_batch(engine, request):
            return gpu_call(setup, engine.translate_batch, request[1])

        request_threads = 1 if recipe["backend"] == "marian" else threads
        for (offset, batch), values in ordered_requests(backend, requests, request_threads, translate_batch):
            if progress:
                progress(f"Translated {recipe['source']} → {recipe['target']} (parts {offset+1}–{offset+len(batch)}/{len(pieces)}).")
            if len(values) != len(batch) or any(not isinstance(value,str) or not value.strip() for value in values):
                raise ValueError("Translation backend returned invalid results.")
            translations.extend(value.strip() for value in values)
        if not translations:
            raise ValueError("Translation backend returned no text.")
        provenance = {key:copy.deepcopy(value) for key,value in recipe.items() if key != "configuration"}
        raw = ' '.join(translations)
        provenance.update(translation_cleanup=cleanup.configuration)
        corrected, applied = apply_translation_suggestions(
            document, source_text, cleanup.apply(raw, document.get("target_language")), source_language, document.get("target_language"))
        if applied:
            provenance["translation_terminology"] = applied
        if raw != corrected:
            provenance['translation_model_text'] = raw
        return corrected, provenance
    finally:
        # Cached review backends stay loaded until the review save queue closes.
        # Standalone callers keep the prior one-shot lifetime.
        if backend_cache is None:
            torch = getattr(backend,"torch",None)
            del backend
            if recipe["device"] == "cuda" and torch is not None:
                torch.cuda.empty_cache()
