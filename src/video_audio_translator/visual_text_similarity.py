"""Similarity between individual stored text tracks, independent of table filters."""

from .visual_transfer import combined_similar_frames, validate_similarity_settings


def accepted_track(track):
    return bool(track.get("enabled",True) and track.get("reviewed",False)
                and track.get("review_status","accepted") == "accepted")


def reference_action(track):
    return "rejected" if not track.get("enabled",True) or track.get("review_status") == "rejected" else "accepted"


def track_signature(track):
    return (track["text"],track.get("translated_text"),tuple(track["bbox"]),
            track.get("language"),track.get("enabled",True),track.get("reviewed",False),
            track.get("review_status"),track.get("translation_outdated",False))


def similar_text_tracks(source_id, tracks, image_size, settings, field="text", include_accepted=False):
    if field not in ("text","translated_text"):
        raise ValueError("Choose source text or translation for similarity.")
    settings = validate_similarity_settings(dict(settings,count_percent=0))
    frames = []
    for track in tracks:
        text = track.get(field,"")
        frames.append(dict(name=track["id"],timestamp=track["start"],track_ids=[track["id"]],
                           raw_text=text,raw_text_length=len(text),rectangles=[track["bbox"]],image_size=image_size))
    source = next(frame for frame in frames if frame["name"] == source_id)
    matches = combined_similar_frames(source,frames,settings)
    eligible = {track["id"] for track in tracks if include_accepted or not accepted_track(track)}
    matches = [match for match in matches if match["name"] in eligible]
    # Keep the reference itself available for acceptance, without self-comparison.
    if source_id in eligible:
        matches.insert(0,dict(source,rectangle_distance_percent=0 if settings["rectangles"] else None,
                             text_distance_percent=0 if settings["text"] else None,reference=True))
    return matches
