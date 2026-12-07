"""Translate canonical transcripts, retaining their source and approximate timeline."""

from .parallel_translation import validate_threads, translate_blocks, remove_block_journals, remove_translation_journals
from .translation_batching import translation_batch_size, translation_batches

import hashlib
import copy
import json
import math
import re
import sys
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from . import __version__
from .stage_warnings import warning_stage, warn, inherit_warnings
from .progress import format_progress
from .backend_registry import backend_class
from .options import describe_type, parse_options
from .output import check_outputs, output_paths, write_outputs, output_in_directory
from .gpu_errors import gpu_call
from .text_boundaries import compound_continuation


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
        if "language" in segment:
            if not isinstance(segment["language"], str):
                raise ValueError("Segment language tags must be language code strings.")
            normalize_language(segment["language"])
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
    inherit_warnings(document)
    return document


def default_output(input_path: Path, source_language: str, target_language: str, source=None) -> Path:
    from .artifact_naming import artifact_stem, transcript_basename

    stem = transcript_basename(input_path.stem, source_language, source)
    return input_path.parent / f"{artifact_stem(stem, target_language, 'translation', source)}.json"


def join_compound_fragments(segments: list[dict], fallback_language: str | None = None):
    """Join adjacent hyphenated word fragments without editing the source JSON."""
    current = None
    for original in segments:
        segment = dict(original)
        segment["_source_segment_ids"] = [original["id"]]
        left = current["text"].rstrip() if current else ""
        right = segment["text"].lstrip()
        if (current and compound_continuation(left, right)
                and -0.05 <= segment["start"] - current["end"] <= 0.5
                and current.get("speaker_id", 0) == segment.get("speaker_id", 0)
                and current.get("language", fallback_language) == segment.get("language", fallback_language)):
            current["text"] = left + right
            current["end"] = max(current["end"], segment["end"])
            current["_source_segment_ids"].extend(segment["_source_segment_ids"])
        else:
            if current is not None:
                yield current
            current = segment
    if current is not None:
        yield current


def source_pieces(segment: dict, backend):
    text = segment["text"].strip()
    if not text:
        return
    limit = backend.settings["max_input_tokens"]
    if backend.token_count(text) <= limit:
        yield {"start": segment["start"], "end": segment["end"], "source_text": text,
               "source_segment_ids": segment.get("_source_segment_ids", [segment["id"]]),
               "speaker_id": segment.get("speaker_id", 0), "timing_approximate": False}
        return
    chunks = []
    current = ""
    for match in re.finditer(r"\s*\S+", text):
        word = match.group()
        candidate = current + word
        if backend.token_count(candidate) > limit:
            if not current:
                raise ValueError(f"A single word in {segment['id']} exceeds max_input_tokens.")
            chunks.append(current)
            current = word
            if backend.token_count(word) > limit:
                raise ValueError(f"A single word in {segment['id']} exceeds max_input_tokens.")
        else:
            current = candidate
    if current:
        chunks.append(current)
    total = sum(len(chunk) for chunk in chunks)
    offset = 0
    duration = segment["end"] - segment["start"]
    for chunk in chunks:
        start = segment["start"] + duration * offset / total
        offset += len(chunk)
        yield {
            "start": start, "end": segment["start"] + duration * offset / total,
            "source_text": chunk, "source_segment_ids": segment.get("_source_segment_ids", [segment["id"]]),
            "speaker_id": segment.get("speaker_id", 0),
            "timing_approximate": len(chunks) > 1,
        }


def translation_units(segments: list[dict], backend, source_language: str | None = None) -> list[dict]:
    units = []
    current = None
    for segment in join_compound_fragments(segments, source_language):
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


@warning_stage('translate')
def run_translation(args) -> int:
    if args.device not in ("cpu", "cuda"):
        raise ValueError("Translation supports --device cpu or --device cuda.")
    if args.list_backend_options:
        adapter = backend_class("translate", args.backend, args.config_path)
        for name, spec in sorted(adapter.options.items()):
            print(f"{name} ({spec.target}): {describe_type(spec.annotation)}; default={spec.default!r}")
        return 0
    if not args.target_language:
        raise ValueError("--target-language is required. Specify an output language, for example --target-language en.")
    input_path = args.input.expanduser().resolve()
    from .translation_cleanup import TranslationCleanup
    cleanup = TranslationCleanup.from_config(args.config_path)
    document = load_transcript(input_path)
    from .time_range import select_document

    document = select_document(document, args)
    from .models import model_config, normalize_language

    source_language = normalize_language(document["language"])
    if args.source_language and normalize_language(args.source_language) != source_language:
        raise ValueError("--source-language disagrees with the language stored in the transcript.")
    target_language = normalize_language(args.target_language)
    if document.get("language_detection") or any("language" in segment for segment in document["segments"]):
        from .multilingual_translation import run_multilingual_translation

        return run_multilingual_translation(args, document, input_path, source_language, target_language)
    args.resolved_model = model_config("translate", args.config_path, source_language, target_language,
                                       backend=args.backend)
    adapter = backend_class("translate", args.resolved_model["backend"], args.config_path, model=args.resolved_model)
    if args.model_path is None:
        args.model_path = Path(args.resolved_model["directory"])
    model_path = args.model_path.expanduser().resolve()
    paths = output_paths((output_in_directory(args.output, default_output(input_path, source_language, target_language, document.get("source")))).expanduser().resolve())
    args.overwrite = check_outputs(paths, input_path, model_path, args.overwrite)
    if args.batch_size <= 0:
        raise ValueError("--batch-size must be greater than zero.")
    threads = validate_threads(args, adapter.name)
    options = parse_options(args.backend_option, adapter.options)
    from .models import ensure_model

    ensure_model(args)
    adapter.validate_model(model_path)
    from .dependencies import ensure_dependencies

    ensure_dependencies(args)
    block_journals = []
    started = time.monotonic()
    print(f"Loading local {source_language}-to-{target_language} model on {args.device}: {model_path}",
          file=sys.stderr, flush=True)
    backend = gpu_call(args, adapter, model_path, options, target_prefix=args.resolved_model.get("target_prefix", ""),
                      device=args.device)
    if hasattr(backend, "set_document"):
        backend.set_document(document)
    units = translation_units(document["segments"], backend, source_language)
    batch_size = translation_batch_size((unit["source_text"] for unit in units), args.batch_size, adapter.name)
    from .checkpoints import TranslationCheckpoint, file_identity

    checkpoint_path = paths[0].with_suffix(".partial.jsonl")
    if checkpoint_path == input_path or checkpoint_path.is_relative_to(model_path):
        raise ValueError(f"Checkpoint must not replace the input or a model file: {checkpoint_path}")
    signature = {
        "task": "translate", "application_version": __version__, "backend": adapter.name,
        "backend_configuration": adapter.configuration,
        "terminology": getattr(backend, "terminology", ()),
        "input": file_identity(input_path), "input_sha256": hashlib.sha256(input_path.read_bytes()).hexdigest(),
        "model": [file_identity(path) for path in (sorted(model_path.iterdir()) if model_path.is_dir() else [])
                  if path.is_file() and path.suffix.lower() in (".json", ".spm", ".bin", ".safetensors")],
        "repository": args.resolved_model.get("repository"), "revision": args.resolved_model.get("revision"),
        "source_language": source_language, "target_language": target_language,
        "target_prefix": backend.target_prefix, "backend_options": backend.settings,
        "batch_size": batch_size, "device": args.device,
        "runtime": {name: version(name) for name in adapter.runtime_distributions},
        "units_count": len(units),
        "units_sha256": hashlib.sha256(json.dumps(units, ensure_ascii=False, sort_keys=True,
                                                   allow_nan=False).encode("utf-8")).hexdigest(),
    }
    checkpoint = TranslationCheckpoint(checkpoint_path, signature, units, resume=args.resume)
    translated = checkpoint.segments
    resumed_units = len(translated)
    last_percent = resumed_units * 100 // max(1, len(units))
    print(f"Translation checkpoint: {checkpoint_path}", file=sys.stderr, flush=True)
    if resumed_units:
        print(f"Resuming translation: reusing {resumed_units}/{len(units)} completed units.",
              file=sys.stderr, flush=True)
    try:
        if resumed_units == len(units):
            print(format_progress(100, time.monotonic()-started, "Translation",
                                  f"{resumed_units}/{len(units)} units | cached"), file=sys.stderr, flush=True)
        parallel_values = None
        if threads > 1 or (args.resume and adapter.name == 'codex'):
            parallel_values, journals = translate_blocks(backend, units, threads=threads,
                batch_size=batch_size, checkpoint_path=checkpoint_path, signature=signature,
                resume=args.resume, start=resumed_units, progress_started=started)
            block_journals.extend(journals)
        for offset, batch in translation_batches(units, resumed_units, batch_size, adapter.name,
                                                  lambda unit: unit['source_text'], context=True):
            def save_prefix(values):
                start = len(checkpoint.segments) - offset
                checkpoint.add_batch([{"id": f"translation-{offset + start + index + 1:06d}", **batch[start + index],
                                       "text": value, "words": []} for index, value in enumerate(values)])
                checkpoint.flush(force=True)
            if adapter.name == 'codex' and parallel_values is None:
                backend.prefix_callback = save_prefix
            from .translation_diagnostics import set_translation_contexts
            set_translation_contexts(backend, [
                {"translation_unit_id": f"translation-{offset + index + 1:06d}",
                 "source_segment_ids": unit["source_segment_ids"],
                 "source_start": unit["start"], "source_end": unit["end"],
                 "before": units[offset + index - 1]["source_text"] if offset + index else "",
                 "after": units[offset + index + 1]["source_text"] if offset + index + 1 < len(units) else "",
                 "source_language": source_language, "target_language": target_language}
                for index, unit in enumerate(batch)])
            texts = ([parallel_values[offset+i] for i in range(len(batch))] if parallel_values is not None else
                 gpu_call(args, backend.translate_batch, [unit["source_text"] for unit in batch]))
            if len(texts) != len(batch):
                raise ValueError("Translation backend returned the wrong number of results.")
            completed = [{"id": f"translation-{offset + index + 1:06d}", **unit,
                          "text": text, "words": []}
                         for index, (unit, text) in enumerate(zip(batch, texts))]
            for segment in completed:
                diagnostics = [copy.deepcopy(record) for record in getattr(backend, "last_translation_splits", [])
                               if record.get("translation_unit_id") == segment["id"]]
                if diagnostics:
                    segment["translation_split_diagnostics"] = diagnostics
            # Validate completed batches immediately; disk writes are buffered
            # to the wall-clock checkpoint interval.
            already_saved = len(checkpoint.segments) - offset
            if already_saved < len(completed):
                checkpoint.add_batch(completed[already_saved:])
            percent = len(translated) * 100 // len(units)
            if parallel_values is None and percent > last_percent:
                print(format_progress(len(translated)*100/len(units), time.monotonic()-started, "Translation",
                                      f"{len(translated)}/{len(units)} units",
                                      initial_percent=resumed_units*100/max(1,len(units))), file=sys.stderr, flush=True)
                last_percent = percent
        checkpoint.finish()
    except BaseException:
        checkpoint.preserve_pending()
        print(f"\nSaved translation remains at:\n{checkpoint_path}\n"
              "Rerun the same translation command to resume. In run, skip earlier completed stages.",
              file=sys.stderr, flush=True)
        raise
    # Checkpoints retain raw model text. Apply current cleanup once on export,
    # including resumed units, without invalidating inference checkpoints.
    translated = cleanup.segments(translated, target_language)
    from .translation_diagnostics import report_translation_split
    for segment in translated:
        for record in segment.get("translation_split_diagnostics", []):
            report_translation_split(record)
    output = {
        "schema_version": "1.0", "created_at": datetime.now(timezone.utc).isoformat(),
        "language": target_language, "source_language": source_language,
        "timestamp_unit": "seconds", "timestamp_origin": document.get("timestamp_origin"),
        "source": document.get("source"), "speakers": document.get("speakers", []),
        "original_transcription": document,
        "processing": {
            "translation_cleanup": cleanup.configuration,
            "task": "translate", "backend": adapter.name, "device": args.device,
            "backend_configuration": adapter.configuration,
            "gpu": getattr(args, "gpu_info", None),
            "application_version": __version__, "model_path": str(model_path),
            "repository": args.resolved_model.get("repository"), "revision": args.resolved_model.get("revision"),
            "target_prefix": args.resolved_model.get("target_prefix", ""),
            "runtime": {name: version(name) for name in adapter.runtime_distributions},
            "input_transcript": str(input_path), "backend_options": backend.settings,
            "resumed_units": resumed_units, "translation_threads": threads,
            "batch_size": batch_size, "elapsed_seconds": round(time.monotonic() - started, 3),
        },
        "segments": translated, "text": " ".join(segment["text"] for segment in translated),
    }
    try:
        write_outputs(output, paths, args.overwrite)
    except BaseException:
        print(f"Translation checkpoint retained at {checkpoint_path}.", file=sys.stderr, flush=True)
        raise
    remove_translation_journals([checkpoint_path])
    if args.device == "cuda" and adapter.configuration.get("runtime") == "pytorch":
        # Release PyTorch's cached VRAM before a subsequent ONNX synthesis stage.
        del backend
        import torch

        torch.cuda.empty_cache()
    print(f"Wrote {len(translated)} translated units:\n{paths[0]}\n{paths[1]}")
    remove_block_journals(block_journals)
    args.result_json = paths[0]
    return 0
