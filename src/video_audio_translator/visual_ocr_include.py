"""Reassess inclusion patterns without overriding explicit review decisions."""

import copy

from .visual_text import ocr_include_argument, ocr_include_pattern, text_character_count, DEFAULT_OCR_INCLUDE


def reassess_ocr_include(document, *, final_only=False):
    value = ocr_include_argument(document.get("processing", {}).get("ocr_include", DEFAULT_OCR_INCLUDE))
    pattern = ocr_include_pattern(value)
    tracks = []
    changed = False
    for before in document["tracks"]:
        discard = before.get("automatic_discard", {})
        automatic = discard.get("reason") == "ocr-include-no-match"
        explicit = any(record.get("action") in ("accepted", "rejected") for record in before.get("review_history", []))
        if ((final_only and (before.get("merge_hidden") or before.get("copy_backup")))
                or (before.get("manual_created") and not before["text"].strip())
                or explicit or before.get("_manual_ocr_request") or (before.get("reviewed") and not automatic)
                or (not before.get("enabled", True) and not automatic)
                or (discard and not automatic)):
            tracks.append(before)
            continue
        matches = pattern is None or pattern.search(before.get("raw_text") or before["text"]) is not None
        track = before
        if not matches:
            evidence = dict(reason="ocr-include-no-match", pattern=pattern.pattern,
                minimum_characters=document.get("processing", {}).get("ocr_min_length", 3),
                character_count=text_character_count(before["text"]),
                previous_review_reasons=discard.get("previous_review_reasons", before.get("review_reasons", [])))
            if not automatic or discard != evidence:
                track = copy.deepcopy(before)
                track.update(enabled=False, reviewed=True, review_status="rejected", review_reasons=[], automatic_discard=evidence)
        elif automatic:
            track = copy.deepcopy(before)
            track.update(enabled=True, reviewed=False, review_reasons=discard.get("previous_review_reasons", []))
            track.pop("review_status", None)
            track.pop("automatic_discard", None)
        changed |= track != before
        tracks.append(track)
    if not changed:
        return document
    from .visual_frame_text import update_frame_text_lengths
    working = dict(document, tracks=tracks)
    working.pop("frame_text_lengths", None)
    return update_frame_text_lengths(working)
