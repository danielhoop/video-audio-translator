"""Opt-in local speaker detection and timestamp-based transcript attribution."""

import bisect
import copy
import math
import os
import subprocess
import sys
import tempfile
import time
import wave
from argparse import Namespace
from pathlib import Path

from .diarization_runtime import ensure_runtime
from .models import ensure_model, model_config, model_filenames
from .stage_warnings import warning_stage
from .output import check_outputs, output_paths, write_outputs, output_in_directory
from .gpu_errors import gpu_call


def runtime_environment(runtime: Path) -> dict:
    environment = os.environ.copy()
    root = runtime.parent.parent
    paths = [str(root / "bin"), str(root / "lib"), str(root / "lib64")]
    variable = "PATH" if os.name == "nt" else "LD_LIBRARY_PATH"
    environment[variable] = os.pathsep.join(paths + [environment.get(variable, "")])
    environment["HF_HUB_OFFLINE"] = "1"
    return environment


def prepare_diarization(args) -> dict:
    cached = getattr(args, "diarization_setup", None)
    if cached is not None:
        return cached
    config = model_config("diarize", args.config_path)
    if config.get("backend") != "nemo-speech-cpp":
        raise ValueError("This diarization adapter requires the nemo-speech-cpp backend.")
    directory = (args.diarization_model_path or Path(config["directory"])).expanduser().resolve()
    setup = Namespace(command="diarize", config_path=args.config_path, resolved_model=config,
                      model_path=directory, auto_install=args.auto_install)
    ensure_model(setup)
    weights = [name for name in model_filenames(config) if name.lower().endswith(".gguf")]
    if len(weights) != 1:
        raise ValueError("Diarization config must specify exactly one GGUF model file.")
    runtime = gpu_call(args, ensure_runtime, args, config, operation="diarize")
    try:
        check = subprocess.run([str(runtime), "--version"], capture_output=True, text=True,
                               errors="replace", check=False, timeout=30, env=runtime_environment(runtime))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f"Cannot start diarization runtime {runtime}: {error}. "
                           "Install the matching native runtime libraries, or select --diarization-device cpu.") from error
    if check.returncode:
        raise RuntimeError(f"Diarization runtime failed to start (exit {check.returncode}): "
                           f"{check.stderr.strip() or check.stdout.strip()}\n"
                           "Try --diarization-device cpu or provide a working --diarization-runtime-path. "
                           "On Windows, a missing MSVC runtime can be installed with: "
                           "winget install --id Microsoft.VCRedist.2015+.x64 -e")
    args.diarization_setup = {"config": config, "directory": directory, "model": directory / weights[0],
                              "runtime": runtime, "version": check.stdout.strip() or check.stderr.strip()}
    return args.diarization_setup


def parse_turns(path: Path, duration: float) -> list[dict]:
    turns = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        fields = line.split()
        if len(fields) < 8 or fields[0] != "SPEAKER":
            raise ValueError("Diarization runtime returned an invalid RTTM record.")
        start, length = float(fields[3]), float(fields[4])
        if not math.isfinite(start) or not math.isfinite(length) or start < 0 or length < 0:
            raise ValueError("Diarization runtime returned invalid speaker timestamps.")
        end = min(duration, start + length)
        if end > start:
            turns.append({"start": start, "end": end, "speaker_id": fields[7]})
    turns.sort(key=lambda turn: (turn["start"], turn["speaker_id"]))
    labels = {}
    for turn in turns:
        label = turn["speaker_id"]
        if label not in labels:
            labels[label] = len(labels)
        turn["speaker_id"] = labels[label]
    if len(labels) > 8:
        raise ValueError("Nemotron-3 diarization returned more than its supported eight speakers.")
    return turns


def detect_turns(audio, args, folder: Path) -> tuple[list[dict], dict]:
    import numpy as np

    setup = prepare_diarization(args)
    folder.mkdir(parents=True, exist_ok=True)
    began = time.monotonic()
    with tempfile.TemporaryDirectory(dir=folder, prefix=".diarize-") as temporary:
        staging = Path(temporary).resolve()
        if not staging.is_relative_to(folder.resolve()):
            raise ValueError("Diarization staging directory escaped its configured parent.")
        # The pinned native CLI accepts WAV. This temporary decoded stream is
        # removed after inference; persistent synthesis clips still use FLAC.
        wav = staging / "audio.wav"
        with wave.open(str(wav), "wb") as output:
            output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            for offset in range(0, len(audio), 16000 * 30):
                pcm = (np.clip(audio[offset:offset + 16000 * 30], -1, 1) * 32767).astype("<i2")
                output.writeframesraw(pcm.tobytes())
        rttm = staging / "speakers.rttm"
        device = "cuda:0" if args.diarization_device == "cuda" else "cpu"
        command = [str(setup["runtime"]), "diarize", str(wav), "--model", str(setup["model"]),
                   "--device", device, "--preset", "v3-offline", "--format", "rttm", "--output", str(rttm)]
        environment = runtime_environment(setup["runtime"])
        print(f"Detecting speakers with Nemotron-3 on {device}...", file=sys.stderr, flush=True)
        process = subprocess.Popen(command, env=environment, stdout=sys.stderr, stderr=sys.stderr)
        try:
            code = process.wait()
        except BaseException:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            raise
        if code or not rttm.is_file():
            raise RuntimeError(f"Nemotron diarization failed (exit {code}). "
                               "The recognition checkpoint is preserved. Review the native runtime output above; "
                               "use --diarization-device cpu for explicit CPU execution.")
        turns = parse_turns(rttm, len(audio) / 16000)
    return turns, {"backend": "nemo-speech-cpp", "repository": setup["config"].get("repository"),
                   "revision": setup["config"].get("revision"), "model_path": str(setup["model"]),
                   "runtime_path": str(setup["runtime"]), "runtime_version": setup["version"],
                   "device": args.diarization_device, "elapsed_seconds": round(time.monotonic() - began, 3)}


def assign_speakers(document: dict, turns: list[dict]) -> dict:
    """Attribute complete words; retain unsplittable text with an approximation flag."""
    if not turns and any(segment["text"].strip() for segment in document["segments"]):
        raise ValueError("No speaker turns were detected for the recognized speech; transcript was not relabeled.")
    result = copy.deepcopy(document)
    starts = [turn["start"] for turn in turns]
    prefix_ends = []
    end = 0.0
    for turn in turns:
        end = max(end, turn["end"])
        prefix_ends.append(end)

    def assign(start, end):
        candidates = turns[bisect.bisect_right(prefix_ends, start):bisect.bisect_left(starts, end)]
        scores = {}
        for turn in candidates:
            overlap = min(end, turn["end"]) - max(start, turn["start"])
            if overlap > 0:
                speaker = turn["speaker_id"]
                scores[speaker] = scores.get(speaker, 0) + overlap
        simultaneous = any(a["speaker_id"] != b["speaker_id"] and
                           min(end, a["end"], b["end"]) > max(start, a["start"], b["start"])
                           for index, a in enumerate(candidates) for b in candidates[index + 1:])
        if scores:
            return min(scores, key=lambda speaker: (-scores[speaker], speaker)), False, simultaneous
        if not turns:
            return None, True, False
        middle = (start + end) / 2
        nearest = min(turns, key=lambda turn: max(turn["start"] - middle, middle - turn["end"], 0))
        return nearest["speaker_id"], True, False

    segments = []
    approximate = overlaps = 0
    for original in result["segments"]:
        words = original.get("words") or []
        can_split = words and "".join(word["text"] for word in words).split() == original["text"].split()
        groups = []
        if can_split:
            for word in words:
                speaker, guessed, overlap = assign(word["start"], word["end"])
                word["speaker_id"] = speaker
                if not groups or groups[-1]["speaker_id"] != speaker:
                    groups.append({"speaker_id": speaker, "words": [], "approximate": False, "overlap": False})
                groups[-1]["words"].append(word)
                groups[-1]["approximate"] |= guessed
                groups[-1]["overlap"] |= overlap
        else:
            speaker, _, overlap = assign(original["start"], original["end"])
            for word in words:
                word["speaker_id"] = speaker
            groups = [{"speaker_id": speaker, "words": words, "approximate": True, "overlap": overlap}]
        for group in groups:
            segment = dict(original)
            segment.update({"id": f"segment-{len(segments) + 1:06d}", "speaker_id": group["speaker_id"],
                            "recognition_segment_id": original["id"], "words": group["words"],
                            "speaker_assignment_approximate": group["approximate"],
                            "overlapping_speech": group["overlap"]})
            if can_split:
                segment.update({"start": group["words"][0]["start"], "end": group["words"][-1]["end"],
                                "text": "".join(word["text"] for word in group["words"]).strip()})
            approximate += int(group["approximate"])
            overlaps += int(group["overlap"])
            segments.append(segment)
    result["segments"] = segments
    result["text"] = " ".join(segment["text"] for segment in segments)
    result["speakers"] = [{"id": speaker, "label": f"Speaker {speaker}", "assignment": "automatic_diarization"}
                          for speaker in sorted({turn["speaker_id"] for turn in turns})]
    result["diarization"] = {"turns": turns, "speaker_count": len(result["speakers"]),
                            "approximate_segments": approximate, "overlapping_segments": overlaps}
    if approximate or overlaps:
        print(f"Speaker assignment: {approximate} approximate segment(s), {overlaps} with overlapping speech. "
              "Review speaker IDs before synthesis; overlapping speakers are synthesized sequentially.", file=sys.stderr)
    return result


def annotate_transcript(document: dict, audio, args, folder: Path) -> dict:
    turns, metadata = gpu_call(args, detect_turns, audio, args, folder, operation="diarize")
    result = assign_speakers(document, turns)
    result.setdefault("processing", {})["diarization"] = metadata
    print(f"Detected {len(result['speakers'])} speaker(s), numbered from 0.", file=sys.stderr, flush=True)
    return result


@warning_stage('diarize')
def run_diarization(args) -> int:
    from .media import decode_audio
    from .translation import load_transcript

    input_path = args.input.expanduser().resolve()
    document = load_transcript(input_path)
    source = document.get("source") or {}
    media = args.media or (Path(source["path"]) if source.get("path") else None)
    if media is None:
        raise ValueError("Transcript has no source media path; provide --media.")
    media = media.expanduser().resolve()
    stream = args.audio_stream if args.audio_stream is not None else source.get("audio_stream", 0)
    if type(stream) is not int or stream < 0:
        raise ValueError("--audio-stream must be a nonnegative integer.")
    setup = prepare_diarization(args)
    from .artifact_naming import derived_stem

    paths = output_paths((output_in_directory(args.output, input_path.with_name(derived_stem(input_path.stem, "transcript.diarized", source, document["language"]) + ".json"))).expanduser().resolve())
    args.overwrite = check_outputs(paths, input_path, setup["directory"], args.overwrite)
    if media in paths:
        raise ValueError("Diarization output must not replace its source media.")
    audio_metadata = {}
    audio = decode_audio(media, stream, metadata=audio_metadata)
    if source.get("time_range"):
        selection = source["time_range"]
        audio = audio[round(selection["start"] * 16000):round(selection["end"] * 16000)]
    document["source"] = {**source, **audio_metadata, "path": str(media), "audio_stream": stream,
                          "duration_seconds": len(audio) / 16000}
    result = annotate_transcript(document, audio, args, paths[0].parent)
    write_outputs(result, paths, args.overwrite)
    args.result_json = paths[0]
    print(f"Wrote transcript with speakers:\n{paths[0]}\n{paths[1]}")
    return 0
