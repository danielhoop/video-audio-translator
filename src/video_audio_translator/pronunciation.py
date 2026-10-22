"""Reviewable documentary pronunciations, applied only to synthesis input."""

import json
import re
from pathlib import Path

from .models import normalize_language


def load_pronunciation_map(path: Path, language: str | None = None) -> dict:
    """Validate every dictionary; optionally select an exact normalized language."""
    path = path.expanduser().resolve()

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key {key!r}.")
            result[key] = value
        return result

    try:
        document = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        if not isinstance(document, dict) or set(document) != {"schema_version", "languages"}:
            raise ValueError("Expected schema_version and languages objects.")
        if document["schema_version"] != "1.0":
            raise ValueError("Unsupported schema_version; expected '1.0'.")
        languages = document["languages"]
        if not isinstance(languages, dict) or not languages:
            raise ValueError("languages must be a nonempty object.")
        for code, entries in languages.items():
            if normalize_language(code) != code:
                raise ValueError(f"Language {code!r} must be a normalized lowercase code.")
            if (not isinstance(entries, dict)
                    or any(not key.strip() or key != key.strip() or not isinstance(value, str)
                           or not value.strip() for key, value in entries.items())):
                raise ValueError(f"languages.{code} must map nonempty words/phrases to nonempty pronunciations; "
                                 "keys must have no surrounding whitespace.")
        if language is None:
            return languages
        language = normalize_language(language)
        if language not in languages:
            raise ValueError(f"No dictionary for synthesis language {language!r}.")
        return languages[language]
    except (OSError, UnicodeError, ValueError) as error:
        raise ValueError(f"Pronunciation map {path}: {error}") from error


def apply_pronunciations(text: str, documentary: dict, profile: dict | None = None,
                         overrides: dict | None = None) -> str:
    """One longest-first whole-word/phrase pass, with CLI > documentary > profile.

    Documentary entries are case-sensitive. Existing profile/CLI entries retain
    their case-insensitive semantics, including precedence for case variants.
    """
    entries = [(key, value, False) for key, value in (profile or {}).items()]
    for values, sensitive in ((documentary, True), (overrides or {}, False)):
        names = {key.casefold() for key in values}
        entries = [entry for entry in entries if entry[0].casefold() not in names]
        entries.extend((key, value, sensitive) for key, value in values.items())
    entries.sort(key=lambda entry: len(entry[0]), reverse=True)
    if not entries:
        return text
    alternatives = []
    for index, (key, _, sensitive) in enumerate(entries):
        pattern = re.escape(key)
        if not sensitive:
            pattern = f"(?i:{pattern})"
        alternatives.append(f"(?P<p{index}>{pattern})")
    pattern = r"(?<!\w)(?:" + "|".join(alternatives) + r")(?!\w)"
    return re.sub(pattern, lambda match: entries[int(match.lastgroup[1:])][1], text)


def run_prepare_speech(args) -> int:
    """Persist curated segment text without loading an engine or changing subtitles."""
    from .synthesis import resolve_synthesis, synthesis_options, temporary_path, publish
    from .translation import load_transcript
    from .output import confirm_overwrite

    input_path = args.input.expanduser().resolve()
    document = load_transcript(input_path)
    if args.pronunciation_map is None:
        raise ValueError("prepare-speech requires --pronunciation-map PATH.")
    entries = load_pronunciation_map(args.pronunciation_map, document["language"])
    config, backend, _, _ = resolve_synthesis(args, document["language"])
    settings = synthesis_options(backend, args.backend_option)
    profile_hook = getattr(backend, "pronunciation_configuration", None)
    profile = profile_hook() if profile_hook else {}
    overrides = settings.get("pronunciation_overrides", {})
    output = input_path
    if output == args.pronunciation_map.expanduser().resolve():
        raise ValueError("Output must not replace the pronunciation map.")
    if output.is_relative_to(Path(config["directory"]).expanduser().resolve()):
        raise ValueError("Speech preparation must not replace a model file.")
    args.overwrite = confirm_overwrite((output,), args.overwrite)
    for segment in document["segments"]:
        # Always rebuild from the subtitle text, never recursively from prior preparation.
        segment["synthesis_text"] = apply_pronunciations(segment["text"], entries, profile, overrides)
    document["speech_preparation"] = {
        "schema_version": "1.0", "language": normalize_language(document["language"]),
        "pronunciation_map": entries, "profile_pronunciations": profile,
        "pronunciation_overrides": overrides, "synth_model": config["name"],
    }
    temporary = temporary_path(output)
    try:
        from .output import millisecond_timestamps

        temporary.write_text(json.dumps(millisecond_timestamps(document), ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n",
                             encoding="utf-8")
        publish(temporary, output, args.overwrite)
    finally:
        temporary.unlink(missing_ok=True)
    args.result_json = output
    print(f"Wrote speech preparation:\n{output}")
    return 0
