"""Serialize the canonical transcript and VLC-compatible subtitles."""

import json
import math
import os
import re
import tempfile
import textwrap
from pathlib import Path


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


def output_paths(output: Path) -> tuple[Path, Path]:
    base_name = re.sub(r"\.(json|srt)$", "", output.name, flags=re.IGNORECASE)
    return (
        output.with_name(base_name + ".json"),
        output.with_name(base_name + ".srt"),
    )


def check_outputs(paths: tuple[Path, Path], input_path: Path, model_path: Path,
                  overwrite: bool) -> None:
    for path in paths:
        if path == input_path or path.is_relative_to(model_path):
            raise ValueError(f"Output must not replace the input or a model file: {path}")
        if path.exists() and (not overwrite or not path.is_file()):
            raise ValueError(f"Output already exists: {path}. Use --overwrite to replace files.")
        ancestor = path.parent
        while not ancestor.exists():
            ancestor = ancestor.parent
        if not ancestor.is_dir():
            raise ValueError(f"Output parent is not a directory: {ancestor}")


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
        words = segment["words"]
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


def render_srt(segments: list[dict]) -> str:
    blocks = []
    for index, (start, end, text) in enumerate(subtitle_cues(segments), 1):
        # Recognition output is literal text, not SRT/HTML markup.
        text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        lines = textwrap.wrap(text, width=42, break_long_words=False, break_on_hyphens=False)
        blocks.append(f"{index}\n{timestamp(start)} --> {timestamp(end)}\n" + "\n".join(lines))
    return "\n\n".join(blocks) + ("\n\n" if blocks else "")


def write_outputs(document: dict, paths: tuple[Path, Path], overwrite: bool) -> None:
    # Validate timing before replacing nonfinite metadata values with null.
    subtitles = render_srt(document["segments"])
    contents = (
        json.dumps(json_safe(document), ensure_ascii=False, indent=2, allow_nan=False) + "\n",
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
