"""Import subtitle corrections using unchanged timed cues as alignment anchors."""

import copy
import html
import json
import re
import sys
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

from .output import confirm_overwrite, subtitle_layout, timestamp
from .translation import load_transcript


TIMING = re.compile(r"^(\d{2,}):([0-5]\d):([0-5]\d)[,.](\d{1,3})\s*-->\s*"
                    r"(\d{2,}):([0-5]\d):([0-5]\d)[,.](\d{1,3})$")


def plain_text(text: str) -> str:
    # Ignore SRT styling and layout when comparing with literal transcript text.
    text = re.sub(r"</?(?:b|i|u|font)(?:\s[^>]*)?>", "", text, flags=re.IGNORECASE)
    return " ".join(html.unescape(text).split())


def read_srt(path: Path, *, preserve_formatting: bool = False) -> list[dict]:
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    cues = []
    position = 0
    skipped = 0

    def fail(reason, first, last=None):
        if last is None:
            last = first + 1
            while last < len(lines) and lines[last].strip():
                last += 1
        block = "\n".join(lines[first:last])
        raise ValueError(f"{reason}\nFile: {path}\nLines {first + 1}-{last}:\n"
                         f"--- SRT block ---\n{block}\n--- end SRT block ---")

    while position < len(lines):
        if not lines[position].strip():
            position += 1
            continue
        first = position
        if lines[position].strip().isdigit():
            position += 1
            if position == len(lines) or not lines[position].strip() or lines[position].strip().isdigit():
                # An index left behind after deleting a whole cue.
                skipped += 1
                continue
        match = TIMING.fullmatch(lines[position].strip())
        if not match:
            fail("Invalid SRT block: expected a timing line, optionally preceded by an index.", first)
        position += 1
        text_start = position
        while position < len(lines) and lines[position].strip():
            if TIMING.fullmatch(lines[position].strip()):
                break  # Next cue without an index or blank separator.
            if (lines[position].strip().isdigit() and position + 1 < len(lines)
                    and TIMING.fullmatch(lines[position + 1].strip())):
                break  # Next indexed cue without a blank separator.
            if "-->" in lines[position]:
                fail("Invalid SRT timing line inside a subtitle block.", first)
            position += 1
        values = [int(value) for value in match.groups()]
        values[3] = int(match.group(4).ljust(3, "0"))
        values[7] = int(match.group(8).ljust(3, "0"))
        start = values[0] * 3600 + values[1] * 60 + values[2] + values[3] / 1000
        end = values[4] * 3600 + values[5] * 60 + values[6] + values[7] / 1000
        raw_text = "\n".join(lines[text_start:position])
        text = plain_text(raw_text)
        if not text:
            skipped += 1  # Empty cue after moving its text into another cue.
            continue
        if end < start or (cues and start < cues[-1]["start"]):
            fail("SRT cue must have valid chronological timing.", first, position)
        cues.append(dict(start=start, end=end, text=raw_text if preserve_formatting else text))
    if skipped:
        print(f"Skipped {skipped} empty cue(s) or leftover index line(s).", file=sys.stderr)
    return cues


def normalized_srt(cues: list[dict]) -> str:
    """Normalize structure without merging cues or changing subtitle markup."""
    blocks = [f"{index}\n{timestamp(cue['start'])} --> {timestamp(cue['end'])}\n{cue['text']}"
              for index, cue in enumerate(cues, 1)]
    return "\n\n".join(blocks) + ("\n\n" if blocks else "")


def cue_key(cue: dict, *, srt: bool = False) -> tuple:
    text = cue["text"] if srt else " ".join(cue["text"].split())
    return round(cue["start"] * 1000), round(cue["end"] * 1000), text


def synchronize(document: dict, edited: list[dict], source_map=None) -> tuple[dict, int]:
    original = document["segments"]
    edited_keys = [cue_key(cue, srt=True) for cue in edited]
    # Older SRTs predate single-word merges. Prefer whichever layout has more
    # exact anchors, so those files remain usable without regenerating subtitles.
    layouts = [subtitle_layout(original), subtitle_layout(original, merge_compounds=False),
               subtitle_layout(original, merge_single_words=False, merge_compounds=False)]
    matches = [SequenceMatcher(None, [cue_key(cue) for cue in layout], edited_keys, autojunk=False)
               for layout in layouts]
    choice = max(range(len(layouts)), key=lambda index: sum(block.size for block in matches[index].get_matching_blocks()))
    cues, matcher = layouts[choice], matches[choice]
    owners = [cue["owners"] for cue in cues]
    operations = matcher.get_opcodes()
    equal = {index for operation, first, last, _, _ in operations if operation == "equal"
             for index in range(first, last)}
    owned = {owner: set() for owner in range(len(original))}
    for index, group in enumerate(owners):
        for owner in group:
            owned[owner].add(index)
    preserve = {owner for owner, indices in owned.items() if indices and indices <= equal}
    # A merged cue may touch several original segments. Retain them together only
    # when every cue belonging to each of those segments is unchanged.
    while True:
        invalid = {owner for group in owners if not set(group) <= preserve for owner in group if owner in preserve}
        if not invalid:
            break
        preserve -= invalid
    emitted = set()
    result = []
    identifiers = {segment["id"] for segment in original}
    serial = 0
    changed = 0
    if source_map is None:
        source_map = {}
    source_map.update({segment['id']: [] for segment in original})

    def insert(cue, inherited, *, corrected, linked=()):
        nonlocal serial
        while True:
            serial += 1
            identifier = f"srt-{serial:06d}"
            if identifier not in identifiers:
                break
        identifiers.add(identifier)
        segment = dict(id=identifier, **cue)
        segment["speaker_id"] = inherited.get("speaker_id", 0)
        segment["language"] = inherited.get("language", document["language"])
        if corrected:
            segment["manually_corrected"] = True
        result.append(segment)
        for owner in linked:
            source_map[original[owner]['id']].append(identifier)

    for operation, first, last, new_first, new_last in operations:
        if operation == "equal":
            offset = first
            while offset < last:
                group = owners[offset]
                if set(group) <= preserve:
                    for owner in group:
                        if owner not in emitted:
                            result.append(copy.deepcopy(original[owner]))
                            source_map[original[owner]['id']].append(original[owner]['id'])
                            emitted.add(owner)
                else:
                    # Part of an original segment was edited. Retain its other
                    # cues with their own speaker/language, without stale words.
                    insert(edited[new_first + offset - first], original[group[0]], corrected=False, linked=group)
                offset += 1
        else:
            changed += max(last - first, new_last - new_first)
            fallback = original[owners[first][0]] if first < len(owners) else (original[-1] if original else {})
            inherited = result[-1] if result else fallback
            linked = sorted({owner for group in owners[first:last] for owner in group})
            if not linked and owners:
                linked = owners[min(first, len(owners) - 1)]
            for cue in edited[new_first:new_last]:
                insert(cue, inherited, corrected=True, linked=linked)
    if any(right["start"] < left["start"] for left, right in zip(result, result[1:])):
        raise ValueError("Edited cues conflict with retained segment timing; adjust the surrounding SRT timestamps.")
    updated = copy.deepcopy(document)
    updated["segments"] = result
    updated["text"] = " ".join(segment["text"] for segment in result)
    return updated, changed


def run_sync(args) -> int:
    srt = args.input.expanduser().resolve()
    transcript = (args.transcript or srt.with_suffix(".json")).expanduser().resolve()
    from .output import output_in_directory
    output = output_in_directory(args.output, transcript).expanduser().resolve()
    if output.suffix.lower() != ".json":
        output = output.with_name(output.name + ".json")
    if output == srt:
        raise ValueError("JSON output must not replace the edited SRT.")
    if transcript == srt:
        raise ValueError("Transcript JSON and input SRT must be different files.")
    # Importing edits authorizes updating the source transcript in place.
    # An explicit refusal still wins, and distinct destinations stay protected.
    overwrite = True if output == transcript and args.overwrite is None else args.overwrite
    args.overwrite = confirm_overwrite((output,), overwrite)
    document = load_transcript(transcript)
    formatted = read_srt(srt, preserve_formatting=True)
    edited = [dict(cue, text=plain_text(cue["text"])) for cue in formatted]
    source_map = {}
    updated, changed = synchronize(document, edited, source_map)
    updated.setdefault("processing", {}).setdefault("subtitle_corrections", []).append({
        "srt_path": str(srt), "transcript_path": str(transcript),
        "applied_at": datetime.now(timezone.utc).isoformat(), "changed_cues": changed,
    })
    # Validate and stage the normalized subtitles before publishing either file.
    # Replacing the input SRT is an intentional part of this command; overwrite
    # confirmation applies only to the JSON destination.
    from .sentence_edits import SentenceEditPlan
    from .srt_retranslate import plan_retranslations
    plan = SentenceEditPlan(srt.parent)
    plan.add(output, b'')
    plan.add(srt, b'')
    if getattr(args, 'translate', True):
        args.sync_output = output
        translated = plan_retranslations(args, transcript, document, updated, source_map)
        plan.files.update(translated.files)
    plan.files[output] = (plan.files[output][0], (json.dumps(updated, ensure_ascii=False, allow_nan=False) + '\n').encode('utf-8'))
    plan.files[srt] = (plan.files[srt][0], normalized_srt(formatted).encode('utf-8'))
    # Do not overwrite concurrent source edits, including with a separate output.
    if load_transcript(transcript) != document:
        raise ValueError(f'Transcript changed during synchronization: {transcript}. Reload and retry.')
    plan.publish()
    args.result_json = output
    print(f"Imported subtitle edits ({changed} changed/inserted/deleted cues).\nWrote: {output}\n"
          f"Normalized SRT timestamps and numbering: {srt}")
    return 0
