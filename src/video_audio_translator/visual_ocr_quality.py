"""Post-OCR rejection and resumable correction of editable source text."""

import copy
import math
import re
from pathlib import Path


def rejection_settings(config):
    values = {'ocr_confidence_percent': 80, 'dictionary_reject_percent': 10,
              'dictionary_review_percent': 20}
    supplied = config.get('ocr-auto-reject', {})
    if not isinstance(supplied, dict) or set(supplied) - set(values):
        raise ValueError('Invalid ocr-auto-reject settings.')
    values.update(supplied)
    if any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 100
           for v in values.values()) or values['dictionary_reject_percent'] > values['dictionary_review_percent']:
        raise ValueError('OCR rejection thresholds must be percentages, with reject <= review.')
    return values


def correction_settings(config):
    values = {'backend': 'codex', 'batch_size': 4}
    supplied = config.get('ocr-correction', {})
    if not isinstance(supplied, dict) or set(supplied) - set(values):
        raise ValueError('Invalid ocr-correction settings.')
    values.update(supplied)
    if not isinstance(values['backend'], str) or not values['backend'].strip():
        raise ValueError('ocr-correction.backend must be a nonempty backend name.')
    if type(values['batch_size']) is not int or values['batch_size'] < 1:
        raise ValueError('ocr-correction.batch_size must be a positive integer.')
    return values


def eligible(track):
    return (track.get('enabled', True) and not track.get('merge_hidden') and not track.get('copy_backup')
            and not track.get('reviewed') and not track.get('done'))


def reject(track, reason, *, review, evidence):
    track.pop('_translation_request', None)
    track.update(enabled=False, reviewed=not review, done=not review, review_status='rejected',
                 auto_rejection_review=review,
                 automatic_discard=dict(reason=reason, **evidence),
                 review_reasons=[reason] if review else [])


def auto_reject(document, config):
    settings = rejection_settings(config)
    result = copy.deepcopy(document)
    for track in result['tracks']:
        evidence = track.get('dictionary_review') or {}
        coverage = evidence.get('coverage_percent')
        confidence = track.get('confidence')
        if (not eligible(track) or evidence.get('status') != 'assessed'
                or type(coverage) not in (int, float) or not math.isfinite(coverage)
                or type(confidence) not in (int, float) or not math.isfinite(confidence)):
            continue
        if confidence * 100 < settings['ocr_confidence_percent'] and coverage < settings['dictionary_review_percent']:
            review = coverage >= settings['dictionary_reject_percent']
            reject(track, 'ocr-low-confidence-and-coverage', review=review,
                   evidence={'ocr_confidence_percent': confidence * 100, 'dictionary_coverage_percent': coverage,
                             'thresholds': dict(settings)})
    result.setdefault('processing', {})['ocr_auto_reject'] = dict(enabled=True, thresholds=settings)
    return result


def correction_backend(args, config, document=None):
    from .backend_registry import backend_class
    from .options import parse_options
    settings = correction_settings(config)
    backend = backend_class('ocr-correction', getattr(args, 'ocr_correction_backend', None) or settings['backend'],
                            getattr(args, 'config_path', None))
    options = parse_options(getattr(args, 'ocr_correction_backend_option', []), backend.options)
    # Explicit correction context wins; otherwise reuse the documentary context
    # already supplied for translation, including its configured Codex default.
    context = backend.options.get('context')
    if context is not None and context.default is None and 'context' not in options:
        inherited = [value for value in getattr(args, 'translation_backend_option', [])
                     if value.partition('=')[0].strip() == 'context']
        if inherited:
            options.update(parse_options(inherited, backend.options))
        else:
            processing = (document or {}).get('processing', {})
            value = processing.get('ocr_auto_correct', {}).get('options', {}).get('context')
            if value is None:
                value = processing.get('translation', {}).get('identity', {}).get('options', {}).get('context')
            if value is None:
                value = config.get('backends', {}).get('translate', {}).get('codex', {}).get('options', {}).get('context', {}).get('default')
            if value is not None:
                options['context'] = value
    validator = getattr(backend, 'validate_options', None)
    if validator:
        try:
            validator(options)
        except ValueError as error:
            raise ValueError(f'OCR correction: {error} Use --ocr-correction-backend-option context=... '
                             'or --ocr-auto-correct false.') from error
    return backend, options, settings


def correction_signature(document, backend, options):
    return {'version': 1, 'source': document['source'], 'backend': correction_backend_identity(backend.configuration),
            'options': correction_backend_identity(options), 'protocol_version': 1}


def correction_backend_identity(value):
    result = copy.deepcopy(value)
    if isinstance(result, dict):
        result.pop('retry_effort_1', None)
        result.pop('retry_effort_2', None)
        if isinstance(result.get('options'), dict):
            result['options'].pop('retry_effort_1', None)
            result['options'].pop('retry_effort_2', None)
    return result


def correction_cache(path, document, backend, options, resume):
    from .output import millisecond_timestamps
    from .video_translation import VisualCache, visual_sidecar

    def normalize_source(signature):
        if isinstance(signature, dict) and isinstance(signature.get('source'), dict):
            return {**signature, 'source': millisecond_timestamps(signature['source'])}
        return signature

    signature = normalize_source(correction_signature(document, backend, options))
    return VisualCache(visual_sidecar(path, '.correction-cache.jsonl'), signature, resume,
                       normalize_signature=normalize_source)


def correction_format(text, backend_name):
    from .backends.codex import LINE_BREAK, PUNCTUATION_FORMAT

    if backend_name == 'codex' and (LINE_BREAK.search(text) or '<br>' in text):
        return PUNCTUATION_FORMAT


def correction_key(language, text, backend_name):
    from .video_translation import digest

    input_format = correction_format(text, backend_name)
    return digest([language, text, input_format] if input_format else [language, text])


def correction_passages(document, tracks, backend_name=None):
    pairs = {}
    for track in tracks:
        language = track.get('language', document['source_language'])
        text = track['text']
        pairs.setdefault(language, {})[correction_key(language, text, backend_name)] = text
    return pairs


def split_correction_text(text, token_count, limit):
    """Split at whitespace where possible, retaining every original character."""
    pieces = []
    remaining = text
    while remaining and token_count(remaining) > limit:
        low, high = 1, len(remaining)
        while low < high:
            middle = (low + high + 1) // 2
            if token_count(remaining[:middle]) <= limit:
                low = middle
            else:
                high = middle - 1
        if token_count(remaining[:low]) > limit:
            raise ValueError("OCR correction token limit is too small for one character.")
        boundary = max((match.end() for match in re.finditer(r"\s+", remaining[:low])), default=low)
        pieces.append(remaining[:boundary])
        remaining = remaining[boundary:]
    if remaining:
        pieces.append(remaining)
    return pieces


def matches_legacy_correction_checkpoint(document, args, path, config):
    """Recognize a pre-existing correction run from its source and ordered journal keys."""
    processing = document.get('processing', {})
    if 'ocr_auto_correct' in processing:
        return False
    rejection = processing.get('ocr_auto_reject')
    if getattr(args, 'ocr_auto_reject', True):
        if rejection != dict(enabled=True, thresholds=rejection_settings(config)):
            return False
    elif rejection is not None:
        return False
    from .video_translation import digest, visual_sidecar
    journal = visual_sidecar(path, '.correction-cache.jsonl')
    if not journal.is_file() or journal.stat().st_mtime_ns < path.stat().st_mtime_ns:
        return False
    backend, options, _ = correction_backend(args, config, document)
    cache = correction_cache(path, document, backend, options, True)
    tracks = [track for track in document['tracks'] if eligible(track) and track['text'].strip()]
    passages = correction_passages(document, tracks, backend.name)
    aliases = {correction_key(language, text, None): key
               for language, entries in passages.items()
               for key, text in entries.items()}
    keys = list(aliases.values())
    if backend.name == 'codex':
        aliases.update({digest([language, text, 'line-break-protocol']): key
                        for language, entries in passages.items()
                        for key, text in entries.items() if correction_format(text, backend.name)})
    cached = {aliases.get(key, key) for key in cache.records}
    return bool(cached) and cached == set(keys[:len(cached)])


def auto_correct(document, args, path, config):
    from .backends.codex import LINE_BREAK, numbered_input_text
    from .backends.codex_correction import JUNK, ORIGINAL
    from .parallel_translation import ordered_requests, validate_threads
    from .video_translation import digest, ensure_packages

    tracks = [track for track in document['tracks'] if eligible(track) and track['text'].strip()]
    if not tracks:
        return document
    backend, options, settings = correction_backend(args, config, document)
    identity = digest({'backend': correction_backend_identity(backend.configuration),
                       'options': correction_backend_identity(options), 'protocol_version': 1})
    if getattr(args, 'resume', True):
        def completed(track):
            record = track.get('ocr_correction', {})
            expected = record.get('original_text') if record.get('outcome') == 'original' else record.get('result')
            return record.get('identity') == identity and track['text'] == expected
        tracks = [track for track in tracks if not completed(track)]
    if not tracks:
        return document
    ensure_packages(backend.dependencies, getattr(args, 'auto_install', None))
    engine = backend(Path('.'), options)
    cache = correction_cache(Path(path), document, backend, options, getattr(args, 'resume', True))
    result = copy.deepcopy(document)
    indexed = {track['id']: track for track in result['tracks']}
    # Unique texts are corrected once per language; never join across languages.
    pairs = correction_passages(document, tracks, backend.name)
    limit = options.get('max_input_tokens', backend.options.get('max_input_tokens').default
                        if 'max_input_tokens' in backend.options else 4096)
    threads = validate_threads(args, backend.name)

    def batches(pending):
        batch_size = 32 if backend.name == 'codex' else settings['batch_size']
        batch, size, characters = [], 0, 0
        for key, text in pending:
            count = engine.token_count(text)
            if batch and (len(batch) == batch_size or size + count > limit or
                          (backend.name == 'codex' and characters + len(text) + 8 > 1200)):
                yield batch
                batch, size, characters = [], 0, 0
            batch.append((key, text))
            size += count
            characters += len(text) + 8
        if batch:
            yield batch

    def correct(worker, batch, language):
        if len(batch) == 1 and worker.token_count(batch[0][1]) > limit:
            text = batch[0][1]
            flattened = backend.name == 'codex' and bool(LINE_BREAK.search(text))
            if flattened:
                text = numbered_input_text(text)
            pieces = split_correction_text(text, worker.token_count, limit)
            corrected = []
            outcomes = []
            for piece in pieces:
                if not piece.strip():
                    corrected.append(piece)
                    continue
                values = worker.correct_batch([piece], language)
                if not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], str) or not values[0].strip():
                    raise ValueError('Correction backend returned incomplete or empty results; batch not accepted.')
                value = values[0]
                outcomes.append(value)
                if value in (ORIGINAL, JUNK):
                    corrected.append(piece)
                else:
                    leading = piece[:len(piece) - len(piece.lstrip())]
                    trailing = piece[len(piece.rstrip()):]
                    corrected.append(leading + value.strip() + trailing)
            if outcomes and all(value == JUNK for value in outcomes):
                return [JUNK]
            if all(value in (ORIGINAL, JUNK) for value in outcomes):
                return [text if flattened else ORIGINAL]
            return [''.join(corrected)]
        values = worker.correct_batch([text for _, text in batch], language)
        if (not isinstance(values, list) or len(values) != len(batch)
                or any(not isinstance(value, str) or not value.strip() for value in values)):
            raise ValueError('Correction backend returned incomplete or empty results; batch not accepted.')
        return values

    try:
        for language, entries in pairs.items():
            pending = [(key, text) for key, text in entries.items() if key not in cache.records]
            completed = len(entries) - len(pending)
            previous_percent = 100 * completed // len(entries)
            for batch, values in ordered_requests(engine, batches(pending), threads,
                                                    lambda worker, items: correct(worker, items, language)):
                for (key, _), value in zip(batch, values):
                    cache.put(key, value)
                completed += len(batch)
                percent = 100 * completed // len(entries)
                if percent > previous_percent:
                    print(f'OCR correction ({language}): {percent}% | {completed}/{len(entries)} unique passages', flush=True)
                    previous_percent = percent
        for original in tracks:
            track = indexed[original['id']]
            language = track.get('language', document['source_language'])
            value = cache.records[correction_key(language, track['text'], backend.name)]
            if not isinstance(value, str) or not value.strip():
                raise ValueError('Invalid cached correction result; rerun with --no-resume.')
            outcome = 'junk' if value == JUNK else 'original' if value == ORIGINAL else 'corrected'
            track['ocr_correction'] = dict(original_text=track['text'], result=value,
                                           outcome=outcome, backend=backend.name, language=language, identity=identity)
            input_format = correction_format(track['text'], backend.name)
            if input_format:
                track['ocr_correction']['input_format'] = input_format
            if outcome == 'junk':
                reject(track, 'ocr-correction-junk', review=False, evidence={'backend': backend.name})
            elif outcome == 'corrected':
                track['text'] = value
                track.pop('_translation_request', None)
                track['review_reasons'] = sorted(set(track.get('review_reasons', [])) | {'ocr-auto-corrected'})
                if track.get('translated_text'):
                    track['translation_outdated'] = True
                    track['translation_status'] = 'needs-translation'
        result.setdefault('processing', {})['ocr_auto_correct'] = dict(enabled=True, backend=backend.configuration,
                                                                       options=options, protocol_version=1)
        cache.finish()
        return result
    except BaseException:
        cache.preserve_pending()
        raise


def process_ocr_quality(document, args, path, config, *, checkpoint=None, rejection_saved=False):
    """Run after merge/containment, before translation; raw OCR stays immutable."""
    from .visual_dictionary import DictionaryReview
    from .visual_frame_text import update_frame_text_lengths
    result = document
    rejection = getattr(args, 'ocr_auto_reject', True)
    correction = getattr(args, 'ocr_auto_correct', True)
    if rejection and not rejection_saved:
        assessor = DictionaryReview(config, config_path=getattr(args, 'config_path', None),
                                    auto_install=getattr(args, 'auto_install', None))
        result = auto_reject(assessor.assess_document(result), config)
        result.pop('frame_text_lengths', None)
        result = update_frame_text_lengths(result)
        if checkpoint:
            checkpoint(result)
    if correction:
        result = auto_correct(result, args, path, config)
        assessor = DictionaryReview(config, config_path=getattr(args, 'config_path', None),
                                    auto_install=getattr(args, 'auto_install', None))
        result = assessor.assess_document(result)
    result.setdefault('processing', {}).setdefault('ocr_auto_reject', {'enabled': bool(rejection)})
    result['processing'].setdefault('ocr_auto_correct', {'enabled': bool(correction)})
    result = dict(result)
    result.pop('frame_text_lengths', None)
    return update_frame_text_lengths(result)


def restore_correction_input(document):
    """Use saved OCR input when a previous correction lost its layout."""
    from .backends.codex import LINE_BREAK, PUNCTUATION_FORMAT

    def markers(text):
        return len(LINE_BREAK.split(text)), text.count('<br>')

    tracks = []
    for track in document['tracks']:
        record = track.get('ocr_correction', {})
        previous = record.get('original_text')
        if (eligible(track) and record.get('backend') == 'codex'
                and record.get('input_format') != PUNCTUATION_FORMAT
                and record.get('outcome') == 'corrected' and track['text'] == record.get('result')
                and isinstance(previous, str) and previous.strip()
                and markers(previous) != markers(track['text'])):
            track = dict(track, text=previous)
            track.pop('ocr_correction')
            if track.get('translated_text'):
                track.update(translation_outdated=True, translation_status='needs-translation')
        tracks.append(track)
    return dict(document, tracks=tracks)


def run_correction(args):
    from .backend_registry import read_config, backend_class
    from .output import check_outputs, confirm_overwrite
    from .video_translation import is_visual_json_path, load_json, validate_visual, save_json
    from .visual_dictionary import DictionaryReview
    from .visual_frame_text import update_frame_text_lengths

    config = read_config(args.config_path)
    if getattr(args, 'list_backend_options', False):
        from .options import describe_type
        backend = backend_class('ocr-correction', args.ocr_correction_backend or correction_settings(config)['backend'], args.config_path)
        for name, spec in sorted(backend.options.items()):
            print(f'{name} ({spec.target}): {describe_type(spec.annotation)}; default={spec.default!r}')
        return 0
    if args.input is None:
        raise ValueError('correct-visual-text requires --input PATH unless listing backend options.')
    source = args.input.expanduser().resolve()
    output = args.output.expanduser().resolve() if args.output else source
    if not is_visual_json_path(output):
        raise ValueError('Correction output must end in .json or .json.gz.')
    original = source.read_bytes()
    document = validate_visual(load_json(source))
    if output == Path(document['source']['path']).expanduser().resolve():
        raise ValueError('Correction output cannot replace the original media.')
    if output == source:
        approval = confirm_overwrite((output,), args.overwrite)
    else:
        approval = check_outputs((output,), source, None, args.overwrite)
    backend, _, _ = correction_backend(args, config, document)
    if backend.name == 'codex':
        document = restore_correction_input(document)
    result = auto_correct(document, args, output, config)
    result = DictionaryReview(config, config_path=args.config_path, auto_install=args.auto_install).assess_document(result)
    result.pop('frame_text_lengths', None)
    result = update_frame_text_lengths(result)
    if source.read_bytes() != original:
        raise ValueError('Input JSON changed during correction; completed requests remain cached. Reopen the current file.')
    save_json(output, result, approval, review_source=source)
    print(f'Wrote corrected visual text: {output}')
    return 0
