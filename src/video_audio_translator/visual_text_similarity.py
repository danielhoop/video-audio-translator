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
            track.get("review_status"),track.get("translation_outdated",False),track.get("raw_text"))


def comparison_text(track, field):
    if field == "raw_text":
        return track.get("raw_text", track.get("text", "")).strip()
    if field == "final_text":
        text = track.get("text")
        return text.strip() if isinstance(text, str) and text.strip() else track.get("raw_text", "").strip()
    return track.get(field, "").strip()


def similar_text_tracks(source_id, tracks, image_size, settings, field="raw_text", include_accepted=False):
    tracks = [track for track in tracks if not track.get("copy_backup", False) and not track.get("merge_hidden", False)]
    if field not in ("text","raw_text","translated_text","final_text"):
        raise ValueError("Choose source text, translation or final text for similarity.")
    # Individual text candidates are independent, not consecutive video frames.
    # A dynamic frame-family default must not stop at an unrelated text track.
    settings = validate_similarity_settings(dict(settings,count_percent=0, family_builder="static"))
    frames = []
    for track in tracks:
        text = comparison_text(track, field)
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
