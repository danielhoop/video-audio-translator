"""Language-neutral coverage assessment with replaceable local dictionary engines."""

import math
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Protocol
from urllib.parse import urlsplit


class WordDictionary(Protocol):
    def accepts(self, word: str) -> bool: ...


class SpyllsDictionary:
    def __init__(self, path):
        from contextlib import ExitStack
        from spylls.hunspell import Dictionary, readers
        from spylls.hunspell.readers.file_reader import FileReader
        # Spylls 0.1.7's from_files leaves readers open, including when SET
        # reopens the affix file in another encoding. Own all those handles here.
        with ExitStack() as handles:
            class ManagedReader(FileReader):
                def _open(self, filename, encoding):
                    return handles.enter_context(super()._open(filename, encoding))
            aff, context = readers.read_aff(ManagedReader(str(path) + ".aff"))
            dic = readers.read_dic(ManagedReader(str(path) + ".dic", encoding=context.encoding),
                                   aff=aff, context=context)
            self.dictionary = Dictionary(aff, dic)
        self.accepts = lru_cache(maxsize=50000)(self._accepts)

    def _accepts(self, word):
        try:
            return self.dictionary.lookup(word)
        except IndexError:
            # Spylls can fail while generating capitalization variants for
            # unusual Unicode input. Treat that word as unknown.
            return False


ENGINES = {"spylls": SpyllsDictionary}


def dictionary_words(text):
    """Separate punctuation-delimited words without concealing OCR corruption."""
    text = unicodedata.normalize("NFC", text)
    apostrophes = "'’ʼ"
    separated = []
    for index, char in enumerate(text):
        if char in apostrophes:
            internal = (0 < index < len(text) - 1
                        and unicodedata.category(text[index - 1])[0] in "LM"
                        and unicodedata.category(text[index + 1])[0] in "LM")
            separated.append(char if internal else " ")
        elif (char.isspace() or char in "+|=÷×"
              or (unicodedata.category(char).startswith("P") and char not in "@#%")):
            separated.append(" ")
        else:
            separated.append(char)
    words = []
    for token in "".join(separated).split():
        while token and unicodedata.category(token[0])[0] in "PS":
            token = token[1:]
        while token and unicodedata.category(token[-1])[0] in "PS":
            token = token[:-1]
        if any(char.isalpha() for char in token):
            words.append(token)
    return words


@lru_cache(maxsize=2)
def _load_dictionary(engine, path, file_stats):
    """Reuse parsed dictionaries across runs in one process, invalidate edited files."""
    return ENGINES[engine](path)


def dictionary_settings(config):
    settings = {"enabled": False, "minimum_coverage_percent": 80,
                "numeric_skip_percent": 75, "maximum_word_length": 64,
                "dictionaries": {}, "engines": {}}
    supplied = config.get("dictionary-review", {})
    if not isinstance(supplied, dict) or set(supplied) - set(settings):
        raise ValueError("Invalid dictionary-review settings.")
    settings.update(supplied)
    if type(settings["enabled"]) is not bool:
        raise ValueError("dictionary-review.enabled must be boolean.")
    for key in ("minimum_coverage_percent", "numeric_skip_percent"):
        value = settings[key]
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError(f"dictionary-review.{key} must be in [0, 100].")
    if type(settings["maximum_word_length"]) is not int or not 1 <= settings["maximum_word_length"] <= 256:
        raise ValueError("dictionary-review.maximum_word_length must be in [1, 256].")
    if not isinstance(settings["engines"], dict) or not isinstance(settings["dictionaries"], dict):
        raise ValueError("Dictionary engines and dictionaries must be objects.")
    for name, engine in settings["engines"].items():
        if name not in ENGINES or not isinstance(engine, dict) or not isinstance(engine.get("dependencies"), dict):
            raise ValueError(f"Invalid dictionary engine {name!r}.")
        for spec in engine["dependencies"].values():
            if not isinstance(spec, dict) or not all(isinstance(spec.get(k), str) and spec[k] for k in ("module", "requirement")):
                raise ValueError("Dictionary dependencies require module and requirement strings.")
    for language, entry in settings["dictionaries"].items():
        from .models import normalize_language
        if normalize_language(language) != language or not isinstance(entry, dict):
            raise ValueError("Dictionary keys must be normalized language codes.")
        if entry.get("engine") not in settings["engines"]:
            raise ValueError(f"Unknown dictionary engine for {language}.")
        if not isinstance(entry.get("directory"), str) or not entry["directory"].strip():
            raise ValueError("Dictionary directory must be a nonempty path.")
        stem = entry.get("name")
        if not isinstance(stem, str) or not re.fullmatch(r"[\w-]+", stem):
            raise ValueError("Dictionary name must be a plain filename stem.")
        files = entry.get("files")
        if not isinstance(files, list) or not files:
            raise ValueError("Dictionary files must be a nonempty manifest.")
        names = set()
        for item in files:
            if (not isinstance(item, dict) or not isinstance(item.get("name"), str)
                    or not re.fullmatch(r"[\w.-]+", item["name"]) or item["name"] in (".", "..")
                    or item["name"] in names or not isinstance(item.get("url"), str)
                    or urlsplit(item["url"]).scheme != "https" or not urlsplit(item["url"]).netloc):
                raise ValueError("Invalid dictionary file manifest entry.")
            names.add(item["name"])
        if not {stem + ".dic", stem + ".aff"} <= names:
            raise ValueError("Dictionary manifest must contain its .dic and .aff files.")
    return settings


class DictionaryReview:
    def __init__(self, config, *, config_path=None, auto_install=None):
        self.settings = dictionary_settings(config)
        self.review_defaults = config.get("visual-review", {})
        self.config_path, self.auto_install = config_path, auto_install
        self.loaded = {}
        self._cached_assessment = lru_cache(maxsize=50000)(self.assess)

    def dictionary(self, language) -> WordDictionary:
        if language not in self.loaded:
            from .models import ensure_model
            entry = self.settings["dictionaries"][language]
            engine = self.settings["engines"][entry["engine"]]
            packages = {key: (value["module"], value["requirement"])
                        for key, value in engine["dependencies"].items()}
            # Reuse normal installation consent and atomic configured-file downloads.
            from .dependencies import missing_packages, install_packages
            missing = missing_packages(packages)
            if missing:
                install_packages(missing, self.auto_install)
            directory = Path(entry["directory"]).expanduser().resolve()
            ensure_model(SimpleNamespace(command="dictionary-review", resolved_model=entry,
                         model_path=directory, config_path=self.config_path, auto_install=self.auto_install))
            stats = tuple((name, (directory / name).stat().st_size, (directory / name).stat().st_mtime_ns)
                          for name in (entry["name"] + ".aff", entry["name"] + ".dic"))
            self.loaded[language] = _load_dictionary(entry["engine"], directory / entry["name"], stats)
        return self.loaded[language]

    def assess(self, text, language, numeric_skip_percent=None, extensions=()):
        result = {"language": language, "text": text, "coverage_percent": None,
                  "recognized_words": 0, "assessed_words": 0, "unknown_words": []}
        if not self.settings["enabled"]:
            return dict(result, status="disabled")
        numeric_skip_percent = self.settings["numeric_skip_percent"] if numeric_skip_percent is None else numeric_skip_percent
        if text and 100 * sum(c.isdigit() for c in text) / len(text) > numeric_skip_percent:
            return dict(result, status="numeric-text")
        if language not in self.settings["dictionaries"] and not extensions:
            return dict(result, status="unsupported-language")
        words = dictionary_words(text)
        if not words:
            return dict(result, status="no-words")
        custom = set(extensions)
        remaining = [word for word in words if unicodedata.normalize("NFC", word).casefold() not in custom]
        dictionary = self.dictionary(language) if remaining and language in self.settings["dictionaries"] else None
        unknown = [word for word in remaining if len(word) > self.settings["maximum_word_length"]
                   or dictionary is None or not dictionary.accepts(word)]
        count = len(words) - len(unknown)
        entry = self.settings["dictionaries"].get(language, {"engine": "language-config", "name": "extensions"})
        return dict(result, status="assessed", engine=entry["engine"], dictionary=entry["name"],
                    revision=entry.get("revision"),
                    coverage_percent=100 * count / len(words), recognized_words=count,
                    assessed_words=len(words), unknown_words=unknown,
                    minimum_coverage_percent=self.settings["minimum_coverage_percent"])

    def flag(self, evidence):
        return (evidence["status"] == "assessed" and
                evidence["coverage_percent"] < evidence.get("minimum_coverage_percent", self.settings["minimum_coverage_percent"]))

    def assess_track(self, track, source_language, target_language=None, thresholds=None, extensions=None):
        """Return a new track; keep explicit review decisions and original OCR intact."""
        result = dict(track)
        extensions = extensions or {}
        thresholds = thresholds or {"source_coverage_percent": self.settings["minimum_coverage_percent"],
                                    "translation_coverage_percent": self.settings["minimum_coverage_percent"],
                                    "numeric_skip_percent": self.settings["numeric_skip_percent"]}
        language = track.get("language", source_language)
        result["dictionary_review"] = dict(self._cached_assessment(track["text"], language, thresholds["numeric_skip_percent"],
                                                                  tuple(sorted(extensions.get(language, ())))),
                                          minimum_coverage_percent=thresholds["source_coverage_percent"])
        if track.get("translated_text") and target_language:
            result["translation_dictionary_review"] = dict(self._cached_assessment(track["translated_text"], target_language, thresholds["numeric_skip_percent"],
                                                                                 tuple(sorted(extensions.get(target_language, ())))),
                                                          minimum_coverage_percent=thresholds["translation_coverage_percent"])
        else:
            result.pop("translation_dictionary_review", None)
        reasons = set(track.get("review_reasons", [])) - {"low-dictionary-coverage", "low-translation-dictionary-coverage"}
        # Reassessment must never reopen an explicitly accepted or rejected item.
        if not track.get("reviewed") and track.get("enabled", True):
            if self.flag(result["dictionary_review"]):
                reasons.add("low-dictionary-coverage")
            if result.get("translation_dictionary_review") and self.flag(result["translation_dictionary_review"]):
                reasons.add("low-translation-dictionary-coverage")
        result["review_reasons"] = sorted(reasons)
        return track if result == track else result

    def assess_document(self, document):
        from .visual_review_settings import review_thresholds
        from .language_config import document_extensions
        extensions = document_extensions(document)
        thresholds = review_thresholds(document, {"dictionary-review": self.settings,
                                                  "visual-review": self.review_defaults})
        return dict(document, tracks=[track if track.get("copy_backup", False) or track.get("merge_hidden", False) else
                                      self.assess_track(track, document["source_language"], document.get("target_language"), thresholds, extensions)
                                      for track in document["tracks"]],
                    processing=dict(document.get("processing", {}), dictionary_review=self.settings))
