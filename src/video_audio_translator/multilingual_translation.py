"""Translate tagged source languages one model at a time, retaining source order."""

from .parallel_translation import validate_threads, translate_blocks, remove_block_journals, remove_translation_journals
from .translation_batching import translation_batch_size, translation_batches

import argparse
import gc
import hashlib
import itertools
import json
import sys
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from . import __version__
from .stage_warnings import warning_stage, warn, inherit_warnings
from .progress import format_progress
from .backend_registry import backend_class
from .checkpoints import TranslationCheckpoint, file_identity
from .dependencies import ensure_dependencies
from .models import ensure_model, model_config, normalize_language
from .options import parse_options
from .output import check_outputs, output_paths, write_outputs, output_in_directory
from .gpu_errors import gpu_call
from .translation import default_output, translation_units


@warning_stage('translate')
def run_multilingual_translation(args, document: dict, input_path: Path,
                                 fallback: str, target: str) -> int:
    inherit_warnings(document)
    from .translation_cleanup import TranslationCleanup
    cleanup = TranslationCleanup.from_config(args.config_path)
    if args.batch_size <= 0:
        raise ValueError("--batch-size must be greater than zero.")
    paths = output_paths((output_in_directory(args.output, default_output(input_path, fallback, target, document.get("source")))).expanduser().resolve())
    def selected_language(segment):
        return normalize_language(segment.get("language", fallback))
    languages = list(dict.fromkeys(selected_language(segment) for segment in document["segments"]
                                  if segment["text"].strip()))
    needed = [language for language in languages if language != target]
    if args.model_path is not None and len(needed) > 1:
        raise ValueError("--model-path cannot select multiple translation language pairs. "
                         "Configure their directories with --global-config instead.")
    setups = {}
    for language in needed:
        config = model_config("translate", args.config_path, language, target, backend=args.backend)
        directory = (args.model_path or Path(config["directory"])).expanduser().resolve()
        args.overwrite = check_outputs(paths, input_path, directory, args.overwrite)
        setup = argparse.Namespace(**vars(args))
        setup.command = "translate"
        setup.model_path, setup.resolved_model = directory, config
        setups[language] = setup
    # Check output protection even for an entirely target-language transcript.
    if not setups:
        args.overwrite = check_outputs(paths, input_path, None, args.overwrite)
    # Complete all downloads/setup before inference or runtime restart.
    for setup in setups.values():
        adapter = backend_class("translate", setup.resolved_model["backend"], args.config_path, model=setup.resolved_model)
        parse_options(args.backend_option, adapter.options)
        ensure_model(setup)
        adapter.validate_model(setup.model_path)
    if setups:
        for setup in setups.values():
            ensure_dependencies(setup)
    block_journals = []
    started = time.monotonic()
    source_order = {segment["id"]: index for index, segment in enumerate(document["segments"])}
    ordered_runs = [(language, list(run)) for language, run in
                    itertools.groupby(document["segments"], key=selected_language)]
    translated = []
    checkpoints = []
    model_reports = []
    resumed_units = 0
    input_hash = hashlib.sha256(input_path.read_bytes()).hexdigest()
    runtime = {}
    print(f"Translating source languages: {', '.join(languages) or '(empty transcript)'}. "
          "Each required model is loaded at most once.", file=sys.stderr, flush=True)
    for language in languages:
        runs = [run for tag, run in ordered_runs if tag == language]
        if language == target:
            for run in runs:
                for segment in run:
                    if not segment["text"].strip():
                        continue
                    translated.append({
                        "start": segment["start"], "end": segment["end"],
                        "text": segment["text"].strip(), "source_text": segment["text"].strip(),
                        "source_segment_ids": [segment["id"]], "source_order": source_order[segment["id"]],
                        "speaker_id": segment.get("speaker_id", 0), "words": [],
                        "source_language": language, "language": target, "translation_skipped": True,
                        "timing_approximate": False,
                    })
            continue
        setup = setups[language]
        adapter = backend_class("translate", setup.resolved_model["backend"], args.config_path, model=setup.resolved_model)
        options = parse_options(args.backend_option, adapter.options)
        model_runtime = {name: version(name) for name in adapter.runtime_distributions}
        runtime.update(model_runtime)
        threads = validate_threads(args, adapter.name)
        backend = None
        checkpoint = None
        try:
            print(f"Loading {language}-to-{target} model on {args.device}: {setup.model_path}",
                  file=sys.stderr, flush=True)
            backend = gpu_call(args, adapter, setup.model_path, options,
                              target_prefix=setup.resolved_model.get("target_prefix", ""), device=args.device)
            if hasattr(backend, "set_document"):
                backend.set_document(document)
            # Build units within contiguous language runs, not filtered disjoint text.
            units = []
            for run in runs:
                for unit in translation_units(run, backend, language):
                    unit.update({"source_language": language,
                                 "source_order": source_order[unit["source_segment_ids"][0]]})
                    units.append(unit)
            batch_size = translation_batch_size((unit["source_text"] for unit in units), args.batch_size, adapter.name)
            checkpoint_path = paths[0].with_name(paths[0].stem + f".partial.{language}.jsonl")
            if checkpoint_path == input_path or checkpoint_path.is_relative_to(setup.model_path):
                raise ValueError(f"Checkpoint must not replace the input or a model file: {checkpoint_path}")
            signature = {
                "task": "translate_multilingual", "application_version": __version__, "backend": adapter.name,
                "backend_configuration": adapter.configuration,
                "terminology": getattr(backend, "terminology", ()),
                "input": file_identity(input_path), "input_sha256": input_hash,
                "model": [file_identity(path) for path in (sorted(setup.model_path.iterdir()) if setup.model_path.is_dir() else [])
                          if path.is_file() and path.suffix.lower() in (".json", ".spm", ".bin", ".safetensors")],
                "repository": setup.resolved_model.get("repository"), "revision": setup.resolved_model.get("revision"),
                "source_language": language, "target_language": target,
                "target_prefix": backend.target_prefix, "backend_options": backend.settings,
                "batch_size": batch_size, "device": args.device, "runtime": model_runtime,
                "units_count": len(units),
                "units_sha256": hashlib.sha256(json.dumps(units, ensure_ascii=False, sort_keys=True,
                                                           allow_nan=False).encode("utf-8")).hexdigest(),
            }
            checkpoint = TranslationCheckpoint(checkpoint_path, signature, units, resume=args.resume)
            checkpoints.append(checkpoint)
            resumed = len(checkpoint.segments)
            pair_started = time.monotonic()
            last_percent = resumed * 100 // max(1, len(units))
            resumed_units += resumed
            print(f"Translation checkpoint: {checkpoint_path} ({resumed}/{len(units)} units reused).",
                  file=sys.stderr, flush=True)
            if resumed == len(units):
                print(format_progress(100, time.monotonic()-pair_started, f"Translation {language} -> {target}",
                                      f"{resumed}/{len(units)} units | cached"), file=sys.stderr, flush=True)
            parallel_values = None
            if threads > 1 or (args.resume and adapter.name == 'codex'):
                parallel_values, journals = translate_blocks(backend, units, threads=threads,
                    batch_size=batch_size, checkpoint_path=checkpoint_path, signature=signature,
                    resume=args.resume, start=resumed, progress_started=pair_started,
                    progress_label=f"Translation {language} -> {target}")
                block_journals.extend(journals)
            for offset, batch in translation_batches(units, resumed, batch_size, adapter.name,
                                                      lambda unit: unit['source_text'], context=True):
                def save_prefix(values):
                    start = len(checkpoint.segments) - offset
                    checkpoint.add_batch([{'id': f'translation-{offset + start + i + 1:06d}', **batch[start + i],
                                           'text': value, 'words': []} for i, value in enumerate(values)])
                    checkpoint.flush(force=True)
                if adapter.name == 'codex' and parallel_values is None:
                    backend.prefix_callback = save_prefix
                if hasattr(backend, 'set_translation_contexts'):
                    backend.set_translation_contexts([{'before': units[offset-1]['source_text']
                                                       if offset and units[offset-1]['end'] <= batch[0]['start'] else ''}])
                texts = ([parallel_values[offset+i] for i in range(len(batch))] if parallel_values is not None else
                     gpu_call(args, backend.translate_batch, [unit["source_text"] for unit in batch]))
                if len(texts) != len(batch):
                    raise ValueError("Translation backend returned the wrong number of results.")
                already_saved = len(checkpoint.segments) - offset
                if already_saved < len(batch):
                    checkpoint.add_batch([{"id": f"translation-{offset + index + 1:06d}", **unit,
                                           "text": text, "words": []}
                                          for index, (unit, text) in enumerate(zip(batch, texts))
                                          if index >= already_saved])
                percent = len(checkpoint.segments) * 100 // len(units)
                if parallel_values is None and percent > last_percent:
                    print(format_progress(len(checkpoint.segments)*100/len(units), time.monotonic()-pair_started, f"Translation {language} -> {target}",
                                          f"{len(checkpoint.segments)}/{len(units)} units",
                                          initial_percent=resumed*100/max(1,len(units))), file=sys.stderr, flush=True)
                    last_percent = percent
            checkpoint.finish()
            translated.extend({**segment, "language": target, "translation_skipped": False}
                              for segment in checkpoint.segments)
            model_reports.append({"source_language": language, "target_language": target,
                                  "backend": adapter.name, "backend_configuration": adapter.configuration,
                                  "model_path": str(setup.model_path), "repository": setup.resolved_model.get("repository"),
                                  "revision": setup.resolved_model.get("revision"), "target_prefix": backend.target_prefix,
                                  "backend_options": backend.settings, "resumed_units": resumed,
                                  "translation_threads": threads})
        except BaseException:
            if checkpoint is not None:
                checkpoint.preserve_pending()
            print("\nCompleted language batches remain in their translation checkpoints. "
                  "Rerun with the same input/settings to resume; skip earlier completed pipeline stages.",
                  file=sys.stderr, flush=True)
            raise
        finally:
            # Do not retain one backend while allocating the next language model.
            if backend is not None:
                del backend
                gc.collect()
                if args.device == "cuda" and adapter.configuration.get("runtime") == "pytorch":
                    import torch

                    torch.cuda.empty_cache()
    translated = cleanup.segments(translated, args.target_language)
    translated.sort(key=lambda segment: (segment["start"], segment["source_order"]))
    for index, segment in enumerate(translated, 1):
        segment["id"] = f"translation-{index:06d}"
    output = {
        "schema_version": "1.0", "created_at": datetime.now(timezone.utc).isoformat(),
        "language": target, "source_language": fallback, "source_languages": languages,
        "timestamp_unit": "seconds", "timestamp_origin": document.get("timestamp_origin"),
        "source": document.get("source"), "speakers": document.get("speakers", []),
        "original_transcription": document,
        "processing": {"translation_cleanup": cleanup.configuration,
                       "task": "translate", "backends": sorted({item["backend"] for item in model_reports}), "device": args.device,
                       "multilingual_source": True, "application_version": __version__,
                       "input_transcript": str(input_path), "models": model_reports, "runtime": runtime,
                       "resumed_units": resumed_units, "translation_threads": getattr(args, "translation_threads", 1), "batch_size": args.batch_size,
                       "elapsed_seconds": round(time.monotonic() - started, 3)},
        "segments": translated, "text": " ".join(segment["text"] for segment in translated),
    }
    try:
        write_outputs(output, paths, args.overwrite)
    except BaseException:
        print("Translation checkpoints retained because final publication failed.", file=sys.stderr, flush=True)
        raise
    remove_translation_journals([checkpoint.path for checkpoint in checkpoints])
    remove_block_journals(block_journals)
    args.result_json = paths[0]
    print(f"Wrote {len(translated)} translated units:\n{paths[0]}\n{paths[1]}")
    return 0
