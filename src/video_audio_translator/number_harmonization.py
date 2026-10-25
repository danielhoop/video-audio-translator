"""Interpret localized numeric text once, preserving decimal precision for TTS."""

import re
from decimal import Decimal, InvalidOperation


CANONICAL = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?\Z")


def validate_settings(settings):
    if not isinstance(settings, dict):
        raise ValueError("number-harmonization must be an object.")
    allowed = {"grouping-separators", "input-decimal-separators", "three-digit-separator",
               "zero-integer-is-decimal", "decimal-separators", "overrides"}
    if set(settings) - allowed:
        raise ValueError("Unknown number-harmonization settings: " + ", ".join(sorted(set(settings) - allowed)))
    for name in ("grouping-separators", "input-decimal-separators"):
        if name in settings:
            values = settings[name]
            if (not isinstance(values, list) or not values or any(
                    not isinstance(value, str) or len(value) != 1 or value.isalnum() or value in "+-%\r\n"
                    for value in values) or len(set(values)) != len(values)):
                raise ValueError(f"number-harmonization.{name} needs distinct single-character separators.")
            if name == "input-decimal-separators" and set(values) - {".", ","}:
                raise ValueError("Input decimal separators must be comma and/or period.")
    if set(settings.get("grouping-separators", [])) & set(settings.get("input-decimal-separators", [])):
        raise ValueError("Grouping separators and input decimal separators must not overlap.")
    if settings.get("three-digit-separator", "grouping") not in ("grouping", "decimal"):
        raise ValueError("number-harmonization.three-digit-separator must be grouping or decimal.")
    if type(settings.get("zero-integer-is-decimal", True)) is not bool:
        raise ValueError("number-harmonization.zero-integer-is-decimal must be boolean.")
    from .models import normalize_language
    decimals = settings.get("decimal-separators", {})
    if not isinstance(decimals, dict):
        raise ValueError("number-harmonization.decimal-separators must map languages to comma or period.")
    for language, separator in decimals.items():
        if (not isinstance(language, str) or language != "default" and normalize_language(language) != language
                or separator not in (".", ",")):
            raise ValueError("number-harmonization.decimal-separators needs normalized language codes and comma/period values.")
    overrides = settings.get("overrides", {})
    if not isinstance(overrides, dict):
        raise ValueError("number-harmonization.overrides must map languages to numeric overrides.")
    for language, entries in overrides.items():
        if not isinstance(language, str) or normalize_language(language) != language or not isinstance(entries, dict):
            raise ValueError("Invalid language in number-harmonization.overrides.")
        for token, canonical in entries.items():
            if (not isinstance(token, str) or not token.strip()
                    or canonical is not None and (not isinstance(canonical, str) or not CANONICAL.fullmatch(canonical))):
                raise ValueError("Number overrides must map original tokens to canonical decimal strings, or null to keep original text.")


def settings_from_config(config_path=None, movie_config=None):
    from .backend_registry import read_config, read_global_config, _merge_config
    selected = read_config(config_path).get("number-harmonization", {})
    movie = (movie_config or {}).get("number-harmonization", {})
    validate_settings(selected)
    validate_settings(movie)
    settings = _merge_config(read_global_config().get("number-harmonization", {}),
                             selected)
    settings = _merge_config(settings, movie)
    validate_settings(settings)
    return settings


def decimal_separator(language, settings):
    mapping = settings.get("decimal-separators", {})
    return mapping.get(language, mapping.get(language.split("-")[0], mapping.get("default", ".")))


def format_number(canonical, language, settings):
    if not isinstance(canonical, str) or not CANONICAL.fullmatch(canonical):
        raise ValueError("Enter a numeric value without grouping separators and with a decimal point, for example 10000.34.")
    return canonical.replace(".", decimal_separator(language, settings))


def parse_number(token, settings, *, interpretation=None):
    """Return (canonical decimal string, whether a heuristic was needed)."""
    validate_settings(settings)
    sign = token[:1] if token[:1] in ("+", "-") else ""
    body = token[len(sign):]
    explicit_grouping = False
    for separator in settings.get("grouping-separators", ["'", "’", " ", "\u00a0", "\u202f"]):
        # Only strip grouping characters separating complete groups of three.
        if separator in body:
            explicit_grouping = True
            pattern = r"[0-9]+(?:" + re.escape(separator) + r"[0-9]{3})+(?:[.,][0-9]+)?"
            if not re.fullmatch(pattern, body):
                raise ValueError(f"Invalid numeric grouping in {token!r}.")
            body = body.replace(separator, "")
    markers = settings.get("input-decimal-separators", [",", "."])
    separators = [char for char in body if char in markers]
    ambiguous = False
    if not separators:
        canonical = sign + body
    elif interpretation == "grouping":
        canonical = sign + "".join(char for char in body if char not in markers)
    elif len(separators) == 1:
        left, right = body.split(separators[0])
        ambiguous = not explicit_grouping and len(right) == 3 and bool(int(left))
        grouping = (not explicit_grouping and interpretation != "decimal" and len(right) == 3
                    and settings.get("three-digit-separator", "grouping") == "grouping"
                    and not (settings.get("zero-integer-is-decimal", True) and not int(left)))
        canonical = sign + left + ("" if grouping else ".") + right
    elif len(set(separators)) == 1:
        groups = body.split(separators[0])
        if not all(len(group) == 3 for group in groups[1:]):
            raise ValueError(f"Multiple separators in {token!r} do not form numeric groups of three.")
        canonical = sign + "".join(groups)
    else:
        # With both comma and period, the rightmost marker is decimal.
        last = separators[-1]
        left, right = body.rsplit(last, 1)
        other = "." if last == "," else ","
        groups = left.split(other)
        if last in left or not all(len(group) == 3 for group in groups[1:]):
            raise ValueError(f"Invalid mixed numeric separators in {token!r}.")
        canonical = sign + "".join(groups) + "." + right
    if not CANONICAL.fullmatch(canonical):
        raise ValueError(f"Cannot interpret numeric token {token!r}.")
    try:
        Decimal(canonical)
    except InvalidOperation as error:
        raise ValueError(f"Cannot interpret numeric token {token!r}.") from error
    return canonical, ambiguous


def number_matches(text, settings):
    grouping = settings.get("grouping-separators", ["'", "’", " ", "\u00a0", "\u202f"])
    markers = settings.get("input-decimal-separators", [",", "."])
    punct = [value for value in grouping if not value.isspace()] + markers
    space = [value for value in grouping if value.isspace()]
    parts = []
    if punct:
        parts.append("[" + re.escape("".join(punct)) + r"][0-9]+")
    if space:
        parts.append("[" + re.escape("".join(space)) + r"][0-9]{3}(?![0-9])")
    tail = "(?:" + "|".join(parts) + ")*" if parts else ""
    pattern = r"(?<![\w.,'’])(?P<number>[+-]?[0-9]+" + tail + r")(?!\w)(?P<percent>[ \t]*%)?"
    return re.finditer(pattern, text)


def changed_by_heuristics(token, language, settings):
    """Compare numeric formatting before verbalization, independently of manual overrides."""
    try:
        canonical, _ = parse_number(token, settings)
        return format_number(canonical, language, settings) != token
    except ValueError:
        return False


def harmonize_numbers(text, language, settings=None, *, render=None):
    """Render each original numeric token once; render receives exact canonical decimals."""
    settings = settings if settings is not None else settings_from_config()
    validate_settings(settings)
    overrides = settings.get("overrides", {}).get(language, {})
    pieces, position = [], 0
    for match in number_matches(text, settings):
        token = match.group("number")
        if token in overrides and overrides[token] is None:
            replacement = match.group()
        else:
            try:
                canonical = overrides[token] if token in overrides else parse_number(token, settings)[0]
            except ValueError:
                # Dates, versions and malformed groupings must not be guessed at.
                replacement = match.group()
            else:
                replacement = (render(canonical, bool(match.group("percent"))) if render else
                               format_number(canonical, language, settings) + (match.group("percent") or ""))
        pieces.extend((text[position:match.start()], replacement))
        position = match.end()
    return "".join(pieces) + text[position:]


def review_candidates(document, settings):
    """List all numeric spellings, marking those requiring a heuristic interpretation."""
    from .pronunciation import record_candidate_context, sentence_context
    found = {}
    for segment in document.get("segments", []):
        for match in number_matches(segment["text"], settings):
            token = match.group("number")
            try:
                canonical, ambiguous = parse_number(token, settings)
            except ValueError:
                canonical, ambiguous = None, True
            override = settings.get("overrides", {}).get(document["language"], {})
            if token in override and override[token] is not None:
                canonical = override[token]
            candidate = found.setdefault(token, {"word": token, "kind": "number", "first_start": segment["start"],
                                     "ambiguous": ambiguous,
                                     **sentence_context(document, segment),
                                     "latin_pronunciation": canonical, "pronunciation": format_number(canonical, document["language"], settings) if canonical else None,
                                     "transliteration_status": "pending", "ignored": token in override and override[token] is None})
            record_candidate_context(candidate, segment, sentence_context(document, segment),
                                     match.start("number"), match.end("number"))
    return list(found.values())
