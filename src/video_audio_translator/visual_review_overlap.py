"""Find review samples with intersecting visible element rectangles."""


def overlapping_frames(document, frames, *, max_position_percent=None):
    """Inspect geometry before automatic layout; touching edges do not overlap."""
    from .visual_motion import TextMotion
    from .visual_timeline import timeline_membership

    motion = TextMotion(document, max_position_percent=max_position_percent)
    tracks = [motion.timeline(track) for track in document["tracks"]
              if track.get("enabled", True) and not track.get("copy_backup") and not track.get("merge_hidden")]
    by_id = {track["id"]: track for track in tracks}
    samples = [dict(frame) for frame in frames]
    timeline_membership(samples, tracks)
    names, identifiers = set(), set()
    originals = {frame["name"]: frame for frame in frames}
    for frame in samples:
        boxes = sorted((motion.move(by_id[identifier], frame["timestamp"])["bbox"]
                        for identifier in frame["track_ids"]), key=lambda box: box[0])
        overlapping = False
        for index, left in enumerate(boxes):
            for right in boxes[index + 1:]:
                if right[0] >= left[2]:
                    break
                if min(left[3], right[3]) > max(left[1], right[1]):
                    overlapping = True
                    break
            if overlapping:
                break
        if overlapping:
            names.add(frame["name"])
            identifiers.update(originals[frame["name"]]["track_ids"])
            identifiers.update(frame["track_ids"])
    return names, identifiers
