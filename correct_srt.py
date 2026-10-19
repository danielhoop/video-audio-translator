"""Join split compounds and isolated single-word SRT cues, preserving the source.

Usage: python correct_srt.py --input "path/to/video.srt"
Requires only Python's standard library and this repository's source files.
SRT files have no speaker/language metadata, so those boundaries cannot be checked.
"""

import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from video_audio_translator.cli import boolean_argument
from video_audio_translator.output import OperationCancelled, confirm_overwrite, render_srt, subtitle_layout
from video_audio_translator.srt_sync import read_srt


def main() -> int:
    print(flush=True)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Existing UTF-8 SRT.")
    parser.add_argument("--output", type=Path, help="Default: <input-stem>.corrected.srt.")
    parser.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument)
    args = parser.parse_args()
    source = args.input.expanduser().resolve()
    output = (args.output or source.with_name(source.stem + ".corrected.srt")).expanduser().resolve()
    temporary = None
    try:
        if source == output:
            raise ValueError("Output must not replace the input SRT.")
        overwrite = confirm_overwrite((output,), args.overwrite)
        cues = read_srt(source)
        segments = [dict(id=f"cue-{index}", **cue) for index, cue in enumerate(cues, 1)]
        merged = subtitle_layout(segments)
        contents = render_srt(segments)
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=output.parent,
                                         prefix=f".{output.name}.", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(contents)
        if overwrite:
            os.replace(temporary, output)
        else:
            os.link(temporary, output)
        print(f"Applied subtitle cleanup; reduced cue count by {len(cues) - len(merged)}. "
              f"Subtitles: {len(cues)} -> {len(merged)}.\nWrote: {output}")
        return 0
    except (ValueError, OSError, OperationCancelled) as error:
        print(str(error), file=sys.stderr)
        return 1
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
