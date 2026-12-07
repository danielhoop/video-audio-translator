"""Reuse timestamp formatting across immutable, ordered review snapshots."""

from .output import millisecond_timestamps


def normalize_track(track):
    formatted = millisecond_timestamps(track)
    intervals = [(track, formatted)] if "start" in track and "end" in track else []
    for key in ("display_spans", "hidden_spans"):
        intervals.extend(zip(track.get(key, ()), formatted.get(key, ())))
    if any(old["end"] > old["start"] and new["end"] <= new["start"] for old, new in intervals):
        return track  # Preserve a valid interval that is shorter than the storage precision.
    return formatted


class ReviewTimestampCache:
    """Keep only the preceding snapshot's sections and individual tracks.

    Review edits replace touched tracks/metadata rather than mutate queued
    snapshots. Retaining the original object also prevents recycled object IDs
    from being mistaken for a cache hit. Never use this for mutable documents.
    """

    def __init__(self):
        self.sections = {}
        self.tracks = {}

    def seed(self, document):
        """Remember a document whose timestamps already follow export precision."""
        self.sections = {key: (value, value) for key, value in document.items() if key != "tracks"}
        self.tracks = {track["id"]: (track, track) for track in document["tracks"]}

    def normalize(self, document):
        sections, tracks, result = {}, {}, {}
        for key, value in document.items():
            if key == "tracks":
                normalized = []
                for track in value:
                    cached = self.tracks.get(track["id"])
                    formatted = (cached[1] if cached is not None and cached[0] is track
                                 else normalize_track(track))
                    tracks[track["id"]] = (track, formatted)
                    normalized.append(formatted)
                result[key] = normalized
            else:
                cached = self.sections.get(key)
                formatted = (cached[1] if cached is not None and cached[0] is value
                             else millisecond_timestamps({key: value})[key])
                sections[key] = (value, formatted)
                result[key] = formatted
        self.sections, self.tracks = sections, tracks
        return result
