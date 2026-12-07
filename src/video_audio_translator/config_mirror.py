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
        values['ocr-auto-merge'] = review['auto_merge']
    if 'auto_translate_after_merge' in review:
        values['merge-auto-translate'] = review['auto_translate_after_merge']
    for axis, settings in review.get('merge_overlap', {}).items():
        if axis in ('horizontal', 'vertical'):
            if 'value' in settings:
                values[f'ocr-auto-merge-{axis}-overlap'] = f"{settings['value']:g}{settings.get('unit', 'px')}"
    for key, option in (('remove_hyphen', 'merge-remove-hyphen'),
                        ('dictionary_check_after_removal', 'merge-dictionary-check')):
        if key in review.get('merge_text', {}):
            values[option] = review['merge_text'][key]
    if 'target_font' in review:
        values['font'] = review['target_font'] or None
    return values


def review_from_cli(values):
    review = {}
    if 'ocr-auto-merge' in values or 'auto-merge' in values:
        review['auto_merge'] = values.get('ocr-auto-merge', values.get('auto-merge'))
    if 'merge-auto-translate' in values:
        review['auto_translate_after_merge'] = values['merge-auto-translate']
    for axis in ('horizontal', 'vertical'):
        option = f'ocr-auto-merge-{axis}-overlap'
        if option in values:
            from .visual_review_settings import overlap_argument
            review.setdefault('merge_overlap', {})[axis] = overlap_argument(values[option])
    for option, key in (('merge-remove-hyphen', 'remove_hyphen'),
                        ('merge-dictionary-check', 'dictionary_check_after_removal')):
        if option in values:
            review.setdefault('merge_text', {})[key] = values[option]
    if 'font' in values:
        review['target_font'] = values['font'] or ''
    return review


def _application(document):
    return ('schema_version' not in document and any(key in document for key in
            ('defaults', 'backends', 'synthesize', 'transliteration_maps', 'number-harmonization', 'video-translation', 'dictionary-review')))


def _visual(document):
    return document.get('kind') == 'visual-text'


def _areas(document):
    if _application(document):
        areas = {key: copy.deepcopy(value) for key, value in document.items()
                 if isinstance(value, dict) or key == 'transliteration_maps' and isinstance(value, list)}
        review = areas.setdefault('visual-review', {})
        # CLI defaults are the authoritative merge defaults for future processing.
        defaults = document.get('defaults', {})
        if not isinstance(defaults, dict):
            defaults = {}
        review.update(review_from_cli(defaults.get('translate-video-text', {})))
        return areas
    if _visual(document):
        processing = document.get('processing', {})
        review = {key: copy.deepcopy(value) for key, value in processing.get('visual_review', {}).items()
                  if key in REVIEW_KEYS}
        command = merge_cli_values(review)
        for key, option in (('interval', 'video-translation-interval'), ('ocr_min_length', 'ocr-min-length'), ('ocr_include', 'ocr-include'), ('ocr_include_stage', 'ocr-include-stage'),
                            ('ocr_rotation', 'ocr-rotation'), ('ocr_auto_concat', 'ocr-auto-concat'),
                            ('ocr_save_review_frames', 'ocr-save-review-frames')):
            if key in processing:
                command[option] = processing[key]
        return {'video-translation': copy.deepcopy(processing.get('settings', {})),
                'dictionary-review': copy.deepcopy(processing.get('dictionary_review', {})),
                'visual-review': review, 'defaults': {'translate-video-text': command}}
    if 'schema_version' in document and 'languages' in document:
        areas = {key: copy.deepcopy(document.get(key, {} if key == 'number-harmonization' else []))
                 for key in ('transliteration_maps', 'number-harmonization')
                 if isinstance(document.get(key, {} if key == 'number-harmonization' else []), (dict, list))}
        return areas
    processing = document.get('processing')
    if isinstance(processing, dict) and isinstance(processing.get('command_defaults'), dict):
        return {'defaults': copy.deepcopy(processing['command_defaults'])}
    if document.get('schema_version') == '1.0' and isinstance(document.get('segments'), list) and isinstance(processing, dict):
        return {'defaults': {}}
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
        if area == 'defaults' and _visual(destination):
            source_areas[area] = {'translate-video-text': source_areas[area].get('translate-video-text', {})}
        allow_new = (area == 'visual-review' and (_visual(destination) or _application(destination)))
        allow_new = allow_new or (area in ('transliteration_maps', 'number-harmonization') and
                                  (_application(destination) or ('schema_version' in destination and 'languages' in destination)))
        allow_new = allow_new or (area == 'defaults' and
                                  (_application(destination) or _visual(destination)
                                   or (isinstance(destination.get('processing'), dict)
                                       and (isinstance(destination['processing'].get('command_defaults'), dict)
                                            or destination.get('schema_version') == '1.0'))))
        if area == 'transliteration_maps' and isinstance(source_areas[area], list):
            if allow_new or area not in result:
                if source_areas[area] != destination_areas[area]:
                    paths.append(area)
                destination_areas[area] = copy.deepcopy(source_areas[area])
        else:
            paths.extend(_overlap(source_areas[area], destination_areas[area], area, allow_new=allow_new))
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
        for key, option in (('interval', 'video-translation-interval'), ('ocr_min_length', 'ocr-min-length'), ('ocr_include', 'ocr-include'), ('ocr_include_stage', 'ocr-include-stage'),
                            ('ocr_rotation', 'ocr-rotation'), ('ocr_auto_concat', 'ocr-auto-concat'),
                            ('ocr_save_review_frames', 'ocr-save-review-frames')):
            if option in command:
                processing[key] = command[option]
    elif (isinstance(result.get('processing'), dict) and
          (isinstance(result['processing'].get('command_defaults'), dict) or result.get('schema_version') == '1.0')):
        result['processing'].setdefault('command_defaults', {})
        result['processing']['command_defaults'] = destination_areas['defaults']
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
    raw = path.read_bytes()
    if raw.startswith(b'\x1f\x8b'):
        import gzip
        raw = gzip.decompress(raw)
    result = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique, parse_constant=reject)
    if not isinstance(result, dict):
        raise ValueError('Configuration mirroring requires JSON objects.')
    return result


def run_mirror_config(args):
    from .output import confirm_overwrite
    from .synthesis import temporary_path, publish

    from .output import output_in_directory
    source = args.input.expanduser().resolve()
    destination = output_in_directory(args.output, source)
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
        if isinstance(result.get('backends'), dict):
            validate_defaults(result)
        else:
            from .backend_registry import read_global_config, _merge_config
            validate_defaults(_merge_config(read_global_config(), result))
        if isinstance(result.get('backends'), dict):
            from .visual_text import settings_from_config
            settings_from_config(result)
            from .visual_dictionary import dictionary_settings
            dictionary_settings(result)
        validate_transliteration_maps(result.get('transliteration_maps', []))
        from .number_harmonization import validate_settings as validate_numbers
        validate_numbers(result.get('number-harmonization', {}))
    elif 'schema_version' in result and 'languages' in result:
        from .language_config import validate_language_config
        validate_language_config(result)
    # Validate all saved review controls without loading engines or dictionaries.
    validate_review_defaults(_areas(result).get('visual-review', {}))
    overwrite = confirm_overwrite((destination,), args.overwrite)
    temporary = temporary_path(destination)
    try:
        # Visual documents contain large OCR/track histories; match their compact
        # serialization without normalizing or otherwise changing content.
        formatting = {'separators': (',', ':')} if _visual(result) else {'indent': 2}
        payload = (json.dumps(result, ensure_ascii=False, allow_nan=False, **formatting) + '\n').encode('utf-8')
        if destination.name.lower().endswith('.json.gz'):
            import gzip
            payload = gzip.compress(payload, compresslevel=1, mtime=0)
        temporary.write_bytes(payload)
        if destination.read_bytes() != before:
            raise ValueError('Output JSON changed during mirroring; external edits were preserved. Retry with the current file.')
        publish(temporary, destination, overwrite)
    finally:
        temporary.unlink(missing_ok=True)
    print(f'Mirrored {len(paths)} settings into {destination}')
    for path in paths:
        print(f'  {path}')
    return 0


def validate_transliteration_maps(maps):
    if not isinstance(maps, list):
        raise ValueError('transliteration_maps must be an array of source/target map objects.')
    import re
    covered = {}
    for index, entry in enumerate(maps):
        if not isinstance(entry, dict) or set(entry) != {'source', 'target', 'map'}:
            raise ValueError(f'transliteration_maps[{index}] must contain exactly source, target and map.')
        sources, targets, mapping = entry['source'], entry['target'], entry['map']
        if (not isinstance(sources, list) or not sources or not isinstance(targets, list) or not targets
                or any(not isinstance(code, str) or not re.fullmatch(r'[a-z]{2,3}(?:-[a-z0-9]{2,8})*', code)
                       for code in [*sources, *targets])
                or len(set(sources)) != len(sources) or len(set(targets)) != len(targets)
                or not isinstance(mapping, dict) or not mapping
                or any(not isinstance(key, str) or not key or not isinstance(value, str) for key, value in mapping.items())):
            raise ValueError(f'transliteration_maps[{index}] has invalid source, target or map entries.')
        for source in sources:
            for target in targets:
                pair = (source, target)
                if pair in covered:
                    raise ValueError(f'Transliteration maps overlap for {source}-{target} in entries {covered[pair]} and {index}.')
                covered[pair] = index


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
        raise ValueError('target_font must be a configured font name, file path or blank.')
    from .visual_transfer import validate_region_matching, validate_similarity_settings
    for key in ('child_track_matching', 'frame_region_matching'):
        if key in review:
            validate_region_matching(review[key])
    if 'frame_similarity' in review:
        validate_similarity_settings(review['frame_similarity'])
