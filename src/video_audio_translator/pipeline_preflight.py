"""Validate pipeline language/model choices before dependency setup or inference."""

import sys

from .backend_registry import backend_class, backend_definition
from .language_support import check_translation_language, transcript_languages
from .models import model_config
from .options import parse_options


def check_translation_plan(args, source: str, target: str, document: dict | None = None, *,
                           allow_passthrough: bool = False) -> None:
    adapter = backend_class("translate", args.backend, args.config_path)
    options = parse_options(args.backend_option, adapter.options)
    validator = getattr(adapter, "validate_options", None)
    if validator is not None:
        try:
            validator(options)
        except ValueError as error:
            raise ValueError(str(error).replace("--backend-option", "--translation-backend-option")) from error
    from .parallel_translation import validate_threads
    validate_threads(args, adapter.name)
    if document is None and source == "auto":
        definition = backend_definition("translate", args.backend, args.config_path)
        check_translation_language(definition.get("model", {}), None, target)
        print(f"Translation: {definition['name']} — target {target}; source-pair check deferred "
              "until automatic transcription supplies language metadata.", file=sys.stderr, flush=True)
        return
    languages = transcript_languages(document) if document is not None else [source]
    tagged = allow_passthrough or (document is not None and (document.get("language_detection")
                                   or any("language" in segment for segment in document["segments"])))
    needed = [language for language in languages if not (tagged and language == target)]
    if len(needed) > 1 and args.model_path is not None:
        raise ValueError("--translation-model-path cannot select multiple source-language models. "
                         "Configure their directories in config.json.")
    for language in needed:
        model = model_config("translate", args.config_path, language, target, backend=args.backend)
        print(f"Translation: {model['backend']} — {language} -> {target} — {model.get('repository', model['directory'])}",
              file=sys.stderr, flush=True)
    if tagged and target in languages:
        print(f"Translation: existing {target} segments pass through.", file=sys.stderr, flush=True)
