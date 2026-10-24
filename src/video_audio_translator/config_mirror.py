"""Mirror recognized configuration areas without copying movie content or IDs."""

import copy
import json


REVIEW_KEYS = frozenset({
    'thresholds', 'target_font', 'auto_merge', 'merge_overlap', 'merge_text', 'auto_translate_after_merge',
    'child_track_matching', 'frame_region_matching', 'frame_similarity', 'frame_transfer_threshold_percent',
    'frame_rectangle_threshold_percent', 'frame_rectangle_count_threshold_percent', 'frame_transfer_hide_children',
    'frame_transfer_mode', 'show_final_text', 'hide_children', 'show_details',
})


def merge_cli_values(review):
    values = {}
    if 'auto_merge' in review:
        values['auto-merge'] = review['auto_merge']
    for axis, settings in review.get('merge_overlap', {}).items():
        if axis in ('horizontal', 'vertical'):
            if 'value' in settings:
                values[f'merge-{axis}-overlap'] = settings['value']
            if 'unit' in settings:
                values[f'merge-{axis}-unit'] = settings['unit']
    for key, option in (('remove_hyphen', 'merge-remove-hyphen'),
                        ('dictionary_check_after_removal', 'merge-dictionary-check')):
        if key in review.get('merge_text', {}):
            values[option] = review['merge_text'][key]
    if 'target_font' in review:
        values['font'] = review['target_font'] or None
    return values


def review_from_cli(values):
    review = {}
    if 'auto-merge' in values:
        review['auto_merge'] = values['auto-merge']
    for axis in ('horizontal', 'vertical'):
        for suffix, key in (('overlap', 'value'), ('unit', 'unit')):
            option = f'merge-{axis}-{suffix}'
            if option in values:
                review.setdefault('merge_overlap', {}).setdefault(axis, {})[key] = values[option]
    for option, key in (('merge-remove-hyphen', 'remove_hyphen'),
                        ('merge-dictionary-check', 'dictionary_check_after_removal')):
        if option in values:
            review.setdefault('merge_text', {})[key] = values[option]
    if 'font' in values:
        review['target_font'] = values['font'] or ''
    return review


def _application(document):
    return isinstance(document.get('defaults'), dict) and isinstance(document.get('backends'), dict)


def _visual(document):
    return document.get('kind') == 'visual-text'


def _areas(document):
    if _application(document):
        areas = {key: copy.deepcopy(value) for key, value in document.items() if isinstance(value, dict)}
        review = areas.setdefault('visual-review', {})
        # CLI defaults are the authoritative merge defaults for future processing.
        review.update(review_from_cli(document.get('defaults', {}).get('translate-video-text', {})))
        return areas
    if _visual(document):
        processing = document.get('processing', {})
        review = {key: copy.deepcopy(value) for key, value in processing.get('visual_review', {}).items()
                  if key in REVIEW_KEYS}
        command = merge_cli_values(review)
        for key, option in (('interval', 'video-translation-interval'), ('ocr_min_length', 'ocr-min-length'),
                            ('ocr_rotation', 'ocr-rotation'), ('ocr_auto_concat', 'ocr-auto-concat'),
                            ('ocr_save_review_frames', 'ocr-save-review-frames')):
            if key in processing:
                command[option] = processing[key]
        return {'video-translation': copy.deepcopy(processing.get('settings', {})),
                'dictionary-review': copy.deepcopy(processing.get('dictionary_review', {})),
                'visual-review': review, 'defaults': {'translate-video-text': command}}
    # Other JSON schemas can share explicit settings/configuration blocks too.
    return {key: copy.deepcopy(value) for key, value in document.items()
            if isinstance(value, dict) and
            (key in ('settings', 'config', 'configuration', 'defaults') or key.endswith(('_settings', '_configuration')))}


def _overlap(source, destination, prefix='', *, allow_new=False):
    paths = []
    for key, value in source.items():
        path = f'{prefix}.{key}' if prefix else key
        if key not in destination:
            if allow_new:
                destination[key] = copy.deepcopy(value)
                paths.append(path)
            continue
        current = destination[key]
        if isinstance(value, dict) and isinstance(current, dict):
            paths.extend(_overlap(value, current, path, allow_new=allow_new))
        elif isinstance(value, dict) or isinstance(current, dict):
            continue
        elif (value is None or current is None or type(value) is type(current) or
              (type(value) in (int, float) and type(current) in (int, float))):
            if value != current or type(value) is not type(current):
                destination[key] = copy.deepcopy(value)
                paths.append(path)
    return paths


def mirror_settings(source, destination):
    result = copy.deepcopy(destination)
    source_areas, destination_areas = _areas(source), _areas(destination)
    validate_review_defaults(source_areas.get('visual-review', {}))
    paths = []
    for area in source_areas.keys() & destination_areas.keys():
        paths.extend(_overlap(source_areas[area], destination_areas[area], area,
                              allow_new=area == 'visual-review' and (_visual(destination) or _application(destination))))
    if _application(destination):
        for area, value in destination_areas.items():
            result[area] = value
        # The review representation and command-default representation stay aligned.
        values = merge_cli_values(destination_areas.get('visual-review', {}))
        defaults = result.setdefault('defaults', {}).setdefault('translate-video-text', {})
        paths.extend(_overlap(values, defaults, 'defaults.translate-video-text'))
        review = destination_areas.get('visual-review', {})
        if 'target_font' in review and 'font' in result.get('video-translation', {}):
            result['video-translation']['font'] = review['target_font'] or None
    elif _visual(destination):
        processing = result.setdefault('processing', {})
        for area, key in (('video-translation', 'settings'), ('dictionary-review', 'dictionary_review'),
                          ('visual-review', 'visual_review')):
            if destination_areas[area]:
                processing[key] = {**processing.get(key, {}), **destination_areas[area]}
        # Include options whose canonical home is the command's defaults block.
        command = destination_areas['defaults']['translate-video-text']
        for key, option in (('interval', 'video-translation-interval'), ('ocr_min_length', 'ocr-min-length'),
                            ('ocr_rotation', 'ocr-rotation'), ('ocr_auto_concat', 'ocr-auto-concat'),
                            ('ocr_save_review_frames', 'ocr-save-review-frames')):
            if option in command:
                processing[key] = command[option]
    else:
        result.update(destination_areas)
    return result, sorted(set(paths))


def _load(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'Duplicate JSON key {key!r}.')
            result[key] = value
        return result
    def reject(value):
        raise ValueError(f'Nonfinite JSON number: {value}')
    result = json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique, parse_constant=reject)
    if not isinstance(result, dict):
        raise ValueError('Configuration mirroring requires JSON objects.')
    return result


def run_mirror_config(args):
    from .output import confirm_overwrite
    from .synthesis import temporary_path, publish

    source, destination = (path.expanduser().resolve() for path in (args.input, args.output))
    if source == destination:
        raise ValueError('Choose distinct input and output JSON files.')
    before = destination.read_bytes()
    result, paths = mirror_settings(_load(source), _load(destination))
    if not paths:
        print('No overlapping settings need updating.')
        return 0
    if _visual(result):
        from .video_translation import validate_visual
        validate_visual(result)
    if _application(result):
        from .config_validation import validate_defaults
        from .visual_text import settings_from_config
        validate_defaults(result)
        settings_from_config(result)
        from .visual_dictionary import dictionary_settings
        dictionary_settings(result)
    # Validate all saved review controls without loading engines or dictionaries.
    validate_review_defaults(_areas(result).get('visual-review', {}))
    overwrite = confirm_overwrite((destination,), args.overwrite)
    temporary = temporary_path(destination)
    try:
        temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        if destination.read_bytes() != before:
            raise ValueError('Output JSON changed during mirroring; external edits were preserved. Retry with the current file.')
        publish(temporary, destination, overwrite)
    finally:
        temporary.unlink(missing_ok=True)
    print(f'Mirrored {len(paths)} settings into {destination}')
    for path in paths:
        print(f'  {path}')
    return 0


def validate_review_defaults(review):
    from .visual_review_settings import validate_thresholds, merge_overlap, merge_text_settings, auto_translate_after_merge
    if not isinstance(review, dict):
        raise ValueError('visual-review must be an object.')
    validate_thresholds(review.get('thresholds', {}))
    document = {'processing': {'visual_review': review}}
    merge_overlap(document)
    merge_text_settings(document)
    auto_translate_after_merge(document)
    if 'auto_merge' in review and type(review['auto_merge']) is not bool:
        raise ValueError('auto_merge must be true or false.')
    if 'target_font' in review and not isinstance(review['target_font'], str):
        raise ValueError('target_font must be a font path or blank.')
    from .visual_transfer import validate_region_matching, validate_similarity_settings
    for key in ('child_track_matching', 'frame_region_matching'):
        if key in review:
            validate_region_matching(review[key])
    if 'frame_similarity' in review:
        validate_similarity_settings(review['frame_similarity'])
