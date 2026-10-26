"""Numbered visual element IDs, preserving all existing identities."""

import re


def next_numbered_id(tracks, prefix):
    pattern = re.compile(re.escape(prefix) + r"-([0-9]+)")
    numbers = [int(match.group(1)) for track in tracks if (match := pattern.fullmatch(track["id"]))]
    return f"{prefix}-{max(numbers, default=0) + 1:05d}"
