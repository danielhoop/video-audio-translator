"""Structured warning provenance shared by standalone commands and the pipeline."""

import copy
import hashlib
import json
import os
import sys
import tempfile
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path


_CURRENT = ContextVar('stage_warning_scope', default=None)


def warning_record(stage, code, message, **details):
    from .output import millisecond_timestamps
    record = {'code': code, 'message': message, **copy.deepcopy(details)}
    record = millisecond_timestamps(record)
    record['id'] = hashlib.sha256(json.dumps([stage, record], sort_keys=True, ensure_ascii=False,
                                           default=str).encode('utf-8')).hexdigest()[:24]
    return record


def merge_warnings(*maps):
    merged = {}
    for mapping in maps:
        if not isinstance(mapping, dict):
            continue
        for stage, records in mapping.items():
            if not isinstance(stage, str) or not isinstance(records, list):
                continue
            bucket = merged.setdefault(stage, [])
            for record in records:
                if not isinstance(record, dict) or not isinstance(record.get('message'), str):
                    continue
                record = copy.deepcopy(record)
                record.setdefault('code', 'WARNING')
                if not record.get('id'):
                    record = warning_record(stage, record.pop('code', 'WARNING'), record.pop('message'), **record)
                if not any(existing['id'] == record['id'] for existing in bucket):
                    bucket.append(record)
    return merged


def document_warnings(document):
    if not isinstance(document, dict):
        return {}
    processing = document.get('processing')
    result = merge_warnings(processing.get('warnings') if isinstance(processing, dict) else {})
    original = document.get('original_transcription')
    if isinstance(original, dict):
        nested = document_warnings(original)
        result = merge_warnings(result, {stage: records for stage, records in nested.items() if stage not in result})
    return result


def file_warnings(path):
    try:
        from .video_translation import load_json
        return document_warnings(load_json(Path(path)))
    except (OSError, ValueError, UnicodeError, TypeError):
        return {}


def input_warnings(args):
    maps = [getattr(args, 'inherited_warnings', {})]
    for attribute in ('input', 'audio', 'translated_audio', 'with_text'):
        raw = getattr(args, attribute, None)
        if not raw:
            continue
        path = Path(raw).expanduser().resolve()
        candidates = [path] if path.name.lower().endswith(('.json', '.json.gz')) else [path.with_suffix('.json'), path.with_suffix('.render.json')]
        maps.extend(file_warnings(candidate) for candidate in candidates if candidate.is_file())
    return merge_warnings(*maps)


def warn(code, message, *, emit=True, **details):
    scope = _CURRENT.get()
    if scope is not None:
        if scope.get('origin'):
            details.setdefault('source_artifact', scope['origin'])
        record = warning_record(scope['stage'], code, message, **details)
        scope['warnings'] = merge_warnings(scope['warnings'], {scope['stage']: [record]})
    if emit:
        print(f'Warning [{code}]: {message}', file=sys.stderr, flush=True)


def clear_warning(code):
    scope = _CURRENT.get()
    if scope is not None:
        bucket = scope['warnings'][scope['stage']]
        scope['warnings'][scope['stage']] = [record for record in bucket if record['code'] != code]


def inherit_warnings(document):
    scope = _CURRENT.get()
    if scope is not None:
        inherited = document_warnings(document)
        inherited.pop(scope['stage'], None)
        scope['warnings'] = merge_warnings(scope['warnings'], inherited)


def attach_warnings(document):
    scope = _CURRENT.get()
    if scope is None:
        return document
    existing = document_warnings(document)
    existing.pop(scope['stage'], None)
    merged = merge_warnings(existing, scope['warnings'])
    if any(merged.values()) or 'warnings' in (document.get('processing') or {}):
        document.setdefault('processing', {})['warnings'] = merged
    return document


def persist_warnings(path):
    """Catch late warnings after publication without rewriting subtitles or audio."""
    path = Path(path)
    before = path.read_bytes()
    from .video_translation import parse_json_bytes
    document = parse_json_bytes(before)
    original = copy.deepcopy(document)
    attach_warnings(document)
    if original == document:
        return
    content = (json.dumps(document, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n').encode('utf-8')
    if path.name.lower().endswith('.json.gz'):
        import gzip
        content = gzip.compress(content, compresslevel=1, mtime=0)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', dir=path.parent,
                                         prefix='.' + path.name + '.', suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
        if path.read_bytes() != before:
            raise ValueError(f'External edits detected while saving warning metadata: {path}')
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def summary_text(mapping):
    mapping = merge_warnings(mapping)
    count = sum(len(records) for records in mapping.values())
    if not count:
        return ''
    lines = [f'WARNING SUMMARY — {count} warning(s), grouped by originating stage:']
    for stage, records in mapping.items():
        if not records:
            continue
        lines.append(f'{stage}:')
        for record in records:
            context = []
            if record.get('source_segment_ids'):
                context.append('segments ' + ', '.join(map(str, record['source_segment_ids'])))
            if record.get('source_track_ids'):
                context.append('regions ' + ', '.join(map(str, record['source_track_ids'])))
            if 'source_start' in record:
                value = record['source_start']
                context.append(f'at {value:.3f}s' if type(value) in (int, float) else f'at {value}')
            suffix = ' (' + '; '.join(context) + ')' if context else ''
            lines.append(f"  WARNING [{record['code']}]: {record['message']}{suffix}")
    return '\n'.join(lines)


def finish_warnings(args, mapping, output=None, *, emit=True):
    text = summary_text(mapping)
    log = Path(output).with_suffix('.warnings.log') if output else None
    if log and (text or log.exists()):
        try:
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open('a', encoding='utf-8') as handle:
                handle.write(f'\n=== Consolidated warnings {datetime.now(timezone.utc).isoformat()} ===\n')
                handle.write((text or 'No warnings for this result.') + '\n')
                for stage, records in mapping.items():
                    for record in records:
                        handle.write(json.dumps({'stage': stage, **record}, ensure_ascii=False, default=str) + '\n')
        except OSError as error:
            print(f'Warning: could not write consolidated warnings log {log}: {error}', file=sys.stderr, flush=True)
        else:
            if text:
                text += f'\nWarnings log: {log}'
    args.result_warnings = copy.deepcopy(mapping)
    args.warning_summary = text
    if emit and text:
        print('\n' + text, file=sys.stderr, flush=True)


def warning_stage(stage, *, enabled=None):
    def decorate(function):
        @wraps(function)
        def wrapped(args, *positional, **keywords):
            if enabled is not None and not enabled(args):
                return function(args, *positional, **keywords)
            current = _CURRENT.get()
            if current is not None and current['stage'] == stage:
                return function(args, *positional, **keywords)
            warnings = input_warnings(args)
            warnings[stage] = []  # Replace the old stage's diagnostics, never append stale results.
            origin = getattr(args, 'input', None)
            scope = {'stage': stage, 'warnings': warnings,
                     'origin': str(Path(origin).expanduser().resolve()) if origin else None}
            token = _CURRENT.set(scope)
            try:
                status = function(args, *positional, **keywords)
                if status:
                    return status
                outputs = []
                for name in ('result_json', 'result_ocr_json', 'result_translation_json', 'result_render_json', 'result_render_report'):
                    path = getattr(args, name, None)
                    if path and Path(path).is_file() and Path(path) not in outputs:
                        outputs.append(Path(path))
                for path in outputs:
                    try:
                        persist_warnings(path)
                    except (OSError, ValueError, UnicodeError) as error:
                        warn('WARNING_METADATA_SAVE_FAILED', str(error))
                output = getattr(args, 'result_video', None) or getattr(args, 'result_audio', None) or (outputs[-1] if outputs else None)
                finish_warnings(args, scope['warnings'], output,
                                emit=not getattr(args, '_defer_warning_summary', False))
                return status
            finally:
                _CURRENT.reset(token)
        return wrapped
    return decorate
