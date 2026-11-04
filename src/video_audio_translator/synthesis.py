"""Synthesize timed JSON transcripts into FLAC clips and AAC/M4A narration."""

import hashlib
import json
import math
import os
import re
import sys
import tempfile
import wave
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from .synthesis_speed import speed_settings, next_speed, correct_speed
from .audio_encoding import AudioWriter, narration_bit_rate
from .backend_registry import backend_class as get_backend_class
from .models import ensure_model, model_config, model_filenames, normalize_language
from .options import describe_type, parse_options
from .output import check_outputs
from .gpu_errors import gpu_call
from .progress import format_progress
from .translation import load_transcript
from .pronunciation import apply_pronunciations, load_pronunciation_map
from .stage_warnings import warning_stage, warn, inherit_warnings, attach_warnings


def validate_synthesis_config(config: dict) -> None:
    """Validate voice catalogs for every configured synthesis model."""
    from .models import normalize_language
    sync_languages = config.get("synthesize", {}).get("prevent_sync_problems_languages", [])
    if (not isinstance(sync_languages, list)
            or any(not isinstance(language, str) or normalize_language(language) != language
                   for language in sync_languages)
            or len(sync_languages) != len(set(sync_languages))):
        raise ValueError("synthesize.prevent_sync_problems_languages must contain unique normalized language codes.")
    models = config.get("synthesize", {}).get("models")
    if not isinstance(models, dict) or not models:
        raise ValueError("synthesize.models must be a nonempty object in config.json.")
    for model_name, model in models.items():
        if not isinstance(model, dict):
            raise ValueError(f"Synthesis model {model_name!r} must be an object.")
        speed_settings(model)
        model_voices = model.get("voice_ids")
        if (not isinstance(model_voices, list) or not model_voices
                or any(not isinstance(voice, str) or not voice.strip() for voice in model_voices)):
            raise ValueError(f"Synthesis model {model_name!r} voice_ids must be a nonempty array of voice IDs.")
        languages = model.get("languages")
        if not isinstance(languages, dict) or not languages:
            raise ValueError(f"Synthesis model {model_name!r} languages must be a nonempty object.")
        model_set = set(model_voices)
        aliases = model.get("voice_aliases", {})
        if not isinstance(aliases, dict) or any(not isinstance(alias, str) or not alias.strip()
                                                 or not isinstance(voice, str) or not voice.strip()
                                                 for alias, voice in aliases.items()):
            raise ValueError(f"Synthesis model {model_name!r} voice_aliases must map names to model voice_ids.")
        invalid_aliases = sorted(alias for alias, voice in aliases.items() if voice not in model_set)
        if invalid_aliases:
            raise ValueError(f"Synthesis model {model_name!r} voice_aliases target IDs absent from model voice_ids:\n"
                             f"  {', '.join(invalid_aliases)}.\n"
                             f"Compare\n  synthesize.models.{model_name}.voice_aliases\n"
                             f"to\n  synthesize.models.{model_name}.voice_ids")
        for language_name, settings in languages.items():
            label = f"Synthesis model {model_name!r}, language {language_name!r}"
            normalize_language(language_name)
            if not isinstance(settings, dict):
                raise ValueError(f"{label} configuration must be an object.")
            if type(settings.get("requires_spoken_numbers", False)) is not bool:
                raise ValueError(f"{label} requires_spoken_numbers must be a boolean.")
            language_voices = settings.get("voice_ids")
            if (not isinstance(language_voices, list)
                    or any(not isinstance(voice, str) or not voice.strip() for voice in language_voices)):
                raise ValueError(f"{label} voice_ids must be an array of voice IDs.")
            invalid = sorted(set(language_voices) - model_set)
            if invalid:
                raise ValueError(f"{label} voice_ids contains IDs absent from the model voice_ids:\n"
                                 f"  {', '.join(invalid)}.\n"
                                 f"Compare\n  synthesize.models.{model_name}.languages.`{language_name}`.voice_ids\n"
                                 f"to\n  synthesize.models.{model_name}.voice_ids")
            defaults = settings.get("default_voice_ids")
            if defaults is not None:
                if (not isinstance(defaults, list)
                        or any(not isinstance(voice, str) or not voice.strip() for voice in defaults)):
                    raise ValueError(f"{label} default_voice_ids must be an array of voice IDs.")
                invalid = sorted(set(defaults) - set(language_voices))
                if invalid:
                    raise ValueError(f"{label} default_voice_ids contains IDs absent from language voice_ids:\n"
                                     f"  {', '.join(invalid)}.\n"
                                     f"Compare\n  synthesize.models.{model_name}.languages.`{language_name}`.default_voice_ids\n"
                                     f"to\n  synthesize.models.{model_name}.languages.`{language_name}`.voice_ids")
            if not (defaults or language_voices):
                raise ValueError(f"{label} must provide at least one voice in voice_ids or default_voice_ids.")


def voice_configuration(args, config: dict, language: dict) -> tuple[list[str], dict[int, str]]:
    catalog = language.get("voice_ids", [])
    if (not isinstance(catalog, list)
            or any(not isinstance(voice, str) or not voice.strip() for voice in catalog)):
        raise ValueError("Language voice_ids must be an array of voice names in config.json.")

    def normalize(value: str) -> str:
        value = value.strip().lower()
        value = config.get("voice_aliases", {}).get(value, value)
        if not re.fullmatch(r"[a-z0-9_]+", value):
            raise ValueError("Invalid voice ID; use a short name such as liam or a full ID such as am_liam.")
        # Only models declaring this catalog opt into prefix-free voice names.
        # Resolve within the language: alex exists in Spanish and Portuguese.
        if value not in catalog and "_" not in value and catalog:
            matches = [voice for voice in catalog
                       if voice.partition("_")[2] == value]
            if len(matches) != 1:
                detail = ("Use a full voice ID: " + ", ".join(matches) if matches
                          else "Use a voice supported by the requested language, or its full ID.")
                raise ValueError(f"Cannot resolve voice name {value!r}. {detail}")
            value = matches[0]
        if catalog and value not in catalog:
            raise ValueError(f"Voice {value!r} is incompatible with the requested synthesis language.")
        return value

    if args.voice is not None:
        selected = args.voice.split(",")
    else:
        selected = language.get("default_voice_ids")
        if selected is None or selected == []:
            selected = catalog
        if (not isinstance(selected, list) or not selected
                or any(not isinstance(value, str) or not value.strip() for value in selected)):
            raise ValueError("Synthesis language needs a nonempty default_voice_ids or voice_ids array in config.json.")
    voices = [normalize(value) for value in selected]
    overrides = {}
    for value in getattr(args, "speaker_voice", []):
        number, separator, voice = value.partition("=")
        if not separator or not re.fullmatch(r"[0-9]+", number.strip()):
            raise ValueError("Use --speaker-voice NUMBER=VOICE, for example --speaker-voice 0=liam.")
        number = int(number)
        if number in overrides:
            raise ValueError(f"Speaker {number} has more than one --speaker-voice assignment.")
        overrides[number] = normalize(voice)
    return voices, overrides


def resolve_synthesis(args, language: str) -> tuple[dict, type, str, dict]:
    config = model_config("synthesize", args.config_path, synth_model=args.synth_model, target_language=language)
    name = config["name"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("Synthesis model names must contain only letters, numbers, underscores or hyphens.")
    backend = get_backend_class("synthesize", config.get("backend"), args.config_path, model=config)
    supported = config.get("languages", {})
    language_settings = supported.get(normalize_language(language))
    if not language_settings:
        raise ValueError(f"Synthesis model {name!r} does not support language {language!r} in this adapter. "
                         f"Supported languages: {', '.join(supported)}. "
                         "Select a compatible --synth-model from config.json.")
    voices, _ = voice_configuration(args, config, language_settings)
    return config, backend, "+".join(voices), language_settings


def group_passages(segments: list[dict]) -> list[dict]:
    passages = []
    current = None
    for segment in segments:
        text = segment["text"].strip()
        if not text:
            continue
        supplied_text = segment.get("synthesis_text", text)
        if not isinstance(supplied_text, str) or not supplied_text.strip():
            raise ValueError(f"Invalid synthesis_text for segment {segment['id']!r}.")
        is_prepared = "synthesis_text" in segment
        if current and (segment.get("speaker_id", 0) != current["speaker_id"]
                        or is_prepared != current["_prepared"]
                        or segment["start"] - current["end"] > 1.5
                        or len((current["text"] + " " + text).split()) > 120):
            passages.append(current)
            current = None
        if current is None:
            current = {"start": segment["start"], "end": segment["end"], "text": text,
                       "synthesis_text": supplied_text.strip(), "_prepared": is_prepared,
                       "speaker_id": segment.get("speaker_id", 0),
                       "source_segment_ids": [segment["id"]]}
        else:
            current["text"] += " " + text
            current["synthesis_text"] += " " + supplied_text.strip()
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
    if not math.isfinite(args.overlap_threshold) or not 0 <= args.overlap_threshold <= 1:
        raise ValueError("--overlap-threshold must be a fraction between 0 and 1, for example 0.05 for 5%.")
    if args.auto_speedup and getattr(args, "timing", getattr(args, "synthesis_timing", "aligned")) != "aligned":
        raise ValueError("--auto-speedup requires aligned timing (--timing aligned or --synthesis-timing aligned).")
    maximum = getattr(args, "speedup_max", 2.0)
    if not math.isfinite(maximum) or not 0.5 <= maximum <= 2.0:
        raise ValueError("--speedup-max must be between 0.5 and 2.0.")
    if args.auto_speedup and maximum < args.speed:
        raise ValueError("--speedup-max must be at least --speed when --auto-speedup is enabled.")
    if args.retry_speedup and not args.auto_speedup:
        raise ValueError("--retry-speedup requires --auto-speedup.")
    if args.max_segments is not None and args.max_segments <= 0:
        raise ValueError("--max-segments must be greater than zero.")


def window_overrun_summary(records: list[dict], speed: float = 1.0,
                           dynamic_speed: dict | None = None) -> dict:
    """Collect own overruns, excluding inherited playback delay and padding.

    Windows end at the next source start (last passage: its source end).
    Factors describe proportional duration scaling, not a TTS guarantee.
    """
    from statistics import mean, median

    findings = []
    recommendations = []
    settings = dynamic_speed or speed_settings({})
    for index, record in enumerate(records):
        end = (records[index + 1]["source_start"] if index + 1 < len(records)
               else record["source_end"])
        window = max(0.0, end - record["source_start"])
        initial = record["initial_audio_duration_seconds"]
        final = record["end"] - record["start"]
        if max(initial, final) <= window:
            continue
        findings.append({"passage_id": record["id"],
                         "source_segment_ids": record["source_segment_ids"],
                         "original_window_seconds": window,
                         "initial_synthesized_seconds": initial,
                         "final_synthesized_seconds": final,
                         "initial_overrun_seconds": max(0.0, initial - window),
                         "final_overrun_seconds": max(0.0, final - window),
                         "initial_speed_factor": initial / window if window else None,
                         "final_speed_factor": final / window if window else None})
        if window and final > window:
            correction = correct_speed(record.get("speed", speed) * final / window, settings)
            findings[-1]["final_speed_recommendation"] = correction
            recommendations.append(correction["corrected_total_speed"])
    initial_factors = [f["initial_speed_factor"] for f in findings
                       if f["initial_overrun_seconds"] > 0 and f["initial_speed_factor"] is not None]
    final_factors = [f["final_speed_factor"] for f in findings
                     if f["final_overrun_seconds"] > 0 and f["final_speed_factor"] is not None]
    return {"basis": "own_duration_over_window_to_next_source_start_last_uses_source_end",
            "formula": "synthesized_seconds / original_window_seconds",
            "passages": findings, "count": len(findings),
            "zero_window_count": sum(f["original_window_seconds"] == 0 for f in findings),
            "initial_mean_speed_factor": mean(initial_factors) if initial_factors else None,
            "initial_median_speed_factor": median(initial_factors) if initial_factors else None,
            "final_mean_speed_factor": mean(final_factors) if final_factors else None,
            "final_median_speed_factor": median(final_factors) if final_factors else None,
            "recommendations": {
                "basis": "mean_and_median_of_individually_corrected_total_speeds_for_final_overruns",
                "passage_count": len(recommendations), "requested_speed": speed,
                "mean_speed": mean(recommendations) if recommendations else None,
                "median_speed": median(recommendations) if recommendations else None}}


def speed_recommendation_message(summary: dict) -> str | None:
    recommendations = summary["recommendations"]
    if not recommendations["passage_count"]:
        return None
    base = recommendations["requested_speed"]
    lines = [f"{recommendations['passage_count']} passages ran past their allotted time."]
    for label in ("mean", "median"):
        value = recommendations[f"{label}_speed"]
        increase = (value / base - 1) * 100
        if value <= 2.0:
            action = "To reduce overruns, try" if label == "mean" else "The median estimate suggests"
            lines.append(f"{action} --speed {value:.6g} ({increase:.1f}% faster than your "
                         f"requested speed of {base:g}; {label} estimate).")
        else:
            lines.append(f"The {label} estimate is {value:.6g} ({increase:.1f}% faster), "
                         "above the supported maximum. The highest setting is --speed 2.0.")
    if summary["zero_window_count"]:
        lines.append(f"Excluded {summary['zero_window_count']} zero-length windows from speed estimates.")
    lines.append("These estimates include the model’s speed correction and are based on passages "
                 "that overran. Applying one speed to the whole narration may still leave some "
                 "passages too long.")
    lines.append("Alternatively, enable --auto-speedup to automatically increase the speed of "
                 "individual passages that overrun their time windows. Add --retry-speedup "
                 "to allow up to three adjustments per passage.")
    return "\n".join(lines)


def overlap_summary(records: list[dict], speed: float, threshold: float,
                    dynamic_speed: dict | None = None) -> dict:
    """Measure source-timeline overruns independently of accumulated playback drift."""
    durations = [record["end"] - record["start"] for record in records]
    overlaps = [min(durations[index], max(0.0, record["source_start"] + durations[index]
                                          - records[index + 1]["source_start"]))
                if index + 1 < len(records) else 0.0
                for index, record in enumerate(records)]
    for record, duration, overlap in zip(records, durations, overlaps):
        record["audio_duration_seconds"] = duration
        record["overlap_with_next_seconds"] = overlap
    total_duration = sum(durations)
    total_overlap = sum(overlaps)
    fraction = total_overlap / total_duration if total_duration else 0.0
    uncorrected_speed = speed * (1 + fraction)
    correction = correct_speed(uncorrected_speed, dynamic_speed or speed_settings({}))
    # Retain the uncapped estimate so warnings can explain unsupported speeds.
    suggested_speed = correction["corrected_total_speed"]
    return {"basis": "passages_at_source_starts_before_timeline_shifts",
            "audio_duration_seconds": total_duration, "overlap_seconds": total_overlap,
            "overlapping_boundaries": sum(value > 0 for value in overlaps),
            "evaluated_boundaries": max(0, len(records) - 1),
            "overlap_fraction": fraction, "threshold": threshold,
            "threshold_exceeded": fraction > threshold,
            "suggested_speed_correction": correction,
            "suggested_speed": suggested_speed,
            "suggested_speed_supported": 0.5 <= suggested_speed <= 2.0}


def synthesis_options(backend_class: type, raw_options: list[str]) -> dict:
    settings = {name: spec.default for name, spec in backend_class.options.items()}
    settings.update(parse_options(raw_options, backend_class.options))
    validator = getattr(backend_class, "validate_options", None)
    if validator is not None:
        validator(settings)
    return settings


def synthesis_paths(input_path: Path, output: Path | None, model: str, voice: str,
                    preview: bool, source=None, language=None) -> tuple[Path, Path]:
    if output is None or output.expanduser().is_dir():
        directory = output.expanduser().resolve() if output is not None else input_path.parent
        from .artifact_naming import derived_stem

        suffix = ".preview" if preview else ""
        output = directory / f"{derived_stem(input_path.stem, 'voices', source, language)}{suffix}"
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


def prepare_passage_texts(passages, backend_class, model_path, settings, language, resolved_numbers,
                         pronunciations=None, cleanup=None):
    """Prepare a complete input in memory, without constructing a synthesis engine."""
    from .number_harmonization import harmonize_numbers
    texts = [passage["synthesis_text"] for passage in passages]
    if cleanup is not None and pronunciations is None:
        texts = [cleanup.apply(text, language) for text in texts]
    pronunciation_configuration = getattr(backend_class, "pronunciation_configuration", None)
    if pronunciations is not None:
        profile = pronunciation_configuration() if pronunciation_configuration else {}
        texts = [apply_pronunciations(cleanup.apply(passage["text"], language) if cleanup else passage["text"], pronunciations, profile,
                                     settings.get("pronunciation_overrides", {})) for passage in passages]
    numeric_inputs = [bool(re.search(r"[0-9]", text)) for text in texts]
    if not getattr(backend_class, "harmonizes_numbers", False):
        texts = [harmonize_numbers(text, language, resolved_numbers) for text in texts]
    prepared = list(texts)
    prepare_texts = getattr(backend_class, "prepare_texts", None)
    if prepare_texts is not None:
        # Two complete cohorts preserve the adapter's curated-text contract.
        for already_curated in (False, True):
            indices = [index for index, passage in enumerate(passages)
                       if (pronunciations is not None or passage["_prepared"]) == already_curated]
            if not indices:
                continue
            preparation_options = ({"pronunciations_applied": True}
                                   if already_curated and pronunciation_configuration else {})
            results = prepare_texts(model_path, [texts[index] for index in indices], settings, **preparation_options)
            if not isinstance(results, list) or len(results) != len(indices):
                raise ValueError("The synthesis adapter returned invalid prepared passage text.")
            for index, text in zip(indices, results):
                prepared[index] = text
    if any(not isinstance(text, str) or not text.strip() for text in prepared):
        raise ValueError("The synthesis adapter returned invalid prepared passage text.")
    return prepared, numeric_inputs


@warning_stage('synthesize')
def run_synthesis(args) -> int:
    if args.device not in ("cpu", "cuda"):
        raise ValueError("Synthesis supports --device cpu or --device cuda.")
    if args.list_backend_options:
        config = model_config("synthesize", args.config_path, synth_model=args.synth_model)
        backend = get_backend_class("synthesize", config.get("backend"), args.config_path, model=config)
        for name, spec in sorted(backend.options.items()):
            print(f"{name}: {describe_type(spec.annotation)}; default={spec.default!r}")
        return 0
    input_path = args.input.expanduser().resolve()
    document = load_transcript(input_path)
    inherit_warnings(document)
    from .time_range import select_document, segment_preview

    document = select_document(document, args)
    document = segment_preview(document, args.max_segments)
    bit_rate, bit_rate_source = narration_bit_rate(document, args.audio_bitrate)
    config, backend_class, voice, language_settings = resolve_synthesis(args, document["language"])
    dynamic_speed = speed_settings(config)
    from .pronunciation import resolve_pronunciation_map, pronunciation_map_disabled
    map_path = resolve_pronunciation_map(getattr(args, "pronunciation_map", None), document)
    from .number_harmonization import settings_from_config as number_settings
    from .language_config import language_config_path, load_language_config
    movie_number_config = {}
    number_config_path = getattr(args, "number_config_path", None)
    discover_numbers = not pronunciation_map_disabled(getattr(args, 'pronunciation_map', None))
    if number_config_path is not None or map_path is not None or (discover_numbers and (
            (document.get("source") or {}).get("path") or document.get("processing", {}).get("language_config"))):
        movie_path = number_config_path or map_path or language_config_path(document)
        movie_number_config = load_language_config(movie_path, missing_ok=True)
    resolved_numbers = number_settings(args.config_path, movie_number_config)
    backend_class.number_settings = resolved_numbers
    backend_class.number_language = document["language"]
    pronunciations = (load_pronunciation_map(map_path, document["language"])
                      if map_path is not None else None)
    configured_voice_pool = voice
    voices, overrides = voice_configuration(args, config, language_settings)
    speaker_numbers = {}
    for segment in document["segments"]:
        speaker = str(segment.get("speaker_id", 0))
        if speaker not in speaker_numbers:
            speaker_numbers[speaker] = int(speaker) if re.fullmatch(r"[0-9]+", speaker) else len(speaker_numbers)
    unknown = set(overrides) - set(speaker_numbers.values())
    if unknown:
        raise ValueError(f"--speaker-voice refers to speaker(s) not present in the transcript: {sorted(unknown)}")
    speaker_voices = {speaker: overrides.get(number, voices[number % len(voices)])
                      for speaker, number in speaker_numbers.items()}
    voices = list(dict.fromkeys(speaker_voices[str(segment.get("speaker_id", 0))]
                               for segment in document["segments"][:args.max_segments] if segment["text"].strip()))
    voice = "+".join(voices)
    print(f"Synthesis: {config['name']} — backend {config['backend']} — language {document['language']} — voice {voice}",
          file=sys.stderr, flush=True)
    validate_synthesis_parameters(args)
    settings = synthesis_options(backend_class, args.backend_option)
    args.resolved_model = config
    args.model_path = args.model_path or Path(config["directory"])
    model_path = args.model_path.expanduser().resolve()
    paths = synthesis_paths(input_path, None if getattr(args, "default_output", False) else args.output,
                            config["name"], voice, args.max_segments is not None, document.get("source"), document["language"])
    args.overwrite = check_outputs(paths, input_path, model_path, args.overwrite)
    segments = document["segments"][:args.max_segments]
    passages = group_passages(segments)
    if not passages:
        raise ValueError("The transcript has no nonempty segments to synthesize.")
    preview_passage_count = len(passages)
    if args.max_segments is not None:
        # Preserve existing preview grouping/timing but validate the rest of the
        # movie as well, before allocating any engine or touching cached clips.
        passages.extend(group_passages(document["segments"][args.max_segments:]))
    ensure_model(args)
    from .dependencies import ensure_dependencies

    ensure_dependencies(args)
    from .synthesis_warnings import residual_digit_warnings, save_preparation_log
    warning_log = paths[0].with_suffix('.warnings.log')
    print(f"Preparing and checking all {len(passages)} passages in memory before synthesis...", file=sys.stderr, flush=True)
    from .translation_cleanup import TranslationCleanup
    cleanup = TranslationCleanup.from_config(args.config_path)
    try:
        cleanup_changed = any(cleanup.apply(text, document['language']) != text for text in (
            passage['text'] if pronunciations is not None else passage['synthesis_text'] for passage in passages))
        prepared, numeric_inputs = prepare_passage_texts(passages, backend_class, model_path, settings,
                                                       document['language'], resolved_numbers, pronunciations, cleanup)
    except ValueError as error:
        log_error = save_preparation_log(warning_log, input_path, config['name'], document['language'], [],
                                         checked=False, errors=[str(error)])
        details = f'Could not write preparation log: {log_error}' if log_error else f'Preparation log: {warning_log}'
        raise ValueError(f'Speech preparation failed. Synthesis was not started.\n{error}\n{details}') from error
    for passage, text in zip(passages, prepared):
        passage['synthesis_text'] = text
    has_numbers = any(numeric_inputs[:preview_passage_count])
    preparation_warnings = residual_digit_warnings(passages, language_settings)
    stop_on_error = getattr(args, 'stop_on_prep_error', True)
    # Save before loading weights so findings survive a later inference failure.
    log_error = save_preparation_log(warning_log, input_path, config['name'], document['language'],
                                     preparation_warnings,
                                     checked=language_settings.get('requires_spoken_numbers', False),
                                     stop_on_error=stop_on_error)
    if preparation_warnings and stop_on_error:
        details = (f'Could not write preparation log: {log_error}' if log_error else
                   f'Find [UNSPOKEN_DIGITS] in the preparation log: {warning_log}')
        first = preparation_warnings[0]
        raise ValueError(f"Speech preparation failed [UNSPOKEN_DIGITS]: digits remain in "
                         f"{len(preparation_warnings)} passage(s). Synthesis was not started.\n"
                         f"First affected passage: {first['passage']} at {first['source_start']:.3f}s: "
                         f"{', '.join(first['tokens'])}\n{details}\n"
                         "Correct the text, or explicitly use --stop-on-prep-error false to continue with warnings.")
    prepared_passage_count = len(passages)
    passages = passages[:preview_passage_count]
    for finding in preparation_warnings:
        details = {key: value for key, value in finding.items() if key != 'code'}
        warn(finding['code'], 'Digits remain in final prepared synthesis text; the voice may omit or mispronounce them.',
             emit=False, **details)
    if log_error:
        warn('PREPARATION_LOG_WRITE_FAILED', f'Could not write speech preparation log {warning_log}: {log_error}', emit=False)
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
                       for name in model_filenames(config) if not name.lower().endswith(".md")]
    signature = {"backend": config["backend"], "model": str(model_path), "model_files": model_signature,
                 "runtime": {name: runtime_version(name) for name in backend_class.runtime_distributions},
                 "device": args.device,
                 "language": document["language"],
                 "phonemizer": language_settings.get("phonemizer"), "voice": configured_voice_pool,
                 "speed": args.speed, "settings": settings, "cache_version": 1}
    signature["backend_configuration"] = backend_class.configuration
    if cleanup_changed:
        signature['speech_cleanup'] = cleanup.configuration
    if has_numbers:
        signature["number_harmonization"] = resolved_numbers
    if pronunciations is not None:
        signature["pronunciation_map"] = pronunciations
    elif any(passage["_prepared"] for passage in passages) and "speech_preparation" in document:
        signature["speech_preparation"] = document["speech_preparation"]
    # Adapters declare additional cache identity without exposing native settings
    # to the shared timeline code. Existing adapters retain their cache keys.
    cache_configuration = getattr(backend_class, "cache_configuration", None)
    if cache_configuration is not None:
        from .synthesis_warnings import without_diagnostic_settings
        signature["model_settings"] = without_diagnostic_settings(cache_configuration())
        signature["language_settings"] = without_diagnostic_settings(language_settings)
    engine = None

    def passage_clip(text: str, passage_voice: str, speed: float, index: int):
        nonlocal engine
        prepared_identity = ({"synthesis_text": passages[index - 1]["synthesis_text"]}
                             if passages[index - 1]["_prepared"] and pronunciations is None else {})
        key = hashlib.sha256(json.dumps({**signature, **prepared_identity,
                                        "voice": passage_voice, "speed": speed, "text": text},
                                        sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        clip = cache_dir / (key + ".flac")
        legacy_clip = cache_dir / (key + ".wav")
        cached_clip = clip if clip.is_file() else legacy_clip
        if args.resume and cached_clip.is_file():
            try:
                pcm = read_clip(cached_clip, sample_rate)
            except (OSError, ValueError, EOFError, wave.Error, av.error.FFmpegError):
                print(f"Cached clip {index} is invalid; regenerating it.", file=sys.stderr)
            else:
                if cached_clip == legacy_clip:
                    save_clip(clip, pcm, sample_rate)
                return pcm, clip, True
        if engine is None:
            print(f"Loading {config['name']} on {args.device} with voice {passage_voice}...", file=sys.stderr, flush=True)
            engine = gpu_call(args, backend_class, model_path, passage_voice, language_settings, args.speed, settings,
                                   device=args.device)
        speak = getattr(engine, "synthesize_prepared", engine.synthesize)
        synthesis_text = passages[index - 1]["synthesis_text"]
        audio = np.asarray(gpu_call(args, speak, synthesis_text, voice=passage_voice, speed=speed), dtype=np.float32)
        if audio.ndim != 1 or not len(audio) or not np.isfinite(audio).all():
            raise ValueError(f"Synthesis returned empty or invalid audio for passage {index}.")
        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
        save_clip(clip, pcm, sample_rate)
        return pcm, clip, False

    temporary_audio = temporary_path(paths[0])
    temporary_json = None
    records = []
    position = 0
    progress_started = time.monotonic()
    last_percent = 0
    try:
        print(f"Encoding AAC/M4A at {bit_rate / 1000:g} kb/s ({bit_rate_source}).",
              file=sys.stderr, flush=True)
        with AudioWriter(temporary_audio, sample_rate, codec="aac", bit_rate=bit_rate) as output:
            for index, passage in enumerate(passages, 1):
                passage_voice = speaker_voices[str(passage["speaker_id"])]
                requested_start = round(passage["start"] * sample_rate) if args.timing == "aligned" else 0
                start = max(requested_start, position + (round(0.15 * sample_rate) if records else 0))
                pcm, clip, reused = passage_clip(passage["text"], passage_voice, args.speed, index)
                speed = args.speed
                initial_duration = len(pcm) / 2 / sample_rate
                attempts = []
                remaining_overlap = 0.0
                stop_reason = None
                if args.auto_speedup and index < len(passages):
                    next_start = passages[index]["start"]
                    duration = initial_duration
                    # Only this passage's own duration can trigger acceleration.
                    # Delayed playback caused by earlier passages is measured separately.
                    remaining_overlap = max(0.0, passage["start"] + duration - next_start)
                    for _ in range(3 if args.retry_speedup else 1):
                        if remaining_overlap <= 1 / sample_rate:
                            break
                        if speed >= args.speedup_max:
                            stop_reason = "maximum_speed"
                            break
                        if next_start <= passage["start"]:
                            stop_reason = "no_available_time_window"
                            break
                        adjustment = next_speed(speed, duration, next_start - passage["start"], dynamic_speed, args.speedup_max)
                        increased_speed = adjustment["speed"]
                        print(f"  passage {index}: {remaining_overlap:.2f}s own overlap; "
                              f"retrying at speed {increased_speed:.6g}...", file=sys.stderr, flush=True)
                        candidate_pcm, candidate_clip, candidate_reused = passage_clip(
                            passage["text"], passage_voice, increased_speed, index)
                        candidate_duration = len(candidate_pcm) / 2 / sample_rate
                        attempts.append({**adjustment, "audio_duration_seconds": candidate_duration,
                                         "clip": str(candidate_clip), "reused": candidate_reused})
                        if candidate_duration >= duration:
                            stop_reason = "no_duration_improvement"
                            break
                        pcm, clip, reused, speed = candidate_pcm, candidate_clip, candidate_reused, increased_speed
                        duration = candidate_duration
                        remaining_overlap = max(0.0, passage["start"] + duration - next_start)
                    if remaining_overlap > 1 / sample_rate:
                        stop_reason = stop_reason or ("maximum_speed" if speed >= args.speedup_max else
                                                      "retry_limit" if args.retry_speedup else "single_adjustment_complete")
                        if remaining_overlap > args.max_drift:
                            warn('RESIDUAL_PASSAGE_OVERLAP', f"Passage {index} retains {remaining_overlap:.2f}s of its own "
                                  f"overlap after auto-speedup ({stop_reason}); "
                                  "later speech will be shifted to preserve all text.", passage=index,
                                  source_segment_ids=passage['source_segment_ids'], source_start=passage['start'])
                write_silence(output, start - position)
                output.writeframesraw(pcm)
                position = start + len(pcm) // 2
                drift = start / sample_rate - passage["start"]
                own_overlap = (max(0.0, passage["start"] + len(pcm) / 2 / sample_rate - passages[index]["start"])
                               if index < len(passages) else 0.0)
                timeline_overlap = (max(0.0, position / sample_rate - passages[index]["start"])
                                    if index < len(passages) else 0.0)
                if args.timing == "aligned" and drift > args.max_drift:
                    warn('PASSAGE_START_DRIFT', f"Passage {index} starts {drift:.1f}s late; all speech is preserved.",
                         passage=index, source_segment_ids=passage['source_segment_ids'], source_start=passage['start'])
                records.append({"id": f"speech-{index:06d}", "text": passage["text"],
                                **({"synthesis_text": passage["synthesis_text"]} if "synthesis_text" in passage else {}),
                                "speaker_id": passage["speaker_id"], "voice": passage_voice,
                                "source_segment_ids": passage["source_segment_ids"],
                                "source_start": passage["start"], "source_end": passage["end"],
                                "speed": speed, "initial_audio_duration_seconds": initial_duration,
                                "auto_speedup_attempts": attempts,
                                "auto_speedup_stop_reason": stop_reason,
                                "own_overlap_seconds": own_overlap,
                                "inherited_delay_seconds": max(0.0, drift),
                                "inherited_overlap_seconds": max(0.0, timeline_overlap - own_overlap),
                                "remaining_timeline_overlap_seconds": timeline_overlap,
                                "start": start / sample_rate, "end": position / sample_rate,
                                "start_drift_seconds": drift, "clip": str(clip), "reused": reused})
                percent = index * 100 // len(passages)
                if percent > last_percent:
                    print(format_progress(percent, time.monotonic()-progress_started, "Synthesis",
                          f"passage {index}/{len(passages)} | {'cached' if reused else 'generated'} | {len(pcm) / 2 / sample_rate:.1f}s audio | speed {speed:.6g}"),
                          file=sys.stderr, flush=True)
                    last_percent = percent
            source_duration = (document.get("source") or {}).get("duration_seconds", segments[-1]["end"])
            if type(source_duration) not in (int, float) or not math.isfinite(source_duration) or source_duration < 0:
                source_duration = segments[-1]["end"]
            desired_end = (segments[-1]["end"] if args.max_segments is not None else source_duration)
            if args.timing == "aligned":
                final_frames = max(position, round(desired_end * sample_rate))
                write_silence(output, final_frames - position)
                position = final_frames
                if position / sample_rate > desired_end + args.max_drift:
                    warn('NARRATION_PAST_SOURCE', f"Narration extends {position / sample_rate - desired_end:.1f}s "
                         "beyond the source window; speech has not been truncated.")
        window_overruns = window_overrun_summary(records, args.speed, dynamic_speed)
        overlap = overlap_summary(records, args.speed, args.overlap_threshold, dynamic_speed)
        report = {"schema_version": "1.0", "task": "synthesize",
                  "created_at": datetime.now(timezone.utc).isoformat(), "input_transcript": str(input_path),
                  "language": document["language"], "synth_model": config["name"], "voice": voice,
                  "voices": voices, "speaker_voices": speaker_voices,
                  "device": args.device, "gpu": getattr(args, "gpu_info", None),
                  "source": document.get("source"),
                  "encoding": {"codec": "aac", "container": "m4a", "bit_rate_bps": bit_rate,
                               "bit_rate_source": bit_rate_source, "clip_codec": "flac"},
                  "sample_rate_hz": sample_rate, "speed": args.speed,
                  "auto_speedup": args.auto_speedup,
                  "retry_speedup": args.retry_speedup,
                  "auto_speedup_settings": {"max_retries_per_passage": 3 if args.retry_speedup else 1,
                                            "formula": "current_speed * synthesized_duration / source_window",
                                            "dynamic_speed_increase": dynamic_speed,
                                            "maximum_speed": args.speedup_max, "overlap_basis": "own_source_timeline_overrun"},
                  "timing": args.timing, "preview": args.max_segments is not None,
                  "overlap_diagnostics": overlap,
                  "window_overrun_diagnostics": window_overruns,
                  "speech_preparation_check": {"scope": "complete_selected_input",
                                               "prepared_passages": prepared_passage_count,
                                               "rendered_passages": len(passages),
                                               "stop_on_prep_error": stop_on_error},
                  "speech_preparation_warning_log": str(warning_log) if warning_log.exists() else None,
                  "duration_seconds": position / sample_rate, "audio_path": str(paths[0]),
                  "processing": signature, "segments": records}
        temporary_json = temporary_path(paths[1])
        from .output import millisecond_timestamps

        temporary_json.write_text(json.dumps(millisecond_timestamps(attach_warnings(report)), ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n",
                                  encoding="utf-8")
        publish(temporary_audio, paths[0], args.overwrite)
        publish(temporary_json, paths[1], args.overwrite)
    finally:
        temporary_audio.unlink(missing_ok=True)
        if temporary_json:
            temporary_json.unlink(missing_ok=True)
    args.result_audio, args.result_json = paths
    print(f"Wrote narration:\n{paths[0]}\nTiming report:\n{paths[1]}")
    if args.auto_speedup:
        print(f"Auto-speedup adjusted {sum(record['speed'] > args.speed for record in records)} "
              f"of {len(records)} passages; per-passage speeds are recorded in the timing report.",
              file=sys.stderr, flush=True)
    recommendation_message = speed_recommendation_message(window_overruns)
    if args.timing == "aligned" and recommendation_message:
        warn('SYNTHESIS_SPEED_RECOMMENDATION', recommendation_message,
             recommendations=window_overruns['recommendations'])
    if args.timing == "aligned" and overlap["threshold_exceeded"]:
        warn('SPEECH_OVERLAP', f"{overlap['overlap_fraction']:.1%} of generated speech would overlap "
              f"following passages at their intended source starts "
              f"({overlap['overlap_seconds']:.1f}s across {overlap['overlapping_boundaries']} "
              f"of {overlap['evaluated_boundaries']} passage boundaries).\n"
             "The saved track shifts passages later to avoid simultaneous speech.")
    return 0
