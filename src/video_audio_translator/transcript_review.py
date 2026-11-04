"""Conservative recognition checks and a human-readable subtitle review report."""

import copy
import math
import os
import re
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone
from difflib import SequenceMatcher

from .backend_registry import read_config
from .output import confirm_overwrite, timestamp


DEFAULTS = {
    "lookback-seconds": 20.0,
    "minimum-matching-words": 8,
    "zero-duration-word-fraction": 0.5,
    "minimum-zero-duration-words": 3,
    "repetition-word-coverage": 0.6,
    "repetition-similarity": 0.85,
    "removal-zero-duration-word-fraction": 0.8,
    "low-word-probability": 0.2,
    "removal-low-probability-word-fraction": 0.5,
    "auto-remove-repetitions": True,
}


def valid_review_setting(key: str, value) -> bool:
    fallback = DEFAULTS[key]
    if type(fallback) is bool:
        return type(value) is bool
    if type(fallback) is int:
        return type(value) is int and value > 0
    return (type(value) in (int, float) and math.isfinite(value)
            and (0 < value <= 30 if key == "lookback-seconds" else 0 <= value <= 1))


def review_settings(config_path=None) -> dict:
    configured = read_config(config_path).get("transcript-review", {})
    settings = dict(DEFAULTS)
    if not isinstance(configured, dict):
        return settings
    for key in DEFAULTS:
        value = configured.get(key)
        if valid_review_setting(key, value):
            settings[key] = value
    return settings


def tokens(text: str) -> list[str]:
    return re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold())


def word_evidence(segment: dict):
    words = segment.get("words") or []
    owners, normalized = [], []
    for index, word in enumerate(words):
        if not isinstance(word, dict) or not isinstance(word.get("text"), str):
            return [], []
        start, end = word.get("start"), word.get("end")
        if (any(type(value) not in (int, float) or not math.isfinite(value) for value in (start, end))
                or start < 0 or end < start):
            return [], []
        parts = tokens(word.get("text", ""))
        normalized.extend(parts)
        owners.extend([index] * len(parts))
    # Never use stale word metadata after manual text changes.
    if normalized != tokens(segment["text"]):
        return [], []
    return words, owners


def zero_duration(word) -> bool:
    start, end = word.get("start"), word.get("end")
    return (type(start) in (int, float) and type(end) in (int, float)
            and math.isfinite(start) and math.isfinite(end) and end == start)


def low_probability(word, threshold) -> bool:
    value = word.get("probability")
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value < threshold


def analyze_transcript(document: dict, settings: dict, *, apply_removals: bool) -> dict:
    result = copy.deepcopy(document)
    previous_report = document.get("transcript_review") or {}
    removals = copy.deepcopy(previous_report.get("removed_passages", []))
    history, retained = [], []
    missing_details = 0
    for segment in result["segments"]:
        original_text = segment["text"]
        identifier = segment["id"]
        if segment["end"] == segment["start"]:
            removals.append({"segment_id": identifier, "start": segment["start"], "end": segment["end"],
                             "text": original_text, "reason": "Segment has zero duration.",
                             "action": "removed" if apply_removals else "suggested removal"})
            if not apply_removals:
                retained.append(segment)
            continue
        current_tokens = tokens(original_text)
        words, owners = word_evidence(segment)
        if not words:
            missing_details += 1
        history = [entry for entry in history
                   if segment["start"] - entry["end"] <= settings["lookback-seconds"]]
        candidates = [entry for entry in history if entry["end"] <= segment["start"] + 0.05
                      and entry["speaker_id"] == segment.get("speaker_id", 0)
                      and entry["language"] == segment.get("language", document["language"])]
        best = None
        matches = []
        for entry in candidates:
            matcher = SequenceMatcher(None, entry["tokens"], current_tokens, autojunk=False)
            blocks = matcher.get_matching_blocks()
            longest = max((block.size for block in blocks), default=0)
            coverage = longest / len(current_tokens) if current_tokens else 0
            similarity = matcher.ratio()
            if min(len(entry["tokens"]), len(current_tokens)) >= settings["minimum-matching-words"] and (
                    (longest >= settings["minimum-matching-words"] and coverage >= settings["repetition-word-coverage"])
                    or similarity >= settings["repetition-similarity"]):
                evidence = {"reference_segment_id": entry["id"], "matching_words": longest,
                            "word_coverage": coverage, "similarity": similarity}
                if best is None or longest > best["matching_words"]:
                    best = evidence
            if words and settings["auto-remove-repetitions"]:
                for block in blocks:
                    if block.size >= settings["minimum-matching-words"]:
                        matches.append((block, entry))
                        # A long exact match can start with legitimate words and
                        # end in a zero-timed hallucination. Assess its zero-time
                        # runs separately so the valid prefix need not be removed.
                        run_start = None
                        for offset in range(block.size + 1):
                            is_zero = offset < block.size and zero_duration(words[owners[block.b + offset]])
                            if is_zero and run_start is None:
                                run_start = offset
                            elif not is_zero and run_start is not None:
                                length = offset - run_start
                                if length >= settings["minimum-matching-words"]:
                                    matches.append((block._replace(a=block.a + run_start, b=block.b + run_start,
                                                                   size=length), entry))
                                run_start = None
        removed_words = set()
        for block, reference in sorted(matches, key=lambda item: item[0].size, reverse=True):
            first, last = owners[block.b], owners[block.b + block.size - 1]
            # A normalized word can contain several tokens. Remove only whole
            # original words, never a partial match within a hyphenated token.
            if ((block.b and owners[block.b - 1] == first)
                    or (block.b + block.size < len(owners) and owners[block.b + block.size] == last)):
                continue
            indices = set(range(first, last + 1))
            if indices & removed_words:
                continue
            passage = words[first:last + 1]
            matching_words = sum(bool(tokens(word["text"])) for word in passage)
            if matching_words < settings["minimum-matching-words"]:
                continue
            if any(type(word.get("probability")) not in (int, float)
                   or not math.isfinite(word["probability"]) or not 0 <= word["probability"] <= 1
                   for word in passage):
                continue  # Missing confidence evidence never authorizes deletion.
            zero_fraction = sum(zero_duration(word) for word in passage) / len(passage)
            low_fraction = sum(low_probability(word, settings["low-word-probability"])
                               for word in passage) / len(passage)
            if (zero_fraction < settings["removal-zero-duration-word-fraction"]
                    or low_fraction < settings["removal-low-probability-word-fraction"]):
                continue
            removed_words.update(indices)
            removals.append({"segment_id": identifier, "start": passage[0]["start"], "end": passage[-1]["end"],
                             "text": "".join(word["text"] for word in passage).strip(),
                             "reason": "Repeated passage with mostly zero-duration, low-probability words.",
                             "action": "removed" if apply_removals else "suggested removal",
                             "reference_segment_id": reference["id"], "matching_words": matching_words,
                             "zero_duration_word_fraction": zero_fraction, "low_probability_word_fraction": low_fraction})
        if removed_words and apply_removals:
            remaining = [word for index, word in enumerate(words) if index not in removed_words]
            if not remaining:
                continue
            segment["words"] = remaining
            segment["text"] = "".join(word["text"] for word in remaining).strip()
            segment["start"] = min(word["start"] for word in remaining)
            segment["end"] = max(word["end"] for word in remaining)
            segment.pop("metrics", None)
            segment.pop("subtitle_cues", None)
            if segment["end"] == segment["start"]:
                removals.append({"segment_id": identifier, "start": segment["start"], "end": segment["end"],
                                 "text": segment["text"], "reason": "Remaining segment has zero duration.",
                                 "action": "removed"})
                continue
            words = remaining
            # Partial cleanup still deserves human review; retain the original
            # repetition evidence rather than claiming the whole segment is bad.
            best = dict(best or {}, partially_removed=True)
        reasons = []
        zero_count = sum(zero_duration(word) for word in words)
        fraction = zero_count / len(words) if words else 0
        if (zero_count >= settings["minimum-zero-duration-words"]
                and fraction >= settings["zero-duration-word-fraction"]):
            reasons.append(f"{fraction:.0%} of words have zero duration ({zero_count}/{len(words)}).")
        if best:
            reasons.append("Part of a suspected repetition was removed; review the remaining text."
                           if best.get("partially_removed") else
                           f"Possible repetition of {best['reference_segment_id']} "
                           f"({best['matching_words']} consecutive matching words).")
        existing = segment.get("review") or {}
        if not words:
            fraction = existing.get("zero_duration_word_fraction", fraction)
        reasons = list(dict.fromkeys([*existing.get("reasons", []), *reasons]))
        if reasons:
            segment["review"] = {"reasons": reasons, "zero_duration_word_fraction": fraction,
                                 "repetition": best or existing.get("repetition")}
        retained.append(segment)
        history.append({"id": identifier, "start": segment["start"], "end": segment["end"],
                        "tokens": tokens(segment["text"]), "speaker_id": segment.get("speaker_id", 0),
                        "language": segment.get("language", document["language"])})
    result["segments"] = retained
    result["text"] = " ".join(segment["text"] for segment in retained)
    result["transcript_review"] = {"analyzed_at": datetime.now(timezone.utc).isoformat(), "settings": settings,
                                   "flagged_segments": sum(bool(segment.get("review")) for segment in retained),
                                   "removed_passages": removals, "segments_without_word_details": missing_details}
    return result


def render_review(document: dict) -> str:
    records = []
    for segment in document["segments"]:
        review = segment.get("review") or {}
        if review.get("reasons"):
            records.append((segment["start"], segment["end"], segment["text"],
                            f"REVIEW {segment['id']}: " + " ".join(review["reasons"])))
    for entry in document["transcript_review"]["removed_passages"]:
        reason = entry["reason"]
        if entry.get("reference_segment_id"):
            reason += (f" Matches {entry['reference_segment_id']}: {entry['matching_words']} words; "
                       f"{entry['zero_duration_word_fraction']:.0%} zero-duration, "
                       f"{entry['low_probability_word_fraction']:.0%} low-probability.")
        records.append((entry["start"], entry["end"], entry["text"],
                        f"{entry['action'].upper()} {entry['segment_id']}: {reason}"))
    blocks = []
    for index, (start, end, text, reason) in enumerate(sorted(records, key=lambda item: item[0]), 1):
        literal = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        blocks.append(f"{index}\n{timestamp(start)} --> {timestamp(max(end, start + 0.001))}\n"
                      f"[{reason}]\n{literal}")
    return "\n\n".join(blocks) + ("\n\n" if blocks else "")


def run_review(args) -> int:
    from .translation import load_transcript

    source = args.input.expanduser().resolve()
    from .output import output_in_directory
    output = output_in_directory(args.output, source.with_name(source.stem + ".review.srt")) if args.output is not None else None
    if output == source:
        raise ValueError("Review output must not replace the input JSON.")
    overwrite = confirm_overwrite((output,), args.overwrite) if output else False
    original = load_transcript(source)
    document = analyze_transcript(original, review_settings(args.config_path), apply_removals=False)
    report = render_review(document)
    if document["transcript_review"]["segments_without_word_details"] and not original.get("transcript_review"):
        print("Some segments lack usable word timings/probabilities. Repetition can still be flagged, "
              "but word-based removal cannot be assessed for those segments.", file=sys.stderr)
    if output is None:
        print(report, end="")
        if not report:
            print("No flagged segments or removal candidates found.", file=sys.stderr)
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=output.parent,
                                             prefix=f".{output.name}.", suffix=".tmp", delete=False) as handle:
                temporary = handle.name
                handle.write(report)
            if overwrite:
                os.replace(temporary, output)
            else:
                os.link(temporary, output)
        finally:
            if temporary is not None:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        print(f"Wrote review report: {output}", file=sys.stderr)
    return 0
