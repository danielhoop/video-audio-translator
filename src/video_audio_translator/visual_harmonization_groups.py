"""Reviewable temporal groups and reversible master/subordinate relationships."""

import copy
import re
from datetime import datetime, timezone

STATE_FIELDS = ("enabled", "start", "end", "bbox", "polygon", "display_spans", "sample_background", "inserted_observations",
                "reviewed", "review_status", "done")
FILTERS = ("Harmonization candidates", "Harmonization masters", "Harmonization subordinates")


def state(track):
    return {key: copy.deepcopy(track[key]) for key in STATE_FIELDS if key in track}


def groups(document):
    return document.get("processing", {}).get("visual_review", {}).get("text_harmonization", {}).get("groups", [])


def members(group):
    return list(dict.fromkeys([group["root_id"], *group.get("member_ids", []), *group.get("disabled_element_ids", [])]))


def roles(document, candidates=(), excluded_roots=()):
    """Stable group IDs, with unapplied candidates distinguishable from active roles."""
    result = {}
    combined = [(group, False) for group in groups(document)
                if group["root_id"] not in excluded_roots and len(members(group)) >= 2]
    active_roots = {group["root_id"] for group, _ in combined}
    combined.extend((group, True) for group in candidates
                    if group["root_id"] not in active_roots and len(members(group)) >= 2)
    for index, (group, candidate) in enumerate(combined, 1):
        name = group.get("group_id", f"H{index}")
        for identifier in members(group):
            result[identifier] = {"group": group, "group_id": name,
                                  "role": "Candidate" if candidate else "Master" if identifier == group["root_id"] else "Subordinate"}
    return result


def restore_group(document, group):
    tracks = {track["id"]: track for track in document["tracks"]}
    for identifier in members(group):
        track = tracks.get(identifier)
        if track is None:
            continue
        original = group.get("original_states", {}).get(identifier)
        applied = group.get("applied_states", {}).get(identifier)
        if original is None:
            # Older harmonized files contain raw observations but no saved state.
            original = state(track)
            original["enabled"] = True
            if identifier == group["root_id"]:
                observations = track.get("observations", [])
                if observations:
                    interval = document.get("processing", {}).get("interval", 1)
                    original["end"] = min(track["end"], max(o["timestamp"] for o in observations) + interval)
                    box = observations[0].get("bbox", track["bbox"])
                    original["bbox"] = box
                    original["polygon"] = [[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]]
            original.pop("display_spans", None)
        for key in STATE_FIELDS:
            # Retain edits made since applying the group, including moved boxes.
            if applied is not None and (key in track) != (key in applied):
                continue
            if applied is not None and track.get(key) != applied.get(key):
                continue
            if key in original:
                track[key] = copy.deepcopy(original[key])
            else:
                track.pop(key, None)
        if track.get("review_status") == "rejected":
            track["enabled"] = False
        track.pop("harmonization", None)
        track.pop("harmonized_into", None)
        track.pop("geometry_stabilization", None)


def create_group(document, master_id, identifiers, group_id, *, geometry=None):
    tracks = {track["id"]: track for track in document["tracks"]}
    selected = [tracks[identifier] for identifier in identifiers]
    master = tracks[master_id]
    originals = {track["id"]: state(track) for track in selected}
    start, end = min(t["start"] for t in selected), max(t["end"] for t in selected)
    box, polygon = geometry or (master["bbox"], master["polygon"])
    master.update(start=start, end=end, bbox=copy.deepcopy(box), polygon=copy.deepcopy(polygon),
                  enabled=True, sample_background=True)
    if master.get("review_status") == "rejected":
        master.pop("review_status")
        master.update(reviewed=False, done=False)
    if "display_spans" in master:
        master["display_spans"] = [{"start": start, "end": end}]
    for track in selected:
        if track is not master:
            track.update(enabled=False, harmonized_into=master_id)
    group = {"group_id": group_id, "root_id": master_id, "text": master["text"], "manual": True,
             "start": start, "end": end, "bbox": copy.deepcopy(box), "member_ids": list(identifiers),
             "disabled_element_ids": [identifier for identifier in identifiers if identifier != master_id],
             "original_states": originals, "applied_states": {t["id"]: state(t) for t in selected}}
    master["harmonization"] = copy.deepcopy({key: value for key, value in group.items()
                                             if key not in ("original_states", "applied_states")})
    return group


def change_groups(document, action, identifier, selected=(), candidates=(), recalculated_roots=()):
    """Return a copy for one explicit manual operation; preserve unrelated groups."""
    working = copy.deepcopy(document)
    tracks = {track["id"]: track for track in working["tracks"]}
    if identifier not in tracks:
        raise ValueError("The selected element no longer exists.")
    mapping = roles(document, candidates, recalculated_roots)
    role = mapping.get(identifier)
    chosen = list(dict.fromkeys(selected))
    if action == "define":
        chosen = list(dict.fromkeys([identifier, *chosen])) if len(chosen) > 1 else members(role["group"]) if role else [identifier]
        if len(chosen) < 2:
            raise ValueError("Select another element or analyze harmonization candidates first.")
    elif action == "dissolve":
        if not role or role["role"] == "Candidate":
            raise ValueError("This element has no applied harmonization group.")
        chosen = members(role["group"])
    elif action == "remove":
        chosen = chosen or [identifier]
        if any(mapping.get(item, {}).get("role") != "Subordinate" for item in chosen):
            raise ValueError("Select subordinate elements to remove; dissolve the group to release its master.")
    else:
        raise ValueError("Unknown harmonization action.")
    if any(item not in tracks for item in chosen):
        raise ValueError("A candidate element no longer exists. Analyze again.")
    old_groups = groups(working)
    existing_ids = {entry["group_id"] for entry in mapping.values()}
    next_id = max([int(name[1:]) for name in existing_ids if re.fullmatch(r"H\d+", name)] or [0]) + 1
    retained = []
    geometry = copy.deepcopy((tracks[identifier]["bbox"], tracks[identifier]["polygon"]))
    old_stabilizations = working.get("processing", {}).get("visual_review", {}).get("text_harmonization", {}).get("stabilizations", [])
    retained_stabilizations = []
    for stabilization in old_stabilizations:
        if set(members(stabilization)) & set(chosen):
            restore_group(working, stabilization)
        else:
            retained_stabilizations.append(stabilization)
    for index, group in enumerate(old_groups, 1):
        affected = set(members(group)) & set(chosen)
        if not affected:
            retained.append(group)
            continue
        old_master = tracks[group["root_id"]]
        old_geometry = copy.deepcopy((old_master["bbox"], old_master["polygon"]))
        restore_group(working, group)
        remaining = [item for item in members(group) if item not in chosen]
        if len(remaining) > 1:
            master = group["root_id"] if group["root_id"] in remaining else remaining[0]
            retained.append(create_group(working, master, remaining, group.get("group_id", f"H{index}"),
                                         geometry=old_geometry if master == group["root_id"] else None))
    if action == "define":
        master = tracks[identifier]
        for item in chosen:
            other = tracks[item]
            if other.get("merge_hidden") or other.get("copy_backup"):
                raise ValueError("Hidden merge/transfer backups cannot become harmonization members.")
            if (other.get("language", working["source_language"]) != master.get("language", working["source_language"])
                    or other.get("rotation", 0) != master.get("rotation", 0)
                    or re.findall(r"\d+", other["text"]) != re.findall(r"\d+", master["text"])):
                raise ValueError("Harmonization members must have matching digits, language and rotation.")
        name = role["group_id"] if role and set(chosen) == set(members(role["group"])) else f"H{next_id}"
        taken = {group.get("group_id", f"H{index}") for index, group in enumerate(retained, 1)}
        while name in taken:
            name = f"H{next_id}"
            next_id += 1
        retained.append(create_group(working, identifier, chosen, name, geometry=geometry))
    review = working.setdefault("processing", {}).setdefault("visual_review", {})
    report = review.setdefault("text_harmonization", {"version": 1})
    report["groups"] = retained
    report["stabilizations"] = retained_stabilizations
    originals = {track["id"]: track for track in document["tracks"]}
    for track in working["tracks"]:
        if track != originals[track["id"]]:
            track.setdefault("review_history", []).append({"action": f"harmonization-{action}",
                "master_id": identifier, "time": datetime.now(timezone.utc).isoformat()})
    working.pop("frame_text_lengths", None)
    return working
