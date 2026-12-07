"""Scan independent video ranges and reconcile tracks at their boundaries."""

import base64
import math
import multiprocessing
import sys
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from types import SimpleNamespace

from .thread_settings import available_logical_cpus, resolve_thread_count
from .time_range import requested_range, selected_range
from .visual_progress import VideoProgress, video_duration
from .visual_text import box_overlap, normalized_text


def scan_plan(args, media):
    available = available_logical_cpus()
    workers = resolve_thread_count(getattr(args, "ocr_scan_workers", 1), available=available)
    if workers == 1:
        return None
    timeline = scan_timeline(args, media)
    return plan_ranges(timeline, workers) if timeline else None


def scan_timeline(args, media):
    import av

    with av.open(str(media)) as container:
        if not container.streams.video:
            raise ValueError("--input must contain video.")
        stream = container.streams.video[getattr(args, "video_stream", 0)]
        duration = video_duration(stream, container)
        if stream.start_time is None or stream.time_base is None or duration is None:
            return None  # A shared timeline and bounded ranges must be known up front.
        origin = float(stream.start_time * stream.time_base)
    start, end = selected_range(args, duration)
    interval = args.video_translation_interval
    samples = math.ceil((end - start) / interval)
    return origin, start, end, interval, samples


def plan_ranges(timeline, workers):
    origin, start, end, interval, samples = timeline
    workers = min(workers, samples // 2)
    if workers < 2:
        return None
    edges = [start + (samples * index // workers) * interval for index in range(workers)] + [end]
    return origin, list(zip(edges, edges[1:]))


def choose_saved_plan(args, media, path, plan, scan_identity, signature, identity_settings, review_dir):
    from .video_translation import digest, json_safe, load_json, ocr_cache_signature, visual_sidecar

    requested = len(plan[1]) if plan else 1
    candidates = {}

    def read_checkpoint(file):
        saved = load_json(file)
        document = saved["document"]
        images = [track.get("review_crop") for track in document["tracks"]]
        images.extend(frame.get("image") for frame in document["frame_ocr"]["frames"])
        if any(name and not (review_dir / name).is_file() for name in images):
            raise ValueError("Missing OCR review images.")
        return saved, document

    checkpoint = visual_sidecar(path, ".ocr-scan.json.gz")
    legacy = visual_sidecar(path, ".ocr-scan.json")
    for file in (checkpoint, legacy):
        if not file.is_file():
            continue
        try:
            saved, document = read_checkpoint(file)
            scan = document["processing"].get("ocr_scan")
            candidate = (document["source"]["time_origin"] - document["source"]["time_range"]["start"],
                         scan["ranges"]) if scan else None
            count = len(candidate[1]) if candidate else 1
            if count != requested and saved["identity"] == scan_identity(candidate):
                candidates[count] = (file.stat().st_mtime, candidate)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue

    folder = visual_sidecar(path, ".ocr-parts")
    if folder.is_dir():
        timeline = scan_timeline(args, media)
        for directory in folder.iterdir():
            if not timeline or not directory.is_dir():
                continue
            if plan and digest(plan[1])[:12] == directory.name:
                continue
            for file in sorted(directory.glob("part-*.ocr-scan.json.gz")):
                try:
                    saved, document = read_checkpoint(file)
                    modified = file.stat().st_mtime
                    part_number = int(file.name.removeprefix("part-").split(".")[0])
                    bounds = document["source"]["range_request"]
                    start, end = bounds["start"], bounds["end"]
                    part_signature = dict(signature, time_range=[start, end])
                    part_settings = {**identity_settings, "ocr": ocr_cache_signature(part_signature),
                                     "scan_part": f"p{directory.name}-{part_number:03d}-", "scan_version": 1}
                    if saved["identity"] != digest(json_safe(part_settings)):
                        continue
                    # Match the original range geometry before generating and hashing the plan.
                    _, first, last, interval, samples = timeline
                    for count in range(max(2, part_number), samples // 2 + 1):
                        expected_start = first + (samples * (part_number - 1) // count) * interval
                        expected_end = last if part_number == count else first + (samples * part_number // count) * interval
                        if (start, end) != (expected_start, expected_end):
                            continue
                        candidate = plan_ranges(timeline, count)
                        if digest(candidate[1])[:12] == directory.name:
                            if count not in candidates or modified > candidates[count][0]:
                                candidates[count] = (modified, candidate)
                            break
                    else:
                        continue
                    break
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    continue
    if not candidates:
        return plan
    count, (_, candidate) = max(candidates.items(), key=lambda item: item[1][0])
    if not sys.stdin.isatty():
        print(f"Saved OCR work uses {count} workers; continuing with the requested {requested} workers. "
              f"Use --ocr-scan-workers {count} to resume the saved work.", file=sys.stderr, flush=True)
        return plan
    while True:
        try:
            choice = input(f"Saved OCR work uses {count} workers, but the current settings use {requested}. "
                           f"Resume with {count} workers or start with {requested}? [resume/start] ").strip().lower()
        except EOFError:
            raise ValueError("OCR run cancelled.")
        if choice in ("resume", "r", ""):
            return candidate
        if choice in ("start", "s"):
            return plan
        print("Enter 'resume' or 'start'.", file=sys.stderr)


_progress = _cancelled = None


def _init_worker(progress, cancelled, config_sources):
    from .backend_registry import set_config_sources

    global _progress, _cancelled
    _progress = progress
    _cancelled = cancelled
    if config_sources is not None:
        set_config_sources(*config_sources)


def _scan_worker(index, args, media, work_path, model, model_path, settings, glossary, part):
    from .video_translation import analyze_video

    def report(position, detail, *, complete=False):
        _progress[index] = min(part.duration, max(0.0, position))

    part.report = report
    part.cancelled = _cancelled
    evidence = {}
    document = analyze_video(args, media, work_path, model, model_path, settings, glossary,
                             merge_results=evidence, preserve_review_images=part.preserve_images,
                             scan_checkpoint=True, _scan_part=part)
    return document, evidence


def scan_in_parallel(args, media, path, model, model_path, settings, glossary, plan, review_dir,
                     thread_settings, preserve_images):
    from .backend_registry import get_config_sources
    from .video_translation import digest, visual_sidecar

    origin, ranges = plan
    workers = min(len(ranges), available_logical_cpus(), 61 if sys.platform == "win32" else len(ranges))
    part_key = digest(ranges)[:12]
    folder = visual_sidecar(path, ".ocr-parts") / part_key
    folder.mkdir(parents=True, exist_ok=True)
    work_args = SimpleNamespace(**{key: value for key, value in vars(args).items() if
                                   key.startswith("ocr_") or key in {
                                       "config_path", "invocation", "resume", "source_language", "secondary_source_language",
                                       "video_translation_interval", "video_stream", "auto_merge",
                                   }})
    work_args.auto_install = False  # Setup is handled by the parent.
    work_args.sequence_length = None
    detail = f"Scanning {len(ranges)} video ranges with {workers} workers"
    if thread_settings:
        work_args.ocr_threads = min(thread_settings["effective"], max(1, thread_settings["available"] // workers))
        work_args.ocr_threads_explicit = True
        detail += f" (OCR inference threads per worker: {work_args.ocr_threads})"
    print(detail, file=sys.stderr, flush=True)
    progress = VideoProgress("Visual OCR", ranges[-1][1] - ranges[0][0])
    parallel = multiprocessing.get_context("spawn")
    done_seconds = parallel.Array("d", len(ranges))
    cancelled = parallel.Event()
    results = [None] * len(ranges)
    with ProcessPoolExecutor(max_workers=workers, mp_context=parallel, initializer=_init_worker,
                             initargs=(done_seconds, cancelled, get_config_sources())) as pool:
        pending = {}
        for index, (start, end) in enumerate(ranges):
            part = SimpleNamespace(origin=origin + start, end_stamp=origin + end, duration=end - start,
                                   prefix=f"p{part_key}-{index + 1:03d}-",
                                   review_dir=review_dir, preserve_images=preserve_images)
            child_args = SimpleNamespace(**vars(work_args), range_from=start, range_to=end)
            future = pool.submit(_scan_worker, index, child_args, media, folder / f"part-{index + 1}.json",
                                 model, model_path, settings, glossary, part)
            pending[future] = index
        try:
            while pending:
                finished, _ = wait(pending, timeout=1, return_when=FIRST_COMPLETED)
                for future in finished:
                    index = pending.pop(future)
                    results[index] = future.result()
                    done_seconds[index] = ranges[index][1] - ranges[index][0]
                progress.update(sum(done_seconds[:]), f"{workers} workers")
        except BaseException:
            cancelled.set()
            for future in pending:
                future.cancel()
            raise
    document, evidence = join_scans(args, ranges, results, settings)
    progress.update(document["source"]["duration"], f"{len(ranges)} ranges scanned | {len(document['tracks'])} tracks",
                    complete=True)
    return document, evidence


def join_scans(args, ranges, results, settings):
    from .video_translation import validate_visual

    first = results[0][0]
    tracks, frames, cuts, evidence = [], [], [], {}
    stats = Counter()
    boundary_report = []
    previous_edge, previous_stamp, previous_probe = [], None, None
    start = ranges[0][0]
    for (left, _), (document, crops) in zip(ranges, results):
        offset = left - start
        block_tracks = document["tracks"]
        block_frames = document["frame_ocr"]["frames"]
        first_probe, last_probe = document["processing"].pop("edge_probes", (None, None))
        for frame in block_frames:
            frame["timestamp"] += offset
            frame["id"] = f"f-{len(frames) + 1:06d}"
            frames.append(frame)
        cuts.extend(stamp + offset for stamp in document["processing"]["scene_cuts"])
        stats.update(document["processing"]["stats"])
        evidence.update({(pts, base, stamp + offset, box): reading for (pts, base, stamp, box), reading in crops.items()})
        for track in block_tracks:
            track["start"] += offset
            track["end"] += offset
            track["review_frame"]["timestamp"] += offset
            for observation in track["observations"]:
                observation["timestamp"] += offset
            for suggestion in track["suggestions"]:
                if "timestamp" in suggestion:
                    suggestion["timestamp"] += offset
        first_stamp = block_frames[0]["timestamp"] if block_frames else None
        last_stamp = block_frames[-1]["timestamp"] if block_frames else None
        incoming = [track for track in block_tracks if track["observations"][0]["timestamp"] == first_stamp
                    and track["start"] <= first_stamp]
        outgoing = [track for track in block_tracks if track["observations"][-1]["timestamp"] == last_stamp
                    and track["end"] > last_stamp]
        joined = {}
        if offset:
            # Match observations on either side of the split only when there is
            # no missing sample and both tracks actually reach the boundary.
            tolerance = settings["probe_interval"] + 0.001
            interval = document["processing"]["interval"]
            scene_cut = any(offset - tolerance <= stamp <= first_stamp for stamp in cuts) if first_stamp is not None else False
            if cross_boundary_cut(previous_probe, first_probe, offset, tolerance, settings):
                cuts.append(offset + first_probe[0])
                scene_cut = True
            if (previous_stamp is not None and first_stamp is not None and not scene_cut
                    and first_stamp - previous_stamp <= interval + tolerance):
                ending = [track for track in previous_edge if track["end"] >= offset - tolerance]
                starting = [track for track in incoming if track["start"] <= offset + tolerance]
                joined = join_boundary(ending, starting, settings["max_geometry_drift"])
            boundary_report.append({"timestamp": offset, "joined_tracks": len(joined)})
        for track in block_tracks:
            if track["id"] not in joined:
                tracks.append(track)
        previous_edge = [joined.get(track["id"], track) for track in outgoing]
        previous_stamp = last_stamp
        previous_probe = (last_probe[0] + offset, last_probe[1]) if last_probe else None
    for index, track in enumerate(tracks, 1):
        track["id"] = f"t-{index:06d}"
    end = max((left + document["source"]["duration"] for (left, _), (document, _) in zip(ranges, results)
               if document["source"]["duration"] > 0), default=start)
    if end <= start:
        raise ValueError("The selected range contains no decoded video frames.")
    source = first["source"]
    full_duration = source["media_duration_seconds"]
    source.update(duration=end - start, range_request={"start": start, "end": requested_range(args)[1]},
                  time_range={"start": start, "end": end, "duration": end - start,
                              "is_partial": start > 0 or round(end, 3) < round(full_duration, 3)})
    first["frame_ocr"]["frames"] = frames
    first["processing"].update(stats=dict(stats), scene_cuts=sorted(set(cuts)),
                               ocr_scan={"workers": len(ranges), "ranges": ranges, "boundaries": boundary_report})
    first["tracks"] = tracks
    return validate_visual(first), evidence


def cross_boundary_cut(previous_probe, first_probe, offset, tolerance, settings):
    if previous_probe is None or first_probe is None or offset + first_probe[0] - previous_probe[0] > 2 * tolerance:
        return False
    from PIL import Image

    from .video_translation import scene_changed

    def thumbnail(probe):
        size, pixels = probe[1]
        return Image.frombytes("L", tuple(size), base64.b64decode(pixels))

    return scene_changed(thumbnail(first_probe), thumbnail(previous_probe), settings["scene_threshold"])


def join_boundary(ending, starting, max_drift):
    def same_label(left, right):
        if (left["language"] != right["language"] or left["rotation"] != right["rotation"]
                or left["enabled"] != right["enabled"] or normalized_text(left["text"]) != normalized_text(right["text"])):
            return False
        last_box = left["observations"][-1]["bbox"]
        first_box = right["observations"][0]["bbox"]
        return (box_overlap(last_box, first_box) > 0.65 and
                max(abs(x - y) for x, y in zip(left["bbox"], first_box)) <= max_drift)

    pairs = [(left, right) for left in ending for right in starting if same_label(left, right)]
    left_count = Counter(id(left) for left, _ in pairs)
    right_count = Counter(right["id"] for _, right in pairs)
    joined = {}
    for left, right in pairs:
        if left_count[id(left)] != 1 or right_count[right["id"]] != 1:
            continue
        left["end"] = right["end"]
        left["observations"].extend(right["observations"])
        left["review_reasons"] = sorted(set(left["review_reasons"] + right["review_reasons"]))
        left["suggestions"].extend(right["suggestions"])
        joined[right["id"]] = left
    return joined
