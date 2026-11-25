"""Refresh dependent translations after subtitle corrections, before publication."""

from .interaction import read_input

import copy
import json
import threading
from pathlib import Path


def dependents(path, document):
    """Follow recorded input paths, with embedded-source matching for moved files."""
    found = []
    for candidate in sorted(path.parent.glob('*.json')):
        if candidate == path:
            continue
        try:
            data = json.loads(candidate.read_text(encoding='utf-8-sig'))
        except (ValueError, UnicodeError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get('segments'), list):
            continue
        processing = data.get('processing', {})
        if processing.get('task') != 'translate':
            continue
        recorded = processing.get('input_transcript')
        embedded = data.get('original_transcription', {})
        # Equality of the complete embedded source also supports renamed folders.
        matches = isinstance(embedded, dict) and embedded.get('language') == document.get('language') \
            and embedded.get('segments') == document.get('segments') and embedded.get('source') == document.get('source')
        if (recorded and Path(recorded).expanduser().resolve() == path) or matches:
            found.append((candidate, data))
    return found


def refresh(before, after, translation, mapping, translate, *, translate_many=None):
    """Group units sharing new source segments, translating each group only once."""
    old_source = {item['id']: item for item in before['segments']}
    new_source = {item['id']: item for item in after['segments']}
    order = {identifier: index for index, identifier in enumerate(new_source)}
    units = translation['segments']
    # A previous sync may already have changed source IDs. Recover their links
    # from the embedded original and the unchanged timeline, without dummy edits.
    embedded = translation.get('original_transcription', {})
    historical = {item['id']: item for item in embedded.get('segments', [])}
    for identifier, item in historical.items():
        if identifier not in old_source:
            old_source[identifier] = item
            mapping = dict(mapping)
            mapping[identifier] = [current['id'] for current in after['segments']
                                   if current['start'] < item['end'] and current['end'] > item['start']]
    links = []
    for unit in units:
        ids = unit.get('source_segment_ids')
        if not isinstance(ids, list):
            raise ValueError('A dependent translation has no source segment links; translate it again first.')
        if any(identifier not in old_source for identifier in ids):
            raise ValueError('A dependent translation has stale source segment links; translate it again first.')
        links.append(set(identifier for old in ids for identifier in mapping.get(old, [old]) if identifier in new_source))
    groups = []
    for index, identifiers in enumerate(links):
        touching = [group for group in groups if any(identifiers & links[other] for other in group)]
        group = {index}
        for previous in touching:
            group.update(previous)
            groups.remove(previous)
        groups.append(group)
    result, target_map = [], {unit['id']: [] for unit in units}
    requests = []
    context = list(new_source.values())
    for group in sorted(groups, key=min):
        indices = sorted(group)
        originals = [units[index] for index in indices]
        ids = sorted(set().union(*(links[index] for index in indices)), key=order.get)
        if not ids:
            continue
        source = [new_source[identifier] for identifier in ids]
        text = ' '.join(item['text'].strip() for item in source)
        old_text = ' '.join(item.get('source_text') or ' '.join(old_source[identifier]['text'].strip()
                            for identifier in item['source_segment_ids']) for item in originals)
        unit = copy.deepcopy(originals[0])
        changed = text != old_text or len(originals) > 1
        if changed:
            position = order[ids[0]]
            following = order[ids[-1]] + 1
            request = (text, ' '.join(item['text'] for item in context[max(0, position-2):position]),
                       ' '.join(item['text'] for item in context[following:following+2]))
            requests.append((unit, request))
        unit.update(source_text=text, source_segment_ids=ids, start=source[0]['start'], end=source[-1]['end'])
        if unit['start'] != originals[0]['start'] or unit['end'] != originals[-1]['end']:
            unit.pop('subtitle_cues', None)
        result.append(unit)
        for original in originals:
            target_map[original['id']] = [unit['id']]
    inputs = [request for _, request in requests]
    values = translate_many(inputs) if translate_many else (translate(*request) for request in inputs)
    for (unit, _), value in zip(requests, values, strict=True):
        unit.update(text=value['text'])
        unit.pop('translation_model_text', None)
        if 'translation_model_text' in value and value['translation_model_text'] != value['text']:
            unit['translation_model_text'] = value['translation_model_text']
        for field in ('synthesis_text', 'subtitle_cues', 'metrics', 'translation_outdated'):
            unit.pop(field, None)
        unit['words'] = []
    updated = copy.deepcopy(translation)
    updated.update(segments=result, text=' '.join(item['text'] for item in result), original_transcription=copy.deepcopy(after))
    if result != translation['segments']:
        updated.setdefault('processing', {})['speech_preparation_outdated'] = True
    return updated, target_map


def plan_retranslations(args, path, before, after, mapping):
    from .cli import build_parser
    from .dependencies import interactive
    from .output import confirm_overwrite, render_srt
    from .parallel_translation import ordered_requests, validate_threads
    from .sentence_edits import SentenceEditPlan
    from .speech_review_translation import SentenceTranslator

    plan = SentenceEditPlan(path.parent)
    visited, jobs = {path}, []
    # Discover the entire dependency graph before inference and overwrite approval.
    pending = [(path, before)]
    while pending:
        parent, document = pending.pop(0)
        for child, data in dependents(parent, document):
            if child in visited:
                raise ValueError(f'Ambiguous or cyclic translation dependencies: {child}')
            visited.add(child)
            jobs.append((parent, child, data))
            pending.append((child, data))
    if jobs:
        args.overwrite = confirm_overwrite(tuple(p for _, child, _ in jobs for p in (child, child.with_suffix('.srt'))), args.overwrite)
    for _, child, _ in jobs:
        for target in (child, child.with_suffix('.srt')):
            plan.add(target, b'')  # Capture fingerprints before model setup/inference.
    states = {path: (before, after, mapping)}
    translator = SentenceTranslator()
    def consent(message):
        if not interactive():
            return False
        return read_input(message + '\nAllow setup? [y,N] ').strip().lower() in ('y', 'yes')
    try:
        for parent, child, document in jobs:
            previous, current, links = states[parent]
            invocation = ['translate', '--input', str(parent), '--target-language', document['language']]
            defaults = build_parser(args.config_path, invocation=invocation).parse_args(invocation)
            defaults.config_path = args.config_path
            defaults.translation_threads = getattr(args, 'translation_threads', defaults.translation_threads)
            if getattr(args, 'auto_install', None) is not None:
                defaults.auto_install = args.auto_install
            def translate_with(worker, request):
                text, preceding, following = request
                print(f'{child.name}...', flush=True)
                print(f'Retranslating changed passage: {json.dumps(text, ensure_ascii=False)}', flush=True)
                return worker.translate(defaults, document, text, current['language'], document['language'],
                                            preceding, following, consent, lambda message: print(message, flush=True),
                                            threading.Event())
            recorded = document.get('processing', {})
            if isinstance(recorded.get('models'), list):
                recorded = next((model for model in recorded['models']
                                 if model.get('source_language') == current['language']
                                 and model.get('target_language') == document['language']), {})
            backend = recorded.get('backend', defaults.backend)
            threads = validate_threads(defaults, backend)

            def translate_many(requests):
                if backend != 'codex' or threads == 1 or len(requests) <= 1:
                    for request in requests:
                        yield translate_with(translator, request)
                    return
                for _, value in ordered_requests(SentenceTranslator(), requests, threads, translate_with):
                    yield value

            updated, target_map = refresh(previous, current, document, links, None, translate_many=translate_many)
            updated['processing']['input_transcript'] = str(getattr(args, 'sync_output', parent)) if parent == path else str(parent)
            updated['processing'].setdefault('subtitle_retranslations', []).append({'source': str(parent)})
            states[child] = document, updated, target_map
            plan.files[child] = (plan.files[child][0], (json.dumps(updated, ensure_ascii=False, allow_nan=False) + '\n').encode('utf-8'))
            plan.files[child.with_suffix('.srt')] = (plan.files[child.with_suffix('.srt')][0], render_srt(updated['segments']).encode('utf-8'))
    finally:
        translator.close()
    return plan
