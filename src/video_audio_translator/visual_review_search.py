"""Compile one matcher per track-table search, without optional dependencies."""

import re


def track_search(query, *, match_case=False, whole_word=False, regex=False):
    if regex and whole_word:
        raise ValueError("Choose either Whole word or Regex.")
    if not query:
        return lambda value: True
    if regex or whole_word:
        pattern = query if regex else r"(?<!\w)" + re.escape(query) + r"(?!\w)"
        try:
            compiled = re.compile(pattern, 0 if match_case else re.IGNORECASE)
        except re.error as error:
            raise ValueError(f"Invalid regular expression: {error}") from error
        return lambda value: compiled.search(value) is not None
    if match_case:
        return lambda value: query in value
    folded = query.casefold()
    return lambda value: folded in value.casefold()
