"""Model language capabilities, checked without importing inference libraries."""

from .models import normalize_language


def language_list(value, label: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{label} must be a nonempty array of language codes.")
    result = []
    for item in value:
        if not isinstance(item, str) or normalize_language(item) != item:
            raise ValueError(f"{label} must use normalized lowercase language codes.")
        if item in result:
            raise ValueError(f"{label} contains duplicate language {item!r}.")
        result.append(item)
    return result


def translation_pairs(model: dict) -> set[tuple[str, str]]:
    """Group rules cover template models; explicit pair overrides also declare support."""
    rules = model.get("language_support", [])
    if not isinstance(rules, list):
        raise ValueError("Translation model language_support must be an array of source/target groups.")
    pairs = set()
    for rule in rules:
        if not isinstance(rule, dict) or set(rule) != {"source_languages", "target_languages"}:
            raise ValueError("Each translation language_support rule needs source_languages and target_languages.")
        sources = language_list(rule["source_languages"], "source_languages")
        targets = language_list(rule["target_languages"], "target_languages")
        pairs.update((source, target) for source in sources for target in targets if source != target)
    overrides = model.get("language_pairs", {})
    if not isinstance(overrides, dict):
        raise ValueError("Translation language_pairs must be an object.")
    for key, entry in overrides.items():
        parts = key.split("-")
        if (len(parts) != 2 or any(not part.isalpha() or len(part) not in (2, 3) for part in parts)
                or key != key.lower() or parts[0] == parts[1] or not isinstance(entry, dict)):
            raise ValueError(f"Invalid translation language_pairs entry {key!r}; use source-target language codes.")
        pairs.add(tuple(parts))
    if not pairs:
        raise ValueError("Declare translation model language_support groups or explicit language_pairs.")
    return pairs


def check_translation_language(model: dict, source: str | None, target: str) -> None:
    pairs = translation_pairs(model)
    if source is None:
        supported = any(pair[1] == target for pair in pairs)
    else:
        supported = (source, target) in pairs
    if not supported:
        pair = f"{source} -> {target}" if source is not None else f"target {target} (source not yet known)"
        raise ValueError(f"Translation model configuration does not support {pair}. "
                         "Select a compatible --translation-backend for run (--backend for translate), "
                         "or configure a verified model under language_support/language_pairs. "
                         "No pivot language is selected automatically.")


def check_transcription_language(model: dict, source: str) -> None:
    languages = language_list(model.get("languages"), "Transcription model languages")
    if source != "auto" and source not in languages:
        raise ValueError(f"Transcription model does not support source language {source!r}. "
                         "Select a compatible --transcription-backend or model configuration.")


def transcript_languages(document: dict) -> list[str]:
    fallback = normalize_language(document["language"])
    return list(dict.fromkeys(normalize_language(segment.get("language", fallback))
                              for segment in document["segments"] if segment["text"].strip())) or [fallback]
