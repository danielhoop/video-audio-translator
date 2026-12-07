"""Assemble independent merges from cached OCR or the original video."""

import multiprocessing
import sys
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import dataclass, field

from .visual_auto_merge import AutoMergePlan
from .visual_ids import next_numbered_id
from .visual_manual import ManualOCR, merge_ocr_key, queue_merge_ocr
from .visual_merge import merge_regions
from .visual_merge_text import LocalMergeDictionary
from .visual_merge_timing import overlap_components
from .visual_review_settings import merge_detection_overlap
from .visual_timeline import display_spans
from .thread_settings import available_logical_cpus, resolve_thread_count


@dataclass
class _Layout:
    first_frame: dict
    # Earliest actual sample with OCR for each rectangle in this layout.
    crops: dict = field(default_factory=dict)


def _component_layouts(document, components, evidence):
    from .visual_review import frame_index

    owners = {track['id']: number for number, members in enumerate(components) for track in members}
    layouts = [{} for _ in components]
    crops_by_frame = defaultdict(dict)
    for (pts, base, timestamp, box), reading in evidence.items():
        crops_by_frame[pts, base, timestamp][box] = reading
    # frame_index is chronological. Within a timed fragment the planner uses
    # its fixed bbox, so the same IDs imply exactly the same overlap decisions.
    for frame in frame_index(document):
        members_by_owner = defaultdict(list)
        for identifier in frame['track_ids']:
            if identifier in owners:
                members_by_owner[owners[identifier]].append(identifier)
        crops = crops_by_frame.get(merge_ocr_key(frame, ())[:3], {})
        for owner, identifiers in members_by_owner.items():
            if len(identifiers) < 2:
                continue
            members = tuple(identifiers)  # frame_index emits IDs in document order.
            by_members = layouts[owner]
            if members not in by_members:
                by_members[members] = _Layout({**{key: frame[key] for key in
                    ('name', 'id', 'image', 'timestamp', 'pts', 'time_base') if key in frame},
                    'track_ids': members})
            for box, reading in crops.items():
                by_members[members].crops.setdefault(box, (frame, reading))
    return layouts


def _merge_batch(context, config, language_config, jobs, progress, *, existing=False, config_path=None):
    checker = LocalMergeDictionary(config_path=config_path, language_config=language_config, config=config)
    recognizer = ManualOCR(config_path=config_path, config=config)
    output = []
    completed = 0
    for tracks, layouts in jobs:
        plan = AutoMergePlan(context, [track['id'] for track in tracks],
                             frames=[layout.first_frame for layout in layouts.values()])
        inputs = {track['id']: track for track in tracks}
        component = dict(context, tracks=tracks)
        spans = {track['id']: tuple(display_spans(track)) for track in tracks}
        for group in plan.frozen_groups(component, progress=lambda checked: progress(completed + checked)):
            if len({spans[identifier] for identifier in group}) != 1:
                continue
            # The planning candidates are frozen. Advance consumes these inputs;
            # other merges do not need this group's proposed changes.
            selected = [inputs[identifier] for identifier in group]
            merged_document, _, merged_id = merge_regions(
                dict(context, tracks=selected), group, word_checker=checker, finalize=False,
                flatten_existing=not existing)
            merged = merged_document['tracks'][-1]
            box = tuple(merged['bbox'])
            matches = (layouts[name].crops[box] for name in plan.common_frames(group) if box in layouts[name].crops)
            match = min(matches, key=lambda item: (item[0]['timestamp'], item[0]['name']), default=None)
            if match is not None:
                frame, reading = match
                key = merge_ocr_key(frame, merged['bbox'])
                recognizer.merge_results = {key: reading}
                single = dict(context, tracks=[merged])
                queue_merge_ocr(single, merged_id, frame=frame)
                merged['_merge_ocr_translate'] = False
                merged = recognizer.apply(single)['tracks'][0]
            elif existing:
                frame = min((layouts[name].first_frame for name in plan.common_frames(group)),
                            key=lambda item: (item['timestamp'], item['name']))
                recognizer.merge_results = {}
                single = dict(context, tracks=[merged])
                reviewed_text = any(track.get('enabled', True) and
                                    (track.get('reviewed') or track.get('done')) for track in selected)
                curated = {key: merged.get(key) for key in ('text', 'raw_text', 'review_reasons')}
                queue_merge_ocr(single, merged_id, frame=frame)
                merged['_merge_ocr_translate'] = False
                merged = recognizer.apply(single)['tracks'][0]
                if reviewed_text and not merged.get('manual_ocr_error'):
                    merged['merge_ocr_candidate'] = {'text': merged['text'], 'confidence': merged.get('confidence')}
                    merged.update(curated)
            merged['automatic_merge'] = True
            output.append((group[0], merged, match is None and
                           (not existing or bool(merged.get('manual_ocr_error')))))
        completed += len(tracks)
        progress(completed)
    return output


_worker_progress = None


def _initialize_worker(progress):
    global _worker_progress
    _worker_progress = progress


def _merge_worker(index, context, config, language_config, jobs, existing, config_path):
    def report(completed):
        _worker_progress[index] = completed

    return _merge_batch(context, config, language_config, jobs, report, existing=existing, config_path=config_path)


def merge_fresh_tracks(document, tracks, evidence, config, requested_workers, *, progress, existing=False, config_path=None):
    from .language_config import language_config_path

    # Frame inventory includes hidden occurrences for review. Use the same
    # visibility here so every possible merge stays within one component.
    components = [members for members in overlap_components(
        [display_spans(track, include_hidden=True) for track in tracks],
        [[track['bbox']] for track in tracks], merge_detection_overlap(document)) if len(members) > 1]
    if not components:
        return document, 0, 0
    group_tracks = [[tracks[index] for index in members] for members in components]
    jobs = [(members, {layout.first_frame['name']: layout for layout in by_members.values()})
            for members, by_members in zip(group_tracks, _component_layouts(document, group_tracks, evidence))
            if by_members]
    if not jobs:
        return document, 0, 0

    def weight(job):
        return sum(1 + len(track.get('observations', ())) for track in job[0]) + len(job[1])

    available = available_logical_cpus()
    workers = min(resolve_thread_count(requested_workers, available=available), available, len(jobs))
    if sys.platform == 'win32':
        workers = min(workers, 61)  # ProcessPoolExecutor's Windows limit.
    batches = [[] for _ in range(workers)]
    loads = [0] * workers
    for job in sorted(jobs, key=weight, reverse=True):
        worker = min(range(workers), key=loads.__getitem__)
        batches[worker].append(job)
        loads[worker] += weight(job)
    context = {key: document[key] for key in ('source', 'source_language', 'secondary_source_language',
                                             'target_language', 'processing') if key in document}
    dictionary = language_config_path(document)
    total = sum(len(members) for members, _ in jobs)
    progress(0, total, workers)
    if workers == 1:
        proposals = _merge_batch(context, config, dictionary, batches[0],
                                 lambda completed: progress(completed, total, workers), existing=existing, config_path=config_path)
    else:
        proposals = []
        spawn = multiprocessing.get_context('spawn')
        completed = spawn.Array('q', workers)
        with ProcessPoolExecutor(max_workers=workers, mp_context=spawn, initializer=_initialize_worker,
                                 initargs=(completed,)) as pool:
            pending = {pool.submit(_merge_worker, index, context, config, dictionary, batch, existing, config_path)
                       for index, batch in enumerate(batches)}
            while pending:
                done, pending = wait(pending, timeout=1, return_when=FIRST_COMPLETED)
                for future in done:
                    proposals.extend(future.result())
                progress(sum(completed[:]), total, workers)

    # Allocate IDs in chronological order regardless of worker completion order.
    order = {track['id']: index for index, track in enumerate(tracks)}
    number = int(next_numbered_id(document['tracks'], 'me').split('-')[1])
    replacements, merged_tracks = {}, []
    for index, (_, merged, _) in enumerate(sorted(proposals, key=lambda item: order[item[0]]), number):
        merged['id'] = f'me-{index:06d}'
        merged_tracks.append(merged)
        replacements.update(dict.fromkeys(merged['merged_from'], merged['id']))
    updated = [dict(track, merge_hidden=True, merged_into=replacements[track['id']])
               if track['id'] in replacements else track for track in document['tracks']]
    return dict(document, tracks=[*updated, *merged_tracks]), len(proposals), sum(item[2] for item in proposals)
