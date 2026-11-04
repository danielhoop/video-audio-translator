"""Shared per-movie pronunciations, accepted vocabulary and remembered translations."""

import copy
import json
import math
import os
import re
import tempfile
import threading
import unicodedata
from datetime import datetime, timezone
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
            "translation_suggestions": [],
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
               "translation_suggestions", "transliteration_maps", "pronunciation_candidates", "number-harmonization", "number_candidates", "_examples", "_comment"}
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
    suggestions = document.get("translation_suggestions", [])
    if not isinstance(suggestions, list):
        raise ValueError("translation_suggestions must be an array.")
    for entry in suggestions:
        if (not isinstance(entry, dict) or set(entry) - {"source_language", "target_language", "source_text", "target_text",
                "status", "wrong_translations", "origins", "review"} or entry.get("status") not in ("automatic", "approved", "rejected")):
            raise ValueError("Translation suggestions require a status: automatic, approved or rejected.")
        for key in ("source_language", "target_language"):
            _language(entry.get(key))
        if entry["source_language"] == entry["target_language"]:
            raise ValueError("Translation suggestion languages must differ.")
        for key in ("source_text", "target_text"):
            if not isinstance(entry.get(key), str) or not entry[key].strip() or entry[key] != entry[key].strip():
                raise ValueError("Translation suggestions require trimmed nonempty source_text and target_text.")
        if "review" in entry:
            review = entry["review"]
            if (not isinstance(review, dict) or any(not isinstance(review.get(key), str) for key in
                    ("original_text", "model_text", "user_text", "action", "updated_at"))
                    or type(review.get("done")) is not bool or not isinstance(review.get("history"), list)):
                raise ValueError("Term review must retain original/model/user text, action, timestamp, done and history.")
            for event in review["history"]:
                if (not isinstance(event, dict) or any(not isinstance(event.get(key), str) for key in ("action", "user_text", "updated_at"))
                        or type(event.get("done")) is not bool or event.get("status") not in ("approved", "rejected")):
                    raise ValueError("Invalid term review history event.")
        wrong = entry.get("wrong_translations", [])
        if not isinstance(wrong, list) or any(not isinstance(text, str) or not text.strip() for text in wrong):
            raise ValueError("Suggestion wrong_translations must be an array of nonempty strings.")
        origins = entry.get("origins", [])
        if not isinstance(origins, list):
            raise ValueError("Suggestion origins must be an array.")
        for origin in origins:
            if (not isinstance(origin, dict) or set(origin) != {"run_key", "assessment_ids"}
                    or not isinstance(origin["run_key"], str) or not origin["run_key"]
                    or not isinstance(origin["assessment_ids"], list)
                    or any(not isinstance(value, str) or not value for value in origin["assessment_ids"])):
                raise ValueError("Suggestion origins must retain run_key and assessment_ids.")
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
    key = normalized_term(source_text)
    values = {entry[target] for entry in config.get("translation_extension", [])
              if source in entry and target in entry and normalized_term(entry[source]) == key}
    if len(values) > 1:
        raise ValueError("Conflicting remembered translations in the movie language config.")
    if values:
        return next(iter(values))
    candidates = [entry for entry in config.get("translation_suggestions", [])
                  if entry["source_language"] == source and entry["target_language"] == target
                  and normalized_term(entry["source_text"]) == normalized_term(source_text)
                  and entry["status"] != "rejected"]
    approved = [entry for entry in candidates if entry["status"] == "approved"]
    selected = approved or candidates
    proposed = {entry["target_text"] for entry in selected}
    # Conflicting automatic suggestions are retained, but cannot silently choose an override.
    return next(iter(proposed)) if len(proposed) == 1 else None


def normalized_term(text):
    return unicodedata.normalize("NFC", " ".join(text.split()))


def save_translation_suggestions(path, suggestions, run_key):
    """Merge a whole run atomically without changing manual approval/rejection."""
    def change(document):
        entries = document.setdefault("translation_suggestions", [])
        for proposal in suggestions:
            keys = ("source_language", "target_language", "source_text", "target_text")
            matches = [entry for entry in entries if all(normalized_term(entry[key]) == normalized_term(proposal[key]) for key in keys)]
            if len(matches) > 1:
                raise ValueError("Duplicate terminology suggestions in movie config; merge their manual decisions first.")
            entry = matches[0] if matches else {key: proposal[key] for key in keys}
            if not matches:
                entry.update(status="automatic", wrong_translations=[], origins=[])
                entries.append(entry)
            for wrong in proposal["wrong_translations"]:
                if normalized_term(wrong) not in {normalized_term(value) for value in entry.get("wrong_translations", [])}:
                    entry.setdefault("wrong_translations", []).append(wrong)
            origin = next((value for value in entry.get("origins", []) if value["run_key"] == run_key), None)
            if origin is None:
                origin = {"run_key": run_key, "assessment_ids": []}
                entry.setdefault("origins", []).append(origin)
            for identifier in proposal["assessment_ids"]:
                if identifier not in origin["assessment_ids"]:
                    origin["assessment_ids"].append(identifier)
    return _update(path, change)


def save_translation_reviews(path, decisions):
    """Publish explicit word decisions and approved memory entries in one update."""
    def change(document):
        suggestions = document.setdefault("translation_suggestions", [])
        memory = document.setdefault("translation_extension", [])
        for decision in decisions:
            source, target = decision["source_language"], decision["target_language"]
            source_text, target_text = normalized_term(decision["source_text"]), normalized_term(decision["target_text"])
            if decision["status"] not in ("approved", "rejected") or not source_text or not target_text:
                raise ValueError("Word review requires nonempty text and an approved/rejected status.")
            previous = decision.get("original_target_text", target_text)
            for entry in suggestions:
                if (entry["source_language"] == source and entry["target_language"] == target
                        and normalized_term(entry["source_text"]) == source_text
                        and normalized_term(entry["target_text"]) == normalized_term(previous)):
                    entry["status"] = decision["status"] if target_text == normalized_term(previous) else "rejected"
                    if target_text != normalized_term(previous):
                        stamp = decision.get("review", {}).get("updated_at") or datetime.now(timezone.utc).isoformat()
                        event = {"action": "superseded", "user_text": entry["target_text"], "user_input": target_text,
                                 "status": "rejected", "done": True, "updated_at": stamp}
                        old_review = entry.get("review", {})
                        entry["review"] = {**old_review, **event,
                            "original_text": old_review.get("original_text", next(iter(entry.get("wrong_translations", [])), entry["target_text"])),
                            "model_text": old_review.get("model_text", entry["target_text"]), "superseded_by": target_text,
                            "history": [*old_review.get("history", []), event]}
            matches = [entry for entry in suggestions if entry["source_language"] == source and entry["target_language"] == target
                       and normalized_term(entry["source_text"]) == source_text and normalized_term(entry["target_text"]) == target_text]
            if matches:
                for entry in matches:
                    entry["status"] = decision["status"]
            else:
                suggestions.append({"source_language": source, "target_language": target, "source_text": source_text,
                                    "target_text": target_text, "status": decision["status"],
                                    "wrong_translations": list(decision.get("wrong_translations", [])), "origins": []})
            for entry in suggestions:
                if (entry["source_language"] == source and entry["target_language"] == target
                        and normalized_term(entry["source_text"]) == source_text and normalized_term(entry["target_text"]) == target_text):
                    if decision.get("review"):
                        entry["review"] = copy.deepcopy(decision["review"])
                    for wrong in decision.get("wrong_translations", []):
                        if wrong not in entry.setdefault("wrong_translations", []):
                            entry["wrong_translations"].append(wrong)
            if decision["status"] == "approved":
                remembered = [entry for entry in memory if source in entry and normalized_term(entry[source]) == source_text]
                if len(remembered) > 1:
                    raise ValueError("Conflicting manual translation entries; resolve them in the movie config before approving this word.")
                entry = remembered[0] if remembered else {source: source_text}
                entry[target] = target_text
                if not remembered:
                    memory.append(entry)
            else:
                for entry in list(memory):
                    if (source in entry and target in entry and normalized_term(entry[source]) == source_text
                            and normalized_term(entry[target]) in {target_text, normalized_term(previous)}):
                        del entry[target]
                        if len(entry) < 2:
                            memory.remove(entry)
    return _update(path, change)


def apply_translation_suggestions(document, source_text, translated_text, source, target, *, config=None):
    """Use attested wrong→correct forms only when the associated source term occurs.

    No stemming, inflection guessing or recursive replacements. Whole-block memory
    lookup is handled before inference by remembered_translation().
    """
    if config is None:
        if not document.get("source", {}).get("path") and not document.get("processing", {}).get("language_config"):
            return translated_text, []
        config = load_language_config(language_config_path(document), missing_ok=True)
    rules, evidence = {}, {}
    for entry in config.get("translation_suggestions", []):
        if entry["source_language"] != source or entry["target_language"] != target or entry["status"] == "rejected":
            continue
        term = entry["source_text"]
        if not re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", normalized_term(source_text)):
            continue
        selected = remembered_translation(document, term, source, target, config=config)
        if selected is None or selected != entry["target_text"]:
            continue
        for wrong in entry.get("wrong_translations", []):
            if wrong != selected:
                rules.setdefault(wrong, set()).add(selected)
                evidence.setdefault((wrong, selected), []).append({"source": term, "status": entry["status"]})
    rules = {wrong: next(iter(values)) for wrong, values in rules.items() if len(values) == 1}
    if not rules:
        return translated_text, []
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(term) for term in sorted(rules, key=len, reverse=True)) + r")(?!\w)")
    applied = []
    def replace(match):
        old = match.group()
        applied.append({"translated_wrong": old, "translated_correctly": rules[old],
                        "suggestions": evidence[(old, rules[old])]})
        return rules[old]
    return pattern.sub(replace, translated_text), applied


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
