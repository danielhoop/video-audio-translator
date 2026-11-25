"""Hyphen-aware joining at visual block boundaries, with local dictionary lookup."""

import unicodedata
from pathlib import Path


HYPHEN_CHARACTERS = frozenset("-‐‑‒–—−﹘﹣－~∼〜～")


class LocalMergeDictionary:
    """Reuse configured dictionary engines without installation or downloads."""

    def __init__(self, config_path=None, language_config=None, *, config=None):
        self.config_path, self.review = config_path, None
        self.language_config = language_config
        self.config = config

    def __call__(self, language, word):
        from .backend_registry import read_config
        from .dependencies import missing_packages
        from .visual_dictionary import DictionaryReview, dictionary_words
        try:
            if self.language_config is not None:
                from .language_config import accepts_extension
                if accepts_extension(self.language_config, language, word):
                    return True
            if self.review is None:
                config = self.config if self.config is not None else read_config(self.config_path)
                self.review = DictionaryReview(config, auto_install=False)
            entry = self.review.settings["dictionaries"].get(language)
            if entry is None:
                return None
            tokens = dictionary_words(word)
            if len(tokens) != 1 or len(tokens[0]) > self.review.settings["maximum_word_length"]:
                return False
            if language not in self.review.loaded:
                engine = self.review.settings["engines"][entry["engine"]]
                packages = {key: (spec["module"], spec["requirement"])
                            for key, spec in engine["dependencies"].items()}
                if missing_packages(packages):
                    return None
                directory = Path(entry["directory"]).expanduser().resolve()
                if any(not (directory / item["name"]).is_file() or not (directory / item["name"]).stat().st_size
                       for item in entry["files"]):
                    return None
            return bool(self.review.dictionary(language).accepts(tokens[0]))
        except Exception:
            # Dictionary failures must preserve text, never prevent a merge.
            return None


def normalized_block(text):
    text = " ".join((text or "").split())
    attached = (len(text) >= 2 and text[-1] in HYPHEN_CHARACTERS
                and (text[-2].isalnum() or unicodedata.category(text[-2]).startswith("M")))
    return (text[:-1] + "-" if attached else text), attached


def join_blocks(tracks, field, *, source_language, target_language, settings, word_checker=None):
    """Join source/target blocks in order, keeping raw OCR and constituents intact."""
    result, previous_language, trailing_hyphen = "", None, False
    audit = []
    for track in tracks:
        block, attached = normalized_block(track.get(field))
        if not block:
            continue
        language = target_language if field == "translated_text" else track.get("language", source_language)
        if result and trailing_hyphen:
            left_word, right_word = result.split()[-1][:-1], block.split()[0]
            # A following block may itself be a hyphenated continuation.
            candidate = left_word + (right_word[:-1] if attached and " " not in block else right_word)
            accepted, reason = False, "removal-disabled"
            if settings["remove_hyphen"]:
                if not settings["dictionary_check_after_removal"]:
                    accepted, reason = True, "dictionary-check-disabled"
                elif previous_language != language or not language:
                    reason = "different-or-missing-language"
                else:
                    if word_checker is None:
                        word_checker = LocalMergeDictionary()
                    try:
                        decision = word_checker(language, candidate)
                    except Exception:
                        decision = None
                    accepted = decision is True
                    reason = "dictionary-accepted" if accepted else "dictionary-rejected" if decision is False else "dictionary-unavailable"
            audit.append({"field": field, "next_track_id": track["id"], "language": language,
                          "candidate": candidate, "hyphen_removed": accepted, "reason": reason})
            if accepted:
                result = result[:-1]
            result += block
        else:
            result += (" " if result else "") + block
        previous_language, trailing_hyphen = language, attached
    return result, audit
