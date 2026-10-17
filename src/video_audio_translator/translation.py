"""Translate canonical transcripts, retaining their source and approximate timeline."""

import hashlib
import json
import math
import re
import sys
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from . import __version__
from .backends.marian import MarianBackend
from .options import describe_type, parse_options
from .output import check_outputs, output_paths, write_outputs


def load_transcript(path: Path) -> dict:
    def reject_constant(value):
        raise ValueError(f"Input transcript contains a nonstandard JSON number: {value}")

    document = json.loads(path.read_text(encoding="utf-8-sig"), parse_constant=reject_constant)
    if not isinstance(document, dict) or document.get("schema_version") != "1.0":
        raise ValueError("Translation requires a schema_version 1.0 JSON transcript from transcribe.")
    from .models import normalize_language

    if not isinstance(document.get("language"), str):
        raise ValueError("The transcript must specify its source language.")
    normalize_language(document["language"])
    segments = document.get("segments")
    if not isinstance(segments, list):
        raise ValueError("Transcript segments must be a list.")
    seen = set()
    previous_start = -1
    for segment in segments:
        if not isinstance(segment, dict) or not isinstance(segment.get("text"), str):
            raise ValueError("Each transcript segment must have text and timing information.")
        identifier = segment.get("id")
        if not isinstance(identifier, str) or not identifier or identifier in seen:
            raise ValueError("Transcript segment IDs must be nonempty, unique strings.")
        seen.add(identifier)
        start, end = segment.get("start"), segment.get("end")
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in (start, end)):
            raise ValueError(f"Invalid source timing for {identifier}.")
        if start < previous_start or start < 0 or end < start:
            raise ValueError(f"Source segments must have valid chronological timing: {identifier}.")
        previous_start = start
    return document


def default_output(input_path: Path, source_language: str, target_language: str) -> Path:
    stem = re.sub(r"\." + re.escape(source_language) + r"$", "", input_path.stem, flags=re.IGNORECASE)
    return input_path.parent / f"{stem}.{target_language}.json"


def source_pieces(segment: dict, backend):
    text = segment["text"].strip()
    if not text:
        return
    limit = backend.settings["max_input_tokens"]
    chunks = []
    current = []
    for word in text.split():
        candidate = " ".join([*current, word])
        if backend.token_count(candidate) > limit:
            if not current:
                raise ValueError(f"A single word in {segment['id']} exceeds max_input_tokens.")
            chunks.append(" ".join(current))
            current = [word]
            if backend.token_count(word) > limit:
                raise ValueError(f"A single word in {segment['id']} exceeds max_input_tokens.")
        else:
            current.append(word)
    if current:
        chunks.append(" ".join(current))
    total = sum(len(chunk) for chunk in chunks)
    offset = 0
    duration = segment["end"] - segment["start"]
    for chunk in chunks:
        start = segment["start"] + duration * offset / total
        offset += len(chunk)
        yield {
            "start": start, "end": segment["start"] + duration * offset / total,
            "source_text": chunk, "source_segment_ids": [segment["id"]],
            "speaker_id": segment.get("speaker_id", "narrator"),
            "timing_approximate": len(chunks) > 1,
        }


def translation_units(segments: list[dict], backend) -> list[dict]:
    units = []
    current = None
    for segment in segments:
        for piece in source_pieces(segment, backend):
            if current:
                text = current["source_text"] + " " + piece["source_text"]
                if (current["speaker_id"] != piece["speaker_id"]
                        or piece["start"] - current["end"] > 2
                        or re.search(r'[.!?]["\u201c\u201d\u00ab\u00bb]*$', current["source_text"])
                        or backend.token_count(text) > backend.settings["max_input_tokens"]):
                    units.append(current)
                    current = None
            if current is None:
                current = dict(piece)
            else:
                current["source_text"] += " " + piece["source_text"]
                current["end"] = max(current["end"], piece["end"])
                current["source_segment_ids"] = list(dict.fromkeys(
                    current["source_segment_ids"] + piece["source_segment_ids"]))
                current["timing_approximate"] |= piece["timing_approximate"]
    if current:
        units.append(current)
    return units


def run_translation(args) -> int:
    if args.device not in ("cpu", "cuda"):
        raise ValueError("Translation supports --device cpu or --device cuda.")
    if args.list_backend_options:
        for name, spec in sorted(MarianBackend.options.items()):
            print(f"{name} ({spec.target}): {describe_type(spec.annotation)}; default={spec.default!r}")
        return 0
    input_path = args.input.expanduser().resolve()
    document = load_transcript(input_path)
    from .models import model_config, normalize_language

    source_language = normalize_language(document["language"])
    if args.source_language and normalize_language(args.source_language) != source_language:
        raise ValueError("--source-language disagrees with the language stored in the transcript.")
    target_language = normalize_language(args.target_language)
    args.resolved_model = model_config("translate", args.models_config, source_language, target_language)
    if args.model_path is None:
        args.model_path = Path(args.resolved_model["directory"])
    model_path = args.model_path.expanduser().resolve()
    paths = output_paths((args.output or default_output(input_path, source_language, target_language)).expanduser().resolve())
    check_outputs(paths, input_path, model_path, args.overwrite)
    if args.batch_size <= 0:
        raise ValueError("--batch-size must be greater than zero.")
    options = parse_options(args.backend_option, MarianBackend.options)
    from .models import ensure_model

    ensure_model(args)
    MarianBackend.validate_model(model_path)
    from .dependencies import ensure_dependencies

    ensure_dependencies(args)
    started = time.monotonic()
    print(f"Loading local {source_language}-to-{target_language} model on {args.device}: {model_path}",
          file=sys.stderr, flush=True)
    backend = MarianBackend(model_path, options, target_prefix=args.resolved_model.get("target_prefix", ""),
                            device=args.device)
    units = translation_units(document["segments"], backend)
    from .checkpoints import TranslationCheckpoint, file_identity

    checkpoint_path = paths[0].with_suffix(".partial.jsonl")
    if checkpoint_path == input_path or checkpoint_path.is_relative_to(model_path):
        raise ValueError(f"Checkpoint must not replace the input or a model file: {checkpoint_path}")
    signature = {
        "task": "translate", "application_version": __version__, "backend": "marian",
        "input": file_identity(input_path), "input_sha256": hashlib.sha256(input_path.read_bytes()).hexdigest(),
        "model": [file_identity(path) for path in sorted(model_path.iterdir())
                  if path.is_file() and path.suffix.lower() in (".json", ".spm", ".bin", ".safetensors")],
        "repository": args.resolved_model["repository"], "revision": args.resolved_model["revision"],
        "source_language": source_language, "target_language": target_language,
        "target_prefix": backend.target_prefix, "backend_options": backend.settings,
        "batch_size": args.batch_size, "device": args.device,
        "runtime": {name: version(name) for name in ("torch", "transformers", "sentencepiece", "sacremoses")},
        "units_count": len(units),
        "units_sha256": hashlib.sha256(json.dumps(units, ensure_ascii=False, sort_keys=True,
                                                   allow_nan=False).encode("utf-8")).hexdigest(),
    }
    checkpoint = TranslationCheckpoint(checkpoint_path, signature, units, resume=args.resume)
    translated = checkpoint.segments
    resumed_units = len(translated)
    print(f"Translation checkpoint: {checkpoint_path}", file=sys.stderr, flush=True)
    if resumed_units:
        print(f"Resuming translation: reusing {resumed_units}/{len(units)} completed units.",
              file=sys.stderr, flush=True)
    try:
        for offset in range(resumed_units, len(units), args.batch_size):
            batch = units[offset:offset + args.batch_size]
            texts = backend.translate_batch([unit["source_text"] for unit in batch])
            if len(texts) != len(batch):
                raise ValueError("Translation backend returned the wrong number of results.")
            completed = [{"id": f"translation-{offset + index + 1:06d}", **unit,
                          "text": text, "words": []}
                         for index, (unit, text) in enumerate(zip(batch, texts))]
            # Validate completed batches immediately; disk writes are buffered
            # to the wall-clock checkpoint interval.
            checkpoint.add_batch(completed)
            print(f"  {len(translated) / len(units):6.1%} | translated {len(translated)}/{len(units)} units | "
                  f"elapsed {time.monotonic() - started:.0f}s", file=sys.stderr, flush=True)
        checkpoint.finish()
    except BaseException:
        checkpoint.preserve_pending()
        print(f"\nSaved translation remains at:\n{checkpoint_path}\n"
              "Rerun the same translation command to resume. In run, skip earlier completed stages.",
              file=sys.stderr, flush=True)
        raise
    output = {
        "schema_version": "1.0", "created_at": datetime.now(timezone.utc).isoformat(),
        "language": target_language, "source_language": source_language,
        "timestamp_unit": "seconds", "timestamp_origin": document.get("timestamp_origin"),
        "source": document.get("source"), "speakers": document.get("speakers", []),
        "original_transcription": document,
        "processing": {
            "task": "translate", "backend": "marian", "device": args.device,
            "gpu": getattr(args, "gpu_info", None),
            "application_version": __version__, "model_path": str(model_path),
            "repository": args.resolved_model["repository"], "revision": args.resolved_model["revision"],
            "target_prefix": args.resolved_model.get("target_prefix", ""),
            "transformers_version": version("transformers"), "torch_version": version("torch"),
            "input_transcript": str(input_path), "backend_options": backend.settings,
            "resumed_units": resumed_units,
            "batch_size": args.batch_size, "elapsed_seconds": round(time.monotonic() - started, 3),
        },
        "segments": translated, "text": " ".join(segment["text"] for segment in translated),
    }
    try:
        write_outputs(output, paths, args.overwrite)
    except BaseException:
        print(f"Translation checkpoint retained at {checkpoint_path}.", file=sys.stderr, flush=True)
        raise
    try:
        checkpoint_path.unlink()
    except OSError as error:
        print(f"Warning: outputs were saved, but checkpoint cleanup failed: {error}", file=sys.stderr)
    if args.device == "cuda":
        # Release PyTorch's cached VRAM before a subsequent ONNX synthesis stage.
        del backend
        import torch

        torch.cuda.empty_cache()
    print(f"Wrote {len(translated)} translated units:\n{paths[0]}\n{paths[1]}")
    args.result_json = paths[0]
    return 0
