"""Prepare text for character-based Piper voices without losing spoken content."""

import re
import unicodedata
from decimal import Decimal, InvalidOperation


def validate_replacements(values: dict, label: str, *, allow_empty: bool = False) -> None:
    if (not isinstance(values, dict)
            or any(not isinstance(key, str) or not key.strip() or not isinstance(value, str)
                   or (not allow_empty and not value.strip()) for key, value in values.items())):
        raise ValueError(f"{label} must map nonempty strings to {'strings' if allow_empty else 'nonempty pronunciations'}.")
    if len({key.casefold() for key in values}) != len(values):
        raise ValueError(f"{label} contains duplicate names differing only in case.")


def validate_profile(profile: dict) -> None:
    if not isinstance(profile, dict) or profile.get("language") != "uk":
        raise ValueError("Piper text_normalization currently supports language 'uk'.")
    unknown = set(profile) - {"language", "character_replacements", "pronunciation_overrides", "latin_letter_names"}
    if unknown:
        raise ValueError(f"Unknown text_normalization setting(s): {', '.join(sorted(unknown))}.")
    validate_replacements(profile.get("character_replacements", {}), "character_replacements", allow_empty=True)
    if any(len(key) != 1 for key in profile.get("character_replacements", {})):
        raise ValueError("character_replacements keys must each contain one character.")
    validate_replacements(profile.get("pronunciation_overrides", {}), "pronunciation_overrides")
    letters = profile.get("latin_letter_names", {})
    validate_replacements(letters, "latin_letter_names")
    if set(letters) != set("abcdefghijklmnopqrstuvwxyz"):
        raise ValueError("latin_letter_names must declare all 26 lowercase Latin letters.")


def pronunciation_overrides(text: str, values: dict) -> str:
    validate_replacements(values, "pronunciation_overrides")
    if not values:
        return text
    lookup = {key.casefold(): value for key, value in values.items()}
    pattern = r"(?<!\w)(?:" + "|".join(re.escape(key) for key in sorted(values, key=len, reverse=True)) + r")(?!\w)"
    return re.sub(pattern, lambda match: lookup[match.group().casefold()], text, flags=re.IGNORECASE)


def number_words(token: str) -> str:
    from num2words import num2words

    canonical = token.replace(",", ".")
    try:
        # Leading zeros can be significant in identifiers; speak every digit.
        if len(canonical) > 1 and canonical.startswith("0") and "." not in canonical:
            return " ".join(num2words(int(digit), lang="uk") for digit in canonical)
        return num2words(Decimal(canonical), lang="uk")
    except (InvalidOperation, ValueError, OverflowError, NotImplementedError) as error:
        raise ValueError(f"Cannot verbalize number {token!r}; supply a pronunciation_overrides entry.") from error


def prepare_text(text: str, profile: dict | None, alphabet, overrides: dict | None = None,
                 *, pronunciations_applied: bool = False, number_settings=None) -> tuple[str, set[str]]:
    """Return synthesis-only text and Latin tokens that were spelled out."""
    base = profile.get("pronunciation_overrides", {}) if profile else {}
    validate_replacements(overrides or {}, "pronunciation_overrides")
    # Explicit options override model entries irrespective of spelling/case.
    merged = {key.casefold(): (key, value) for key, value in base.items()}
    merged.update({key.casefold(): (key, value) for key, value in (overrides or {}).items()})
    replacements = dict(merged.values())
    prepared = text
    if not pronunciations_applied:
        prepared = pronunciation_overrides(prepared, replacements)
    spelled = set()
    if profile:
        from .number_harmonization import harmonize_numbers

        def speak_number(canonical, is_percent):
            spoken = number_words(canonical)
            if not is_percent:
                return " " + spoken + " "
            value = abs(Decimal(canonical))
            if value != value.to_integral_value():
                suffix = "відсотка"
            else:
                last = int(value % 100)
                suffix = ("відсотків" if 11 <= last <= 14 else
                          "відсоток" if last % 10 == 1 else
                          "відсотки" if last % 10 in (2, 3, 4) else "відсотків")
            return spoken + " " + suffix

        prepared = re.sub(r"(?<=[0-9])[-–—](?=[0-9])", " — ", prepared)
        prepared = harmonize_numbers(prepared, "uk", number_settings, render=speak_number)
        prepared = unicodedata.normalize("NFKC", prepared)
        # The native text frontend only decomposes Unicode. This model's map
        # contains lowercase Ukrainian letters, punctuation and accent marks.
        prepared = prepared.lower()
        prepared = prepared.translate(str.maketrans(profile.get("character_replacements", {})))
        # Fold accented Latin letters before spelling them. Decomposing the
        # entire string here would also break Ukrainian letters such as ї/й.
        folded = []
        for char in prepared:
            if "LATIN" in unicodedata.name(char, ""):
                base = "".join(part for part in unicodedata.normalize("NFKD", char)
                               if not unicodedata.combining(part)).casefold()
                folded.append(base if base and all("a" <= part <= "z" for part in base) else char)
            else:
                folded.append(char)
        prepared = "".join(folded)

        def spell(match):
            token = match.group()
            spelled.add(token)
            return " " + " ".join(profile["latin_letter_names"][letter] for letter in token) + " "

        prepared = re.sub(r"[a-z]+", spell, prepared)
    prepared = unicodedata.normalize("NFD", unicodedata.normalize("NFKC", re.sub(r"\s+", " ", prepared).strip()))
    unknown = sorted(set(prepared) - set(alphabet))
    if unknown:
        details = ", ".join(f"{char!r} (U+{ord(char):04X})" for char in unknown)
        raise ValueError(f"Piper text contains unsupported characters after preparation: {details}. "
                         "Add pronunciation_overrides for foreign names or symbols; "
                         "characters will not be silently dropped.")
    if not any(char.isalpha() for char in prepared):
        raise ValueError("Piper text preparation produced no speakable letters.")
    return prepared, spelled
