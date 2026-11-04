"""Reviewable documentary pronunciations, applied only to synthesis input."""

import json
import re
from pathlib import Path


def pronunciation_map_disabled(value):
    return value is False or (value is not None and str(value).lower() == 'false')


def resolve_pronunciation_map(value, document):
    """Explicit path wins; false disables discovery; missing convention file is optional."""
    if pronunciation_map_disabled(value):
        return None
    if value is not None:
        return Path(value).expanduser().resolve()
    if not (document.get('source') or {}).get('path') and not document.get('processing', {}).get('language_config'):
        return None
    from .language_config import language_config_path
    candidate = language_config_path(document)
    return candidate if candidate.is_file() else None

from .models import normalize_language
from .stage_warnings import warning_stage, warn, attach_warnings, clear_warning


def load_pronunciation_map(path: Path, language: str | None = None) -> dict:
    """Validate dictionaries; an absent language needs no pronunciation help."""
    path = path.expanduser().resolve()

    try:
        from .language_config import load_language_config
        languages = load_language_config(path).get("languages", {})
        if language is None:
            return languages
        language = normalize_language(language)
        return languages.get(language, {})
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


def german_to_russian(text: str, mapping: dict) -> str:
    """Apply the existing kyrillisch project's longest-first German spelling rules."""
    source = text
    changed_pairs = []
    for index in range(len(source) - 1, -1, -1):
        char = source[index]
        nxt = source[index + 1] if index + 1 < len(source) else " "
        prev = source[index - 1] if index else " "
        if char == "l" and (nxt == " " or (nxt in "BbCcDdFfGgKkLlMmNnPpQqRrSsTtVvWwXxZz" and nxt != "l")):
            changed_pairs.append((index, "ль"))
        if prev in "AEIOUaeiouÄÖÜäöü .-" and char == "i":
            changed_pairs.append((index, "й"))
        if prev in "BbCcDdFfGgKkLlMmNnPpQqRrSsTtVvWwXxZz" and char == "j":
            changed_pairs.append((index, "ьj"))
    for index, replacement in changed_pairs:
        source = source[:index] + replacement + source[index + 1:]
    changed = source
    for key in sorted(mapping, key=len, reverse=True):
        changed = changed.replace(key, mapping[key])
    return changed


def resolve_transliteration_map(config: dict, source: str, target: str,
                                requested_pair: str | None = None,
                                fallback_config: dict | None = None) -> tuple[str, dict]:
    """Select an exact pair map first, then the configured German→Russian fallback."""
    maps = config.get("transliteration_maps", [])
    fallback_maps = (fallback_config or {}).get("transliteration_maps", [])
    from .config_mirror import validate_transliteration_maps
    validate_transliteration_maps(maps)
    validate_transliteration_maps(fallback_maps)
    pair = (source, target)
    if requested_pair:
        parts = requested_pair.lower().split("-", 1)
        if len(parts) != 2:
            raise ValueError("--transliteration-map must be a SOURCE-TARGET pair such as de-ru.")
        pair = (parts[0], parts[1])
    for entries in (maps, fallback_maps):
        for entry in entries:
            if pair[0] in entry["source"] and pair[1] in entry["target"]:
                return f"{pair[0]}-{pair[1]}", entry["map"]
    if requested_pair:
        raise ValueError(f"No transliteration map configured for {pair[0]}-{pair[1]}.")
    fallback = ("de", "ru")
    for entries in (maps, fallback_maps):
        for entry in entries:
            if fallback[0] in entry["source"] and fallback[1] in entry["target"]:
                return "de-ru", entry["map"]
    raise ValueError("No exact transliteration map or configured de-ru fallback is available.")


def apply_transliteration(text: str, mapping: dict, pair: str) -> str:
    if pair == "de-ru":
        return german_to_russian(text, mapping)
    for key in sorted(mapping, key=len, reverse=True):
        text = text.replace(key, mapping[key])
    return text


def sentence_context(document: dict, segment: dict) -> dict:
    """Use the translated unit's source text, or its explicit source-segment links."""
    source = segment.get("source_text")
    if not isinstance(source, str) or not source.strip():
        original = document.get("original_transcription") or {}
        originals = {item["id"]: item.get("text", "") for item in original.get("segments", [])}
        ids = segment.get("source_segment_ids", [segment.get("id")])
        source = " ".join(originals.get(identifier, "").strip() for identifier in ids
                          if isinstance(originals.get(identifier), str)).strip() if isinstance(ids, list) else ""
    return {"source_sentence": source or None, "target_sentence": segment.get("text", "")}


def merge_candidate_review(candidate: dict, previous: dict) -> dict:
    """Keep review decisions while refreshing the detected occurrence and its context."""
    merged = {**candidate, **previous}
    for key in ("word", "first_start", "source_sentence", "target_sentence", "contexts", "ambiguous"):
        if key in candidate:
            merged[key] = candidate[key]
    if candidate.get("contexts") and previous.get("contexts"):
        from .sentence_edits import merge_local_context
        groups = {}
        for context in previous["contexts"]:
            groups.setdefault((context.get("segment_id"), context["start"]), []).append(context)
        merged["contexts"] = []
        for context in candidate["contexts"]:
            old = groups.get((context.get("segment_id"), context["start"]), [])
            merged["contexts"].append(merge_local_context(context, old.pop(0), candidate["word"]) if old else context)
        merged.update(source_sentence=merged["contexts"][0].get("source_sentence"),
                      target_sentence=merged["contexts"][0].get("target_sentence"))
    # Compare the context actually shown to the reviewer, after retaining local
    # corrections. Audit metadata alone must not reopen an accepted decision.
    def review_contexts(contexts):
        return [{key: value for key, value in context.items() if key != 'local_sentence_edits'}
                for context in contexts or []]
    if previous.get("accepted") and review_contexts(merged.get("contexts")) != review_contexts(previous.get("contexts")):
        merged["accepted"] = False
    return merged


def record_candidate_context(candidate: dict, segment: dict, context: dict, start: int, end: int) -> None:
    """Retain every textual occurrence, including repeats within the same segment."""
    occurrence = {"start": float(segment.get("start", 0)), "segment_id": segment.get("id"),
                  "end": float(segment.get("end", segment.get("start", 0))),
                  "character_start": start, "character_end": end, **context}
    contexts = candidate.setdefault("contexts", [])
    contexts.append(occurrence)
    contexts.sort(key=lambda item: (item["start"], item["character_start"]))
    first = contexts[0]
    candidate.update(first_start=first["start"], source_sentence=first["source_sentence"],
                     target_sentence=first["target_sentence"])


def warn_transliteration_candidates(candidates, pair=None):
    clear_warning('TRANSLITERATION_FALLBACK')
    words = [item['word'] for item in candidates if item.get('kind', 'word') == 'word'
             and item.get('transliteration_status') == 'fallback' and not item.get('ignored') and not item.get('accepted')]
    if words:
        message = 'Automatic transliteration needs review for: ' + ', '.join(words) + '.'
        if pair:
            message += f' Used {pair} transliteration fallback without a manual Latin pronunciation.'
        warn('TRANSLITERATION_FALLBACK', message, words=words, language_pair=pair)


def find_pronunciation_candidates(document: dict, number_settings: dict) -> list[dict]:
    """Detect current target-text occurrences without saving or changing review decisions."""
    segments = document.get("segments", [])
    found = {}
    def collect(token: str, segment: dict, context: dict, char_start: int, char_end: int) -> None:
        folded = token.casefold()
        candidate = found.setdefault(folded, {"word": token, "first_start": float(segment.get("start", 0)),
                                             "pronunciation": None, "transliteration_status": "pending"})
        if float(segment.get("start", 0)) < candidate["first_start"]:
            candidate["word"] = token
        record_candidate_context(candidate, segment, context, char_start, char_end)

    for segment in segments:
        text = segment.get("text", "")
        context = sentence_context(document, segment)
        for match in re.finditer(r"(?<!\w)[^\W_]+(?:['’][^\W_]+)*(?!\w)", text):
            token = match.group()
            has_latin = bool(re.search(r"[A-Za-z]", token))
            # Catalog names can combine digits with native letters (М61, 1978А)
            # just as with Latin letters (M61, 1978A). Review the whole identifier.
            mixed_identifier = any(char.isalpha() for char in token) and any(char.isdigit() for char in token)
            if has_latin or mixed_identifier:
                collect(token, segment, context, match.start(), match.end())
    from .number_harmonization import review_candidates
    numeric = review_candidates(document, number_settings)
    return sorted([*found.values(), *numeric], key=lambda item: (item["first_start"], item["word"].casefold()))


def recheck_pronunciation_candidates(candidates: list[dict], document: dict, number_settings: dict) -> list[dict]:
    """Retire absent entries and refresh remaining occurrences after a sentence correction."""
    found = {(item.get("kind", "word"), item["word"].casefold()): item
             for item in find_pronunciation_candidates(document, number_settings)}
    updated = [merge_candidate_review(found[key], previous) for previous in candidates
               if (key := (previous.get("kind", "word"), previous["word"].casefold())) in found]
    return sorted(updated, key=lambda item: (item["first_start"], item["word"].casefold()))


def update_pronunciation_candidates(input_path: Path, map_path: Path, *, transliterate: bool = False,
                                    transliteration_map: str | None = None, config_path: Path | None = None) -> list[dict]:
    """Find Latin words and alphanumeric identifiers and persist an editable review list."""
    from .language_config import language_config_path, load_language_config
    from .translation import load_transcript
    from .number_harmonization import settings_from_config

    document = load_transcript(input_path.expanduser().resolve())
    target_language = normalize_language(document.get("target_language", document.get("language", "")))
    if target_language not in {"ru", "uk"}:
        raise ValueError("dictionary currently supports Russian and Ukrainian translated JSON.")
    movie_config_path = map_path.expanduser().resolve() if map_path else language_config_path(document)
    config = load_language_config(movie_config_path, missing_ok=True)
    candidates = find_pronunciation_candidates(document, settings_from_config(config_path, config))
    existing = config.get("pronunciation_candidates", []) + config.get("number_candidates", [])
    by_word = {(entry.get("kind", "word"), entry["word"].casefold()): entry for entry in existing}
    candidates = [merge_candidate_review(item, by_word.get((item.get("kind", "word"), item["word"].casefold()), {}))
                  for item in candidates]
    target_entries = config.get("languages", {}).get(target_language, {})
    for candidate in candidates:
        if candidate.get("ignored") or candidate.get("kind") == "number":
            continue
        if not candidate.get("pronunciation") and candidate["word"] in target_entries:
            candidate["pronunciation"] = target_entries[candidate["word"]]
            candidate["transliteration_status"] = "manual"
    if transliterate:
        from .backend_registry import read_config
        application_config = read_config(config_path)
        source_language = normalize_language(document.get("source_language", "de"))
        target_language = normalize_language(document.get("target_language", document["language"]))
        movie_map_config = {"transliteration_maps": config.get("transliteration_maps", [])}
        pair, mapping = resolve_transliteration_map(movie_map_config, source_language, target_language,
                                                    transliteration_map, application_config)
        completed = {entry["word"].casefold(): entry["pronunciation"] for entry in candidates
                     if entry.get("pronunciation") and not entry.get("ignored") and entry.get("kind") != "number"}
        for candidate in candidates:
            if candidate.get("ignored") or candidate.get("kind") == "number":
                continue
            if candidate.get("transliteration_status") == "fallback" and candidate.get("pronunciation"):
                continue
            if candidate.get("pronunciation"):
                candidate["transliteration_status"] = "manual"
            else:
                source_text = candidate.get("latin_pronunciation") or candidate["word"]
                parts = source_text.split()
                if len(parts) > 1:
                    candidate["pronunciation"] = " ".join(
                        completed.get(part.casefold()) or apply_transliteration(part, mapping, pair) for part in parts)
                else:
                    candidate["pronunciation"] = apply_transliteration(source_text, mapping, pair)
                candidate["transliteration_status"] = "manual" if candidate.get("latin_pronunciation") else "fallback"
            completed[candidate["word"].casefold()] = candidate["pronunciation"]
        warn_transliteration_candidates(candidates, pair)
    save_pronunciation_candidates(movie_config_path, target_language, candidates)
    return candidates


def candidate_configuration(config: dict, target_language: str, candidates: list[dict]) -> dict:
    """Apply current review edits to an in-memory copy, also used by TTS previews."""
    import copy
    config = copy.deepcopy(config)
    previous_candidates = config.get("pronunciation_candidates", [])
    target_language = normalize_language(target_language)
    numeric = [candidate for candidate in candidates if candidate.get("kind") == "number"]
    candidates = [candidate for candidate in candidates if candidate.get("kind") != "number"]
    ignored = [re.compile(r"(?<!\w)" + re.escape(candidate["word"]) + r"(?!\w)")
               for candidate in candidates if candidate.get("ignored")]
    def change(data):
        data["pronunciation_candidates"] = candidates
        data["number_candidates"] = numeric
        from .number_harmonization import CANONICAL
        if numeric:
            overrides = data.setdefault("number-harmonization", {}).setdefault("overrides", {}).setdefault(target_language, {})
            for candidate in numeric:
                if candidate.get("ignored"):
                    overrides[candidate["word"]] = None
                elif candidate.get("transliteration_status") == "manual":
                    canonical = candidate.get("latin_pronunciation")
                    if not isinstance(canonical, str) or not CANONICAL.fullmatch(canonical):
                        raise ValueError(f"Provide an ungrouped numeric value with a decimal point for {candidate['word']!r}.")
                    overrides[candidate["word"]] = canonical
                else:
                    overrides.pop(candidate["word"], None)
        entries = data.setdefault("languages", {}).setdefault(target_language, {})
        # Retire combined phrases generated by older detection. Curated phrase
        # dictionaries remain supported; only matching automatic values are removed.
        words = {candidate["word"] for candidate in candidates}
        for previous in previous_candidates:
            word = previous["word"]
            if (any(char.isspace() for char in word) and word not in words
                    and previous.get("transliteration_status") == "fallback"
                    and entries.get(word) == previous.get("pronunciation")):
                entries.pop(word, None)
        for candidate in candidates:
            word = candidate["word"]
            pronunciation = candidate.get("pronunciation")
            if candidate.get("ignored") or any(pattern.search(word) for pattern in ignored):
                entries[word] = word
            elif pronunciation:
                entries[word] = pronunciation
            else:
                entries.pop(word, None)
    change(config)
    return config


def save_pronunciation_candidates(map_path: Path, target_language: str, candidates: list[dict]) -> None:
    """Persist review rows and the accepted Cyrillic pronunciations."""
    from .language_config import _update
    _update(Path(map_path).expanduser().resolve(),
            lambda data: data.update(candidate_configuration(data, target_language, candidates)))


def prepare_speech_text(text: str, documentary: dict, backend, settings: dict, *, language=None, config_path=None) -> str:
    from .translation_cleanup import TranslationCleanup
    text = TranslationCleanup.from_config(config_path).apply(text, language)
    # Join complete thousands groups while preserving separate numbers and line breaks.
    text = re.sub(r"(?<![\w.,])[0-9]{1,3}(?:[^\S\r\n]+[0-9]{3})+(?!\w)",
                  lambda match: re.sub(r"\s+", "", match.group()), text)
    profile_hook = getattr(backend, "pronunciation_configuration", None)
    profile = profile_hook() if profile_hook else {}
    return apply_pronunciations(text, documentary, profile, settings.get("pronunciation_overrides", {}))


@warning_stage('dictionary')
def run_prevent_sync_problems(args) -> int:
    from .language_config import language_config_path, load_language_config
    from .translation import load_transcript

    document = load_transcript(args.input.expanduser().resolve())
    target = normalize_language(document.get("target_language", document.get("language", "")))
    if target not in {"ru", "uk"} and not args.use_gui:
        raise ValueError("Headless synthesis prevention currently supports Russian and Ukrainian translated JSON.")
    source = normalize_language(document.get("source_language", "de"))
    map_path = args.pronunciation_map.expanduser().resolve() if args.pronunciation_map else language_config_path(document)
    if args.use_gui and target not in {"ru", "uk"}:
        from .pronunciation_review import run_pronunciation_review
        return run_pronunciation_review(args, [], map_path, source, target, {}, "Not applicable")
    if args.use_gui:
        candidates = update_pronunciation_candidates(args.input, map_path, config_path=args.config_path)
        movie_config = load_language_config(map_path, missing_ok=True)
        from .backend_registry import read_config
        application_config = read_config(args.config_path)
        pair, mapping = resolve_transliteration_map(
            {"transliteration_maps": movie_config.get("transliteration_maps", [])},
            source, target, args.transliteration_map, application_config)
        from .pronunciation_review import run_pronunciation_review
        status = run_pronunciation_review(args, candidates, map_path, source, target, mapping, pair)
        warn_transliteration_candidates(load_language_config(map_path, missing_ok=True).get('pronunciation_candidates', []), pair)
        args.result_json = args.input.expanduser().resolve()
        return status

    if not args.identify_problems and not args.transliterate:
        args.identify_problems = True
        args.transliterate = True
    candidates = update_pronunciation_candidates(args.input, map_path,
                                                transliterate=args.transliterate,
                                                transliteration_map=args.transliteration_map,
                                                config_path=args.config_path)
    for candidate in candidates:
        status = candidate.get("transliteration_status", "pending")
        if candidate.get("kind") == "number" and candidate.get("ambiguous") and status == "pending":
            status = "ambiguous number; review interpretation"
        pronunciation = candidate.get("pronunciation") or "<fill pronunciation>"
        print(f"{candidate['first_start']:9.3f}s  {candidate['word']} → {pronunciation} [{status}]")
    if not args.transliterate:
        warn_transliteration_candidates(candidates)
    args.result_json = args.input.expanduser().resolve()
    return 0


@warning_stage('prepare-speech')
def run_prepare_speech(args) -> int:
    """Persist curated segment text without loading an engine or changing subtitles."""
    from .synthesis import resolve_synthesis, synthesis_options, temporary_path, publish
    from .translation import load_transcript
    from .output import confirm_overwrite

    input_path = args.input.expanduser().resolve()
    document = load_transcript(input_path)
    if args.pronunciation_map is None:
        from .language_config import language_config_path
        candidate = language_config_path(document)
        if not candidate.is_file():
            raise ValueError(f"prepare-speech requires --pronunciation-map PATH or the movie language config: {candidate}")
        args.pronunciation_map = candidate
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
        segment["synthesis_text"] = prepare_speech_text(segment["text"], entries, backend, settings,
                                                      language=document['language'], config_path=args.config_path)
    document["speech_preparation"] = {
        "schema_version": "1.0", "language": normalize_language(document["language"]),
        "pronunciation_map": entries, "profile_pronunciations": profile,
        "pronunciation_overrides": overrides, "synth_model": config["name"],
    }
    temporary = temporary_path(output)
    try:
        from .output import millisecond_timestamps

        temporary.write_text(json.dumps(millisecond_timestamps(attach_warnings(document)), ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n",
                             encoding="utf-8")
        publish(temporary, output, args.overwrite)
    finally:
        temporary.unlink(missing_ok=True)
    args.result_json = output
    print(f"Wrote speech preparation:\n{output}")
    return 0
