"""Shared per-movie pronunciations, accepted vocabulary and remembered translations."""

import copy
import json
import math
import os
import re
import tempfile
import threading
import unicodedata
from pathlib import Path

from .models import normalize_language


_SAVE_LOCK = threading.RLock()


def default_language_config_path(media):
    media = Path(media).expanduser().resolve()
    return media.parent / f"{media.stem}_generated" / f"{media.stem}.language-config.json"


def language_config_path(document):
    explicit = document.get("processing", {}).get("language_config")
    return Path(explicit).expanduser().resolve() if explicit else default_language_config_path(document["source"]["path"])


def empty_language_config():
    return {"schema_version": "1.0", "languages": {}, "dictionary_extension": {}, "translation_extension": [],
            "transliteration_maps": [], "pronunciation_candidates": [],
            "number-harmonization": {}, "number_candidates": [],
            "_examples": {"_comment": "Inactive examples. Copy entries into the top-level sections to enable them.",
                          "dictionary_extension": {"de": ["Plasmafilament"]},
                          "translation_extension": [{"de": "Plasmafilamenstruktur", "en": "plasma filament structure",
                                                     "fr": "structure du filament de plasma"}]}}


def _language(code):
    if not isinstance(code, str) or normalize_language(code) != code:
        raise ValueError(f"Language {code!r} must be a normalized lowercase code.")


def validate_language_config(document):
    allowed = {"schema_version", "languages", "dictionary_extension", "translation_extension",
               "transliteration_maps", "pronunciation_candidates", "number-harmonization", "number_candidates", "_examples", "_comment"}
    if not isinstance(document, dict) or set(document) - allowed or document.get("schema_version") != "1.0":
        raise ValueError("Expected language-config schema_version '1.0' and supported language sections.")
    languages = document.get("languages", {})
    if not isinstance(languages, dict):
        raise ValueError("languages must be an object.")
    for code, entries in languages.items():
        _language(code)
        if (not isinstance(entries, dict) or any(not key.strip() or key != key.strip() or
                not isinstance(value, str) or not value.strip() for key, value in entries.items())):
            raise ValueError(f"languages.{code} must map trimmed nonempty words/phrases to nonempty pronunciations.")
    dictionary = document.get("dictionary_extension", {})
    if not isinstance(dictionary, dict):
        raise ValueError("dictionary_extension must be an object.")
    for code, entries in dictionary.items():
        _language(code)
        if not isinstance(entries, list) or any(not isinstance(word, str) or not word.strip() or word != word.strip() for word in entries):
            raise ValueError(f"dictionary_extension.{code} must contain trimmed nonempty text entries.")
    translations = document.get("translation_extension", [])
    if not isinstance(translations, list):
        raise ValueError("translation_extension must be an array.")
    for entry in translations:
        if not isinstance(entry, dict) or len(entry) < 2:
            raise ValueError("Each translation_extension entry needs at least two languages.")
        for code, text in entry.items():
            _language(code)
            if not isinstance(text, str) or not text.strip() or text != text.strip():
                raise ValueError("Remembered translations must be nonempty and have no surrounding whitespace.")
    maps = document.get("transliteration_maps", [])
    from .config_mirror import validate_transliteration_maps
    validate_transliteration_maps(maps)
    from .number_harmonization import validate_settings as validate_numbers
    validate_numbers(document.get("number-harmonization", {}))
    candidates = document.get("pronunciation_candidates", [])
    numbers = document.get("number_candidates", [])
    if not isinstance(candidates, list) or not isinstance(numbers, list):
        raise ValueError("pronunciation_candidates and number_candidates must be arrays.")
    for candidate in candidates + numbers:
        if (not isinstance(candidate, dict) or set(candidate) - {"word", "first_start", "pronunciation", "latin_pronunciation", "transliteration_status", "ignored", "kind", "source_sentence", "target_sentence", "contexts", "accepted", "ambiguous"}
                or any(key in candidate and type(candidate[key]) is not bool for key in ("accepted", "ambiguous"))
                or any(candidate.get(key) is not None and not isinstance(candidate[key], str)
                       for key in ("source_sentence", "target_sentence"))
                or candidate.get("kind", "word") not in ("word", "number")
                or ("ignored" in candidate and not isinstance(candidate["ignored"], bool))
                or not isinstance(candidate.get("word"), str) or not candidate["word"].strip()
                or isinstance(candidate.get("first_start"), bool) or not isinstance(candidate.get("first_start"), (int, float))
                or (candidate.get("pronunciation") is not None and not isinstance(candidate["pronunciation"], str))
                or (candidate.get("latin_pronunciation") is not None and not isinstance(candidate["latin_pronunciation"], str))
                or (candidate.get("latin_pronunciation") is not None and candidate["latin_pronunciation"] != candidate["latin_pronunciation"].strip())
                or candidate.get("transliteration_status", "pending") not in ("pending", "manual", "fallback")):
            raise ValueError("Each pronunciation candidate needs word, first_start, pronunciation and a valid status.")
        if "pronunciation" not in candidate or "transliteration_status" not in candidate:
            raise ValueError("Each pronunciation candidate must explicitly store pronunciation and transliteration_status.")
        if "contexts" in candidate:
            contexts = candidate["contexts"]
            if not isinstance(contexts, list) or not contexts:
                raise ValueError("Candidate contexts must be a nonempty array of occurrences.")
            for context in contexts:
                if (not isinstance(context, dict) or set(context) - {
                        "start", "end", "segment_id", "character_start", "character_end", "source_sentence", "target_sentence", "local_sentence_edits"}
                        or type(context.get("start")) not in (int, float)
                        or not math.isfinite(context["start"]) or context["start"] < 0
                        or context.get("segment_id") is not None and not isinstance(context["segment_id"], str)
                        or context.get("source_sentence") is not None and not isinstance(context["source_sentence"], str)
                        or not isinstance(context.get("target_sentence"), str)):
                    raise ValueError("Each candidate context needs a valid start and source/translated sentence text.")
                local = context.get("local_sentence_edits", {})
                if (not isinstance(local, dict) or set(local) - {"source_sentence", "target_sentence"}
                        or any(not isinstance(edit, dict) or set(edit) != {"original", "text"}
                               or not isinstance(edit["original"], str) or not isinstance(edit["text"], str)
                               for edit in local.values())):
                    raise ValueError("Local sentence edits must retain original and edited text.")
                if "end" in context and (type(context["end"]) not in (int, float) or not math.isfinite(context["end"])
                                         or context["end"] < context["start"]):
                    raise ValueError("Candidate context end must be finite and not precede its start.")
                if "character_start" in context or "character_end" in context:
                    if (type(context.get("character_start")) is not int or type(context.get("character_end")) is not int
                            or not 0 <= context["character_start"] < context["character_end"] <= len(context["target_sentence"])):
                        raise ValueError("Candidate context character positions must select text in its translated sentence.")
    return document


def load_language_config(path, *, missing_ok=False):
    path = Path(path).expanduser().resolve()
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key {key!r}.")
            result[key] = value
        return result
    def reject_constant(value):
        raise ValueError(f"Nonfinite JSON: {value}")
    try:
        if missing_ok and not path.exists():
            return empty_language_config()
        return validate_language_config(json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique,
                                                   parse_constant=reject_constant))
    except (OSError, UnicodeError, ValueError) as error:
        raise ValueError(f"Language config {path}: {error}") from error


def extension_words(document):
    from .visual_dictionary import dictionary_words
    words = {}
    entries = [(code, text) for code, values in document.get("dictionary_extension", {}).items() for text in values]
    entries.extend((code, text) for entry in document.get("translation_extension", []) for code, text in entry.items())
    for code, text in entries:
        words.setdefault(code, set()).update(unicodedata.normalize("NFC", word).casefold() for word in dictionary_words(text))
    return words


def accepts_extension(path, language, word):
    from .visual_dictionary import dictionary_words
    words = dictionary_words(word)
    return (len(words) == 1 and unicodedata.normalize("NFC", words[0]).casefold() in
            extension_words(load_language_config(path, missing_ok=True)).get(language, set()))


def document_extensions(document):
    if not document.get("source", {}).get("path") and not document.get("processing", {}).get("language_config"):
        return {}
    return extension_words(load_language_config(language_config_path(document), missing_ok=True))


def remembered_translation(document, source_text, source, target, *, config=None):
    if config is None:
        if not document.get("source", {}).get("path") and not document.get("processing", {}).get("language_config"):
            return None
        config = load_language_config(language_config_path(document), missing_ok=True)
    key = " ".join(source_text.split())
    values = {entry[target] for entry in config.get("translation_extension", [])
              if source in entry and target in entry and " ".join(entry[source].split()) == key}
    if len(values) > 1:
        raise ValueError("Conflicting remembered translations in the movie language config.")
    return next(iter(values), None)


def _update(path, change):
    path = Path(path).expanduser().resolve()
    with _SAVE_LOCK:
        before = path.read_bytes() if path.exists() else None
        document = copy.deepcopy(load_language_config(path, missing_ok=True))
        change(document)
        validate_language_config(document)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.",
                                             suffix=".tmp", delete=False) as handle:
                temporary = Path(handle.name)
                json.dump(document, handle, ensure_ascii=False, indent=2, allow_nan=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            current = path.read_bytes() if path.exists() else None
            if current != before:
                raise ValueError("Language config changed outside this window; retry to preserve the external edits.")
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return path


def add_dictionary_word(path, language, text):
    _language(language)
    text = text.strip()
    if not text:
        raise ValueError("Select nonempty text to add to the dictionary.")
    def change(document):
        entries = document.setdefault("dictionary_extension", {}).setdefault(language, [])
        if text not in entries:
            entries.append(text)
    return _update(path, change)


def remember_translation(path, source, target, source_text, target_text):
    _language(source)
    _language(target)
    source_text, target_text = source_text.strip(), target_text.strip()
    if source == target or not source_text or not target_text:
        raise ValueError("Remember translation requires distinct languages and nonempty source and target text.")
    def change(document):
        entries = document.setdefault("translation_extension", [])
        matches = [entry for entry in entries if
                   (source in entry and " ".join(entry[source].split()) == " ".join(source_text.split())) or
                   (target in entry and " ".join(entry[target].split()) == " ".join(target_text.split()))]
        if len(matches) > 1:
            raise ValueError("Multiple remembered entries match these texts; resolve them in the language config first.")
        entry = matches[0] if matches else {}
        entry[source] = source_text
        entry[target] = target_text
        if not matches:
            entries.append(entry)
    return _update(path, change)
