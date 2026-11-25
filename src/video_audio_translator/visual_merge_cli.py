"""Noninteractive, reversible merging shared by CLI processing and JSON reuse."""

import copy
import sys
import time
from pathlib import Path

from .progress import format_progress
from .visual_review_settings import validate_merge_overlap, validate_merge_text, overlap_argument


def merge_parameters(args):
    overlap = validate_merge_overlap({axis: overlap_argument(
        getattr(args, f'merge_{axis}_overlap', default))
        for axis, default in (('horizontal', '20px'), ('vertical', '-5px'))})
    text = validate_merge_text({
        'remove_hyphen': getattr(args, 'merge_remove_hyphen', True),
        'dictionary_check_after_removal': getattr(args, 'merge_dictionary_check', True)})
    return overlap, text


def recognize_frame_merges(image, tracks, frame, args, engine, settings, results, groups=None):
    """Read merged rectangles while their clean decoded frame is still alive.

    Keep only OCR evidence; final tracking/temporal partitioning follows decoding.
    """
    from .visual_merge import rectangle_overlap_matches, enclosing_box, contained_merge_candidates
    from .visual_manual import recognize_region, merge_ocr_key
    overlap, _ = merge_parameters(args)
    groups = groups if groups is not None else {}
    from .visual_review_settings import merge_detection_overlap
    overlap = merge_detection_overlap({'processing': {'visual_review': {'merge_overlap': overlap}}})
    contained = contained_merge_candidates({'tracks': tracks})
    remaining = [track for track in tracks if track.get('enabled', True) or track['id'] in contained]
    while remaining:
        component = [remaining.pop(0)]
        pending = list(component)
        while pending:
            left = pending.pop()
            matched = [right for right in remaining if rectangle_overlap_matches(left['bbox'], right['bbox'], overlap)]
            for right in matched:
                remaining.remove(right)
            component.extend(matched)
            pending.extend(matched)
        if len(component) < 2:
            continue
        box = enclosing_box(component)
        key = merge_ocr_key(frame, box)
        if key not in results:
            identity = (tuple(sorted(track['id'] for track in component)), tuple(box))
            if identity not in groups:
                groups[identity] = recognize_region(image, {'bbox': box, 'polygon': [
                    [box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]],
                    'rotation': 0}, engine, settings)
            results[key] = groups[identity]


def auto_merge_document(document, args, *, merge_results=None):
    from .visual_auto_merge import AutoMergePlan
    from .visual_merge import finish, merge_regions
    from .visual_merge_text import LocalMergeDictionary
    from .language_config import language_config_path
    from .backend_registry import read_config
    from .visual_review_settings import apply_review_defaults

    started = time.monotonic()
    overlap, text = merge_parameters(args)
    config = read_config(getattr(args, 'config_path', None))
    result = copy.deepcopy(apply_review_defaults(document, config))
    review = result.setdefault('processing', {}).setdefault('visual_review', {})
    review.update(auto_merge=getattr(args, 'auto_merge', True), merge_overlap=overlap, merge_text=text)
    review['auto_translate_after_merge'] = getattr(args, 'merge_auto_translate', True)
    from .visual_containment import exclude_contained_regions
    if not review['auto_merge']:
        return final_inclusion(exclude_contained_regions(result))
    fresh = merge_results is not None and not any(track.get('merged_from') for track in result['tracks'])

    def report(percent, detail):
        print(format_progress(percent, time.monotonic() - started, 'Visual merge', detail),
              file=sys.stderr, flush=True)

    if fresh:
        report(None, 'Preparing track groups')
    from .visual_merge_timing import partition_merge_timing
    from .visual_timeline import display_spans
    result = partition_merge_timing(result)
    from .visual_merge import contained_merge_candidates
    contained = contained_merge_candidates(result)
    # Full chronological scope, unaffected by table filters or saved selections.
    tracks = [track for track in sorted(result['tracks'], key=lambda track: (track['start'], track['id']))
              if (track.get('enabled', True) or track['id'] in contained)
              and not track.get('merge_hidden') and not track.get('copy_backup')]
    from .visual_containment import hide_regions_inside_merges
    if fresh:
        from .visual_merge_workers import merge_fresh_tracks
        configured_workers = config.get('defaults', {}).get('translate-video-text', {}).get('ocr-merge-workers', 4)
        workers = getattr(args, 'ocr_merge_workers', configured_workers)
        if type(workers) is not int or workers < 1:
            raise ValueError('--ocr-merge-workers must be a positive integer.')
        last_percent = -1

        def progress(checked, total, active_workers):
            nonlocal last_percent
            percent = 99 if checked == total else min(98, checked * 100 // total)
            if percent > last_percent:
                last_percent = percent
                detail = f'{checked}/{total} candidate tracks checked | {active_workers} worker(s)'
                if checked == total:
                    detail += ' | Finalizing merges'
                report(percent, detail)

        result, count, fallback = merge_fresh_tracks(result, tracks, merge_results, config, workers,
                                                     progress=progress)
        if count:
            result = finish(result)
        result = final_inclusion(hide_regions_inside_merges(result))
        report(100, f'{count} merged elements | {fallback} used constituent text without matching crop OCR')
        return result

    identifiers = [track['id'] for track in tracks]
    plan = AutoMergePlan(result, identifiers)
    checker = LocalMergeDictionary(getattr(args, 'config_path', None), language_config_path(result))
    from .visual_manual import ManualOCR, queue_merge_ocr
    recognizer = ManualOCR(getattr(args, 'config_path', None), merge_results=merge_results)
    inputs = {track['id']: track for track in result['tracks']}
    count = 0
    while group := plan.next_group(result):
        if len({tuple(display_spans(inputs[identifier])) for identifier in group}) != 1:
            # Existing user-created merges are kept intact rather than split;
            # do not stretch them automatically over a different lifetime.
            plan.advance(group)
            continue
        frame_document = result
        result, _, merged_id = merge_regions(result, group, word_checker=checker)
        queue_merge_ocr(result, merged_id, frame_document=frame_document)
        merged = next(track for track in result['tracks'] if track['id'] == merged_id)
        if merged.get('_manual_ocr_request'):
            # CLI translation follows this stage independently of review requests.
            merged['_merge_ocr_translate'] = False
            result = recognizer.apply(result)
        next(track for track in result["tracks"] if track["id"] == merged_id)["automatic_merge"] = True
        plan.advance(group)
        count += 1
    print(f'Auto merge complete: {count} merged elements created or reactivated.')
    result = hide_regions_inside_merges(result)
    return final_inclusion(result)


def final_inclusion(document):
    if document.get('processing', {}).get('ocr_include_stage', 'single') == 'merged':
        from .visual_ocr_include import reassess_ocr_include
        return reassess_ocr_include(document, final_only=True)
    return document


def run_merge_existing(args):
    from .output import confirm_overwrite, check_outputs
    from .video_translation import load_json, validate_visual, save_json

    if getattr(args, 'regroup', False) or getattr(args, 'mirror_back', False):
        raise ValueError('--merge-existing cannot be combined with --regroup or --mirror-back.')
    if getattr(args, 'mirror_attributes', False) or getattr(args, 'mirror_added_deleted_regions', False):
        raise ValueError('Mirror attributes/regions apply only to --mirror-back.')
    if args.input is not None:
        raise ValueError('Use --merge-existing JSON without --input.')
    source = Path(args.merge_existing).expanduser().resolve()
    from .output import output_in_directory
    output = output_in_directory(args.output, source).expanduser().resolve()
    if output.suffix.lower() != '.json':
        raise ValueError('--merge-existing output must end in .json.')
    original = source.read_bytes()
    document = validate_visual(load_json(source))
    merge_parameters(args)
    if output == source:
        overwrite = confirm_overwrite((output,), args.overwrite)
    else:
        overwrite = check_outputs((output,), source, None, args.overwrite)
    result = auto_merge_document(document, args)
    if source.read_bytes() != original:
        raise ValueError('The input JSON changed during merging; external edits were preserved. Retry with the current file.')
    output.parent.mkdir(parents=True, exist_ok=True)
    save_json(output, result, overwrite)
    args.result_ocr_json = output
    print(f'Saved merged visual JSON: {output}')
    return 0
