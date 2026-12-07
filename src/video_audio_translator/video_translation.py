"""Resumable visual-text pipeline, independent of narration transcripts."""

import base64
import copy
import gzip
import hashlib
import json
import math
import os
import sys
import time
import zlib
from collections import deque
from importlib.metadata import version, PackageNotFoundError
from pathlib import Path
from types import SimpleNamespace

from .backend_registry import backend_class, backend_definition, backend_dependencies, read_config
from .checkpoints import _CheckpointJournal, file_identity
from .models import ensure_model, model_config, normalize_language
from .stage_warnings import warning_stage, attach_warnings, inherit_warnings
from .options import parse_options
from .output import check_outputs, json_safe, millisecond_timestamps
from .synthesis import publish, temporary_path
from .visual_progress import VideoProgress, video_duration
from .progress import format_progress
from .thread_settings import available_logical_cpus as available_ocr_threads
from .thread_settings import resolve_thread_count, thread_setting
from .visual_profiling import profile_ocr, measured, measured_frames
from .visual_orientation import rotation_angles, upright_vertical_lines
from .visual_review_frames import save_review_image
from .visual_frame_text import summarize_frame_text
from .visual_text import (settings_from_config, normalized_text, bounds, box_overlap,
                          group_lines, review_text, estimate_background, rotation, confusable_text, validate_picture,
                          select_source_language, text_character_count, concatenate_ocr_letters)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     allow_nan=False).encode("utf-8")).hexdigest()


def is_visual_json_path(path):
    return path.name.lower().endswith((".json", ".json.gz"))


def visual_sidecar(path, suffix):
    path = Path(path)
    if path.name.lower().endswith(".json.gz"):
        path = path.with_suffix("")
    return path.with_suffix(suffix)


def stage_json(path, document, *, timestamp_cache=None, exact_timestamps=False):
    temporary = temporary_path(path)
    try:
        with temporary.open("wb") as handle:
            normalized = document if exact_timestamps else (
                timestamp_cache.normalize(document) if timestamp_cache is not None else millisecond_timestamps(document))
            # dumps uses the accelerated encoder; dump iterates millions of
            # small Python chunks even though the file itself is compact.
            payload = json.dumps(normalized, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
            if path.name.lower().endswith(".json.gz"):
                with gzip.GzipFile(filename="", fileobj=handle, mode="wb", compresslevel=1, mtime=0) as compressed:
                    compressed.write(payload)
                    compressed.write(b"\n")
            else:
                handle.write(payload)
                handle.write(b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        return temporary
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def save_json(path, document, overwrite, *, review_source=None, exact_timestamps=False):
    if review_source is not None:
        from .visual_review_frames import rebase_review_directory
        document = rebase_review_directory(document, review_source, path)
    temporary = stage_json(path, document, exact_timestamps=exact_timestamps)
    try:
        publish(temporary, path, overwrite)
    finally:
        temporary.unlink(missing_ok=True)


def parse_json_bytes(raw):
    def reject(value):
        raise ValueError(f"Nonfinite JSON number: {value}")
    if raw.startswith(b"\x1f\x8b"):
        try:
            raw = gzip.decompress(raw)
        except (OSError, EOFError, zlib.error) as error:
            raise ValueError(f"Invalid compressed visual JSON: {error}") from error
    return json.loads(raw.decode("utf-8-sig"), parse_constant=reject)


def load_json(path):
    return parse_json_bytes(path.read_bytes())


class VisualCache(_CheckpointJournal):
    """Durable independent OCR samples / unique translations; torn tail is ignored."""
    def __init__(self, path, signature, resume, normalize_signature=None):
        self.path, self.signature, self.records = path, signature, {}
        self._valid_bytes = 0
        if resume and path.exists():
            with path.open("rb") as handle:
                header = handle.readline()
                try:
                    record = json.loads(header)
                    expected = {"type": "header", "checkpoint_version": 1, "signature": signature}
                    comparable = copy.deepcopy(record)
                    if normalize_signature and isinstance(comparable, dict) and "signature" in comparable:
                        comparable["signature"] = normalize_signature(comparable["signature"])
                        expected["signature"] = normalize_signature(signature)
                    if comparable != expected:
                        raise ValueError("cache identity changed")
                    self._valid_bytes = len(header)
                    for line in handle:
                        if not line.endswith(b"\n"):
                            break
                        item = json.loads(line)
                        if (not isinstance(item, dict) or set(item) != {"key", "value"}
                                or not isinstance(item["key"], str) or item["key"] in self.records):
                            raise ValueError("invalid or duplicate cache record")
                        self.records[item["key"]] = item["value"]
                        self._valid_bytes += len(line)
                except (ValueError, KeyError, TypeError) as error:
                    raise ValueError(f"Cannot resume visual cache {path}: {error}. Use --no-resume or another output path.") from error
        else:
            self._create()
        self._start_buffering()

    def put(self, key, value):
        self.records[key] = value
        self._append({"key": key, "value": value})


def ensure_packages(packages, auto_install):
    from .dependencies import missing_packages, install_packages
    missing = missing_packages(packages)
    if missing:
        install_packages(missing, auto_install)
        remaining = missing_packages(packages)
        if remaining:
            raise ValueError("Packages remain unavailable: " + ", ".join(remaining))


def runtime_identity(adapter):
    result = {}
    for name in adapter.dependencies:
        try:
            result[name] = version(name)
        except PackageNotFoundError:
            if name == "onnxruntime":
                result[name] = version("onnxruntime-gpu")
            else:
                raise
    return result


def stage_args(args, task, model, path, device="cpu"):
    return SimpleNamespace(command=task, config_path=args.config_path, backend=model["backend"],
                           resolved_model=model, model_path=path, device=device,
                           auto_install=args.auto_install, list_backend_options=False,
                           invocation=args.invocation)


def validate_lines(lines, width, height):
    if not isinstance(lines, list):
        raise ValueError("OCR must return a list of lines.")
    for line in lines:
        if not isinstance(line, dict) or not isinstance(line.get("text"), str) or not line["text"].strip():
            raise ValueError("Invalid OCR line text.")
        line["text"] = line["text"].strip()
        confidence = line.get("confidence")
        if type(confidence) not in (int, float) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("Invalid OCR confidence.")
        polygon = line.get("polygon")
        if not isinstance(polygon, list) or len(polygon) != 4:
            raise ValueError("OCR polygons must contain four points.")
        for point in polygon:
            if (not isinstance(point, list) or len(point) != 2 or any(
                    type(v) not in (int, float) or not math.isfinite(v) for v in point)
                    or not 0 <= point[0] <= width or not 0 <= point[1] <= height):
                raise ValueError("OCR polygon coordinates exceed the source dimensions.")
        x0, y0, x1, y1 = bounds(polygon)
        if x1 <= x0 or y1 <= y0:
            raise ValueError("OCR polygon has zero area.")


def crop_thumb(thumb, bbox, width, height):
    x0, y0, x1, y1 = bbox
    return thumb.crop((max(0, int(x0*thumb.width/width)), max(0, int(y0*thumb.height/height)),
                       min(thumb.width, math.ceil(x1*thumb.width/width)),
                       min(thumb.height, math.ceil(y1*thumb.height/height)))).resize((64, 24))


def image_difference(a, b):
    import numpy as np
    return float(np.abs(np.asarray(a, dtype=float)-np.asarray(b, dtype=float)).mean()/255)


def scene_changed(a, b, threshold):
    if image_difference(a, b) <= threshold:
        return False
    # Moving texture can change most pixels while keeping the same distribution.
    # Require a distribution change too, rather than treating motion as a cut.
    ah, bh = a.histogram(), b.histogram()
    a_bins = [sum(ah[i:i+16]) / (a.width*a.height) for i in range(0, 256, 16)]
    b_bins = [sum(bh[i:i+16]) / (b.width*b.height) for i in range(0, 256, 16)]
    return sum(abs(x-y) for x, y in zip(a_bins, b_bins))/2 > threshold


def ocr_options(args, adapter):
    options = {key: spec.default for key, spec in adapter.options.items()}
    overrides = parse_options(args.ocr_backend_option, adapter.options)
    options.update(overrides)
    try:
        requested = thread_setting(getattr(args, "ocr_threads", "75%"))
    except ValueError as error:
        raise ValueError(f"--ocr-threads: {error}") from error
    if "threads" not in adapter.options:
        return options, None
    # Preserve the existing backend-option spelling, with an explicit dedicated
    # flag taking precedence independently of command-line order.
    if "threads" in overrides and not getattr(args, "ocr_threads_explicit", False):
        requested = overrides["threads"]
    available = available_ocr_threads()
    effective = min(resolve_thread_count(requested, available=available), available)
    options["threads"] = effective
    return options, {"requested": requested, "available": available, "effective": effective}


def ocr_cache_signature(signature):
    """Thread count changes execution cost, not cached OCR content semantics."""
    result = copy.deepcopy(signature)
    if isinstance(result, dict):
        if isinstance(result.get("options"), dict):
            result["options"].pop("threads", None)
        model = result.get("model", {})
        if isinstance(model, dict):
            specifications = model.get("options", {})
            spec = specifications.get("threads", {}) if isinstance(specifications, dict) else {}
            if isinstance(spec, dict):
                spec.pop("default", None)
    return result


def restore_ocr_scan(path, identity, review_dir):
    try:
        saved = load_json(path)
        if saved['identity'] != identity:
            raise ValueError('scan settings changed')
        document = saved['document']
        state = saved.get('resume_state')
        if state is None:
            validate_visual(document)
        images = [track.get('review_crop') for track in document['tracks']]
        images.extend(frame.get('image') for frame in document['frame_ocr']['frames'])
        if any(name and not (review_dir / name).is_file() for name in images):
            raise ValueError('review images are missing')
        evidence = {(pts, base, stamp, tuple(box)): reading
                    for (pts, base, stamp, box), reading in saved['merge_results']}
        if state is not None:
            from PIL import Image

            def decode(thumb):
                return Image.frombytes('L', tuple(thumb[0]), base64.b64decode(thumb[1], validate=True)) if thumb else None

            for key in ('previous_thumb', 'previous_ocr_thumb'):
                state[key] = decode(state[key])
            state['recent'] = [(stamp, decode(thumb)) for stamp, thumb in state['recent']]
            by_id = {track['id']: track for track in document['tracks']}
            references = state['active']
            state['active'] = [by_id[identifier] for identifier, _ in references]
            for track, (_, thumb) in zip(state['active'], references):
                track['_reference'] = decode(thumb)
            state['merge_groups'] = {(tuple(ids), tuple(box)): reading
                                     for (ids, box), reading in state['merge_groups']}
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f'Cannot reuse completed OCR scan ({error}). Rebuilding tracks from the OCR cache.',
              file=sys.stderr, flush=True)
        return None
    return document, evidence, state


def save_ocr_scan(path, identity, document, merge_results, *, resume_state=None):
    saved = {'identity': identity, 'document': document, 'merge_results': list((merge_results or {}).items())}
    if resume_state is not None:
        saved['resume_state'] = resume_state
    temporary = stage_json(path, saved, exact_timestamps=True)
    try:
        publish(temporary, path, True)
    finally:
        temporary.unlink(missing_ok=True)


@profile_ocr
def analyze_video(args, media, path, model, model_path, settings, glossary, *, review_samples=None,
                  review_origin=None, adapter_override=None, merge_results=None, preserve_review_images=False,
                  scan_checkpoint=False, _scan_part=None):
    from .visual_text import ocr_include_pattern, ocr_include_argument, ocr_include_stage, DEFAULT_OCR_INCLUDE
    include_value = ocr_include_argument(getattr(args, "ocr_include", DEFAULT_OCR_INCLUDE))
    include_pattern = ocr_include_pattern(include_value)
    include_stage = ocr_include_stage(getattr(args, "ocr_include_stage", "single"))
    adapter = adapter_override or backend_class("ocr", model["backend"], args.config_path, model=model)
    options, thread_settings = ocr_options(args, adapter)
    ensure_packages(adapter.dependencies, args.auto_install)
    import av
    from PIL import ImageDraw
    from wordfreq import zipf_frequency
    from .visual_dictionary import DictionaryReview
    dictionary_review = DictionaryReview(read_config(args.config_path), config_path=args.config_path,
                                        auto_install=args.auto_install)
    setup = stage_args(args, "ocr", model, model_path)
    ensure_model(setup)
    adapter.validate_model(model_path)
    signature = {"version": 1, "media": file_identity(media), "model": adapter.configuration,
                 "files": [file_identity(model_path / f["name"]) for f in model["files"]],
                 "options": options, "runtime": runtime_identity(adapter)}
    from .time_range import requested_range, has_range

    if has_range(args):
        signature["time_range"] = list(requested_range(args))
    angles = rotation_angles(getattr(args, "ocr_rotation", "90,270"))
    save_review_frames = getattr(args, "ocr_save_review_frames", "all")
    if save_review_frames not in ("all", "parent", "none"):
        raise ValueError("--ocr-save-review-frames must be all, parent or none.")
    review_dir = _scan_part.review_dir if _scan_part else visual_sidecar(path, ".review")
    image_prefix = _scan_part.prefix if _scan_part else ""
    partial = None
    if scan_checkpoint:
        from .visual_merge_cli import merge_parameters
        from .visual_scan_workers import scan_in_parallel, scan_plan

        checkpoint = visual_sidecar(path, '.ocr-scan.json.gz')
        legacy_checkpoint = visual_sidecar(path, '.ocr-scan.json')
        plan = scan_plan(args, media) if _scan_part is None and review_samples is None and adapter_override is None else None
        identity_settings = {
            'version': 1, 'ocr': ocr_cache_signature(signature), 'settings': settings,
            'dictionary': dictionary_review.settings, 'glossary': glossary, 'angles': angles,
            'languages': [args.source_language, args.secondary_source_language],
            **({'video_stream': args.video_stream} if getattr(args, 'video_stream', 0) else {}),
            'sample_interval': args.video_translation_interval, 'min_length': args.ocr_min_length,
            'include': [include_value, include_stage], 'review_frames': save_review_frames,
            'auto_concat': getattr(args, 'ocr_auto_concat', True),
            'merge': merge_parameters(args)[0] if getattr(args, 'auto_merge', True) else None,
            **({'scan_part': image_prefix, 'scan_version': 1} if _scan_part else {}),
        }

        def scan_identity(candidate_plan):
            return digest(json_safe({**identity_settings,
                **({'scan_ranges': candidate_plan[1], 'scan_version': 1} if candidate_plan else {})}))

        identity = scan_identity(plan)
        if args.resume and _scan_part is None and review_samples is None and adapter_override is None:
            from .visual_scan_workers import choose_saved_plan
            plan = choose_saved_plan(args, media, path, plan, scan_identity, signature, identity_settings, review_dir)
            identity = scan_identity(plan)
        if args.resume and (checkpoint.is_file() or legacy_checkpoint.is_file()):
            restored = None
            for candidate in (checkpoint, legacy_checkpoint):
                if candidate.is_file():
                    restored = restore_ocr_scan(candidate, identity, review_dir)
                    if restored is not None:
                        break
            if restored is not None:
                document, evidence, partial = restored
                if merge_results is not None:
                    merge_results.update(evidence)
                if partial is None:
                    document["processing"]["review_directory"] = review_dir.name
                    print(f'Resumed completed OCR scan: {len(document["tracks"])} tracks. Continuing with visual processing.',
                          file=sys.stderr, flush=True)
                    return document
        if plan:
            if dictionary_review.settings["enabled"]:
                for language in (args.source_language, args.secondary_source_language):
                    if language in dictionary_review.settings["dictionaries"]:
                        dictionary_review.dictionary(language)
            document, evidence = scan_in_parallel(args, media, path, model, model_path, settings, glossary, plan,
                                                 review_dir, thread_settings, preserve_review_images)
            save_ocr_scan(checkpoint, identity, document, evidence)
            if merge_results is not None:
                merge_results.update(evidence)
            return document
    if thread_settings and _scan_part is None:
        print(f"OCR inference threads: {thread_settings['effective']} (requested {thread_settings['requested']}; available {thread_settings['available']})",
              file=sys.stderr, flush=True)
    cache = VisualCache(visual_sidecar(path, ".ocr-cache.jsonl"), signature, args.resume, ocr_cache_signature)
    if scan_checkpoint and cache.records and partial is None:
        print(f'Rebuilding visual tracks with {len(cache.records)} cached OCR records.', file=sys.stderr, flush=True)
    engine = None
    stats = {"samples": 0, "ocr_calls": 0, "cached_samples": 0, "unchanged_samples": 0, "probes": 0,
             "discarded_by_pattern": 0,
             "crop_retries": 0, "cached_retries": 0, "discarded_short_blocks": 0,
             "rotation_calls": 0, "cached_rotations": 0}

    def recognize_rotated(crop, angle):
        nonlocal engine
        # Old merge entries could contain polygons already mapped onto the full frame.
        crop_kind = {"merge_crop": 1} if angle == 0 else {"rotation_crop": 1, "angle": angle}
        key = digest({**crop_kind, "size": crop.size, "pixels": hashlib.sha256(crop.tobytes()).hexdigest()})
        if key in cache.records:
            recognized = copy.deepcopy(cache.records[key])
            stats["cached_rotations"] += 1
        else:
            if engine is None:
                engine = measured("ocr_model_load", adapter, model_path, options)
            recognized = measured("ocr_rotation_crop", getattr(engine, "recognize_crop", engine.recognize), crop)
            validate_lines(recognized, crop.width, crop.height)
            cache.put(key, recognized)
            stats["rotation_calls"] += 1
            stats["ocr_calls"] += 1
        validate_lines(recognized, crop.width, crop.height)
        return recognized

    def recognize_merge_crop(crop):
        nonlocal engine
        key = digest({"merge_multiline_crop": 1, "size": crop.size,
                      "pixels": hashlib.sha256(crop.tobytes()).hexdigest()})
        if key in cache.records:
            return copy.deepcopy(cache.records[key])
        if engine is None:
            engine = measured("ocr_model_load", adapter, model_path, options)
        recognized = measured("ocr_merge_crop", engine.recognize, crop)
        validate_lines(recognized, crop.width, crop.height)
        cache.put(key, recognized)
        stats["ocr_calls"] += 1
        return recognized
    tracks, active, recent = [], [], deque(maxlen=128)
    frame_records = []
    merge_groups = {}
    previous_thumb, previous_ocr_thumb, previous_lines = None, None, []
    first_probe = last_probe_time = None
    last_ocr_time = -math.inf
    next_sample, next_probe, last_t, origin = 0.0, 0.0, 0.0, None
    cuts = []
    review_dir.mkdir(parents=True, exist_ok=True)
    try:
        with av.open(str(media)) as container:
            if not container.streams.video:
                raise ValueError("--input must contain video.")
            stream = container.streams.video[getattr(args, "video_stream", 0)]
            if _scan_part:
                stream.codec_context.thread_count = 1
            width, height = stream.width, stream.height
            if stream.metadata.get("rotate", "0") not in ("0", "", None):
                raise ValueError("Rotated video metadata is unsupported; normalize orientation first.")
            nominal_step = 1 / float(stream.average_rate or 25)
            from .time_range import requested_range, selected_range

            range_start, range_end = requested_range(args)
            full_duration = video_duration(stream, container)
            if full_duration is not None:
                range_start, range_end = selected_range(args, full_duration)
            progress = VideoProgress("Visual OCR", range_end - range_start if range_end is not None else None)
            # Keep the container timeline for encoding; OCR times are relative to picture start.
            if stream.start_time is not None:
                origin = float(stream.start_time * stream.time_base) + range_start
            if _scan_part:
                origin = _scan_part.origin
            if review_samples is not None:
                origin = review_origin
            def scan_document(saved_tracks):
                covered_duration = last_t
                if range_end is not None:
                    remaining = range_end - (range_start + covered_duration)
                    if 0 < remaining <= nominal_step + 1e-6:
                        covered_duration += remaining
                return {"schema_version": "1.0", "kind": "visual-text", "stage": "ocr",
                        "source": {**file_identity(media), "width": width, "height": height,
                                   "video_stream": getattr(args, "video_stream", 0), "time_origin": origin, "duration": covered_duration,
                                   "media_duration_seconds": full_duration,
                                   "range_request": {"start": range_start, "end": requested_range(args)[1]},
                                   "time_range": {"start": range_start, "end": range_start + covered_duration,
                                                  "duration": covered_duration,
                                                  "is_partial": range_start > 0 or (full_duration is not None and
                                                      round(range_start + covered_duration, 3) < round(full_duration, 3))}},
                        "source_language": args.source_language,
                        "secondary_source_language": args.secondary_source_language,
                        "frame_ocr": {"version": 1, "sort": "casefold_then_original",
                                      "separator": "\n", "frames": frame_records},
                        "processing": {"interval": args.video_translation_interval, "settings": settings,
                                       "ocr_min_length": args.ocr_min_length,
                                       "ocr_include": include_value,
                                       "ocr_include_stage": include_stage,
                                       "ocr_save_review_frames": save_review_frames,
                                       "ocr_threads": thread_settings,
                                       "ocr_rotation": list(angles),
                                       "ocr_auto_concat": getattr(args, "ocr_auto_concat", True),
                                       "dictionary_review": dictionary_review.settings,
                                       "ocr_identity": signature, "stats": stats, "scene_cuts": cuts,
                                       "glossary": glossary, "review_directory": review_dir.name,
                                       **({"edge_probes": [first_probe, [last_probe_time, encode_thumb(previous_thumb)]
                                                           if last_probe_time is not None else None]} if _scan_part else {})},
                        "tracks": saved_tracks}

            milestone = 0
            resume_stamp = None
            if partial is not None:
                tracks = document['tracks']
                frame_records = document['frame_ocr']['frames']
                cuts = document['processing']['scene_cuts']
                stats = document['processing']['stats']
                origin = document['source']['time_origin']
                last_t = document['source']['duration']
                active = partial['active']
                recent = deque(partial['recent'], maxlen=128)
                previous_thumb = partial['previous_thumb']
                previous_ocr_thumb = partial['previous_ocr_thumb']
                if _scan_part:
                    first_probe, last_probe = document['processing']['edge_probes']
                    last_probe_time = last_probe[0]
                previous_lines = partial['previous_lines']
                last_ocr_time = partial['last_ocr_time']
                next_sample, next_probe = partial['next_sample'], partial['next_probe']
                merge_groups = partial['merge_groups']
                milestone = partial['milestone']
                resume_stamp = partial['stamp']
                try:
                    container.seek(math.floor(resume_stamp / float(stream.time_base)), stream=stream, backward=True)
                except av.error.FFmpegError:
                    print('Could not seek to the OCR checkpoint. Skipping previously scanned frames.',
                          file=sys.stderr, flush=True)
                saved_time = frame_records[-1]['timestamp']
                if progress.duration:
                    progress.initial_percent = min(99, int(saved_time * 100 / progress.duration))
                report = _scan_part.report if _scan_part else progress.update
                report(saved_time, f'Resumed checkpoint | {len(tracks)} tracks')
            elif _scan_part and range_start > 0:
                try:
                    container.seek(math.floor(origin / float(stream.time_base)), stream=stream, backward=True)
                except av.error.FFmpegError:
                    print("Could not seek to the OCR range. Decoding up to its start.", file=sys.stderr, flush=True)

            report = _scan_part.report if _scan_part else progress.update

            def encode_thumb(thumb):
                return [thumb.size, base64.b64encode(thumb.tobytes()).decode('ascii')] if thumb is not None else None

            decoded = container.decode(stream) if review_samples is None else review_samples
            previous_sample_end = None
            for frame in measured_frames(decoded):
                if _scan_part and _scan_part.cancelled.is_set():
                    raise RuntimeError("Parallel OCR scan cancelled.")
                if frame.pts is None or frame.time_base is None:
                    raise ValueError("Video frames need presentation timestamps.")
                stamp = float(frame.pts * frame.time_base)
                if resume_stamp is not None and stamp <= resume_stamp:
                    continue
                if origin is None:
                    origin = stamp + range_start
                t = stamp - origin if review_samples is None else frame.review_timestamp
                if t < (0 if _scan_part else -1e-6):
                    continue
                if (_scan_part and stamp >= _scan_part.end_stamp) or (
                        not _scan_part and range_end is not None and t >= range_end - range_start):
                    break
                last_t = t + nominal_step if review_samples is None else frame.review_end
                if review_samples is not None:
                    # Explicit review samples are exact, possibly sparse. Never
                    # infer continuity through unselected frame windows.
                    if previous_sample_end is not None and t > previous_sample_end + 1e-8:
                        active = []
                        recent.clear()
                        previous_thumb = previous_ocr_thumb = None
                        previous_lines = []
                    previous_sample_end = frame.review_end
                    next_probe = next_sample = t
                if t + 1e-8 < next_probe and t + 1e-8 < next_sample:
                    continue
                validate_picture(frame)
                image = measured("frame_to_image", frame.to_image)
                thumb = image.convert("L")
                thumb.thumbnail((settings["probe_width"], settings["probe_width"]))
                if _scan_part:
                    if first_probe is None:
                        first_probe = [t, encode_thumb(thumb)]
                    last_probe_time = t
                scene_cut = previous_thumb is not None and scene_changed(thumb, previous_thumb, settings["scene_threshold"])
                stats["probes"] += 1
                if scene_cut:
                    cuts.append(t)
                    for track in active:
                        track["end"] = t
                    active = []
                    recent.clear()
                    previous_ocr_thumb = None
                    previous_lines = []
                # Motion/texture changes are diagnostic. Keep the box until the next
                # sample supplies a replacement; closing it here would create gaps.
                for track in active:
                    crop = crop_thumb(thumb, track["bbox"], width, height)
                    if image_difference(crop, track["_reference"]) > settings["region_change_threshold"]:
                        track["_region_changed"] = True
                recent.append((t, thumb))
                while recent and recent[0][0] < t - args.video_translation_interval:
                    recent.popleft()
                previous_thumb = thumb
                next_probe = t + settings["probe_interval"]
                if t + 1e-8 < next_sample:
                    continue
                next_sample = t + args.video_translation_interval
                stats["samples"] += 1
                unchanged = (previous_ocr_thumb is not None and
                             image_difference(thumb, previous_ocr_thumb) <= settings["change_threshold"] and
                             t - last_ocr_time < settings["force_ocr_seconds"])
                # Verify old text crops too: whole-image averages can hide a changed number.
                if unchanged:
                    for line in previous_lines:
                        box = bounds(line["polygon"])
                        if image_difference(crop_thumb(thumb, box, width, height),
                                            crop_thumb(previous_ocr_thumb, box, width, height)) > settings["change_threshold"]:
                            unchanged = False
                            break
                if unchanged:
                    lines = copy.deepcopy(previous_lines)
                    stats["unchanged_samples"] += 1
                else:
                    key = digest({"pts": frame.pts, "time_base": str(frame.time_base),
                                  "pixels": hashlib.sha256(image.tobytes()).hexdigest()})
                    if key in cache.records:
                        lines = copy.deepcopy(cache.records[key])
                        stats["cached_samples"] += 1
                    else:
                        if engine is None:
                            print(f"Loading local OCR on CPU: {model_path}", file=sys.stderr, flush=True)
                            engine = measured("ocr_model_load", adapter, model_path, options)
                        lines = measured("ocr_full_frame", engine.recognize, image)
                        validate_lines(lines, width, height)
                        cache.put(key, lines)
                        stats["ocr_calls"] += 1
                    validate_lines(lines, width, height)
                    lines = upright_vertical_lines(image, lines, angles, recognize_rotated, zipf_frequency,
                                                   [language for language in (args.source_language, args.secondary_source_language) if language])
                    previous_ocr_thumb, previous_lines, last_ocr_time = thumb, copy.deepcopy(lines), t
                matched = set()
                retry_budget = settings["max_ocr_retries_per_sample"] if not unchanged else 0
                annotated = image.copy() if not unchanged and save_review_frames == "all" else None
                draw = ImageDraw.Draw(annotated) if annotated is not None else None
                context_image = f"f-{image_prefix}{stats['samples']:06d}.jpg"
                sample_image = (frame.review_name if review_samples is not None else
                                context_image if annotated is not None else None)
                groups = group_lines(lines)
                for group in groups:
                    raw = group["raw_text"]
                    character_count = text_character_count(raw)
                    short = character_count < args.ocr_min_length
                    pattern_excluded = include_stage == "single" and include_pattern is not None and include_pattern.search(raw) is None
                    excluded = short or pattern_excluded
                    same_kind = lambda candidate: bool(candidate.get("automatic_discard")) == excluded
                    if excluded:
                        stats["discarded_short_blocks" if short else "discarded_by_pattern"] += 1
                        text, reasons, suggestions = raw, [], []
                        language = args.source_language
                        language_evidence = {"method":"not-assessed", "selected":language,
                                             "reason":"below-minimum-length" if short else "ocr-include-no-match"}
                    else:
                        language, language_evidence = measured("language_selection", select_source_language, glossary.get(raw,raw), args.source_language,
                                                                         args.secondary_source_language, settings, zipf_frequency)
                        prepared, concatenations = raw, []
                        if getattr(args, "ocr_auto_concat", True) and raw not in glossary:
                            prepared, concatenations = concatenate_ocr_letters(raw, language, zipf_frequency,
                                                                             settings["dictionary_min_zipf"])
                        text, reasons, suggestions = measured("dictionary_review", review_text, prepared, language, group["confidence"],
                                                           settings, zipf_frequency, glossary)
                        suggestions.extend(concatenations)
                        if any(line.get("rotation_recognition", {}).get("ambiguous") for line in group["lines"]):
                            reasons = sorted(set(reasons + ["ocr-ambiguity"]))
                    box = group["bbox"]
                    dictionary_evidence = (measured("dictionary_coverage", dictionary_review.assess, text, language)
                                           if not excluded and raw not in glossary else None)
                    if dictionary_evidence and dictionary_review.flag(dictionary_evidence):
                        reasons.append("low-dictionary-coverage")
                    if set(reasons) - {"low-dictionary-coverage"} and retry_budget:
                        retry_budget -= 1
                        margin = max(3, round((box[3]-box[1])*0.15))
                        retry_box = (max(0, int(box[0])-margin), max(0, int(box[1])-margin),
                                     min(width, math.ceil(box[2])+margin), min(height, math.ceil(box[3])+margin))
                        crop = image.crop(retry_box)
                        if group["rotation"]:
                            crop = crop.rotate(group["rotation"], expand=True)
                        crop = crop.resize((max(1, round(crop.width*settings["retry_ocr_scale"])),
                                            max(1, round(crop.height*settings["retry_ocr_scale"]))))
                        retry_key = digest({"crop_retry": hashlib.sha256(crop.tobytes()).hexdigest(),
                                            "size": crop.size})
                        if retry_key in cache.records:
                            retried = cache.records[retry_key]
                            stats["cached_retries"] += 1
                        else:
                            if engine is None:
                                engine = measured("ocr_model_load", adapter, model_path, options)
                            retried = measured("ocr_crop_retry", engine.recognize, crop)
                            validate_lines(retried, crop.width, crop.height)
                            cache.put(retry_key, retried)
                            stats["ocr_calls"] += 1
                            stats["crop_retries"] += 1
                        validate_lines(retried, crop.width, crop.height)
                        retry_text = " ".join(line["text"] for line in sorted(retried, key=lambda l: bounds(l["polygon"])[1]))
                        retry_confidence = min((l["confidence"] for l in retried), default=0)
                        suggestions.append({"reason": "crop-retry", "text": retry_text, "confidence": retry_confidence})
                        if normalized_text(retry_text) == normalized_text(text) and retry_confidence >= settings["ocr_review_confidence"]:
                            reasons = [r for r in reasons if r != "low-confidence"]
                        elif retry_text and normalized_text(retry_text) != normalized_text(text):
                            reasons.append("ocr-ambiguity")
                    reference = crop_thumb(thumb, box, width, height)
                    track = next((a for a in active if same_kind(a) and a["id"] not in matched and box_overlap(a["bbox"], box) > 0.65
                                  and a.get("rotation", 0) == group["rotation"]
                                  and normalized_text(a["text"]) == normalized_text(text)
                                  and a.get("language",args.source_language) == language
                                  and max(abs(x-y) for x, y in zip(a["bbox"], box)) <= settings["max_geometry_drift"]), None)
                    if track is None:
                        track = next((a for a in active if same_kind(a) and a["id"] not in matched and box_overlap(a["bbox"], box) > 0.65
                                      and a.get("rotation", 0) == group["rotation"]
                                      and confusable_text(a["text"]) == confusable_text(text)
                                      and a.get("language",args.source_language) == language
                                      and max(abs(x-y) for x, y in zip(a["bbox"], box)) <= settings["max_geometry_drift"]
                                      and image_difference(a["_reference"], reference) <= settings["change_threshold"]), None)
                        if track is not None:
                            track["review_reasons"] = sorted(set(track["review_reasons"] + ["ocr-ambiguity"]))
                            track["suggestions"].append({"reason": "recognition-disagreement", "text": text, "timestamp": t})
                    if track is None:
                        moving = any(same_kind(a) and normalized_text(a["text"]) == normalized_text(text) for a in active)
                        # Stop an old label where different text takes its place.
                        for old in active:
                            if same_kind(old) and box_overlap(old["bbox"], box) > 0.5:
                                old["end"] = min(old["end"], t)
                        active = [a for a in active if not same_kind(a) or box_overlap(a["bbox"], box) <= 0.5]
                        onset = t
                        for earlier, earlier_thumb in reversed(recent):
                            if moving:
                                break  # A moving block changes position at sample time.
                            if image_difference(crop_thumb(earlier_thumb, box, width, height), reference) > settings["change_threshold"]:
                                break
                            onset = earlier
                        # Do not backdate a new label across a previous label at the same position.
                        onset = max([onset] + [min(t, a["end"]) for a in tracks if same_kind(a) and box_overlap(a["bbox"], box) > 0.5])
                        polygon = group["lines"][0]["polygon"] if len(group["lines"]) == 1 else [
                            [box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]]
                        style = measured("background_estimation", estimate_background, image, polygon, settings)
                        if moving:
                            reasons.append("moving-text")
                        if style["contrast"] < settings["minimum_contrast"]:
                            reasons.append("low-contrast")
                        if group["vertical"] or any(rotation(l["polygon"]) > settings["max_rotation_degrees"] for l in group["lines"]):
                            reasons.append("rotated-text")
                        track = {"id": f"t-{len(tracks)+1:06d}", "start": onset, "end": t,
                                 "bbox": box, "polygon": polygon, "raw_text": raw, "text": text,
                                 "rotation": group["rotation"],
                                 "language": language, "language_evidence": language_evidence,
                                 "lines": group["lines"], "line_count": len(group["lines"]),
                                 "confidence": group["confidence"], "style": style,
                                 "review_reasons": sorted(set(reasons)), "suggestions": suggestions,
                                 "dictionary_review": dictionary_evidence,
                                 "reviewed": False, "enabled": True, "observations": [],
                                 "review_frame": {"timestamp": t, "pts": frame.pts,
                                                  "time_base": str(frame.time_base),
                                                  "image": sample_image}, "_reference": reference}
                        tracks.append(track)
                        active.append(track)
                        crop = image.crop(tuple(map(int, box)))
                        crop_hash = hashlib.sha256(crop.tobytes()).hexdigest()[:12]
                        # Keep historical crops usable when filtering changes track IDs.
                        track["review_crop"] = f"t-{image_prefix}{track['id'][2:]}-{crop_hash}.png"
                        track["review_image"] = sample_image
                        measured("save_crop", save_review_image, crop, review_dir / track["review_crop"],
                                 overwrite=not preserve_review_images)
                    else:
                        if not unchanged:
                            track["review_reasons"] = sorted(set(track["review_reasons"] + reasons))
                            track["suggestions"].extend(suggestions)
                        if max(abs(a-b) for a, b in zip(box, track["bbox"])) > settings["max_geometry_drift"]:
                            track["review_reasons"] = sorted(set(track["review_reasons"] + ["moving-text"]))
                    if excluded:
                        track.update(enabled=False, reviewed=True, review_status="rejected", review_reasons=[],
                                     automatic_discard={"reason":"below-minimum-length" if short else "ocr-include-no-match",
                                                        "minimum_characters":args.ocr_min_length,
                                                        "character_count":character_count})
                        if pattern_excluded:
                            track["automatic_discard"]["pattern"] = include_pattern.pattern
                    track["end"] = t + args.video_translation_interval + settings["end_padding_ms"]/1000
                    matched.add(track["id"])
                    track["observations"].append({"timestamp": t, "pts": frame.pts, "time_base": str(frame.time_base),
                                                  "raw_text": raw, "confidence": group["confidence"],
                                                  "bbox": box, "reused": unchanged,
                                                  "language": language, "sample_image": sample_image,
                                                  "region_changed_since_sample": track.pop("_region_changed", False)})
                    if draw:
                        draw.rectangle(box, outline="gray" if excluded else "red" if track["review_reasons"] else "lime", width=2)
                if merge_results is not None and getattr(args, 'auto_merge', True):
                    from types import SimpleNamespace
                    from .visual_merge_cli import recognize_frame_merges
                    recognize_frame_merges(image, [track for track in active if track['id'] in matched],
                        {'timestamp': t, 'pts': frame.pts, 'time_base': str(frame.time_base)}, args,
                        SimpleNamespace(recognize=recognize_merge_crop), settings,
                        merge_results, merge_groups)
                for old in active:
                    if old["id"] not in matched:
                        old["end"] = min(old["end"], t)
                active = [a for a in active if a["id"] in matched]
                # Snapshot every sampled frame before glossary, automatic joins,
                # translation or later manual review can change the text.
                frame_records.append({"id": (frame.review_id if review_samples is not None else f"f-{stats['samples']:06d}"),
                                      "timestamp": t, "pts": frame.pts,
                                      "time_base": str(frame.time_base), "image": sample_image,
                                      **summarize_frame_text(group["raw_text"] for group in groups)})
                # One review image per actual OCR event, no full frame dump.
                if annotated is not None:
                    annotated.thumbnail((1280, 1280))
                    measured("save_context", save_review_image, annotated, review_dir / context_image,
                             overwrite=not preserve_review_images)
                if scan_checkpoint and progress.duration:
                    reached = min(99, int(t * 100 / progress.duration)) // 3 * 3
                    if reached > milestone:
                        saved_tracks = [{key: value for key, value in track.items() if key != '_reference'}
                                        for track in tracks]
                        cache.flush(force=True)
                        save_ocr_scan(checkpoint, identity, scan_document(saved_tracks), merge_results, resume_state={
                            'stamp': stamp, 'milestone': reached, 'next_sample': next_sample, 'next_probe': next_probe,
                            'last_ocr_time': last_ocr_time, 'previous_lines': previous_lines,
                            'active': [(track['id'], encode_thumb(track['_reference'])) for track in active],
                            'recent': [(when, encode_thumb(thumb)) for when, thumb in recent],
                            'previous_thumb': encode_thumb(previous_thumb),
                            'previous_ocr_thumb': encode_thumb(previous_ocr_thumb),
                            'merge_groups': list(merge_groups.items()),
                        })
                        milestone = reached
                report(t, f"{stats['ocr_calls']} calls | {len(tracks)} tracks | {stats['cached_samples']} cached samples")
            if origin is None or (last_t <= 0 and _scan_part is None):
                raise ValueError("The selected range contains no decoded video frames.")
            if range_end is not None:
                last_t = min(last_t, range_end - range_start)
            for track in tracks:
                track.pop("_reference", None)
                track.pop("_region_changed", None)
                track["end"] = min(track["end"], last_t)
            document = scan_document([track for track in tracks if track["end"] > track["start"]])
        cache.finish()
        if scan_checkpoint:
            save_ocr_scan(checkpoint, identity, document, merge_results)
        report(last_t, f"{stats['ocr_calls']} calls | {len(tracks)} tracks | {stats['cached_samples']} cached samples", complete=True)
        return document
    except BaseException:
        cache.preserve_pending()
        raise


def load_visual(path, media, source_language, target_language=None):
    document = load_json(path)
    inherit_warnings(document)
    return validate_visual(document, media, source_language, target_language)


def matches_visual_range_request(args, source):
    from .time_range import requested_range

    start, end = requested_range(args)
    return source.get("range_request") == {"start": start, "end": end}


def validate_visual(document, media=None, source_language=None, target_language=None):
    if (not isinstance(document, dict) or document.get("schema_version") != "1.0"
            or document.get("kind") != "visual-text" or document.get("stage") not in ("ocr","translated")
            or not isinstance(document.get("tracks"), list)):
        raise ValueError("Expected a completed visual-text schema 1.0 JSON document.")
    source = document.get("source", {})
    if "ocr_include" in document.get("processing", {}):
        from .visual_text import ocr_include_argument
        ocr_include_argument(document["processing"]["ocr_include"])
    if "ocr_include_stage" in document.get("processing", {}):
        from .visual_text import ocr_include_stage
        ocr_include_stage(document["processing"]["ocr_include_stage"])
    if media is not None and any(source.get(k) != v for k, v in file_identity(media).items()):
        raise ValueError("Visual JSON source does not match --input.")
    if source_language is not None and document.get("source_language") != source_language:
        raise ValueError("Visual JSON source language differs from --source-language.")
    if not isinstance(document.get("source_language"),str):
        raise ValueError("Visual JSON must declare its primary source language.")
    primary = normalize_language(document["source_language"])
    secondary = document.get("secondary_source_language")
    if secondary is not None:
        secondary = normalize_language(secondary)
        if secondary == primary:
            raise ValueError("Visual primary and secondary source languages must differ.")
    if target_language and document.get("target_language") != target_language:
        raise ValueError("Translated visual JSON target differs from --target-language.")
    if target_language and document.get("stage") != "translated":
        raise ValueError("Rendering requires a completed translated visual JSON.")
    for name in ("width", "height"):
        if type(source.get(name)) is not int or source[name] <= 0:
            raise ValueError("Visual JSON needs positive source dimensions.")
    for name in ("time_origin", "duration"):
        if type(source.get(name)) not in (int, float) or not math.isfinite(source[name]):
            raise ValueError("Visual JSON has invalid source timing.")
    identifiers = set()
    for track in document["tracks"]:
        if not isinstance(track, dict) or not isinstance(track.get("id"), str) or track["id"] in identifiers:
            raise ValueError("Visual track IDs must be unique strings.")
        identifiers.add(track["id"])
        if any(type(track.get(k)) not in (int, float) or not math.isfinite(track[k]) for k in ("start", "end")):
            raise ValueError("Visual track times must be finite.")
        if not 0 <= track["start"] < track["end"] <= source["duration"] + 0.001:
            raise ValueError("Visual track timing exceeds the source timeline.")
        from .visual_timeline import validate_display_spans
        validate_display_spans(track, source["duration"])
        manual = track.get("manual_created") is True
        if "manual_created" in track and type(track["manual_created"]) is not bool:
            raise ValueError("Visual manual_created must be boolean.")
        pending_merge = (bool(track.get("_manual_ocr_request")) and bool(track.get("merged_from"))
                         and isinstance(track.get("_merge_ocr_fallback"), str)
                         and bool(track["_merge_ocr_fallback"].strip()))
        if not isinstance(track.get("text"), str) or (not track["text"].strip() and not manual and not pending_merge):
            raise ValueError("Visual tracks require nonempty source text.")
        if normalize_language(track.get("language",primary)) not in (primary,secondary):
            raise ValueError("Visual track language must match the declared primary or secondary language.")
        validate_lines([{"text": track["text"] or "manual region", "polygon": track["polygon"], "confidence": track["confidence"]}],
                       source["width"], source["height"])
        if track.get("bbox") != bounds(track["polygon"]):
            raise ValueError("Visual track bbox must match its polygon.")
        if type(track.get("line_count")) is not int or track["line_count"] <= 0:
            raise ValueError("Visual line_count must be a positive integer.")
        for name in ("enabled", "reviewed"):
            if type(track.get(name)) is not bool:
                raise ValueError(f"Visual track {name} must be a boolean.")
        if "sample_background" in track and type(track["sample_background"]) is not bool:
            raise ValueError("Visual track sample_background must be a boolean.")
        if type(track.get("rotation", 0)) is not int or track.get("rotation", 0) not in (0, 90, 270):
            raise ValueError("Visual track rotation must be 0, 90 or 270.")
        if not isinstance(track.get("review_reasons"), list) or any(not isinstance(v, str) for v in track["review_reasons"]):
            raise ValueError("Visual review_reasons must be an array of strings.")
        if "translated_text" in track and (not isinstance(track["translated_text"], str) or not track["translated_text"].strip()):
            raise ValueError("translated_text must be nonempty when supplied.")
        if "review_status" in track and track["review_status"] not in ("accepted","rejected"):
            raise ValueError("Visual review_status must be accepted or rejected when present.")
    if document.get("processing", {}).get("ocr_save_review_frames", "all") not in ("all", "parent", "none"):
        raise ValueError("Visual processing.ocr_save_review_frames must be all, parent or none.")
    groups = document.get("processing", {}).get("visual_review", {}).get("similar_frame_groups", [])
    visual_review = document.get("processing", {}).get("visual_review", {})
    for key in ("show_final_text", "hide_children"):
        if key in visual_review and type(visual_review[key]) is not bool:
            raise ValueError(f"{key} must be true or false.")
    if "frame_transfer_mode" in visual_review:
        from .visual_transfer import MODES
        mode = visual_review["frame_transfer_mode"]
        if not isinstance(mode, str) or mode not in MODES:
            raise ValueError("frame_transfer_mode must be a supported frame copy mode.")
    if "child_track_matching" in visual_review:
        from .visual_transfer import validate_region_matching
        validate_region_matching(visual_review["child_track_matching"])
    if ("frame_transfer_hide_children" in visual_review and
            type(visual_review["frame_transfer_hide_children"]) is not bool):
        raise ValueError("frame_transfer_hide_children must be true or false.")
    if not isinstance(groups, list):
        raise ValueError("similar_frame_groups must be an array.")
    used_frames = set()
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("Similar-frame groups must be objects.")
        parent, children = group.get("parent_frame"), group.get("child_frames")
        if (not isinstance(parent, str) or not parent or not isinstance(children, list)
                or any(not isinstance(name, str) or not name for name in children)
                or len(children) != len(set(children)) or parent in children):
            raise ValueError("A similar-frame group needs one parent and unique child frame names.")
        members = {parent, *children}
        if len(members) < 2 or used_frames & members:
            raise ValueError("Similar-frame groups must contain at least two disjoint frames.")
        used_frames.update(members)
    return document


def secondary_translation_path(path, language, target):
    if path.name.lower().endswith(".json.gz"):
        path = path.with_suffix("")
    return path.with_name(f"{path.stem}.{language}-{target}{path.suffix}")


def translation_plans(args, document=None):
    languages = {args.source_language}
    if args.secondary_source_language and document is None:
        languages.add(args.secondary_source_language)
    if document:
        languages.update(track.get("language",args.source_language) for track in document["tracks"]
                         if not track.get("pivot_source_missing") and not track.get("copy_backup")
                         and translate_rejected_track(args, track))
    plans = {}
    for language in sorted(languages):
        if language == args.target_language:
            continue
        model = model_config("translate", args.config_path, language, args.target_language, backend=args.translation_backend)
        path = args.translation_model_path if language == args.source_language else None
        plans[language] = (model, (path or Path(model["directory"])).expanduser().resolve())
    return plans


def translate_rejected_track(args, track):
    return (not track.get('merge_hidden') and (getattr(args, 'translate_rejected', False) or
            (track.get('enabled', True) and track.get('review_status') != 'rejected')))


def visual_batch_size(units, configured, backend):
    from .translation_batching import translation_batch_size
    return translation_batch_size((unit[2] for unit in units), configured, backend)


def translate_tracks(args, document, path, model, model_path):
    from .translation_cleanup import TranslationCleanup
    cleanup = TranslationCleanup.from_config(args.config_path)
    result = copy.deepcopy(document)
    result["stage"], result["target_language"] = "translated", args.target_language
    result['processing']['translation_cleanup'] = cleanup.configuration
    groups = {}
    passed = 0
    for track in result["tracks"]:
        if track.get("copy_backup"):
            continue
        if track.get("merge_hidden"):
            track.pop("translated_text", None)
            track["translation_status"] = "skipped-merge-hidden"
            continue
        # A previously translated document is a reusable source, including its
        # rejected/unclear tracks. Never carry their old target text into a new render.
        track.pop("translated_text", None)
        track.pop('translation_model_text', None)
        track.pop('translation_terminology', None)
        track.pop("translation_status", None)
        track.pop("translation_outdated", None)
        track.pop("translation_dictionary_review", None)
        if track.get("pivot_source_missing"):
            track.pop("_translation_request", None)
            track["translation_status"] = "missing-pivot-source"
            continue
        if not track["text"].strip():
            track["translation_status"] = "manual-text-required"
            continue
        language = track.get("language",args.source_language)
        if language == args.target_language:
            # A literal copy needs no inference or OCR-review approval. Keep
            # inclusion/rejection decisions unchanged, including for short text.
            track["translated_text"] = track["text"]
            track["translation_status"] = "already-target-language"
            passed += 1
            continue
        if not translate_rejected_track(args, track):
            track['translation_status'] = 'skipped-rejected'
            continue
        if (getattr(args, "hide_text_for_review", False) and not track["reviewed"] and
                set(track["review_reasons"]) & {"low-confidence","ocr-ambiguity"}):
            continue
        groups.setdefault(language,[]).append(track)
    if set(groups) == {args.source_language} and not passed:
        return _translate_track_group(args,result,path,model,model_path)
    if passed:
        print(f"Preserving {passed} visual blocks already in {args.target_language}.",file=sys.stderr,flush=True)
    # Resolve all actual pairs before loading a model for any group.
    plans = {}
    for language in groups:
        if language == args.source_language:
            plans[language] = model, model_path
        else:
            resolved = model_config("translate",args.config_path,language,args.target_language,backend=args.translation_backend)
            plans[language] = resolved, Path(resolved["directory"]).expanduser().resolve()
    metadata = {}
    for language, tracks in groups.items():
        group_args = copy.copy(args)
        group_args.source_language = language
        group_doc = {**result,"tracks":tracks,"processing":copy.deepcopy(result["processing"])}
        group_path = path if language == args.source_language else secondary_translation_path(path,language,args.target_language)
        translated = _translate_track_group(group_args,group_doc,group_path,*plans[language])
        by_id = {track["id"]:track for track in translated["tracks"]}
        for track in tracks:
            track.update(by_id[track["id"]])
        metadata[language] = translated["processing"].get("translation",{})
    result["processing"]["translation"] = {"language_groups":metadata,"already_target_blocks":passed}
    if not groups:
        print(format_progress(100, 0, "Visual translation", f"{passed} blocks already in target language; no model needed."),file=sys.stderr,flush=True)
    return result


def _translate_track_group(args, document, path, model, model_path):
    from .translation_cleanup import TranslationCleanup
    cleanup = TranslationCleanup.from_config(args.config_path)
    from .dependencies import ensure_dependencies
    from .gpu_errors import gpu_call
    from .translation import source_pieces

    progress_started = time.monotonic()
    result = copy.deepcopy(document)
    progress_label = f"Visual translation ({args.source_language}->{args.target_language})"
    result["stage"], result["target_language"] = "translated", args.target_language
    eligible = [t for t in result["tracks"] if not t.get("copy_backup") and not t.get("pivot_source_missing") and
                translate_rejected_track(args, t) and
                (not getattr(args, "hide_text_for_review", False) or t["reviewed"] or
                 not set(t["review_reasons"]) & {"low-confidence", "ocr-ambiguity"})]
    if not eligible:
        print("No accepted visual text to translate. Review OCR JSON and mark corrected tracks reviewed=true.", file=sys.stderr)
        print(format_progress(100, time.monotonic()-progress_started, progress_label, "0/0 unique blocks"), file=sys.stderr, flush=True)
        return result
    setup = stage_args(args, "translate", model, model_path, args.translation_device)
    ensure_model(setup)
    adapter = backend_class("translate", model["backend"], args.config_path, model=model)
    adapter.validate_model(model_path)
    ensure_dependencies(setup)
    options = parse_options(args.translation_backend_option, adapter.options)
    from .language_config import load_language_config, language_config_path
    movie_config = load_language_config(language_config_path(document), missing_ok=True)
    identity = {"version": 1, "source": args.source_language, "target": args.target_language,
                "configuration": adapter.configuration, "options": options, "device": args.translation_device,
                "files": [file_identity(p) for p in sorted(model_path.rglob("*")) if p.is_file()],
                "runtime": runtime_identity(adapter)}
    if model['backend'] == 'codex':
        identity['terminology'] = {key: movie_config.get(key, [])
                                   for key in ('translation_extension', 'translation_suggestions')}
    cache = VisualCache(visual_sidecar(path, ".translation-cache.jsonl"), identity, args.resume)
    from .translation_diagnostics import set_translation_contexts, report_translation_split
    from .backends.codex import LINE_BREAK, PUNCTUATION_FORMAT

    def translation_text(text):
        if model['backend'] == 'codex':
            return "\n".join(normalized_text(line) for line in LINE_BREAK.split(text)).strip()
        return normalized_text(text)

    tracks_by_text = {}
    for track in eligible:
        tracks_by_text.setdefault(translation_text(track["text"]), []).append(track)

    def split_context(text):
        matches = tracks_by_text[text]
        return {"source_track_ids": [track["id"] for track in matches],
                "source_start": min(track["start"] for track in matches),
                "source_end": max(track["end"] for track in matches),
                "source_language": args.source_language, "target_language": args.target_language,
                "source_block_text": text}

    split_diagnostics = {}
    backend = None
    unique = {translation_text(t["text"]): None for t in eligible}
    from .language_config import load_language_config, language_config_path, remembered_translation, apply_translation_suggestions
    remembered_blocks = 0
    remembered_texts = set()
    missing = []
    for text in unique:
        remembered = remembered_translation(document, text, args.source_language, args.target_language, config=movie_config)
        if remembered is not None:
            unique[text] = remembered
            remembered_texts.add(text)
            remembered_blocks += 1
            continue
        cache_key = {"text": text, "identity": identity}
        if model['backend'] == 'codex' and ("\n" in text or "<br>" in text):
            cache_key["input_format"] = PUNCTUATION_FORMAT
        key = digest(cache_key)
        if key in cache.records:
            value = cache.records[key]
            if isinstance(value, dict) and set(value) == {"text", "translation_splits"}:
                records = value["translation_splits"]
                if not isinstance(records, list) or any(
                        not isinstance(record, dict) or not isinstance(record.get("source_text"), str)
                        or not isinstance(record.get("source_chunks"), list)
                        or not all(isinstance(chunk, str) for chunk in record["source_chunks"])
                        or record.get("chunk_count") != len(record["source_chunks"])
                        for record in records):
                    raise ValueError("Corrupt visual translation split diagnostics.")
                split_diagnostics[text] = [{**record, **split_context(text)} for record in records]
                for record in split_diagnostics[text]:
                    report_translation_split(record)
                value = value["text"]
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Corrupt visual translation cache.")
            unique[text] = value
        else:
            missing.append((text, key))
    if args.resume and missing:
        from .parallel_translation import recover_visual_journals
        journal_path = visual_sidecar(path, '.translation-cache.jsonl')
        recovered = recover_visual_journals(journal_path, identity)
        remaining = []
        for text, key in missing:
            if text in recovered:
                unique[text] = recovered[text]
                cache.put(key, recovered[text])
            else:
                remaining.append((text, key))
        missing = remaining
        cache.flush(force=True)
    reused = len(unique)-len(missing)
    try:
        if missing:
            backend = gpu_call(setup, adapter, model_path, options,
                               target_prefix=model.get("target_prefix", ""), device=args.translation_device)
            if hasattr(backend, "set_document"):
                backend.set_document(document, config=movie_config)
        # Batch independent labels, splitting oversized blocks without truncation.
        units = []
        for text, key in missing:
            pieces = list(source_pieces({"id": key, "text": text, "start": 0, "end": 1}, backend))
            units.extend((text, key, piece["source_text"]) for piece in pieces)
        outputs = {text: [] for text, _ in missing}
        counts = {text: sum(u[0] == text for u in units) for text, _ in missing}
        completed, last_percent = reused, reused*100//max(1, len(unique))
        initial_percent = reused*100/max(1,len(unique))
        print(format_progress(last_percent, time.monotonic()-progress_started, progress_label,
                              f"{completed}/{len(unique)} unique blocks | {reused} cached",
                              initial_percent=initial_percent), file=sys.stderr, flush=True)
        from .parallel_translation import validate_threads, translate_blocks, remove_block_journals
        threads = validate_threads(args, adapter.name)
        batch_size = visual_batch_size(units, args.batch_size, adapter.name)
        parallel_values, block_journals = None, []
        if threads > 1:
            parallel_values, block_journals = translate_blocks(backend,
                [{'source_text': unit[2]} for unit in units], threads=threads,
                batch_size=batch_size, checkpoint_path=visual_sidecar(path, '.translation-cache.jsonl'),
                signature=identity, resume=args.resume, visual=True,
                progress_label=progress_label, progress_started=progress_started)
        from .translation_batching import translation_batches
        for offset, batch in translation_batches(units, 0, batch_size, adapter.name, lambda unit: unit[2]):
            set_translation_contexts(backend, [split_context(unit[0]) for unit in batch])
            values = ([parallel_values[offset+i] for i in range(len(batch))] if parallel_values is not None else
                      gpu_call(setup, backend.translate_batch, [u[2] for u in batch]))
            for record in getattr(backend, "last_translation_splits", []):
                split_diagnostics.setdefault(record["source_block_text"], []).append(copy.deepcopy(record))
            if len(values) != len(batch) or any(not isinstance(v, str) or not v.strip() for v in values):
                raise ValueError("Translation backend returned invalid visual text results.")
            for (text, key, _), value in zip(batch, values):
                outputs[text].append(value)
                if len(outputs[text]) == counts[text]:
                    unique[text] = " ".join(outputs[text])
                    cached = ({"text": unique[text], "translation_splits": split_diagnostics[text]}
                              if split_diagnostics.get(text) else unique[text])
                    cache.put(key, cached)
                    completed += 1
            percent = completed*100//max(1, len(unique))
            if parallel_values is None and percent > last_percent:
                print(format_progress(percent, time.monotonic()-progress_started, progress_label,
                                      f"{completed}/{len(unique)} unique blocks",
                                      initial_percent=initial_percent), file=sys.stderr, flush=True)
                last_percent = percent
        for track in eligible:
            key = translation_text(track['text'])
            raw = unique[key]
            if key in remembered_texts:
                track['translated_text'] = raw
                track.pop('translation_model_text', None)
            else:
                track['translation_model_text'] = raw
                track['translated_text'], applied = apply_translation_suggestions(
                    document, track['text'], cleanup.apply(raw, args.target_language), args.source_language, args.target_language,
                    config=movie_config)
                if track['translation_model_text'] == track['translated_text']:
                    track.pop('translation_model_text', None)
                if applied:
                    track['translation_terminology'] = applied
        result['processing']['translation_cleanup'] = cleanup.configuration
        result["processing"]["translation"] = {"unique_blocks": len(unique), "reused_blocks": reused, "identity": identity,
            "remembered_blocks": remembered_blocks,
            "retranslation": {"backend":model["backend"],"model_path":str(model_path.resolve()),
                              "source":args.source_language,"target":args.target_language,
                              "target_prefix":model.get("target_prefix",""),"device":args.translation_device,
                              "batch_size":args.batch_size,
                              "options":{**{name:spec.default for name,spec in adapter.options.items()},**options}}}
        cache.finish()
        remove_block_journals(block_journals)
        return result
    except BaseException:
        cache.preserve_pending()
        raise
    finally:
        if backend is not None:
            torch = getattr(backend, "torch", None)
            del backend
            if args.translation_device == "cuda" and torch is not None:
                torch.cuda.empty_cache()


def visual_output_paths(args, media):
    from .artifact_naming import requested_source, artifact_stem

    source = getattr(args, "range_naming_source", None) or requested_source(args, media)
    visual_input = getattr(args, "visual_input_path", None)
    folder = visual_input.parent if visual_input else media.parent / f"{media.stem}_generated"
    from .output import output_in_directory
    def default_visual(language):
        plain = folder / f"{artifact_stem(media.stem, language, 'visuals', source)}.json"
        compressed = plain.with_name(plain.name + ".gz")
        return plain if plain.is_file() else compressed
    return tuple(path.expanduser().resolve() for path in (
        args.ocr_output or default_visual(args.source_language),
        args.translation_output or default_visual(args.target_language),
        output_in_directory(args.output, folder / f"{artifact_stem(media.stem, args.target_language, 'visuals', source)}.mp4")))


@warning_stage('translate-video-text')
def run_video_translation(args):
    if getattr(args, "merge_existing", None) is not None:
        from .visual_merge_cli import run_merge_existing
        return run_merge_existing(args)
    if args.input is None:
        raise ValueError("--input is required unless --merge-existing selects a visual JSON.")
    from .visual_merge_cli import merge_parameters
    merge_parameters(args)  # Reject invalid thresholds before inference or downloads.
    if (getattr(args, "mirror_attributes", False) or getattr(args, "mirror_added_deleted_regions", False)) and not getattr(args, "mirror_back", False):
        raise ValueError("--mirror-attributes and --mirror-added-deleted-regions require --mirror-back.")
    if getattr(args, "mirror_added_deleted_regions", False) and not getattr(args, "mirror_attributes", False):
        raise ValueError("--mirror-added-deleted-regions requires --mirror-attributes.")
    if getattr(args, "mirror_back", False):
        if getattr(args, "regroup", False):
            raise ValueError("--mirror-back and --regroup cannot be combined.")
        from .visual_pivot import run_mirror_back
        return run_mirror_back(args)
    if getattr(args, "regroup", False):
        return run_group_similar_frames(args)
    visual_input = None
    input_document = None
    input_path = args.input.expanduser().resolve()
    if is_visual_json_path(input_path):
        visual_input = input_path
        input_document = load_visual(visual_input, None, None)
        recorded_media = input_document["source"].get("path")
        if not isinstance(recorded_media, str) or not recorded_media.strip():
            raise ValueError("Visual JSON must record the original video in source.path.")
        args.visual_input_path = visual_input
        args.range_naming_source = input_document["source"]
        args.skip = list(dict.fromkeys([*args.skip, "ocr"]))
        if args.ocr_output is not None and args.ocr_output.expanduser().resolve() != visual_input:
            raise ValueError("With visual JSON --input, --ocr-output must be omitted or refer to that same JSON.")
        if "translate" not in args.skip:
            args.ocr_output = visual_input
        else:
            if args.translation_output is not None and args.translation_output.expanduser().resolve() != visual_input:
                raise ValueError("With visual JSON --input and --skip translate, omit --translation-output or select that same JSON.")
            args.translation_output = visual_input
        from .time_range import has_range
        selection = input_document["source"].get("time_range")
        if selection and not has_range(args):
            args.range_from, args.range_to = selection["start"], selection["end"]
    args.source_language = normalize_language(args.source_language)
    if args.secondary_source_language:
        args.secondary_source_language = normalize_language(args.secondary_source_language)
        if args.secondary_source_language == args.source_language:
            raise ValueError("--secondary-source-language must differ from --source-language.")
    if args.target_language:
        args.target_language = normalize_language(args.target_language)
    stages = [s for s in ("ocr", "translate", "render") if s not in args.skip]
    limit = ("ocr", "translate", "render").index(args.stop_after)
    stages = [s for s in stages if ("ocr", "translate", "render").index(s) <= limit]
    if not stages:
        print("All visual-text stages skipped.")
        return 0
    from .time_range import requested_range, has_range

    requested_range(args)
    for name in ("video_translation_interval",):
        value = getattr(args, name)
        if value is not None and (not math.isfinite(value) or value <= 0):
            raise ValueError(f"--{name.replace('_', '-')} must be finite and positive.")
    if args.batch_size <= 0:
        raise ValueError("--batch-size must be positive.")
    if args.ocr_min_length < 0:
        raise ValueError("--ocr-min-length must be nonnegative (0 disables filtering).")
    rotation_angles(getattr(args, "ocr_rotation", "90,270"))
    for name in ("ocr_threads", "ocr_scan_workers", "ocr_merge_workers"):
        try:
            thread_setting(getattr(args, name, 1))
        except ValueError as error:
            raise ValueError(f"--{name.replace('_', '-')}: {error}") from error
    parent_position = getattr(args, "similar_frame_parent_position", None)
    if parent_position is not None and parent_position < 1:
        raise ValueError("--similar-frame-parent-position must be a positive integer.")
    lookahead_seconds = getattr(args, "lookahead_seconds", None)
    if lookahead_seconds is not None and (not math.isfinite(lookahead_seconds) or lookahead_seconds <= 0):
        raise ValueError("--lookahead-seconds must be finite and positive.")
    if args.ocr_review_confidence is not None and (not math.isfinite(args.ocr_review_confidence) or not 0 <= args.ocr_review_confidence <= 1):
        raise ValueError("--ocr-review-confidence must be a finite fraction between 0 and 1.")
    if any(s in stages for s in ("translate", "render")) and not args.target_language:
        raise ValueError("--target-language is required for translation/rendering.")
    if args.source_language == args.target_language:
        raise ValueError("Source and target languages must differ.")
    if args.translated_audio and "render" not in stages:
        raise ValueError("--translated-audio requires an enabled render stage.")
    if args.audio_stream is not None and (args.audio_stream < 0 or not args.translated_audio):
        raise ValueError("--audio-stream must be nonnegative and requires --translated-audio.")
    media = (Path(input_document["source"]["path"]).expanduser().resolve()
             if visual_input else input_path)
    requires_media = visual_input is None or "render" in stages
    if requires_media and not media.is_file():
        raise ValueError(f"Input video not found: {media}")
    if has_range(args) and not visual_input:
        from .artifact_naming import requested_source
        from .media import media_duration

        ensure_packages({"av": ("av", "av>=11")}, args.auto_install)
        args.range_naming_source = requested_source(args, media, media_duration(media, video=True))
    config = read_config(args.config_path)
    if "ocr" in stages and getattr(args, "harmonize_text", True):
        from .visual_harmonization import settings_for
        settings_for(args, config)  # Reject invalid thresholds before setup/inference.
    settings = settings_from_config(config, ocr_review_confidence=args.ocr_review_confidence)
    ocr_path, translated_path, output = visual_output_paths(args, media)
    if output.suffix.lower() != ".mp4" or not all(map(is_visual_json_path, (ocr_path, translated_path))):
        raise ValueError("Visual video output requires .mp4; OCR/translation outputs require .json or .json.gz.")
    if len({ocr_path, translated_path, output}) != 3:
        raise ValueError("Visual output paths must be distinct.")
    preserve_review_images = False
    review_images = ()
    quality_resume = getattr(args, "_ocr_quality_resume", None) if "ocr" in stages else None
    if (quality_resume is None and "ocr" in stages and args.resume
            and args.overwrite is not True and ocr_path.is_file()
            and visual_sidecar(ocr_path, ".correction-cache.jsonl").is_file()):
        from .visual_ocr_quality import matches_legacy_correction_checkpoint
        saved_identity = file_identity(ocr_path)
        saved_document = load_visual(ocr_path, media, args.source_language)
        if (matches_visual_range_request(args, saved_document["source"])
                and matches_legacy_correction_checkpoint(saved_document, args, ocr_path, config)):
            if file_identity(ocr_path) != saved_identity:
                raise ValueError("Saved OCR checkpoint changed during preflight. Restart to check the current file.")
            quality_resume = saved_identity
    scan_ocr = "ocr" in stages and quality_resume is None
    if scan_ocr:
        review_dir = visual_sidecar(ocr_path, ".review")
        if review_dir.exists() and not review_dir.is_dir():
            raise ValueError(f"Review image path is not a directory: {review_dir}")
        requested_overwrite = getattr(args, "pipeline_requested_overwrite", args.overwrite)
        preserve_review_images = (requested_overwrite is not True and args.resume and not ocr_path.exists()
                                  and (visual_sidecar(ocr_path, ".ocr-cache.jsonl").is_file()
                                       or visual_sidecar(ocr_path, ".ocr-parts").is_dir()))
        if args.overwrite is not True and not preserve_review_images and any(path.is_file() for path in review_dir.rglob("*")):
            raise ValueError(f"Review image folder already contains files: {review_dir}\n"
                             "Use --overwrite true to continue, or choose another --ocr-output path.")
        review_images = tuple(path for pattern in ("t-*.png", "f-*.jpg", "text-*.png", "sample-*.jpg")
                              for path in review_dir.glob(pattern))
    document = resumed_ocr = None
    if quality_resume is not None:
        if file_identity(ocr_path) != quality_resume:
            raise ValueError("Saved OCR checkpoint changed during preflight. Restart to check the current file.")
        resumed_ocr = load_visual(ocr_path, media, args.source_language)
        if resumed_ocr["stage"] != "ocr" or file_identity(ocr_path) != quality_resume:
            raise ValueError("Saved OCR checkpoint changed during preflight. Restart to check the current file.")
    if "ocr" not in stages and "translate" in stages:
        from .visual_pivot import select_translation_source
        saved = (validate_visual(input_document, media if requires_media else None)
                 if visual_input else load_visual(ocr_path, media, None))
        document = select_translation_source(saved, args.source_language)
    if "translate" not in stages and "render" in stages:
        document = (validate_visual(input_document, media, args.source_language, args.target_language)
                    if visual_input else load_visual(translated_path,media,args.source_language,args.target_language))
    if document is not None:
        inherit_warnings(document)
        secondary = document.get("secondary_source_language")
        if args.secondary_source_language is not None and args.secondary_source_language != secondary:
            raise ValueError("--secondary-source-language differs from saved OCR; rerun with OCR enabled to rebuild language decisions.")
        args.secondary_source_language = secondary
    model = model_config("ocr", args.config_path, backend=args.ocr_backend) if scan_ocr else None
    model_path = (args.ocr_model_path or Path(model["directory"])).expanduser().resolve() if model else None
    if model:
        for language in (args.source_language,args.secondary_source_language):
            if language is not None and language not in model.get("languages", []):
                raise ValueError(f"Selected OCR model does not declare support for {language}.")
    plans = translation_plans(args,document) if "translate" in stages else {}
    translation_model, translation_model_path = plans.get(args.source_language,(None,None))
    glossary = {}
    if args.glossary and scan_ocr:
        glossary = load_json(args.glossary.expanduser().resolve())
        if not isinstance(glossary, dict) or any(not isinstance(k, str) or not k.strip() or
                                               not isinstance(v, str) or not v.strip() for k, v in glossary.items()):
            raise ValueError("--glossary requires a JSON object of nonempty source text corrections.")
    protected = [media, *([visual_input] if visual_input else [])]
    if args.translated_audio:
        args.translated_audio = args.translated_audio.expanduser().resolve()
        if not args.translated_audio.is_file():
            raise ValueError(f"Translated audio not found: {args.translated_audio}")
        protected.extend([args.translated_audio, args.translated_audio.with_suffix(".json")])
    protected.extend(p.expanduser().resolve() for p in
                     (args.glossary, args.config_path, getattr(args, 'project_config_path', None)) if p)
    if args.font:
        from .fonts import font_selection
        protected.append(font_selection(args.font, config)[1])
    outputs = tuple(p for s, p in (("ocr", ocr_path), ("translate", translated_path), ("render", output),
                                   ("render", output.with_suffix(".render.json"))) if s in stages)
    if len(set(outputs)) != len(outputs):
        raise ValueError("Visual JSON, video and render report paths must be distinct.")
    # Skipped artifacts are protected inputs, never overwritten by another stage.
    protected.extend(p for s, p in (("ocr", ocr_path), ("translate", translated_path)) if s not in stages)
    translation_caches = [visual_sidecar(translated_path, ".translation-cache.jsonl")]
    translation_caches.extend(secondary_translation_path(translated_path, language, args.target_language)
                              .with_suffix(".translation-cache.jsonl")
                              for language in plans if language != args.source_language)
    cache_paths = [visual_sidecar(ocr_path, ".ocr-cache.jsonl"), *translation_caches]
    if "ocr" in stages:
        correction_path = visual_sidecar(ocr_path, '.correction-cache.jsonl').resolve()
        if correction_path in outputs:
            raise ValueError(f"OCR correction cache must be distinct from visual outputs: {correction_path}")
        cache_paths.append(correction_path)
        scan_path = visual_sidecar(ocr_path, '.ocr-scan.json.gz').resolve()
        if scan_path in outputs:
            raise ValueError(f"OCR scan checkpoint must be distinct from visual outputs: {scan_path}")
        cache_paths.extend((scan_path, visual_sidecar(ocr_path, '.ocr-scan.json').resolve()))
    extra_locations = [visual_sidecar(ocr_path, suffix).resolve() for suffix in (".review", ".ocr-parts")] if "ocr" in stages else []
    if scan_ocr:
        part_dir = visual_sidecar(ocr_path, ".ocr-parts").resolve()
        if any(item.is_relative_to(part_dir) for item in (*protected, *outputs, model_path)):
            raise ValueError("Input and output paths must be outside the OCR worker checkpoint directory.")
    for candidate in (*outputs, *review_images, *cache_paths, *extra_locations):
        if candidate in protected:
            raise ValueError(f"Visual output/cache must not replace an input: {candidate}")
        for root in (model_path, *(pair[1] for pair in plans.values())):
            if root and candidate.is_relative_to(root):
                raise ValueError("Visual outputs/cache must be outside model directories.")
    checked_outputs = tuple(path for path in outputs if quality_resume is None or path != ocr_path)
    args.overwrite = check_outputs(checked_outputs if preserve_review_images else checked_outputs + review_images,
                                   media, model_path, args.overwrite)
    # Validate reused artifacts and renderer dependencies before expensive inference.
    if document is not None and not matches_visual_range_request(args, document["source"]):
        start, end = requested_range(args)
        saved = document["source"].get("time_range") or {
            "start": 0, "end": document["source"]["duration"]}
        full_duration = document["source"].get("media_duration_seconds")
        if full_duration is not None:
            from .time_range import selected_range

            start, end = selected_range(args, full_duration)
        elif end is None and document["source"].get("range_request", {}).get("end") is not None:
            raise ValueError("Visual JSON contains a bounded range; reuse its --to/--sequence-length.")
        if (abs(saved["start"] - start) > 1e-6 or
                (end is not None and abs(saved["end"] - end) > 0.001 + 1e-9)):
            raise ValueError("Visual JSON range differs; reuse the same --from and --to/--sequence-length.")
    if "render" in stages:
        ensure_packages({"av": ("av", "av>=11"), "Pillow": ("PIL", "Pillow>=11,<13")}, args.auto_install)
        from .visual_render import preflight_render
        preflight_render(args, media, settings, document=document)
    if scan_ocr:
        args.active_command, args.active_device = "ocr", "cpu"
        merge_results = {}
        document = analyze_video(args, media, ocr_path, model, model_path, settings, glossary,
                                 merge_results=merge_results, preserve_review_images=preserve_review_images,
                                 scan_checkpoint=True)
        from .visual_merge_cli import auto_merge_document
        document = auto_merge_document(document, args, merge_results=merge_results)
        merge_results.clear()
        if getattr(args, 'ocr_intelligent_phrase_merge', True):
            from .visual_phrase_merge import merge_phrases
            document = merge_phrases(document, config, horizontal_distance=getattr(args, 'ocr_phrase_merge_horizontal_distance', '5%'),
                                     vertical_tolerance=getattr(args, 'ocr_phrase_merge_vertical_tolerance', '1%'),
                                     reject_after_merge=getattr(args, 'ocr_auto_reject', True))
        if getattr(args, "harmonize_text", True):
            from .visual_harmonization import harmonize_document, settings_for
            print("Harmonizing text boxes...", file=sys.stderr, flush=True)
            document = harmonize_document(document, **settings_for(args, config))
        from .visual_containment import hide_regions_inside_merges
        document = hide_regions_inside_merges(document)
        from .visual_frame_text import update_frame_text_lengths
        document = update_frame_text_lengths(document)
        from .visual_frame_similarity import group_similar_frames
        print("Grouping frames and building frame families...", file=sys.stderr, flush=True)
        document = group_similar_frames(
            document, lookahead_seconds=(lookahead_seconds if lookahead_seconds is not None
                                         else settings["similar_frame_lookahead_seconds"]),
            family_builder=getattr(args, "family_builder", None) or settings["family_builder"],
            minimum_frames=(args.minimum_frames if getattr(args, "minimum_frames", None) is not None
                            else settings["similar_frame_minimum_frames"]),
            parent_position=(parent_position or settings["similar_frame_parent_position"]),
            position_percent=(args.position_threshold if getattr(args, "position_threshold", None) is not None
                              else settings["similar_frame_position_percent"]),
            text_percent=(getattr(args, "family_text_threshold", None) if getattr(args, "family_text_threshold", None) is not None
                          else settings["similar_frame_text_percent"]),
            count_percent=(args.count_threshold if getattr(args, "count_threshold", None) is not None
                           else settings["similar_frame_count_percent"]))
        if getattr(args, "ocr_save_review_frames", "all") == "parent":
            from .visual_review_frames import save_parent_review_frames
            save_parent_review_frames(document, media, review_dir, preserve_existing=preserve_review_images)
        # Publish completed OCR before external correction, retaining it on failure.
        from .visual_review_serialization import ReviewTimestampCache
        document = ReviewTimestampCache().normalize(document)
        save_json(ocr_path, attach_warnings(document), args.overwrite, exact_timestamps=True)
    if "ocr" in stages:
        args.active_command, args.active_device = "ocr", "cpu"
        if resumed_ocr is not None:
            document = resumed_ocr
        if getattr(args, 'ocr_auto_reject', True) or getattr(args, 'ocr_auto_correct', True):
            from .visual_ocr_quality import process_ocr_quality
            record_checkpoint = getattr(args, "pipeline_ocr_checkpoint", None)
            checkpoint_identity = quality_resume or file_identity(ocr_path)

            def save_quality_document(completed):
                nonlocal checkpoint_identity
                if file_identity(ocr_path) != checkpoint_identity:
                    raise ValueError("Saved OCR checkpoint changed during correction. Restart to check the current file.")
                save_json(ocr_path, attach_warnings(completed), True, exact_timestamps=True)
                checkpoint_identity = file_identity(ocr_path)

            def save_rejection_checkpoint(completed):
                save_quality_document(completed)
                if record_checkpoint:
                    record_checkpoint(ocr_path)

            if record_checkpoint:
                record_checkpoint(ocr_path)
            if quality_resume is not None:
                print(f"Resuming OCR correction from saved visual tracks: {ocr_path}", file=sys.stderr, flush=True)
            document = process_ocr_quality(document, args, ocr_path, config,
                                           checkpoint=save_rejection_checkpoint,
                                           rejection_saved=quality_resume is not None and
                                           document.get("processing", {}).get("ocr_auto_reject", {}).get("enabled") is True)
            save_quality_document(document)
        args.result_ocr_json = ocr_path
        if getattr(args, "pipeline_artifact_complete", None):
            args.pipeline_artifact_complete("ocr", (ocr_path, translated_path, output))
        print(f"Wrote OCR tracks: {ocr_path}")
    if "translate" in stages:
        args.active_command, args.active_device = "translate", args.translation_device
        document = translate_tracks(args, document, translated_path, translation_model, translation_model_path)
        print("Translation inference complete. Checking dictionary coverage and preparing the final JSON...", flush=True)
        from .visual_dictionary import DictionaryReview
        assessor = DictionaryReview(config, config_path=args.config_path, auto_install=args.auto_install)
        if assessor.settings["enabled"]:
            document = assessor.assess_document(document)
        from .visual_frame_text import update_frame_text_lengths
        document = update_frame_text_lengths(document)
        from .visual_review_serialization import ReviewTimestampCache
        document = ReviewTimestampCache().normalize(document)
        save_json(translated_path, attach_warnings(document), args.overwrite,
                  review_source=visual_input or ocr_path, exact_timestamps=True)
        args.result_translation_json = translated_path
        if getattr(args, "pipeline_artifact_complete", None):
            args.pipeline_artifact_complete("translate", (ocr_path, translated_path, output))
        # Translation journals are recovery files, not user-facing artifacts.
        # Keep them if inference or publication fails; remove them only after
        # the translated document has been published successfully.
        from .parallel_translation import remove_translation_journals
        remove_translation_journals(translation_caches)
        print(f"Wrote translated visual text: {translated_path}")
    if "render" in stages:
        args.active_command, args.active_device = "translate-video-text", "cpu"
        # Re-read the published JSON through the same validation used by skipped stages.
        document = load_visual(translated_path, media, args.source_language, args.target_language)
        from .visual_render import render_video
        render_video(args, media, output, document, settings)
        args.result_video = output
        if getattr(args, "pipeline_artifact_complete", None):
            args.pipeline_artifact_complete("render", (ocr_path, translated_path, output))
        print(f"Wrote translated video: {output}")
    return 0


def run_group_similar_frames(args):
    """Rebuild similar-frame parent/child groups in a visual JSON artifact."""
    from .output import confirm_overwrite, check_outputs
    from .visual_frame_similarity import group_similar_frames

    config = read_config(args.config_path)
    defaults = settings_from_config(config)
    source = args.input.expanduser().resolve()
    from .output import output_in_directory
    output = output_in_directory(args.output, source).expanduser().resolve()
    if not source.is_file():
        raise ValueError(f"Visual JSON not found: {source}")
    if not is_visual_json_path(output):
        raise ValueError("--output must end in .json or .json.gz.")
    document = load_json(source)
    validate_visual(document)
    parent_position = getattr(args, "similar_frame_parent_position", None)
    if parent_position is None:
        parent_position = getattr(args, "parent_position", None)
    parameters = {
        "family_builder": getattr(args, "family_builder", None) or defaults["family_builder"],
        "lookahead_seconds": defaults["similar_frame_lookahead_seconds"] if args.lookahead_seconds is None else args.lookahead_seconds,
        "minimum_frames": defaults["similar_frame_minimum_frames"] if args.minimum_frames is None else args.minimum_frames,
        "parent_position": defaults["similar_frame_parent_position"] if parent_position is None else parent_position,
        "position_percent": defaults["similar_frame_position_percent"] if args.position_threshold is None else args.position_threshold,
        "text_percent": defaults["similar_frame_text_percent"] if getattr(args, "family_text_threshold", None) is None else args.family_text_threshold,
        "count_percent": defaults["similar_frame_count_percent"] if args.count_threshold is None else args.count_threshold,
        "range_from": getattr(args, "range_from", 0.0),
        "range_to": getattr(args, "range_to", None),
        "sequence_length": getattr(args, "sequence_length", None),
    }
    updated = group_similar_frames(document, **parameters)
    validate_visual(updated)
    if output == source:
        overwrite = confirm_overwrite((output,), args.overwrite)
    else:
        overwrite = check_outputs((output,), source, None, args.overwrite)
    save_json(output, updated, overwrite, review_source=source)
    groups = updated["processing"]["visual_review"]["similar_frame_groups"]
    children = sum(len(group["child_frames"]) for group in groups)
    print(f"Saved {len(groups)} similar-frame groups ({children} child frames): {output}")
    return 0
