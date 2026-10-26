"""Shared context for completed adaptive translation retries."""


def set_translation_contexts(backend, contexts):
    setter = getattr(backend, "set_translation_contexts", None)
    if setter is not None:
        setter(contexts)


def report_translation_split(details):
    from .stage_warnings import warn
    preview = " ".join(details["source_text"].split())
    if len(preview) > 160:
        preview = preview[:157] + "..."
    warn("TRANSLATION_SPLIT_FOR_TOKEN_LIMIT",
         f"Output token limit required {details['chunk_count']} source chunks; "
         f"translation completed without truncation. Review block: {preview}",
         emit=False, **details)
