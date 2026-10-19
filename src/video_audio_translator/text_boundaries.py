"""Conservative detection of a hyphenated word spanning text boundaries."""

import re


def compound_continuation(left: str, right: str) -> bool:
    left, right = left.rstrip(), right.lstrip()
    first_word = re.match(r"[^\W\d_]+", right)
    # Suspended compounds such as "Ein- und Ausgang" retain their space.
    connectors = {"und", "oder", "sowie", "beziehungsweise", "bzw", "and", "or"}
    return bool(re.search(r"[^\W_][-\u2010\u2011]$", left) and first_word
                and first_word.group().lower() not in connectors)
