"""Command-line entry point; heavy dependencies load only when needed."""

import argparse
import logging
import math
import re
import sys
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from . import __version__
from .stage_warnings import warning_stage, warn
from .options import describe_type, parse_options
from .output import OperationCancelled, check_outputs, default_transcription_output, output_paths, write_outputs
from .gpu_errors import failure_message, gpu_call, print_cpu_fallback
from .progress import format_progress
from .visual_orientation import rotation_argument
from .visual_text import ocr_include_argument, DEFAULT_OCR_INCLUDE
from .visual_review_settings import overlap_argument
from .render_threads import default_render_threads
from .thread_settings import thread_setting
from .time_range import add_range_arguments, requested_range, selected_range, has_range, range_metadata, time_argument


def boolean_argument(value: str) -> bool:
    if value.lower() not in ("true", "false"):
        raise argparse.ArgumentTypeError("Use true or false.")
    return value.lower() == "true"


def enabled_unless_false(value: str) -> bool:
    return True if not value.strip() else boolean_argument(value)


def assessment_context_argument(value: str) -> str:
    from .translation_assessment import parse_context
    try:
        parse_context(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    return value


class OCRThreadsAction(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        namespace.ocr_threads_explicit = True


def thread_argument(value):
    try:
        return thread_setting(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def audio_bitrate_argument(value: str) -> int:
    match = re.fullmatch(r"([0-9]+)([kK]?)", value.strip())
    if not match:
        raise argparse.ArgumentTypeError("Use a positive whole number, optionally followed by k or K (e.g. 125k).")
    number = int(match.group(1))
    if number <= 0:
        raise argparse.ArgumentTypeError("Audio bitrate must be greater than zero.")
    return number * 1000 if match.group(2) or number <= 1000 else number


def add_audio_bitrate_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--audio-bitrate", type=audio_bitrate_argument, metavar="RATE",
                        help="AAC target bitrate: 125, 125k or 125000. Bare values <=1000 mean kb/s; "
                             "larger values mean bits/s; k/K always means kb/s. "
                             "Default: source JSON bitrate, otherwise 125 kb/s.")


def add_dependency_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--auto-install", nargs="?", const=True, default=None,
                        type=boolean_argument, metavar="true|false",
                        help="Install missing operation dependencies and download missing models; default: ask in interactive terminals.")
    parser.add_argument("--pause-on-error", choices=["auto", "never"], default="auto",
                        help="Pause errors in interactive terminals (default: auto); never disables pauses.")


def add_diarization_arguments(parser: argparse.ArgumentParser, *, standalone: bool = False) -> None:
    if not standalone:
        parser.add_argument("--diarize", action="store_true", help="Detect speakers locally with Nemotron (default: disabled).")
    parser.add_argument("--diarization-model-path", type=Path, help="Local Nemotron GGUF model directory.")
    parser.add_argument("--diarization-runtime-path", type=Path, help="Path to an existing nemo-speech executable.")
    parser.add_argument("--diarization-device", choices=["cpu", "cuda"], default="cuda",
                        help="Speaker detection device (default: cuda; no silent CPU fallback).")


def add_multilingual_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--multilingual-source", action="store_true",
                        help="Transcribe mixed-language input and tag segments using local text language detection (default: disabled).")
    parser.add_argument("--language-confidence-threshold", type=float, default=0.85,
                        help="Only switch a segment away from the overall source language above this confidence (default: 0.85).")


def build_parser(config_path: Path | None = None, *, use_config_defaults: bool = True,
                 invocation: list[str] | None = None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Transcribe, translate, synthesize narration and assemble translated videos locally.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    visual_review = commands.add_parser("review-video-text", help="Open a local GUI to accept, edit or reject visual text in a completed JSON.")
    visual_review.add_argument("--input", type=Path, help="OCR or translated visual JSON; otherwise choose a file in the GUI.")
    visual_review.add_argument("--review-directory", type=Path, help="Override the folder containing text crops and context images.")
    visual_review.add_argument("--field", choices=["source", "translation"], help="Initially focus the source or translation editor; both are shown in translated files. Default from JSON stage.")
    visual_review.add_argument("--dictionary-check", nargs="?", const=True, type=boolean_argument, default=True, metavar="true|false",
                               help="Reassess source/translation dictionary coverage on opening and saving (default: true).")
    visual_review.add_argument("--verbose", action="store_true")
    add_dependency_arguments(visual_review)
    visual = commands.add_parser("translate-video-text", help="OCR, translate and overlay sampled video text; preserve audio.")
    visual.add_argument("--input", type=Path, help="Original video or saved visual JSON. JSON input automatically skips OCR; rendering uses its recorded video path. Required unless --merge-existing is used.")
    visual.add_argument("--merge-existing", type=Path, help="Merge an existing visual JSON; new regions can require crop OCR from the original video. Updates in place unless --output selects another JSON.")
    visual.add_argument("--ocr-auto-merge", "--auto-merge", dest="auto_merge", nargs="?", const=True, default=True, type=boolean_argument, metavar="true|false",
                        help="Automatically merge matching text regions immediately after OCR (default: true).")
    visual.add_argument("--ocr-merge-workers", type=thread_argument, default="75%", metavar="N|PERCENT",
                        help="Worker processes for merging OCR tracks, as a count or CPU percentage (default: 75%%).")
    visual.add_argument("--ocr-auto-merge-horizontal-overlap", type=overlap_argument, default="-1.2%", metavar="NUMBERpx|NUMBER%", help="Minimum horizontal overlap; negative allows a gap. Percent uses frame width, bare numbers use px (default: -1.2%%).")
    visual.add_argument("--ocr-auto-merge-vertical-overlap", type=overlap_argument, default="-1.2%", metavar="NUMBERpx|NUMBER%", help="Minimum vertical overlap; negative allows a gap. Percent uses frame height, bare numbers use px (default: -1.2%%).")
    from .visual_phrase_merge import distance_argument
    visual.add_argument('--ocr-intelligent-phrase-merge', nargs='?', const=True, default=True, type=boolean_argument,
                        metavar='true|false', help='Use Codex to merge likely phrases across wider gaps (default: true).')
    visual.add_argument('--ocr-phrase-merge-horizontal-distance', type=distance_argument, default='5%', metavar='NUMBERpx|NUMBER%',
                        help='Maximum gap; percent of frame width or pixels. Bare numbers use pixels (default: 5%%).')
    visual.add_argument('--ocr-phrase-merge-vertical-tolerance', type=distance_argument, default='1%', metavar='NUMBERpx|NUMBER%',
                        help='Top and bottom alignment tolerance; percent of frame height or pixels. Bare numbers use pixels (default: 1%%).')
    visual.add_argument("--merge-remove-hyphen", nargs="?", const=True, default=True, type=boolean_argument, metavar="true|false",
                        help="Remove attached trailing hyphens when joining merged text (default: true).")
    visual.add_argument("--merge-dictionary-check", nargs="?", const=True, default=True, type=boolean_argument, metavar="true|false",
                        help="Require dictionary acceptance before removing a merge hyphen (default: true).")
    visual.add_argument("--merge-auto-translate", nargs="?", const=True, default=True, type=boolean_argument, metavar="true|false",
                        help="Save the GUI auto-translate-after-merge setting in visual JSON; pipeline translation follows stage selection (default: true).")
    visual.add_argument("--output", type=Path, help="MP4 output; with --regroup or --merge-existing, JSON output; with --mirror-back, existing destination JSON.")
    visual.add_argument("--regroup", action="store_true", help="Rebuild families in an existing visual JSON without OCR, translation or rendering.")
    visual.add_argument("--mirror-back", action="store_true", help="Sync shared source text from --input visual JSON into existing --output visual JSON; authorizes replacement without prompting; no inference.")
    visual.add_argument("--mirror-attributes", action="store_true", help="With --mirror-back, also sync inclusion/review flags, layout and parent/child relationships.")
    visual.add_argument("--mirror-added-deleted-regions", action="store_true", help="With --mirror-back --mirror-attributes, also sync added/deleted regions. Otherwise mismatched region IDs abort mirror-back.")
    visual.add_argument("--ocr-output", type=Path, help="Output path for editable OCR tracks JSON.")
    visual.add_argument("--translation-output", type=Path, help="Editable translated visual tracks JSON.")
    visual.add_argument("--translated-audio", type=Path, help="Optional AAC/M4A narration: replace the selected audio track during rendering.")
    visual.add_argument("--audio-stream", type=int, help="Original audio track to replace; default from narration report, otherwise 0.")
    visual.add_argument("--source-language", default="de", help="OCR source language, or source/target language selected from reused visual JSON metadata (default: de).")
    visual.add_argument("--secondary-source-language", help="Optional second OCR source language; choose the more plausible dictionary reading per block.")
    visual.add_argument("--target-language", help="Required when translating or rendering.")
    visual.add_argument("--video-translation-interval", type=time_argument, default=1.0,
                        help="Seconds between OCR samples, with . or , milliseconds (e.g. 0.125 or 0,125; default: 1).")
    visual.add_argument("--similar-frame-parent-position", "--parent-position", type=int,
                        help="1-based member to choose as parent in each rectangle-similarity group; default from video-translation settings (2).")
    visual.add_argument("--family-builder", choices=["static", "dynamic"],
                        help="Compare every sample to the first (static) or chain consecutive matches (dynamic). Default from config: dynamic.")
    visual.add_argument("--lookahead-seconds", type=float,
                        help="Family comparison window; a hard maximum for dynamic grouping. Default from config: 60.")
    visual.add_argument("--minimum-frames", type=int,
                        help="Minimum following samples to compare in static grouping; ignored by dynamic. Default from config: 60.")
    visual.add_argument("--position-threshold", type=float,
                        help="Rectangle corner threshold percent for family grouping; default from config: 3.")
    visual.add_argument("--family-text-threshold", type=float,
                        help="Maximum paired-box text distance percent for frame families (default 10; 100 disables text checking).")
    visual.add_argument("--count-threshold", type=float,
                        help="Rectangle count difference percent for family grouping; default from config: 20.")
    visual.add_argument("--ocr-backend", help="Registered OCR adapter; default from config.json.")
    visual.add_argument("--ocr-model-path", type=Path)
    visual.add_argument("--ocr-backend-option", action="append", default=[], metavar="KEY=VALUE")
    visual.add_argument('--ocr-auto-reject', nargs='?', const=True, default=True, type=enabled_unless_false,
                        metavar='true|false', help='Reject low-confidence OCR with very low dictionary coverage (default: true).')
    visual.add_argument('--ocr-auto-correct', nargs='?', const=True, default=True, type=enabled_unless_false,
                        metavar='true|false', help='Assess and correct remaining OCR with a correction backend (default: true).')
    visual.add_argument('--ocr-correction-backend', help='Registered OCR correction adapter (default: codex).')
    visual.add_argument('--ocr-correction-backend-option', action='append', default=[], metavar='KEY=VALUE')
    visual.add_argument("--ocr-review-confidence", type=float, help="OCR confidence required to avoid low-confidence review, from 0 to 1; default from video-translation.ocr_review_confidence (0.85).")
    visual.add_argument("--ocr-save-review-frames", choices=["all", "parent", "none"], default="all",
                        help="Save full-frame review JPEGs for all OCR events, family parents/ungrouped samples, or none (default: all). Text crops are retained.")
    visual.add_argument("--ocr-min-length", type=int, default=3, help="Discard OCR blocks with fewer than N letters/digits before review (default: 3; 0 disables).")
    visual.add_argument("--ocr-include", type=ocr_include_argument, default=DEFAULT_OCR_INCLUDE,
                        help="Include OCR blocks only when raw text matches this regex (default: [a-zA-Z]); false or an empty string disables it.")
    visual.add_argument("--ocr-include-stage", choices=("single", "merged"), default="single",
                        help="Apply the inclusion regex to each detection or final merged/unmerged text blocks (default: single).")
    visual.add_argument("--ocr-rotation", type=rotation_argument, default="90,270",
                        help="Extra recognition rotations for tall text crops: 90,270 (also 90,-90); none disables. Default: 90,270.")
    visual.add_argument("--ocr-auto-concat", nargs="?", const=True, default=True,
                        type=boolean_argument, metavar="true|false",
                        help="Join dictionary-supported single-letter OCR fragments (default: true).")
    visual.add_argument("--ocr-scan-workers", type=thread_argument, default="75%", metavar="N|PERCENT",
                        help="Processes for scanning independent ranges of the video (default: 75%%).")
    visual.add_argument("--ocr-threads", type=thread_argument, default="75%", action=OCRThreadsAction, metavar="N|PERCENT",
                        help="CPU inference threads per OCR process, as a count or CPU percentage (default: 75%%).")
    visual.add_argument("--translation-backend", help="Reuse a registered text translation adapter.")
    visual.add_argument("--translation-model-path", type=Path)
    visual.add_argument("--translation-backend-option", action="append", default=[], metavar="KEY=VALUE")
    visual.add_argument("--translation-device", choices=["cpu", "cuda"], default="cuda")
    visual.add_argument("--render-threads", type=thread_argument, default=default_render_threads(), metavar="N|PERCENT",
                        help="Independent video-chunk processes; 1 uses sequential rendering (default: 75%% of available logical CPUs, rounded down; minimum 1).")
    visual.add_argument("--translate-rejected", nargs="?", const=True, default=False, type=boolean_argument, metavar="true|false", help="Include rejected visual text in translation (default: false).")
    visual.add_argument("--batch-size", type=int, default=4)
    visual.add_argument("--font", metavar="NAME_OR_PATH", help="Configured font name or TrueType/OpenType file covering the target alphabet.")
    visual.add_argument("--text-background-sampling", choices=["single", "grouped"],
                        help="Sample overlapping text backgrounds together per frame (grouped) or independently (single); default: grouped.")
    from .visual_motion import distance_percent
    visual.add_argument("--render-text-motion", nargs="?", const=True, default=True,
                        type=boolean_argument, metavar="true|false",
                        help="Animate text positions and interpolate motion colors; false uses saved static positions and visibility (default: true).")
    visual.add_argument("--text-motion-distance-percent", type=distance_percent,
                        help="Motion matching text distance, 0–100%%; 0 uses exact strings after line-break normalization. Default: video-translation.text_motion_distance_percent (3%%).")
    visual.add_argument("--text-motion-max-position-percent", type=distance_percent,
                        help="Maximum top-left displacement per OCR interval on each axis, as a percentage of video width/height (default: 15%%).")
    visual.add_argument("--hide-text-for-review", nargs="?", const=True, default=False,
                        type=boolean_argument, metavar="true|false",
                        help="Skip unresolved OCR review blocks during translation and hide overlays with blocking review flags (default: false).")
    visual.add_argument("--glossary", type=Path, help="JSON object of exact OCR text corrections; values are source-language text.")
    visual.add_argument("--skip", action="append", choices=["ocr", "translate", "render"], default=[], metavar="STAGE")
    visual.add_argument("--stop-after", choices=["ocr", "translate", "render"], default="render")
    visual.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True)
    visual.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false")
    visual.add_argument("--verbose", action="store_true")
    add_dependency_arguments(visual)
    from .visual_harmonization import add_arguments as add_harmonization_arguments
    visual.add_argument("--harmonize-text", nargs="?", const=True, default=True, type=boolean_argument,
                        help="Stabilize repeated OCR text before frame family grouping (default true).")
    add_harmonization_arguments(visual)
    correct = commands.add_parser('correct-visual-text', help='Correct source OCR in an existing visual JSON without OCR or translation.')
    correct.add_argument('--input', type=Path)
    correct.add_argument('--output', type=Path, help='Output JSON; omitted updates input in place after overwrite approval.')
    correct.add_argument('--backend', dest='ocr_correction_backend', help='Registered OCR correction backend (default: codex).')
    correct.add_argument('--backend-option', dest='ocr_correction_backend_option', action='append', default=[], metavar='KEY=VALUE')
    correct.add_argument('--list-backend-options', action='store_true')
    correct.add_argument('--resume', action=argparse.BooleanOptionalAction, default=True)
    correct.add_argument('--overwrite', nargs='?', const=True, default=None, type=boolean_argument)
    correct.add_argument('--verbose', action='store_true')
    add_dependency_arguments(correct)
    harmonize = commands.add_parser("harmonize-video-text", help="Stabilize repeated OCR regions and mark suppressed elements in a new JSON.")
    harmonize.add_argument("--input", type=Path, required=True)
    harmonize.add_argument("--output", type=Path, help="Separate output JSON; default <input-stem>.harmonized.json.")
    add_harmonization_arguments(harmonize)
    harmonize.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument)
    harmonize.add_argument("--verbose", action="store_true")
    harmonize.add_argument("--pause-on-error", choices=["auto", "never"], default="auto")
    group_frames = commands.add_parser("group-similar-frames", help="Group repeated OCR frames by rectangle position and text for parent/child review.")
    group_frames.add_argument("--input", type=Path, required=True, help="OCR or translated visual JSON to update.")
    group_frames.add_argument("--output", type=Path, help="Output JSON; defaults to updating --input after overwrite approval.")
    group_frames.add_argument("--lookahead-seconds", type=float, help="Lookahead window; default from video-translation config (60).")
    group_frames.add_argument("--family-builder", choices=["static", "dynamic"],
                              help="Family algorithm; dynamic stops at the first mismatch or lookahead limit. Default from config: dynamic.")
    group_frames.add_argument("--minimum-frames", type=int, help="Minimum following frames to compare; default from config (60).")
    group_frames.add_argument("--parent-position", type=int, help="1-based member of each similar group to choose as parent; default from config (2).")
    group_frames.add_argument("--position-threshold", type=float, help="Rectangle corner threshold percent; default from config (3).")
    group_frames.add_argument("--family-text-threshold", type=float, help="Paired-box text distance percent (default 10; 100 disables text checking).")
    group_frames.add_argument("--count-threshold", type=float, help="Rectangle count difference percent; default from config (20).")
    group_frames.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false")
    group_frames.add_argument("--verbose", action="store_true")
    group_frames.add_argument("--pause-on-error", choices=["auto", "never"], default="auto")
    validate_config = commands.add_parser("validate-config", help="Validate backends, models, language routing and command defaults.")
    mirror_config = commands.add_parser("mirror-config", help="Copy overlapping settings between JSON files or into application defaults.")
    mirror_config.add_argument("--input", type=Path, required=True, help="JSON file containing the settings to copy.")
    mirror_config.add_argument("--output", type=Path, required=True, help="Existing destination JSON or application config.json.")
    mirror_config.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false")
    mirror_config.add_argument("--verbose", action="store_true")
    mirror_config.add_argument("--pause-on-error", choices=["auto", "never"], default="auto")
    validate_config.add_argument("--global-config", dest="config_path", type=Path,
                                 help="Global application configuration JSON (default: packaged config.json).")
    validate_config.add_argument("--verbose", action="store_true")
    validate_config.add_argument("--pause-on-error", choices=["auto", "never"], default="auto")
    assessment = commands.add_parser("assess-translation", help="Assess translated speech or visual text with an explicitly selected LLM adapter.")
    assessment.add_argument("--input", type=Path, help="Target JSON; updated in place unless --output is supplied.")
    assessment.add_argument("--source-input", type=Path, help="Source JSON; default: source text/history in --input.")
    assessment.add_argument("--source-language")
    assessment.add_argument("--target-language")
    assessment.add_argument("--output", type=Path)
    assessment.add_argument("--adapter-directory", type=Path, help="Folder containing trusted Python adapter files; default: bundled adapters.")
    assessment.add_argument("--adapter", default="codex.py", help="Exact adapter filename, including .py.")
    context_args = assessment.add_mutually_exclusive_group()
    context_args.add_argument("--context", type=assessment_context_argument, metavar="text=DESCRIPTION|file=PATH",
                              help="Documentary context: inline text=... or UTF-8 file=.... Quote values containing spaces.")
    context_args.add_argument("--context-file", type=Path, help="UTF-8 documentary context and terminology hints; equivalent to --context file=PATH.")
    assessment.add_argument("--batch-size", type=int, default=20)
    assessment.add_argument("--context-units", type=int, default=3)
    assessment.add_argument("--max-batch-characters", type=int, default=24000)
    assessment.add_argument("--timeout", type=int, default=300, help="Timeout in seconds for each adapter call.")
    assessment.add_argument("--backend-option", action="append", default=[], metavar="KEY=VALUE")
    assessment.add_argument("--list-backend-options", action="store_true")
    assessment.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True)
    assessment.add_argument("--retry-failed", action="store_true", help="Explicitly retry cached failed batches once.")
    assessment.add_argument("--omit-good", nargs="?", const=True, default=False, type=boolean_argument,
                            metavar="true|false", help="Omit good assessment entries from saved JSON; preserve original transcript and full batch caches.")
    assessment.add_argument("--language-config", type=Path, help="Movie terminology configuration; default: the recorded or media-specific language config.")
    assessment.add_argument("--existing-assessments", choices=["add-missing", "recreate", "cancel"],
                            help="How to handle saved assessments; omit to choose interactively. Required in scripts when assessments exist.")
    assessment.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false")
    assessment.add_argument("--verbose", action="store_true")
    assessment.add_argument("--pause-on-error", choices=["auto", "never"], default="auto")
    translation_review = commands.add_parser("review-translation", help="Open speech translation review: inspect assessments, edit phrases and approve terminology.")
    translation_review.add_argument("--input", type=Path, help="Translated speech JSON; otherwise choose a file in the window.")
    translation_review.add_argument("--language-config", type=Path, help="Override the movie terminology config.")
    translation_review.add_argument("--run-key", help="Assessment run to inspect; default: latest run.")
    translation_review.add_argument("--filter", choices=["Needs review", "All", "Poor", "Medium", "Good", "Unmatched / errors", "Reviewed", "Unassessed"], default="Needs review")
    translation_review.add_argument("--update-srt", nargs="?", const=True, default=True, type=boolean_argument,
                                    metavar="true|false", help="Regenerate matching SRT on Save; disable to preserve separately edited subtitles.")
    translation_review.add_argument("--verbose", action="store_true")
    translation_review.add_argument("--pause-on-error", choices=["auto", "never"], default="auto")
    review = commands.add_parser("review-transcript", help="Report suspicious transcript segments in SRT style.")
    review.add_argument("--input", type=Path, required=True, help="Transcript JSON; never modified.")
    review.add_argument("--output", type=Path, help="Optional review report file; default: console.")
    review.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false")
    review.add_argument("--verbose", action="store_true")
    review.add_argument("--pause-on-error", choices=["auto", "never"], default="auto")
    sync = commands.add_parser("sync-srt-to-json", help="Import edited subtitles into a transcript JSON.")
    sync.add_argument("--input", type=Path, required=True, help="Edited SRT file.")
    sync.add_argument("--transcript", type=Path, help="Original JSON; default: the SRT path with .json suffix.")
    sync.add_argument("--output", type=Path, help="JSON output; default: update the input transcript JSON in place.")
    sync.add_argument("--translate", nargs="?", const=True, default=True, type=boolean_argument, metavar="true|false",
                      help="Retranslate changed passages in dependent language JSON/SRT files.")
    sync.add_argument("--auto-install", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false")
    sync.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false",
                      help="Replace another existing JSON output; in-place updates are automatic unless false.")
    sync.add_argument("--verbose", action="store_true")
    sync.add_argument("--pause-on-error", choices=["auto", "never"], default="auto")
    diarize = commands.add_parser("diarize", help="Add speaker numbers to an existing transcript using its original media.")
    diarize.add_argument("--input", type=Path, required=True, help="Completed source transcription JSON.")
    diarize.add_argument("--output", type=Path, help="JSON/SRT output; default: <media-stem>.<language>.transcript.diarized.json")
    diarize.add_argument("--media", type=Path, help="Override the original media path stored in the transcript.")
    diarize.add_argument("--audio-stream", type=int, help="Override the source audio track stored in the transcript.")
    diarize.add_argument("--global-config", dest="config_path", type=Path)
    diarize.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false")
    diarize.add_argument("--verbose", action="store_true")
    add_diarization_arguments(diarize, standalone=True)
    diarize.add_argument("--device", choices=["cpu", "cuda"],
                         help="Speaker detection device; --diarization-device takes precedence.")
    add_dependency_arguments(diarize)
    tracks = commands.add_parser("list-audio-tracks", help="List audio track numbers, languages and codecs.")
    tracks.add_argument("--input", type=Path, required=True)
    tracks.add_argument("--verbose", action="store_true")
    add_dependency_arguments(tracks)
    mux = commands.add_parser("mux", help="Replace audio with AAC narration; optionally render prepared translated visual text.")
    mux.add_argument("--input", type=Path, required=True, help="Original video file.")
    mux.add_argument("--audio", type=Path, required=True, help="Synthesized AAC/M4A narration.")
    mux.add_argument("--with-text", type=Path,
                     help="Render an existing translated visual JSON while replacing audio; no OCR or translation.")
    mux.add_argument("--render-threads", type=thread_argument, default=default_render_threads(), metavar="N|PERCENT",
                     help="Independent video-chunk processes for --with-text; 1 uses sequential rendering (default: 75%% of available logical CPUs; minimum 1).")
    mux.add_argument("--font", metavar="NAME_OR_PATH", help="Configured font name or file for --with-text; default from visual rendering configuration.")
    mux.add_argument("--text-background-sampling", choices=["single", "grouped"],
                     help="Background sampling for --with-text: single or grouped per frame (default: grouped).")
    mux.add_argument("--render-text-motion", nargs="?", const=True, default=True,
                     type=boolean_argument, metavar="true|false",
                     help="With --with-text, animate text positions; false uses saved static positions and visibility (default: true).")
    mux.add_argument("--text-motion-distance-percent", type=distance_percent,
                     help="Motion matching text distance for --with-text, 0–100%%; default from video-translation config (3%%).")
    mux.add_argument("--text-motion-max-position-percent", type=distance_percent,
                     help="Maximum motion displacement on each axis for --with-text, as a percentage of video width/height (default: 15%%).")
    mux.add_argument("--hide-text-for-review", nargs="?", const=True, default=False,
                     type=boolean_argument, metavar="true|false",
                     help="With --with-text, hide overlays with unresolved blocking review flags (default: false).")
    mux.add_argument("--output", type=Path, help="MP4 path; default: <audio-folder>/<video-stem>.<language>.video.mp4")
    mux.add_argument("--language", help="Narration language; default: synthesis report language, otherwise en.")
    from .white_noise import noise_volume
    mux.add_argument("--white-noise", nargs="?", const=0.0, default=0.0, type=noise_volume,
                     metavar="VOLUME", help="Fill digital silence with white noise (0..1; default/bare flag: defaults.mux.white-noise).")
    mux.add_argument("--audio-stream", type=int,
                     help="Original zero-based audio track to replace and align to. "
                          "Default: source.audio_stream from the narration JSON report, otherwise 0.")
    mux.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false")
    mux.add_argument("--verbose", action="store_true")
    add_dependency_arguments(mux)
    gpu = commands.add_parser("check-gpu", help="Check CUDA devices and runtime libraries without loading a model.")
    gpu.add_argument("--device-index", type=int, default=0, help="Zero-based CUDA device index (default: 0).")
    gpu.add_argument("--verbose", action="store_true")
    add_dependency_arguments(gpu)
    transcribe = commands.add_parser("transcribe", help="Transcribe audio/video locally; write JSON and SRT.")
    transcribe.add_argument("--backend", help="Registered transcription backend; default from config.json.")
    transcribe.add_argument("--list-backends", action="store_true", help="List registered transcription backends and exit.")
    transcribe.add_argument("--model-path", type=Path,
                            help="Local transcription model directory (default from config.json).")
    transcribe.add_argument("--global-config", dest="config_path", type=Path, help="Select the global application config.json (default: packaged config.json).")
    transcribe.add_argument("--input", type=Path, help="Input video or audio file.")
    transcribe.add_argument("--output", type=Path,
                            help="JSON or SRT path; writes both siblings. Default: <input-folder>/<input-stem>_generated/<input-stem>.<language>.transcript.json")
    transcribe.add_argument("--source-language", "--language", dest="language", default="auto",
                            help="Source language code or auto (default: auto); --language is a compatibility alias.")
    transcribe.add_argument("--device", choices=["cpu", "cuda"], default="cuda",
                            help="Transcription device (default: cuda).")
    transcribe.add_argument("--compute-type", default="auto",
                            choices=["auto", "int8", "int8_float16", "int8_float32", "int8_bfloat16",
                                     "int16", "float16", "float32", "bfloat16"],
                            help="auto selects int8 on CPU, int8_float16 on CUDA.")
    transcribe.add_argument("--audio-stream", type=int, default=0,
                            help="Zero-based audio track (default: 0); discover tracks with list-audio-tracks.")
    transcribe.add_argument("--vad", action=argparse.BooleanOptionalAction, default=True,
                            help="Detect speech and skip nonspeech regions (enabled by default).")
    transcribe.add_argument("--initial-prompt", help="Optional source-language names or vocabulary hints.")
    add_diarization_arguments(transcribe)
    add_multilingual_arguments(transcribe)
    transcribe.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True,
                            help="Resume a matching partial transcription with 30s overlap (default: enabled).")
    transcribe.add_argument("--backend-option", action="append", default=[], metavar="KEY=VALUE",
                            help="Repeatable typed backend option; JSON values or plain strings.")
    transcribe.add_argument("--list-backend-options", action="store_true",
                            help="List supported backend options and exit without loading a model.")
    transcribe.add_argument("--give-transcription-details", action="store_true",
                            help="Include word timings/probabilities and recognition metrics in JSON (default: disabled).")
    transcribe.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false", help="Replace both existing output files.")
    transcribe.add_argument("--verbose", action="store_true", help="Enable debug logs and error tracebacks.")
    add_dependency_arguments(transcribe)
    translate = commands.add_parser("translate", help="Translate a JSON transcript locally.")
    translate.add_argument("--backend", help="Registered translation backend; default from config.json.")
    translate.add_argument("--list-backends", action="store_true", help="List registered translation backends and exit.")
    translate.add_argument("--input", type=Path, help="JSON transcript produced by transcribe.")
    translate.add_argument("--output", type=Path,
                           help="Output base, JSON or SRT path. Default: <input-folder>/<stem>.<target-language>.translation.json")
    translate.add_argument("--model-path", type=Path,
                           help="Local translation model directory (default from config.json).")
    translate.add_argument("--global-config", dest="config_path", type=Path, help="Select the global application config.json (default: packaged config.json).")
    translate.add_argument("--source-language", help="Optional assertion; otherwise read from the transcript.")
    translate.add_argument("--target-language",
                           help="Required output language code; no default or automatic target selection.")
    translate.add_argument("--device", type=str.lower, default="cuda",
                           help="Translation device: cuda (default) or cpu.")
    translate.add_argument("--batch-size", type=int, default=4)
    translate.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True,
                           help="Reuse completed batches from a matching translation checkpoint (default: enabled).")
    translate.add_argument("--backend-option", action="append", default=[], metavar="KEY=VALUE")
    translate.add_argument("--list-backend-options", action="store_true")
    translate.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false")
    translate.add_argument("--verbose", action="store_true")
    add_dependency_arguments(translate)
    preparation = commands.add_parser("prepare-speech", help="Add curated synthesis_text to the input JSON in place without inference.")
    preparation.add_argument("--input", type=Path)
    preparation.add_argument("--pronunciation-map", type=Path)
    preparation.add_argument("--synth-model", help="Model profile used for pronunciation precedence; no weights loaded.")
    preparation.add_argument("--voice")
    preparation.add_argument("--speaker-voice", action="append", default=[], metavar="NUMBER=VOICE")
    preparation.add_argument("--backend-option", action="append", default=[], metavar="KEY=VALUE")
    preparation.add_argument("--global-config", dest="config_path", type=Path)
    preparation.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false")
    preparation.add_argument("--verbose", action="store_true")
    preparation.add_argument("--pause-on-error", choices=["auto", "never"], default="auto")
    sync_guard = commands.add_parser("dictionary", aliases=["prevent-sync-problems"], help="Manage translation dictionaries and prevent speech synthesis problems with names and numbers.")
    sync_guard.add_argument("--input", type=Path)
    sync_guard.add_argument("--pronunciation-map", type=Path, help="Movie language-config JSON; discovered from the input by default.")
    sync_guard.add_argument("--identify-problems", action="store_true", help="List unique Latin words by first timestamp and save candidates without transliterating.")
    sync_guard.add_argument("--transliterate", action="store_true", help="Transliterate missing manual pronunciations using a configured pair map.")
    sync_guard.add_argument("--transliteration-map", metavar="SOURCE-TARGET",
                            help="Force one configured pair map; by default choose the exact pair, then de-ru fallback.")
    sync_guard.add_argument("--use-gui", nargs="?", const=True, default=None, type=boolean_argument,
                            metavar="true|false", help="Open the pronunciation review window (default: true standalone, false in run).")
    sync_guard.add_argument("--global-config", dest="config_path", type=Path)
    sync_guard.add_argument("--verbose", action="store_true", help="Show debug logging and error tracebacks.")
    sync_guard.add_argument("--auto-install", nargs="?", const=True, default=None, type=boolean_argument,
                            metavar="true|false", help="Allow preview dependency/model setup; otherwise ask in the review GUI.")
    sync_guard.add_argument("--pause-on-error", choices=["auto", "never"], default="auto")
    synthesize = commands.add_parser("synthesize", help="Generate local voice-only narration from a timed JSON transcript.")
    synthesize.add_argument("--list-backends", action="store_true", help="List registered synthesis backends and exit.")
    synthesize.add_argument("--input", type=Path)
    synthesize.add_argument("--output", type=Path, help="M4A or base path; saves AAC/M4A plus a JSON timing report beside the input by default.")
    synthesize.add_argument("--synth-model", help="Configured synthesis model; default selected by language in config.json.")
    synthesize.add_argument("--voice", help="Comma-separated voice IDs/aliases, cycled by speaker number; English default: liam.")
    synthesize.add_argument("--speaker-voice", action="append", default=[], metavar="NUMBER=VOICE",
                            help="Override one speaker's voice; repeat for multiple speakers.")
    synthesize.add_argument("--model-path", type=Path)
    synthesize.add_argument("--pronunciation-map", type=Path,
                            metavar="PATH|false", help="Pronunciation dictionary; discover the movie language-config by default. Use false to disable discovery. Paths resolve against cwd.")
    synthesize.add_argument("--global-config", dest="config_path", type=Path)
    synthesize.add_argument("--device", type=str.lower, default="cuda", help="cuda (default) or cpu.")
    synthesize.add_argument("--speed", type=float, default=1.0)
    synthesize.add_argument("--stop-on-prep-error", nargs="?", const=True, default=True,
                            type=boolean_argument, metavar="true|false",
                            help="Stop before synthesis if the whole-input text preparation check finds errors (default: true).")
    synthesize.add_argument("--auto-speedup", nargs="?", const=True, default=False,
                            type=boolean_argument, metavar="true|false",
                            help="Regenerate overrunning passages at a higher speed (aligned timing only; default: false).")
    synthesize.add_argument("--speedup-max", type=float, default=2.0,
                            help="Maximum speed for automatic passage adjustments, including retries (0.5–2.0; default: 2.0).")
    synthesize.add_argument("--retry-speedup", nargs="?", const=True, default=False,
                            type=boolean_argument, metavar="true|false",
                            help="Allow up to three speed adjustments per passage; requires --auto-speedup (default: false).")
    add_audio_bitrate_argument(synthesize)
    synthesize.add_argument("--timing", choices=["aligned", "sequential"], default="aligned")
    synthesize.add_argument("--max-segments", type=int, help="Preview the first N input segments.")
    synthesize.add_argument("--max-drift", type=float, default=3.0, help="Warn beyond this many seconds of timing drift.")
    synthesize.add_argument("--overlap-threshold", type=float, default=0.05,
                            help="Warn if the share of generated speech overrunning the next source start "
                                 "exceeds this fraction, from 0 to 1 (default: 0.05).")
    synthesize.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True,
                            help="Reuse matching cached clips (default: enabled).")
    synthesize.add_argument("--backend-option", action="append", default=[], metavar="KEY=VALUE")
    synthesize.add_argument("--list-backend-options", action="store_true")
    synthesize.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false")
    synthesize.add_argument("--verbose", action="store_true")
    add_dependency_arguments(synthesize)
    pipeline = commands.add_parser("run", help="Transcribe, translate, synthesize narration and assemble a translated MP4.")
    pipeline.add_argument("--input", type=Path, required=True)
    pipeline.add_argument("--source-language", "--language", default="auto",
                          help="Spoken language or auto (default: auto).")
    pipeline.add_argument("--target-language", required=True)
    pipeline.add_argument("--output", type=Path, help="Translated output base/JSON/SRT path.")
    pipeline.add_argument("--transcription-output", type=Path, help="Optional intermediate transcript output.")
    pipeline.add_argument("--transcription-model-path", type=Path)
    pipeline.add_argument("--transcription-backend", help="Registered transcription backend; default from config.json.")
    pipeline.add_argument("--translation-backend", help="Registered translation backend; default from config.json.")
    pipeline.add_argument("--translation-model-path", type=Path)
    pipeline.add_argument("--synthesis-model-path", type=Path)
    pipeline.add_argument("--pronunciation-map", type=Path,
                          metavar="PATH|false", help="Run prepare-speech with this map (inherits synthesize default); false disables automatic map preparation.")
    pipeline.add_argument("--white-noise", nargs="?", const=0.0, default=0.0, type=noise_volume,
                          metavar="VOLUME", help="White noise in mux pauses (0..1; default/bare flag: defaults.mux.white-noise).")
    pipeline.add_argument("--speech-output", type=Path, help="Optional narration M4A/base path.")
    pipeline.add_argument("--video-output", type=Path, help="Translated MP4 path; default: beside narration.")
    pipeline.add_argument("--translate-visual-text", choices=["no", "extract", "extract-and-integrate"], default="no",
                          help="Visual text: no (default), extract and translate text for review, or extract-and-integrate "
                               "to extract, translate and render text before final narration muxing.")
    pipeline.add_argument("--hide-text-for-review", nargs="?", const=True, default=False,
                          type=boolean_argument, metavar="true|false",
                          help="Hide visual text awaiting review; inherits the translate-video-text default (false).")
    pipeline.add_argument("--render-text-motion", nargs="?", const=True, default=True,
                          type=boolean_argument, metavar="true|false",
                          help="Animate rendered visual text; false uses saved static positions and visibility (default: true, inherited from translate-video-text).")
    pipeline.add_argument("--text-motion-distance-percent", type=distance_percent,
                          help="Visual motion matching text distance, 0–100%%; default from video-translation config (3%%).")
    pipeline.add_argument("--text-motion-max-position-percent", type=distance_percent,
                          help="Maximum visual motion displacement per axis, as a percentage of video width/height (default: 15%%).")
    pipeline.add_argument("--skip", action="append", default=[],
                          choices=["validate-config", "transcribe", "translate", "dictionary", "prepare-speech", "synthesize", "translate-video-text", "mux"], metavar="STAGE",
                          help="Skip a pipeline stage; repeat for multiple stages. "
                               "Choices: validate-config, transcribe, translate, dictionary, prepare-speech, synthesize, translate-video-text, mux. "
                               "Later stages use existing artifacts at configured/default paths.")
    pipeline.add_argument("--synth-model", help="Configured synthesis model; default selected by target language in config.json.")
    pipeline.add_argument("--voice", help="Comma-separated synthesis voices, cycled by speaker number (English default: liam).")
    pipeline.add_argument("--speaker-voice", action="append", default=[], metavar="NUMBER=VOICE")
    add_diarization_arguments(pipeline)
    add_multilingual_arguments(pipeline)
    pipeline.add_argument("--speed", type=float, default=1.0)
    pipeline.add_argument("--stop-on-prep-error", nargs="?", const=True, default=True,
                          type=boolean_argument, metavar="true|false",
                          help="Stop before synthesis on whole-input speech preparation errors (default: true).")
    pipeline.add_argument("--auto-speedup", nargs="?", const=True, default=False,
                          type=boolean_argument, metavar="true|false",
                          help="Automatically speed up overrunning synthesis passages (default: false).")
    pipeline.add_argument("--speedup-max", type=float, default=2.0,
                            help="Maximum speed for automatic passage adjustments, including retries (0.5–2.0; default: 2.0).")
    pipeline.add_argument("--retry-speedup", nargs="?", const=True, default=False,
                          type=boolean_argument, metavar="true|false",
                          help="Allow repeated passage speed adjustments; requires --auto-speedup (default: false).")
    add_audio_bitrate_argument(pipeline)
    pipeline.add_argument("--synthesis-timing", choices=["aligned", "sequential"], default="aligned")
    pipeline.add_argument("--max-segments", type=int, help="Limit synthesis to a preview of N translated segments.")
    pipeline.add_argument("--max-drift", type=float, default=3.0)
    pipeline.add_argument("--overlap-threshold", type=float, default=0.05,
                          help="Synthesis overlap warning threshold as a fraction from 0 to 1 (default: 0.05).")
    pipeline.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True,
                          help="Resume checkpoints and reuse synthesis clips and visual-text caches (default: enabled).")
    pipeline.add_argument("--global-config", dest="config_path", type=Path)
    pipeline.add_argument("--device", choices=["cpu", "cuda"],
                          help="Device for all inference stages unless a stage-specific device is given.")
    pipeline.add_argument("--transcription-device", choices=["cpu", "cuda"], default="cuda",
                          help="Override --device for transcription (stage default: cuda).")
    pipeline.add_argument("--translation-device", choices=["cpu", "cuda"], default="cuda")
    pipeline.add_argument("--render-threads", type=thread_argument, default=default_render_threads(), metavar="N|PERCENT",
                          help="Independent visual video-chunk processes; 1 uses sequential rendering (default: inherited from translate-video-text; 75%% of available logical CPUs).")
    pipeline.add_argument("--synthesis-device", choices=["cpu", "cuda"], default="cuda",
                          help="Synthesis device (default: cuda).")
    pipeline.add_argument("--compute-type", default="auto")
    pipeline.add_argument("--audio-stream", type=int, default=0,
                          help="Zero-based input audio track (default: 0); discover tracks with list-audio-tracks.")
    pipeline.add_argument("--vad", action=argparse.BooleanOptionalAction, default=True)
    pipeline.add_argument("--initial-prompt")
    pipeline.add_argument("--give-transcription-details", action="store_true")
    pipeline.add_argument("--translate-rejected", nargs="?", const=True, default=False, type=boolean_argument, metavar="true|false", help="Include rejected visual text in translation (default: false).")
    pipeline.add_argument("--ocr-scan-workers", type=thread_argument, metavar="N|PERCENT",
                          help="Processes for scanning independent video ranges (default: inherited from translate-video-text).")
    pipeline.add_argument("--ocr-threads", type=thread_argument, action=OCRThreadsAction, metavar="N|PERCENT",
                          help="CPU inference threads per OCR process (default: inherited from translate-video-text).")
    pipeline.add_argument('--ocr-auto-reject', nargs='?', const=True, default=True, type=enabled_unless_false, metavar='true|false')
    pipeline.add_argument('--ocr-auto-correct', nargs='?', const=True, default=True, type=enabled_unless_false, metavar='true|false')
    pipeline.add_argument('--ocr-correction-backend')
    pipeline.add_argument('--ocr-correction-backend-option', action='append', default=[], metavar='KEY=VALUE')
    pipeline.add_argument("--batch-size", type=int, default=4, help="Translation batch size.")
    pipeline.add_argument("--transcription-backend-option", action="append", default=[], metavar="KEY=VALUE")
    pipeline.add_argument("--translation-backend-option", action="append", default=[], metavar="KEY=VALUE")
    pipeline.add_argument("--synthesis-backend-option", action="append", default=[], metavar="KEY=VALUE")
    pipeline.add_argument("--overwrite", nargs="?", const=True, default=None, type=boolean_argument, metavar="true|false")
    pipeline.add_argument("--verbose", action="store_true")
    add_dependency_arguments(pipeline)
    from .shutdown import shutdown_delay
    for child in commands.choices.values():
        if not any(action.dest == "shutdown_on_success" for action in child._actions):
            child.add_argument("--shutdown-on-success", nargs="?", const=300, default=None,
                               type=shutdown_delay, metavar="true|false|SECONDS",
                               help="Schedule shutdown after success; bare/true waits 300 seconds, false disables, or specify seconds.")
        if child.prog.split()[-1] in ("run", "transcribe", "translate", "synthesize", "mux", "translate-video-text", "group-similar-frames"):
            add_range_arguments(child)
        for action in child._actions:
            if action.dest == "overwrite":
                action.help = ("Existing outputs: omit to ask interactively; bare flag or true replaces; "
                               "false aborts on conflicts. Noninteractive runs never prompt.")
        if not any(action.dest == "config_path" for action in child._actions):
            child.add_argument("--global-config", dest="config_path", type=Path,
                               help="Global application configuration JSON (default: packaged config.json).")
        if not any(action.dest == "project_config_path" for action in child._actions):
            child.add_argument("--project-config", dest="project_config_path", type=Path,
                               help="Optional project-specific partial configuration; missing values fall back to global config.")
        if not any(action.dest == "config_precedence" for action in child._actions):
            child.add_argument("--config-precedence", default="arguments-metadata-project-global",
                               help="Precedence order, each once: arguments, metadata, project, global (default: arguments-metadata-project-global).")
    for text_command in (translate, visual, correct, pipeline, visual_review, sync):
        text_command.add_argument("--text-correction-translation-threads", "--translation-threads",
                                  dest="translation_threads", type=thread_argument, default=1, metavar="N|PERCENT",
                                  help="Concurrent text requests, as a count or CPU percentage (default: 1).")
    if use_config_defaults:
        from .cli_defaults import apply_config_defaults

        apply_config_defaults(parser, config_path, invocation)
    # Keep the established command/config/GUI name while accepting the shorter spelling.
    visual.set_defaults(command="translate-video-text")
    commands.choices["translate-visual-text"] = visual
    return parser


@warning_stage('transcribe', enabled=lambda args: args.command == 'transcribe')
def run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if hasattr(args, "translation_threads"):
        from .parallel_translation import validate_threads
        args.translation_threads = validate_threads(args)
    if args.command == "assess-translation":
        from .translation_assessment import run_assessment
        return run_assessment(args)
    if args.command == "review-translation":
        from .translation_review import run_translation_review
        return run_translation_review(args)
    if hasattr(args, "render_threads"):
        from .render_threads import render_thread_count
        render_thread_count(args.render_threads)
    if args.command == "mirror-config":
        from .config_mirror import run_mirror_config
        return run_mirror_config(args)
    if hasattr(args, "range_from"):
        requested_range(args)
    if args.command == "review-video-text":
        from .visual_review import run_visual_review

        return run_visual_review(args)
    if args.command == "translate-video-text":
        from .video_translation import run_video_translation

        return run_video_translation(args)
    if args.command == 'correct-visual-text':
        from .visual_ocr_quality import run_correction
        return run_correction(args)
    if args.command == "group-similar-frames":
        from .video_translation import run_group_similar_frames

        return run_group_similar_frames(args)
    if args.command == "harmonize-video-text":
        from .visual_harmonization import run_harmonize
        return run_harmonize(args)
    if args.command == "prepare-speech":
        from .pronunciation import run_prepare_speech

        return run_prepare_speech(args)
    if args.command == "dictionary":
        from .pronunciation import run_prevent_sync_problems
        if args.use_gui is None:
            args.use_gui = True
        return run_prevent_sync_problems(args)
    if args.command == "validate-config":
        from .config_validation import run_config_validation

        return run_config_validation(args.config_path)
    if args.command == "review-transcript":
        from .transcript_review import run_review

        return run_review(args)
    if args.command == "sync-srt-to-json":
        from .srt_sync import run_sync

        return run_sync(args)
    if args.command == "diarize":
        from .diarization import run_diarization

        return run_diarization(args)
    if args.command == "list-audio-tracks":
        from .media import list_audio_tracks

        list_audio_tracks(args.input.expanduser().resolve())
        return 0
    if args.command == "mux":
        from .muxing import run_mux

        return run_mux(args)
    if args.command == "synthesize":
        from .synthesis import run_synthesis

        return run_synthesis(args)
    if args.command == "run":
        from .pipeline import run_pipeline

        return run_pipeline(args, parser)
    if args.command == "translate":
        from .translation import run_translation

        return run_translation(args)
    if args.command == "check-gpu":
        from .gpu import prepare_gpu

        info = prepare_gpu(args.device_index)
        print(f"CUDA ready: {info['device_count']} device(s), selected {info['device_indices']}.")
        print(f"Compute types: {', '.join(info['compute_types'])}")
        print(f"cuDNN version: {info['cudnn_version']}")
        for directory in info["library_directories"]:
            print(f"Library directory: {directory}")
        print("Runtime checks passed. Model memory use and full inference have not been checked.")
        return 0
    from .backend_registry import backend_class

    backend = backend_class("transcribe", args.backend, args.config_path, model=args.resolved_model)()
    if args.list_backend_options:
        for name, spec in sorted(backend.options.items()):
            print(f"{name} ({spec.target}): {describe_type(spec.annotation)}; default={spec.default!r}")
        print("vad_parameters accepts a JSON object with these fields:")
        for name, spec in sorted(getattr(backend, "vad_options", {}).items()):
            print(f"  {name}: {describe_type(spec.annotation)}; default={spec.default!r}")
        return 0
    if args.input is None:
        parser.error("--input is required unless --list-backend-options is used")
    if args.audio_stream < 0:
        raise ValueError("--audio-stream must be nonnegative.")
    input_path = args.input.expanduser().resolve()
    model_path = args.model_path.expanduser().resolve()
    if not input_path.is_file():
        raise ValueError(f"Input file not found: {input_path}")
    # Do not permit an arbitrary language string to become a path component.
    if not args.language.isalpha():
        raise ValueError("--source-language must be a language code such as de, en, or auto.")
    args.language = args.language.lower()
    if not math.isfinite(args.language_confidence_threshold) or not 0 <= args.language_confidence_threshold <= 1:
        raise ValueError("--language-confidence-threshold must be a finite fraction between 0 and 1.")
    detected_output = (args.output is None or args.output.expanduser().is_dir()) and args.language == "auto"
    from .media import decode_audio

    audio, audio_metadata = None, {}
    if has_range(args):
        print(f"Decoding audio stream {args.audio_stream}: {input_path}", file=sys.stderr, flush=True)
        audio = decode_audio(input_path, args.audio_stream, metadata=audio_metadata)
        full_duration = len(audio) / 16000
        range_start, range_end = selected_range(args, full_duration)
        audio_metadata.update(media_duration_seconds=full_duration,
                              time_range=range_metadata(range_start, range_end, full_duration=full_duration))
        audio = audio[round(range_start * 16000):round(range_end * 16000)]
    naming_source = {"path": str(input_path), **audio_metadata}
    from .output import output_in_directory
    output = output_in_directory(args.output, default_transcription_output(input_path, args.language, naming_source))
    paths = output_paths(output.expanduser().resolve())
    # The .auto path supplies a stable recovery journal, not the final filename.
    if detected_output:
        check_outputs(paths, input_path, model_path, True)
    else:
        args.overwrite = check_outputs(paths, input_path, model_path, args.overwrite)
    options = parse_options(args.backend_option, backend.options)
    if args.diarize and options.get("word_timestamps") is False:
        raise ValueError("--diarize requires word timestamps; omit word_timestamps=false.")
    gpu_call(args, backend.configure, args.device, args.compute_type)
    from .models import ensure_model

    ensure_model(args)
    backend.validate(model_path, args.language, options)
    if args.device == "cuda" and getattr(backend, "gpu_info", None):
        print(f"CUDA ready: {backend.gpu_info}", file=sys.stderr, flush=True)

    from .media import decode_audio
    from .checkpoints import TranscriptionCheckpoint, file_identity

    checkpoint_path = paths[0].with_suffix(".partial.jsonl")
    if checkpoint_path == input_path or checkpoint_path.is_relative_to(model_path):
        raise ValueError(f"Checkpoint must not replace the input or a model file: {checkpoint_path}")
    signature = {
        "application_version": __version__, "backend": backend.name,
        "input": file_identity(input_path), "audio_stream": args.audio_stream,
        "model": [file_identity(model_path / entry["name"]) for entry in args.resolved_model["files"]
                  if not entry["name"].lower().endswith(".md")],
        "language": args.language, "vad": args.vad, "initial_prompt": args.initial_prompt,
        "device": backend.device, "compute_type": backend.compute_type, "backend_options": options,
        "runtime": {name: version(name) for name in backend.runtime_distributions},
        "backend_configuration": backend.configuration,
    }
    if args.multilingual_source:
        signature["multilingual_source"] = True
    if has_range(args):
        signature["time_range"] = list(requested_range(args))
    checkpoint = TranscriptionCheckpoint(checkpoint_path, signature, resume=args.resume)

    def transcription_info(info: dict) -> None:
        nonlocal paths
        checkpoint.set_info(info)
        if detected_output:
            from .models import normalize_language

            language = normalize_language(info["language"])
            if language == "auto":
                raise ValueError("The transcription model did not return a detected language.")
            paths = output_paths(output_in_directory(args.output, default_transcription_output(input_path, language, naming_source)))
            args.overwrite = check_outputs(paths, input_path, model_path, args.overwrite)

    if checkpoint.info.get("language"):
        transcription_info(checkpoint.info)
    print(f"Transcription checkpoint: {checkpoint_path}", file=sys.stderr, flush=True)
    if checkpoint.segments:
        print(f"Resuming at {checkpoint.start_seconds:.1f}s; retaining {checkpoint.keep} segments "
              "and retranscribing the saved tail for context.", file=sys.stderr, flush=True)

    started = time.monotonic()
    if audio is None:
        print(f"Decoding audio stream {args.audio_stream}: {input_path}", file=sys.stderr, flush=True)
        audio = decode_audio(input_path, args.audio_stream, metadata=audio_metadata)
        audio_metadata["media_duration_seconds"] = len(audio) / 16000
    print(f"Transcribing {len(audio) / 16000:.1f}s with {backend.name} "
          f"on {backend.device} ({backend.compute_type}).", file=sys.stderr, flush=True)
    audio_duration = len(audio) / 16000
    last_percent = min(99, int(checkpoint.start_seconds * 100 / audio_duration)) if audio_duration else 0
    reported_unknown = False

    def progress(end: float, duration: float) -> None:
        nonlocal last_percent, reported_unknown
        now = time.monotonic()
        percent = min(99, int(end / duration * 100)) if duration else None
        if (percent is not None and percent > last_percent) or (percent is None and not reported_unknown):
            initial = checkpoint.start_seconds / duration * 100 if duration else 0
            print(format_progress(percent, now-started, "Transcription", f"audio {end:.1f}/{duration:.1f}s",
                                  initial_percent=initial), file=sys.stderr, flush=True)
            if percent is None:
                reported_unknown = True
            else:
                last_percent = percent

    try:
        segments, info = gpu_call(args, backend.transcribe,
            audio, model_path, args.language, args.vad, args.initial_prompt, options, progress,
            start_seconds=checkpoint.start_seconds, initial_segments=checkpoint.retained_segments,
            context_text=checkpoint.context_text,
            detected_language=checkpoint.info.get("language"),
            on_info=transcription_info, on_segment=checkpoint.add_segment,
            multilingual_source=args.multilingual_source,
        )
        checkpoint.finish()
        # Resolve even if a future backend returns metadata without a callback.
        transcription_info(info)
        print(format_progress(100, time.monotonic()-started, "Transcription",
                              f"audio {len(audio)/16000:.1f}/{len(audio)/16000:.1f}s"), file=sys.stderr, flush=True)
    except BaseException:
        checkpoint.preserve_pending()
        print(f"\nSaved transcription remains at:\n{checkpoint_path}\n"
              "Rerun the same command to resume.", file=sys.stderr, flush=True)
        raise
    document = {
        "schema_version": "1.0",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "timestamp_unit": "seconds",
        "timestamp_origin": "start_of_decoded_audio_stream",
        "source": {"path": str(input_path), "audio_stream": args.audio_stream,
                   "sample_rate_hz": 16000, "duration_seconds": len(audio) / 16000,
                   **audio_metadata},
        "language": info["language"],
        "speakers": [{"id": 0, "label": "Speaker 0", "assignment": "single_speaker_assumption"}],
        "processing": {
            "application_version": __version__, "backend": backend.name,
            "backend_version": version(backend.configuration["version_distribution"])
            if backend.configuration.get("version_distribution") else None, "model_path": str(model_path),
            "device": backend.device, "compute_type": backend.compute_type,
            "gpu": getattr(backend, "gpu_info", None),
            "requested_language": args.language, "vad": args.vad,
            "initial_prompt": args.initial_prompt, "backend_options": options,
            "task": "transcribe", "elapsed_seconds": round(time.monotonic() - started, 3),
            **info,
        },
        "segments": segments,
        "text": " ".join(segment["text"] for segment in segments),
    }
    if args.diarize:
        from .diarization import annotate_transcript

        try:
            document = annotate_transcript(document, audio, args, paths[0].parent)
        except BaseException:
            print(f"Recognition checkpoint retained at {checkpoint_path}. Rerun to retry speaker detection.",
                  file=sys.stderr, flush=True)
            raise
    try:
        if args.multilingual_source:
            from .language_detection import annotate_languages

            document = annotate_languages(document, args.language_confidence_threshold)
        from .transcript_review import analyze_transcript, review_settings

        document = analyze_transcript(document, review_settings(args.config_path), apply_removals=True)
        review = document["transcript_review"]
        for segment in document['segments']:
            if (segment.get('review') or {}).get('reasons'):
                warn('TRANSCRIPT_REVIEW', ' '.join(segment['review']['reasons']), emit=False,
                     source_segment_ids=[segment['id']], source_start=segment['start'], source_end=segment['end'])
        for entry in review['removed_passages']:
            warn('TRANSCRIPT_PASSAGE_REMOVED', entry['reason'], emit=False,
                 source_segment_ids=[entry['segment_id']], source_start=entry['start'],
                 source_end=entry['end'], text=entry['text'])
        removed = sum(entry["action"] == "removed" for entry in review["removed_passages"])
        if review["flagged_segments"] or removed:
            from .dependencies import format_command

            review_command = [sys.executable, "-m", "video_audio_translator", "review-transcript",
                              "--input", str(paths[0])]
            if args.config_path is not None:
                review_command.extend(["--global-config", str(args.config_path)])
            if args.project_config_path is not None:
                review_command.extend(["--project-config", str(args.project_config_path)])
            review_command.extend(["--config-precedence", args.config_precedence])
            print(f"Transcript review: {review['flagged_segments']} flagged segment(s), "
                  f"{removed} removed passage(s). Inspect with:\n"
                  f"  {format_command(review_command)}",
                  file=sys.stderr, flush=True)
        write_outputs(document, paths, args.overwrite, transcription_details=args.give_transcription_details)
    except BaseException:
        print(f"Transcription checkpoint retained at {checkpoint_path}.", file=sys.stderr, flush=True)
        raise
    try:
        checkpoint_path.unlink()
    except OSError as error:
        warn('CHECKPOINT_CLEANUP_FAILED', f"Outputs were saved, but checkpoint cleanup failed: {error}")
    if not segments:
        print("No speech was recognized; wrote an empty transcript and subtitle file.", file=sys.stderr)
    print(f"Wrote {len(document['segments'])} segments:\n{paths[0]}\n{paths[1]}")
    args.result_json = paths[0]
    return 0


def main(argv: list[str] | None = None) -> int:
    invocation = list(sys.argv[1:] if argv is None else argv)
    bootstrap = argparse.ArgumentParser(add_help=False)
    bootstrap.add_argument("--global-config", dest="config", type=Path)
    bootstrap.add_argument("--project-config", type=Path)
    bootstrap.add_argument("--config-precedence", default="arguments-metadata-project-global")
    configuration, _ = bootstrap.parse_known_args(invocation)
    from .cli_defaults import parse_config_precedence
    from .backend_registry import set_config_sources, reset_config_sources, resolve_project_config
    try:
        precedence = parse_config_precedence(configuration.config_precedence)
        project_path = resolve_project_config(configuration.config, configuration.project_config)
        if configuration.project_config is None and project_path is not None:
            invocation.extend(["--project-config", str(project_path)])
    except (ValueError, OSError) as error:
        print(f"Error reading configuration: {error}", file=sys.stderr)
        return 2
    token = set_config_sources(configuration.config, project_path, precedence)
    try:
        return _main_impl(invocation, configuration.config)
    finally:
        reset_config_sources(token)


def _main_impl(invocation: list[str], global_config: Path | None) -> int:
    print(flush=True)
    try:
        parser = build_parser(global_config, invocation=invocation)
    except (ValueError, OSError) as error:
        print(f"Error reading configuration: {error}", file=sys.stderr)
        return 1
    args = parser.parse_args(invocation)
    if args.command == "prevent-sync-problems":
        args.command = "dictionary"
    args.invocation = invocation
    supplied = {value.split("=", 1)[0] for value in invocation if value.startswith("--")}
    if args.command == "assess-translation":
        if "--context" in supplied:
            args.context_file = None
        elif "--context-file" in supplied:
            args.context = None
    if args.command in ("transcribe", "diarize") and "--diarization-device" not in supplied:
        if "--device" in supplied or (args.command == "diarize" and args.device is not None):
            args.diarization_device = args.device
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)
    try:
        from .dependencies import ensure_dependencies

        if hasattr(args, "range_from"):
            requested_range(args)

        if getattr(args, "list_backends", False):
            from .backend_registry import read_config

            for name, entry in sorted(read_config(args.config_path).get("backends", {}).get(args.command, {}).items()):
                print(f"{name}: {entry['adapter']}")
            if args.shutdown_on_success is not None:
                from .shutdown import schedule_shutdown
                print(f"Scheduling system shutdown in {args.shutdown_on_success} seconds.", file=sys.stderr, flush=True)
                schedule_shutdown(args.shutdown_on_success)
            return 0

        if args.command == "transcribe":
            from .models import model_config
            from .language_support import check_transcription_language

            args.resolved_model = model_config(args.command, args.config_path, backend=args.backend)
            check_transcription_language(args.resolved_model, args.language)
            if args.model_path is None:
                args.model_path = Path(args.resolved_model["directory"])
        if args.command in ("transcribe", "translate", "synthesize") and not args.list_backend_options and args.input is None:
            raise ValueError("--input is required unless --list-backend-options is used")
        if args.command == "dictionary" and args.input is None:
            raise ValueError("dictionary requires --input PATH.")
        if args.command == "prepare-speech" and args.input is None:
            raise ValueError("prepare-speech requires --input PATH.")
        if args.command not in ("correct-visual-text", "review-translation", "assess-translation", "mirror-config", "review-video-text", "translate-video-text", "group-similar-frames", "harmonize-video-text", "translate", "run", "prepare-speech", "dictionary", "synthesize", "sync-srt-to-json", "review-transcript", "validate-config"):
            ensure_dependencies(args)
        status = run(args, parser)
        if status == 0 and args.shutdown_on_success is not None:
            from .shutdown import schedule_shutdown
            print(f"Scheduling system shutdown in {args.shutdown_on_success} seconds.", file=sys.stderr, flush=True)
            schedule_shutdown(args.shutdown_on_success)
        return status
    except OperationCancelled as error:
        print(str(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nOperation interrupted.", file=sys.stderr)
        return 130
    except ImportError as error:
        from .dependencies import operation_packages, format_command, pause_on_error

        active = getattr(args, "active_command", args.command)
        selected = (getattr(args, "transcription_backend", None) if active == "transcribe" and args.command == "run"
                    else getattr(args, "ocr_backend", None) if active == "ocr" and args.command == "translate-video-text"
                    else getattr(args, "translation_backend", None) if active == "translate" and args.command == "translate-video-text"
                    else getattr(args, "translation_backend", None) if active == "translate" and args.command == "run"
                    else getattr(args, "resolved_model", {}).get("backend") or getattr(args, "backend", None))
        packages = operation_packages(active, selected, getattr(args, "config_path", None))
        if active == "mux" and getattr(args, "with_text", None) is not None:
            packages.update(operation_packages("translate-video-text", config_path=getattr(args, "config_path", None)))
        command = format_command([sys.executable, "-m", "pip", "install",
                                  *(item[1] for item in packages.values())])
        print(f"Dependency could not be loaded: {failure_message(args, error)}.\nRepair dependencies with:\n{command}", file=sys.stderr)
        print_cpu_fallback(args, error)
        if args.verbose:
            logging.exception("Dependency loading failed")
        pause_on_error(getattr(args, "pause_on_error", "auto"))
        return 1
    except Exception as error:
        print(f"Error: {failure_message(args, error)}", file=sys.stderr)
        if getattr(args, "active_device", getattr(args, "device", None)) == "cuda" and (
            "out of memory" in str(error).lower() or "cuda_error_out_of_memory" in str(error).lower()
        ):
            print("GPU memory is exhausted. Close other GPU applications, reduce the translation "
                  "--batch-size, or select CPU for the affected operation. Transcription can also "
                  "use --compute-type int8_float16.",
                  file=sys.stderr)
        print_cpu_fallback(args, error)
        if args.verbose:
            logging.exception("Operation failed")
        from .dependencies import pause_on_error

        pause_on_error(getattr(args, "pause_on_error", "auto"))
        return 1
