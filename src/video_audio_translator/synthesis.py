"""Synthesize timed JSON transcripts into FLAC clips and AAC/M4A narration."""

import hashlib
import json
import math
import os
import re
import sys
import tempfile
import wave
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from .audio_encoding import AudioWriter, narration_bit_rate
from .backends.kokoro import SYNTHESIS_BACKENDS
from .models import ensure_model, model_config, normalize_language
from .options import describe_type, parse_options
from .output import check_outputs
from .translation import load_transcript


def resolve_synthesis(args, language: str) -> tuple[dict, type, str, dict]:
    config = model_config("synthesize", args.models_config, synth_model=args.synth_model)
    name = config["name"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("Synthesis model names must contain only letters, numbers, underscores or hyphens.")
    backend = SYNTHESIS_BACKENDS.get(config.get("backend"))
    if backend is None:
        raise ValueError(f"Synthesis backend {config.get('backend')!r} is not implemented. "
                         "Adding a new engine requires an adapter as well as model configuration.")
    supported = config.get("languages", {})
    language_settings = supported.get(normalize_language(language))
    if not language_settings:
        raise ValueError(f"Synthesis model {name!r} does not support language {language!r} in this adapter. "
                         f"Supported languages: {', '.join(supported)}. "
                         "Select a compatible --synth-model; Russian requires another backend.")
    voice = args.voice or language_settings["default_voice"]
    voice = config.get("voice_aliases", {}).get(voice.lower(), voice.lower())
    if not re.fullmatch(r"[a-z0-9_]+", voice):
        raise ValueError("Invalid voice ID; use an ID such as am_liam or the alias liam.")
    if not any(voice.startswith(prefix) for prefix in language_settings["voice_prefixes"]):
        raise ValueError(f"Voice {voice!r} is incompatible with language {language!r}.")
    return config, backend, voice, language_settings


def group_passages(segments: list[dict]) -> list[dict]:
    passages = []
    current = None
    for segment in segments:
        text = segment["text"].strip()
        if not text:
            continue
        if current and (segment.get("speaker_id", "narrator") != current["speaker_id"]
                        or segment["start"] - current["end"] > 1.5
                        or len((current["text"] + " " + text).split()) > 120):
            passages.append(current)
            current = None
        if current is None:
            current = {"start": segment["start"], "end": segment["end"], "text": text,
                       "speaker_id": segment.get("speaker_id", "narrator"),
                       "source_segment_ids": [segment["id"]]}
        else:
            current["text"] += " " + text
            current["end"] = max(current["end"], segment["end"])
            current["source_segment_ids"].append(segment["id"])
        if len(current["text"].split()) >= 80 and re.search(r'[.!?]["\u201d]*$', current["text"]):
            passages.append(current)
            current = None
    if current:
        passages.append(current)
    return passages


def validate_synthesis_parameters(args) -> None:
    if not math.isfinite(args.speed) or not 0.5 <= args.speed <= 2:
        raise ValueError("--speed must be between 0.5 and 2.0.")
    if not math.isfinite(args.max_drift) or args.max_drift < 0:
        raise ValueError("--max-drift must be a nonnegative number of seconds.")
    if args.max_segments is not None and args.max_segments <= 0:
        raise ValueError("--max-segments must be greater than zero.")


def synthesis_options(backend_class: type, raw_options: list[str]) -> dict:
    settings = {name: spec.default for name, spec in backend_class.options.items()}
    settings.update(parse_options(raw_options, backend_class.options))
    if any(settings.get(key, 0) < 0 for key in ("sentence_pause", "clause_pause")):
        raise ValueError("Pause lengths must be nonnegative.")
    return settings


def synthesis_paths(input_path: Path, output: Path | None, model: str, voice: str,
                    preview: bool) -> tuple[Path, Path]:
    if output is None:
        suffix = ".preview" if preview else ""
        output = input_path.parent / f"{input_path.stem}.{model}.{voice}{suffix}"
    else:
        output = output.expanduser().resolve()
    stem = re.sub(r"\.(m4a|wav|json)$", "", output.name, flags=re.IGNORECASE)
    return output.with_name(stem + ".m4a"), output.with_name(stem + ".json")


def publish(temporary: Path, target: Path, overwrite: bool) -> None:
    if overwrite:
        os.replace(temporary, target)
    else:
        os.link(temporary, target)
        temporary.unlink()


def temporary_path(target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp",
                                     delete=False) as handle:
        return Path(handle.name)


def read_clip(path: Path, sample_rate: int) -> bytes:
    if path.suffix.lower() == ".flac":
        import av

        with av.open(str(path)) as container:
            stream = container.streams.audio[0]
            if (stream.codec_context.name != "flac" or stream.codec_context.sample_rate != sample_rate
                    or len(stream.codec_context.layout.channels) != 1):
                raise ValueError("Cached clip format does not match the synthesis backend.")
            resampler = av.AudioResampler(format="s16", layout="mono", rate=sample_rate)
            chunks = []
            for frame in container.decode(stream):
                for converted in resampler.resample(frame):
                    chunks.append(converted.to_ndarray().astype("<i2", copy=False).tobytes())
            for converted in resampler.resample(None):
                chunks.append(converted.to_ndarray().astype("<i2", copy=False).tobytes())
            pcm = b"".join(chunks)
            if not pcm:
                raise ValueError("Cached audio clip is empty.")
            if stream.duration is not None and stream.time_base is not None:
                expected_samples = round(stream.duration * stream.time_base * sample_rate)
                if len(pcm) // 2 != expected_samples:
                    raise ValueError("Cached audio clip is incomplete.")
            return pcm
    # Read earlier WAV caches so existing completed work can be reused.
    with wave.open(str(path), "rb") as handle:
        if (handle.getnchannels(), handle.getsampwidth(), handle.getframerate()) != (1, 2, sample_rate):
            raise ValueError("Cached clip format does not match the synthesis backend.")
        count = handle.getnframes()
        pcm = handle.readframes(count)
        if not count or len(pcm) != count * 2:
            raise ValueError("Cached audio clip is empty or incomplete.")
        return pcm


def save_clip(path: Path, pcm: bytes, sample_rate: int) -> None:
    temporary = temporary_path(path)
    try:
        with AudioWriter(temporary, sample_rate, codec="flac") as handle:
            handle.writeframesraw(pcm)
        publish(temporary, path, overwrite=True)
    finally:
        temporary.unlink(missing_ok=True)


def write_silence(handle, frames: int) -> None:
    while frames > 0:
        count = min(frames, 24000)
        handle.writeframesraw(b"\x00\x00" * count)
        frames -= count


def run_synthesis(args) -> int:
    if args.device not in ("cpu", "cuda"):
        raise ValueError("Synthesis supports --device cpu or --device cuda.")
    if args.list_backend_options:
        config = model_config("synthesize", args.models_config, synth_model=args.synth_model)
        backend = SYNTHESIS_BACKENDS.get(config.get("backend"))
        if backend is None:
            raise ValueError(f"Synthesis backend {config.get('backend')!r} is not implemented.")
        for name, spec in sorted(backend.options.items()):
            print(f"{name}: {describe_type(spec.annotation)}; default={spec.default!r}")
        return 0
    input_path = args.input.expanduser().resolve()
    document = load_transcript(input_path)
    bit_rate, bit_rate_source = narration_bit_rate(document, args.audio_bitrate)
    config, backend_class, voice, language_settings = resolve_synthesis(args, document["language"])
    validate_synthesis_parameters(args)
    settings = synthesis_options(backend_class, args.backend_option)
    args.resolved_model = config
    args.model_path = args.model_path or Path(config["directory"])
    model_path = args.model_path.expanduser().resolve()
    paths = synthesis_paths(input_path, args.output, config["name"], voice, args.max_segments is not None)
    check_outputs(paths, input_path, model_path, args.overwrite)
    segments = document["segments"][:args.max_segments]
    passages = group_passages(segments)
    if not passages:
        raise ValueError("The transcript has no nonempty segments to synthesize.")
    ensure_model(args)
    from .dependencies import ensure_dependencies

    ensure_dependencies(args)
    import av
    import numpy as np

    sample_rate = backend_class.sample_rate
    def runtime_version(name: str) -> str:
        from importlib.metadata import PackageNotFoundError

        try:
            return version(name)
        except PackageNotFoundError:
            if name == "onnxruntime":
                return version("onnxruntime-gpu")
            raise
    cache_dir = paths[0].parent / (paths[0].stem + ".clips")
    cache_dir.mkdir(parents=True, exist_ok=True)
    model_signature = [(name, (model_path / name).stat().st_size, (model_path / name).stat().st_mtime_ns)
                       for name in config["files"] if not name.endswith(".md")]
    signature = {"backend": config["backend"], "model": str(model_path), "model_files": model_signature,
                 "runtime": {name: runtime_version(name) for name in backend_class.runtime_distributions},
                 "device": args.device,
                 "language": document["language"],
                 "phonemizer": language_settings["phonemizer"], "voice": voice,
                 "speed": args.speed, "settings": settings, "cache_version": 1}
    engine = None
    temporary_audio = temporary_path(paths[0])
    temporary_json = None
    records = []
    position = 0
    try:
        print(f"Encoding AAC/M4A at {bit_rate / 1000:g} kb/s ({bit_rate_source}).",
              file=sys.stderr, flush=True)
        with AudioWriter(temporary_audio, sample_rate, codec="aac", bit_rate=bit_rate) as output:
            for index, passage in enumerate(passages, 1):
                key = hashlib.sha256(json.dumps({**signature, "text": passage["text"]},
                                                sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                clip = cache_dir / (key + ".flac")
                legacy_clip = cache_dir / (key + ".wav")
                pcm = None
                reused = False
                cached_clip = clip if clip.is_file() else legacy_clip
                if args.resume and cached_clip.is_file():
                    try:
                        pcm = read_clip(cached_clip, sample_rate)
                        reused = True
                    except (OSError, ValueError, EOFError, wave.Error, av.error.FFmpegError):
                        print(f"Cached clip {index} is invalid; regenerating it.", file=sys.stderr)
                    if reused and cached_clip == legacy_clip:
                        save_clip(clip, pcm, sample_rate)
                if pcm is None:
                    if engine is None:
                        print(f"Loading {config['name']} on {args.device} with voice {voice}...", file=sys.stderr, flush=True)
                        engine = backend_class(model_path, voice, language_settings, args.speed, settings,
                                               device=args.device)
                    audio = np.asarray(engine.synthesize(passage["text"]), dtype=np.float32)
                    if audio.ndim != 1 or not len(audio) or not np.isfinite(audio).all():
                        raise ValueError(f"Synthesis returned empty or invalid audio for passage {index}.")
                    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
                    save_clip(clip, pcm, sample_rate)
                requested_start = round(passage["start"] * sample_rate) if args.timing == "aligned" else 0
                start = max(requested_start, position + (round(0.15 * sample_rate) if records else 0))
                write_silence(output, start - position)
                output.writeframesraw(pcm)
                position = start + len(pcm) // 2
                drift = start / sample_rate - passage["start"]
                if args.timing == "aligned" and drift > args.max_drift:
                    print(f"Warning: passage {index} starts {drift:.1f}s late; all speech is preserved.",
                          file=sys.stderr, flush=True)
                records.append({"id": f"speech-{index:06d}", "text": passage["text"],
                                "source_segment_ids": passage["source_segment_ids"],
                                "source_start": passage["start"], "source_end": passage["end"],
                                "start": start / sample_rate, "end": position / sample_rate,
                                "start_drift_seconds": drift, "clip": str(clip), "reused": reused})
                print(f"  {index / len(passages):6.1%} | passage {index}/{len(passages)} | "
                      f"{'cached' if reused else 'generated'} | {len(pcm) / 2 / sample_rate:.1f}s audio",
                      file=sys.stderr, flush=True)
            source_duration = (document.get("source") or {}).get("duration_seconds", segments[-1]["end"])
            if type(source_duration) not in (int, float) or not math.isfinite(source_duration) or source_duration < 0:
                source_duration = segments[-1]["end"]
            desired_end = (segments[-1]["end"] if args.max_segments is not None else source_duration)
            if args.timing == "aligned":
                final_frames = max(position, round(desired_end * sample_rate))
                write_silence(output, final_frames - position)
                position = final_frames
                if position / sample_rate > desired_end + args.max_drift:
                    print(f"Warning: narration extends {position / sample_rate - desired_end:.1f}s "
                          "beyond the source window; speech has not been truncated.", file=sys.stderr)
        report = {"schema_version": "1.0", "task": "synthesize",
                  "created_at": datetime.now(timezone.utc).isoformat(), "input_transcript": str(input_path),
                  "language": document["language"], "synth_model": config["name"], "voice": voice,
                  "device": args.device, "gpu": getattr(args, "gpu_info", None),
                  "source": document.get("source"),
                  "encoding": {"codec": "aac", "container": "m4a", "bit_rate_bps": bit_rate,
                               "bit_rate_source": bit_rate_source, "clip_codec": "flac"},
                  "sample_rate_hz": sample_rate, "speed": args.speed,
                  "timing": args.timing, "preview": args.max_segments is not None,
                  "duration_seconds": position / sample_rate, "audio_path": str(paths[0]),
                  "processing": signature, "segments": records}
        temporary_json = temporary_path(paths[1])
        temporary_json.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                                  encoding="utf-8")
        publish(temporary_audio, paths[0], args.overwrite)
        publish(temporary_json, paths[1], args.overwrite)
    finally:
        temporary_audio.unlink(missing_ok=True)
        if temporary_json:
            temporary_json.unlink(missing_ok=True)
    args.result_audio, args.result_json = paths
    print(f"Wrote narration:\n{paths[0]}\nTiming report:\n{paths[1]}")
    return 0
