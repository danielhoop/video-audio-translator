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
    from .visual_review import frame_index
    tracks = {track["id"]: track for track in document["tracks"]}
    frames = {frame["name"]: current_frame_lengths((tracks[identifier] for identifier in frame["track_ids"]
                                                 if identifier in tracks), timestamp=frame["timestamp"])
              for frame in frame_index(document)}
    return dict(document, frame_text_lengths={"version": 1, "separator": "\n", "enabled_only": True,
                                             "exclude_outdated_translations": False, "frames": frames})


class FrameTextLengthCache:
    """Reuse frame membership when edits only change text or review decisions."""

    def __init__(self):
        self.document = None
        self.frames = None
        self.track_frames = None

    def update(self, document):
        from .visual_review import frame_index

        previous = self.document
        tracks = document["tracks"]
        old_tracks = previous["tracks"] if previous is not None else []
        membership_fields = ("id", "start", "end", "display_spans", "observations",
                             "inserted_observations", "review_frame", "review_image")
        changed = []
        reusable = (previous is not None and len(tracks) == len(old_tracks)
                    and previous.get("frame_ocr") is document.get("frame_ocr"))
        if reusable:
            for old, new in zip(old_tracks, tracks):
                if old is new:
                    continue
                if any(old.get(key) != new.get(key) for key in membership_fields):
                    reusable = False
                    break
                if old != new:
                    changed.append(new["id"])
        if not reusable:
            self.frames = frame_index(document)
            self.track_frames = {}
            for frame in self.frames:
                for identifier in frame["track_ids"]:
                    self.track_frames.setdefault(identifier, []).append(frame)
            affected = self.frames
            lengths = {}
        else:
            names = {frame["name"] for identifier in changed
                     for frame in self.track_frames.get(identifier, ())}
            affected = [frame for frame in self.frames if frame["name"] in names]
            lengths = dict(previous["frame_text_lengths"]["frames"])
        by_id = {track["id"]: track for track in tracks}
        for frame in affected:
            lengths[frame["name"]] = current_frame_lengths(
                (by_id[identifier] for identifier in frame["track_ids"] if identifier in by_id),
                timestamp=frame["timestamp"])
        result = dict(document, frame_text_lengths={"version": 1, "separator": "\n", "enabled_only": True,
                                                    "exclude_outdated_translations": False, "frames": lengths})
        self.document = result
        return result
