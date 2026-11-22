"""Serialize the canonical transcript and VLC-compatible subtitles."""

from .interaction import read_input

import json
import copy
import math
import os
import re
import tempfile
import textwrap
import sys
from pathlib import Path

from .text_boundaries import compound_continuation


def json_safe(value):
    """Represent unavailable/unbounded numeric metadata with JSON null.

    Backend settings can legitimately contain infinity (for example VAD's
    unlimited maximum speech duration). Recognition metrics may also be nonfinite.
    Return a copy so the original inference result remains unchanged.
    """
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


_SECOND_FIELDS = {"start", "end", "timestamp", "duration", "time_origin", "source_start", "source_end",
                  "range_from", "range_to", "sequence_length", "scene_cuts", "timestamps"}
_CONFIGURATION_FIELDS = {"backend_configuration", "backend_options", "model_settings", "language_settings", "settings"}


def millisecond_timestamps(value, field=None):
    """Format artifact timeline seconds, preserving integers and non-time precision.

    Readers already accept integer seconds from older documents. Raw packet PTS,
    sample counts, probabilities, model options and recovery identities stay exact.
    """
    if isinstance(value, dict):
        return {key: (item if key in _CONFIGURATION_FIELDS else millisecond_timestamps(item, key))
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [millisecond_timestamps(item, field) for item in value]
    if (type(value) is float and math.isfinite(value) and isinstance(field, str)
            and (field in _SECOND_FIELDS or field.endswith("_seconds"))):
        return round(value, 3)
    return value


def default_transcription_output(input_path: Path, language: str, source=None) -> Path:
    from .artifact_naming import artifact_stem

    return input_path.parent / f"{input_path.stem}_generated" / f"{artifact_stem(input_path.stem, language, 'transcript', source)}.json"


def output_in_directory(output: Path | None, default: Path) -> Path:
    """Use the conventional filename when an existing directory is selected."""
    if output is None:
        return default
    output = output.expanduser().resolve()
    return output / default.name if output.is_dir() else output


def output_paths(output: Path) -> tuple[Path, Path]:
    base_name = re.sub(r"\.(json|srt)$", "", output.name, flags=re.IGNORECASE)
    return (
        output.with_name(base_name + ".json"),
        output.with_name(base_name + ".srt"),
    )


class OperationCancelled(Exception):
    """The user declined replacing an existing output."""


def confirm_overwrite(paths, overwrite: bool | None, *, allow_skip: bool = False) -> bool | None | str:
    existing = [path for path in paths if path.exists()]
    if any(not path.is_file() for path in existing):
        raise ValueError("Output path is not a regular file: " +
                         ", ".join(str(path) for path in existing if not path.is_file()))
    if not existing or overwrite is True:
        return overwrite
    listing = "\n".join(f"  {path}" for path in existing)
    if overwrite is False:
        raise ValueError(f"Output already exists (--overwrite false):\n{listing}")
    from .dependencies import interactive

    if not interactive():
        raise ValueError(f"Output already exists:\n{listing}\n"
                         "Use --overwrite true to replace existing files, or choose another output path.")
    print(f"\nThe following output files already exist:\n{listing}\n", file=sys.stderr, flush=True)
    print("Replace these files? [y,N,s=skip] " if allow_skip else "Replace these files? [y,N] ", end="", file=sys.stderr, flush=True)
    try:
        answer = read_input().strip().lower()
    except EOFError:
        answer = ""
    if allow_skip and answer in ("s", "skip"):
        if not all(path.is_file() for path in paths):
            raise ValueError("Cannot skip: the complete output set does not exist.")
        return "skip"
    if answer not in ("y", "yes"):
        raise OperationCancelled("Cancelled. Existing output files were kept.")
    return True


def check_outputs(paths: tuple[Path, ...], input_path: Path, model_path: Path | None,
                  overwrite: bool | None, *, allow_skip: bool = False) -> bool | None | str:
    for path in paths:
        if path == input_path or (model_path is not None and path.is_relative_to(model_path)):
            raise ValueError(f"Output must not replace the input or a model file: {path}")
        ancestor = path.parent
        while not ancestor.exists():
            ancestor = ancestor.parent
        if not ancestor.is_dir():
            raise ValueError(f"Output parent is not a directory: {ancestor}")
    return confirm_overwrite(paths, overwrite, allow_skip=allow_skip)


def timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3600000)
    minutes, remainder = divmod(remainder, 60000)
    seconds, milliseconds = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}"


def subtitle_cues(segments: list[dict]):
    for segment in segments:
        start, end = segment["start"], segment["end"]
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end < start:
            raise ValueError(f"Invalid segment timestamps: {segment['id']}")
        if "subtitle_cues" in segment:
            for cue in segment["subtitle_cues"]:
                if (not math.isfinite(cue["start"]) or not math.isfinite(cue["end"])
                        or cue["start"] < 0 or cue["end"] < cue["start"]):
                    raise ValueError(f"Invalid subtitle timestamps: {segment['id']}")
                yield cue["start"], cue["end"], cue["text"]
            continue
        words = segment.get("words", [])
        for word in words:
            if (not math.isfinite(word["start"]) or not math.isfinite(word["end"])
                    or word["start"] < 0 or word["end"] < word["start"]):
                raise ValueError(f"Invalid word timestamps: {segment['id']}")
        # Only split using word timings when the words reproduce the full transcript.
        # Otherwise preserve all text at the segment's original timestamps.
        if not words or "".join(w["text"] for w in words).split() != segment["text"].split():
            yield start, max(end, start + 0.001), segment["text"]
            continue
        group = []
        for word in words:
            candidate = "".join(w["text"] for w in group) + word["text"]
            if group and (len(candidate.strip()) > 84 or word["end"] - group[0]["start"] > 6):
                yield group[0]["start"], max(group[-1]["end"], group[0]["start"] + 0.001), "".join(w["text"] for w in group).strip()
                group = []
            group.append(word)
        if group:
            yield group[0]["start"], max(group[-1]["end"], group[0]["start"] + 0.001), "".join(w["text"] for w in group).strip()


def subtitle_layout(segments: list[dict], *, merge_single_words: bool = True,
                    merge_compounds: bool = True) -> list[dict]:
    """Track cue ownership so subtitle-only merges can be synchronized later."""
    cues = []
    for owner, segment in enumerate(segments):
        for start, end, text in subtitle_cues([segment]):
            cue = dict(start=start, end=end, text=text, owners=[owner])
            previous = cues[-1] if cues else None
            preceding = segments[previous["owners"][-1]] if previous else None
            if (merge_compounds and previous and compound_continuation(previous["text"], text)
                    and -0.05 <= start - previous["end"] <= 0.5
                    and segment.get("speaker_id", 0) == preceding.get("speaker_id", 0)
                    and segment.get("language") == preceding.get("language")):
                # Move the trailing fragment forward rather than combining two
                # potentially long cues. Keep the rest of their timing intact.
                parts = previous["text"].rstrip().rsplit(None, 1)
                cue["text"] = parts[-1] + text.lstrip()
                cue["owners"] = list(dict.fromkeys(previous["owners"] + [owner]))
                if len(parts) == 2:
                    previous["text"] = parts[0]
                else:
                    cue["start"] = previous["start"]
                    cues.pop()
            previous = cues[-1] if cues else None
            preceding = segments[previous["owners"][-1]] if previous else None
            start, end, text = cue["start"], cue["end"], cue["text"]
            if (merge_single_words and previous and len(text.split()) == 1
                    and -0.001 <= start - previous["end"] <= 0.2
                    and segment.get("speaker_id", 0) == preceding.get("speaker_id", 0)
                    and segment.get("language") == preceding.get("language")
                    and max(end, previous["end"]) - previous["start"] <= 8
                    and len(previous["text"]) + 1 + len(text.strip()) <= 126):
                previous["end"] = max(previous["end"], end)
                previous["text"] = previous["text"].rstrip() + " " + text.strip()
                previous["owners"] = list(dict.fromkeys(previous["owners"] + cue["owners"]))
            else:
                cues.append(cue)
    return cues


def render_srt(segments: list[dict]) -> str:
    blocks = []
    for index, cue in enumerate(subtitle_layout(segments), 1):
        start, end, text = cue["start"], cue["end"], cue["text"]
        # Recognition output is literal text, not SRT/HTML markup.
        text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        lines = textwrap.wrap(text, width=42, break_long_words=False, break_on_hyphens=False)
        blocks.append(f"{index}\n{timestamp(start)} --> {timestamp(end)}\n" + "\n".join(lines))
    return "\n\n".join(blocks) + ("\n\n" if blocks else "")


def without_transcription_details(document: dict) -> dict:
    result = copy.deepcopy(document)
    for segment in result["segments"]:
        cues = list(subtitle_cues([segment]))
        if len(cues) != 1 or cues[0] != (segment["start"], segment["end"], segment["text"]):
            segment["subtitle_cues"] = [dict(start=start, end=end, text=text) for start, end, text in cues]
        segment.pop("words", None)
        segment.pop("metrics", None)
    return result


def write_json_output(document: dict, path: Path, overwrite: bool) -> None:
    """Publish JSON atomically without touching its edited subtitle companion."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                                         prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(json_safe(millisecond_timestamps(document)), handle, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False)
            handle.write("\n")
        if overwrite:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_outputs(document: dict, paths: tuple[Path, Path], overwrite: bool,
                  transcription_details: bool = True) -> None:
    from .stage_warnings import attach_warnings
    document = attach_warnings(document)
    # Validate timing before replacing nonfinite metadata values with null.
    subtitles = render_srt(document["segments"])
    if not transcription_details:
        document = without_transcription_details(document)
    contents = (
        json.dumps(json_safe(millisecond_timestamps(document)), ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n",
        subtitles,
    )
    staged = []
    created = []
    try:
        for path, content in zip(paths, contents):
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                prefix=f".{path.name}.", suffix=".tmp", delete=False,
            ) as handle:
                staged.append(Path(handle.name))
                handle.write(content)
        if not overwrite:
            # Reserve both paths exclusively before publishing either file.
            for path in paths:
                with path.open("x", encoding="utf-8"):
                    created.append(path)
        for temporary, path in zip(staged, paths):
            os.replace(temporary, path)
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    finally:
        for temporary in staged:
            temporary.unlink(missing_ok=True)
