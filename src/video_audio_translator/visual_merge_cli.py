"""Noninteractive, reversible merging shared by CLI processing and JSON reuse."""

import copy
from pathlib import Path

from .visual_review_settings import validate_merge_overlap, validate_merge_text, overlap_argument


def merge_parameters(args):
    overlap = validate_merge_overlap({axis: overlap_argument(
        getattr(args, f'merge_{axis}_overlap', default))
        for axis, default in (('horizontal', '20px'), ('vertical', '-5px'))})
    text = validate_merge_text({
        'remove_hyphen': getattr(args, 'merge_remove_hyphen', True),
        'dictionary_check_after_removal': getattr(args, 'merge_dictionary_check', True)})
    return overlap, text


def auto_merge_document(document, args):
    from .visual_auto_merge import AutoMergePlan
    from .visual_merge import merge_regions
    from .visual_merge_text import LocalMergeDictionary
    from .language_config import language_config_path
    from .backend_registry import read_config
    from .visual_review_settings import apply_review_defaults

    overlap, text = merge_parameters(args)
    result = copy.deepcopy(apply_review_defaults(document, read_config(getattr(args, 'config_path', None))))
    review = result.setdefault('processing', {}).setdefault('visual_review', {})
    review.update(auto_merge=getattr(args, 'auto_merge', True), merge_overlap=overlap, merge_text=text)
    review['auto_translate_after_merge'] = getattr(args, 'merge_auto_translate', True)
    from .visual_containment import exclude_contained_regions
    result = exclude_contained_regions(result)
    if not review['auto_merge']:
        return final_inclusion(result)
    from .visual_merge_timing import partition_merge_timing
    from .visual_timeline import display_spans
    result = partition_merge_timing(result)
    # Full chronological scope, unaffected by table filters or saved selections.
    identifiers = [track['id'] for track in sorted(result['tracks'], key=lambda track: (track['start'], track['id']))
                   if track.get('enabled', True) and not track.get('merge_hidden') and not track.get('copy_backup')]
    plan = AutoMergePlan(result, identifiers)
    checker = LocalMergeDictionary(getattr(args, 'config_path', None), language_config_path(result))
    inputs = {track['id']: track for track in result['tracks']}
    count = 0
    while group := plan.next_group(result):
        if len({tuple(display_spans(inputs[identifier])) for identifier in group}) != 1:
            # Existing user-created merges are kept intact rather than split;
            # do not stretch them automatically over a different lifetime.
            plan.advance(group)
            continue
        result, _, merged_id = merge_regions(result, group, word_checker=checker)
        next(track for track in result["tracks"] if track["id"] == merged_id)["automatic_merge"] = True
        plan.advance(group)
        count += 1
    print(f'Auto merge complete: {count} merged elements created or reactivated.')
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
