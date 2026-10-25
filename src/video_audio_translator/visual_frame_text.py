"""Stable raw OCR summaries for subsequent frame-similarity review."""


def summarize_frame_text(texts):
    """Retain duplicate detections and exact spelling/spacing before corrections."""
    ordered = sorted(texts, key=lambda text: (text.casefold(), text))
    combined = "\n".join(ordered)
    return {"raw_texts": ordered, "raw_text": combined, "raw_text_length": len(combined)}


def current_frame_lengths(tracks, *, timestamp=None):
    """Length of newline-joined enabled source/current target regions, with duplicates."""
    from .visual_timeline import active_at
    enabled = [track for track in tracks if track.get("enabled", True) and not track.get("merge_hidden")
               and (timestamp is None or active_at(track, timestamp))]
    source = [track["text"] for track in enabled if track.get("text")]
    target = [track["translated_text"] for track in enabled
              if track.get("translated_text") and not track.get("_translation_request")]
    length = lambda texts: sum(map(len, texts)) + max(0, len(texts) - 1)
    return {"source_text_length": length(source), "translation_text_length": length(target)}


def frame_text_signature(document):
    """Only editable fields that affect current summaries; raw OCR remains independent."""
    from .visual_timeline import display_spans
    return tuple((track["id"], tuple(display_spans(track)), track["text"], track.get("translated_text"), track.get("enabled", True),
                  bool(track.get("translation_outdated")), track.get("_translation_request"), bool(track.get("merge_hidden")))
                 for track in document["tracks"])


def update_frame_text_lengths(document):
    from .visual_transfer import frames_for_transfer
    tracks = {track["id"]: track for track in document["tracks"]}
    frames = {frame["name"]: current_frame_lengths((tracks[identifier] for identifier in frame["track_ids"]
                                                 if identifier in tracks), timestamp=frame["timestamp"])
              for frame in frames_for_transfer(document)}
    return dict(document, frame_text_lengths={"version": 1, "separator": "\n", "enabled_only": True,
                                             "exclude_outdated_translations": False, "frames": frames})
