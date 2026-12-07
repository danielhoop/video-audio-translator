"""Reversible visual region merges, retaining every constituent in the JSON."""

import copy
from collections import defaultdict
from datetime import datetime, timezone

from .visual_timeline import display_spans, merge_spans, stored_spans


def joined_text(tracks, field):
    return " ".join(" ".join(track.get(field) or "" for track in tracks).split())


def enclosing_box(tracks):
    points = [point for track in tracks for point in track["polygon"]]
    return [min(p[0] for p in points), min(p[1] for p in points),
            max(p[0] for p in points), max(p[1] for p in points)]


def contains_box(outer, inner):
    return outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def contained_merge_candidates(document):
    """Include rejected inner regions when an included outer region overlaps in time."""
    tracks = [t for t in document['tracks'] if not t.get('merge_hidden') and not t.get('copy_backup')]
    events = sorted((time, kind, i) for i, t in enumerate(tracks) for a, b in display_spans(t)
                    for time, kind in ((a, 1), (b, 0)))
    active, candidates = set(), set()
    for _, kind, i in events:
        if not kind:
            active.discard(i)
            continue
        for j in active:
            for outer, inner in ((tracks[i], tracks[j]), (tracks[j], tracks[i])):
                if outer.get('enabled', True) and contains_box(outer['bbox'], inner['bbox']):
                    candidates.add(inner['id'])
        active.add(i)
    return candidates


def nonredundant_merge_tracks(tracks, field):
    """Do not repeat contained text already recognized by an enclosing region."""
    result = []
    for i, track in enumerate(tracks):
        text = ' '.join((track.get(field) or '').split()).casefold()
        duplicate = False
        for j, other in enumerate(tracks):
            if i == j or not contains_box(other['bbox'], track['bbox']):
                continue
            outer = ' '.join((other.get(field) or '').split()).casefold()
            if other['bbox'] == track['bbox'] and outer == text and j > i:
                continue
            if text and (' ' + text + ' ') in (' ' + outer + ' '):
                duplicate = True
                break
        if not duplicate:
            result.append(track)
    return result


def next_merge_id(tracks):
    from .visual_ids import next_numbered_id
    return next_numbered_id(tracks, "me")


def merge_reading_order(tracks):
    """Group nearby tops or 50% vertical overlaps, then read each row left to right."""
    remaining = sorted(tracks, key=lambda track: (track["bbox"][1], track["bbox"][0], track["id"]))
    ordered = []
    while remaining:
        top = remaining[0]["bbox"][1]
        limit = top + abs(top) * 0.05
        row = [remaining.pop(0)]
        pending = list(row)
        while pending:
            member = pending.pop()
            box = member['bbox']
            matched = []
            for candidate in remaining:
                other = candidate['bbox']
                overlap = min(box[3], other[3]) - max(box[1], other[1])
                height = min(box[3] - box[1], other[3] - other[1])
                if other[1] <= limit or (height > 0 and overlap >= height * .5):
                    matched.append(candidate)
            for candidate in matched:
                remaining.remove(candidate)
            row.extend(matched)
            pending.extend(matched)
        ordered.extend(sorted(row, key=lambda track: (track["bbox"][0], track["bbox"][1], track["id"])))
    return ordered


def merge_regions(document, identifiers, *, word_checker=None, reveal_span=None, finalize=True, flatten_existing=True):
    identifiers = list(dict.fromkeys(identifiers))
    if len(identifiers) < 2:
        raise ValueError("Select more than one element to merge.")
    tracks = {track["id"]: track for track in document["tracks"]}
    selected = [tracks[identifier] for identifier in identifiers]
    if any(track.get("merge_hidden") or track.get("copy_backup") for track in selected):
        raise ValueError("Only visible elements can be merged.")
    if flatten_existing and any(track.get("merged_from") for track in selected):
        # Restore constituents before preparing text, geometry and timing. Also
        # flatten older nested merges, keeping the whole action in one undo entry.
        working = document
        previous = {}

        def originals(identifier):
            nonlocal working
            track = next(track for track in working["tracks"] if track["id"] == identifier)
            if not track.get("merged_from"):
                return [identifier]
            working, before, children = split_region(working, identifier)
            for key, value in before.items():
                previous.setdefault(key, value)
            return [leaf for child in children for leaf in originals(child)]

        expanded = [leaf for identifier in identifiers for leaf in originals(identifier)]
        working, before, identifier = merge_regions(working, expanded, word_checker=word_checker,
                                                     reveal_span=reveal_span)
        for key, value in before.items():
            previous.setdefault(key, value)
        return working, previous, identifier
    previous = {track["id"]: copy.deepcopy(track) for track in selected}
    existing = next((track for track in document["tracks"]
                     if set(track.get("merged_from", [])) == set(identifiers)), None)
    if existing is not None:
        merged = copy.deepcopy(existing)
        if not merged.get("merge_hidden"):
            raise ValueError("These elements already have an active merged element.")
        previous[merged["id"]] = copy.deepcopy(existing)
    else:
        selected = merge_reading_order(selected)
        identifiers = [track["id"] for track in selected]
        from .visual_merge_text import join_blocks, LocalMergeDictionary, source_reading_rows, UNCERTAIN_READING_ORDER
        from .language_config import language_config_path
        from .visual_review_settings import merge_text_settings
        settings = merge_text_settings(document)
        if word_checker is None:
            word_checker = LocalMergeDictionary(language_config=language_config_path(document))
        prepared = {}
        boundaries = []
        source_rows, uncertain_order = source_reading_rows(selected, "text")
        raw_rows, _ = source_reading_rows(selected, "raw_text")
        blocks = {
            "text": [fragment for row in source_rows for fragment in nonredundant_merge_tracks(row, "text")],
            "translated_text": nonredundant_merge_tracks(selected, "translated_text"),
        }
        for field, ordered_blocks in blocks.items():
            prepared[field], evidence = join_blocks(ordered_blocks, field, source_language=document["source_language"],
                                                    target_language=document.get("target_language"),
                                                    settings=settings, word_checker=word_checker)
            boundaries.extend(evidence)
        identifier = next_merge_id(document["tracks"])
        merged = copy.deepcopy(selected[0])
        for key in ("review_crop", "dictionary_review", "translation_dictionary_review", "automatic_discard",
                    "_translation_request", "_manual_ocr_request", "last_manual_ocr_request", "manual_ocr_error",
                    "last_review_translation_request", "review_translation_error",
                    "pivot_source_missing", "merged_into", "copy_backup_state", "hidden_spans",
                    "harmonization", "harmonized_into", "merge_timing_partitions", "merge_ocr_candidate"):
            merged.pop(key, None)
        left, top, right, bottom = enclosing_box(selected)
        reasons = {reason for track in selected for reason in track["review_reasons"]}
        if uncertain_order:
            reasons.add(UNCERTAIN_READING_ORDER)
        merged.update(id=identifier, merged_from=identifiers, text=prepared["text"],
                      merge_text_preparation={"settings": settings, "boundaries": boundaries},
                      raw_text=joined_text([fragment for row in raw_rows for fragment in row], "raw_text"),
                      bbox=[left, top, right, bottom],
                      polygon=[[left, top], [right, top], [right, bottom], [left, bottom]],
                      start=min(track["start"] for track in selected), end=max(track["end"] for track in selected),
                      display_spans=stored_spans(merge_spans(span for track in selected for span in display_spans(track))),
                      confidence=min(track["confidence"] for track in selected), line_count=1, rotation=0,
                      enabled=any(track["enabled"] for track in selected),
                      reviewed=all(track["reviewed"] for track in selected),
                      done=all(track.get("done", False) for track in selected), sample_background=True,
                      review_reasons=sorted(reasons))
        # Pending review is represented by an absent status, as in OCR output.
        # Do not retain an accepted status copied from only the first element.
        merged.pop("review_status", None)
        if not merged["enabled"]:
            merged["review_status"] = "rejected"
        elif merged["reviewed"]:
            merged["review_status"] = "accepted"
        target = prepared["translated_text"]
        if target:
            merged["translated_text"] = target
            merged["translation_status"] = "merged"
            if any(not track.get("translated_text") or track.get("translation_outdated") or
                   track.get("_translation_request") for track in selected):
                merged["translation_outdated"] = True
        observations_by_time = defaultdict(list)
        for track in selected:
            for observation in track.get("observations", []):
                observations_by_time[observation["timestamp"]].append(observation)
        merged["observations"] = []
        for timestamp, observations in sorted(observations_by_time.items()):
            merged["observations"].append({"timestamp": timestamp, "sample_image": observations[0].get("sample_image"),
                                            "raw_text": joined_text(observations, "raw_text"),
                                            "bbox": merged["bbox"]})
        merged.pop("review_crop", None)
        # Undo hides the newly created merge instead of deleting its history.
        previous[identifier] = dict(copy.deepcopy(merged), merge_hidden=True)
    merged["merge_hidden"] = False
    if reveal_span is not None:
        from .visual_timeline import subtract_spans
        start, end = max(merged['start'], reveal_span[0]), min(merged['end'], reveal_span[1])
        if start < end:
            spans = merge_spans([*display_spans(merged), (start, end)])
            hidden = subtract_spans([(s['start'], s['end']) for s in merged.get('hidden_spans', [])],
                                    [(start, end)])
            merged['display_spans'] = stored_spans(spans)
            if hidden:
                merged['hidden_spans'] = stored_spans(hidden)
            else:
                merged.pop('hidden_spans', None)
    merged.setdefault("review_history", []).append({"action": "merge-elements", "source_ids": identifiers,
                                                    "time": datetime.now(timezone.utc).isoformat()})
    replacements = {identifier: dict(copy.deepcopy(tracks[identifier]), merge_hidden=True,
                                      merged_into=merged["id"]) for identifier in identifiers}
    replacements[merged["id"]] = merged
    working = dict(document, tracks=[replacements.get(track["id"], track) for track in document["tracks"]])
    if existing is None:
        working["tracks"].append(merged)
    return (finish(working) if finalize else working), previous, merged["id"]


def split_region(document, identifier):
    tracks = {track["id"]: track for track in document["tracks"]}
    merged = tracks[identifier]
    if not merged.get("merged_from") or merged.get("merge_hidden"):
        raise ValueError("Select an active merged element to split.")
    identifiers = merged["merged_from"]
    if any(source_id not in tracks or tracks[source_id].get("merged_into") != identifier for source_id in identifiers):
        raise ValueError("The merged element's original elements are no longer available for splitting.")
    previous = {source_id: copy.deepcopy(tracks[source_id]) for source_id in [identifier, *identifiers]}
    replacements = {identifier: dict(copy.deepcopy(merged), merge_hidden=True)}
    for source_id in identifiers:
        replacements[source_id] = dict(copy.deepcopy(tracks[source_id]), merge_hidden=False)
        replacements[source_id].pop("merged_into", None)
    replacements[identifier].setdefault("review_history", []).append({
        "action": "split-element", "source_ids": list(identifiers), "time": datetime.now(timezone.utc).isoformat()})
    working = dict(document, tracks=[replacements.get(track["id"], track) for track in document["tracks"]])
    return finish(working), previous, identifiers


def finish(document):
    from .video_translation import validate_visual
    from .visual_frame_text import update_frame_text_lengths
    from .visual_merge_timing import suppress_unsampled_fragments
    return update_frame_text_lengths(validate_visual(suppress_unsampled_fragments(document)))


def axis_overlap_matches(box, other_box, axis, setting):
    offset = 1 if axis == "vertical" else 0
    overlap = min(box[offset + 2], other_box[offset + 2]) - max(box[offset], other_box[offset])
    threshold = setting["value"]
    if setting["unit"] == "%":
        extent = min(box[offset + 2] - box[offset], other_box[offset + 2] - other_box[offset])
        threshold = extent * threshold / 100
    return overlap >= threshold and (overlap > 0 or setting["value"] < 0)


def rectangle_overlap_matches(box, other_box, settings):
    if contains_box(box, other_box) or contains_box(other_box, box):
        return True
    return all(axis_overlap_matches(box, other_box, axis, settings[axis])
               for axis in ("horizontal", "vertical"))


def merge_candidate_ids(document, axis):
    """Both candidate views require both configured axes and simultaneous display."""
    if axis not in ("vertical", "horizontal"):
        raise ValueError("Merge candidate axis must be vertical or horizontal.")
    from .visual_review_settings import merge_detection_overlap
    overlap_setting = merge_detection_overlap(document)
    tracks = document["tracks"]
    events = sorted((time, kind, index) for index, track in enumerate(tracks)
                    for start, end in display_spans(track)
                    for time, kind in ((start, 1), (end, 0)))
    active, candidates = set(), set()
    for _, kind, index in events:
        if not kind:
            active.discard(index)
            continue
        box = tracks[index]["bbox"]
        for other in active:
            other_box = tracks[other]["bbox"]
            if rectangle_overlap_matches(box, other_box, overlap_setting):
                candidates.update((tracks[index]["id"], tracks[other]["id"]))
        active.add(index)
    return candidates
