"""Persistent, searchable diagnostics for the exact prepared TTS input."""

import re
from datetime import datetime, timezone


WARNING_CODE = 'UNSPOKEN_DIGITS'


def without_diagnostic_settings(value):
    """Diagnostic capability metadata must not invalidate existing speech clips."""
    if isinstance(value, dict):
        return {key: without_diagnostic_settings(item) for key, item in value.items()
                if key not in ('requires_spoken_numbers', 'dynamic_speed_increase')}
    if isinstance(value, list):
        return [without_diagnostic_settings(item) for item in value]
    return value


def residual_digit_warnings(passages, language_settings):
    if not language_settings.get('requires_spoken_numbers', False):
        return []
    warnings = []
    for index, passage in enumerate(passages, 1):
        text = passage['synthesis_text']
        tokens = [match.group() for match in re.finditer(r'\S+', text)
                  if any(character.isdigit() for character in match.group())]
        if tokens:
            warnings.append({'code': WARNING_CODE, 'passage': index,
                             'source_segment_ids': passage['source_segment_ids'],
                             'source_start': passage['start'], 'source_end': passage['end'],
                             'tokens': tokens, 'text': passage['text'], 'synthesis_text': text})
    return warnings


def save_preparation_log(path, input_path, model, language, warnings, *, checked,
                         stop_on_error=False, errors=()):
    """Append run-scoped results, including clean reruns of previously warned output."""
    if not checked and not errors and not path.exists():
        return None
    lines = [f'\n=== Speech preparation check {datetime.now(timezone.utc).isoformat()} ===',
             f'Input: {input_path}', f'Model: {model}; language: {language}',
             'Scope: complete selected input, including text beyond --max-segments previews.',
             'Check: final prepared TTS text (also checked when cached audio is reused).']
    if errors:
        lines.extend('ERROR [PREPARATION_ERROR]: ' + error for error in errors)
        lines.append('Preparation failed. Synthesis was not started.')
    elif not checked:
        lines.append('Residual-digit check not applicable: this voice does not require numbers written as words.')
    elif not warnings:
        lines.append('No remaining digits detected in final prepared TTS text.')
    else:
        severity = 'ERROR' if stop_on_error else 'WARNING'
        lines.append(f'{severity} [{WARNING_CODE}]: digits remain in {len(warnings)} passage(s); '
                     'the voice may omit or mispronounce these numbers. Review before using the narration.')
        if stop_on_error:
            lines.append('Synthesis blocked by --stop-on-prep-error true; no audio generation was started.')
        for warning in warnings:
            lines.extend([f"Passage {warning['passage']}, source {warning['source_start']:.3f}–{warning['source_end']:.3f}s, "
                          f"segments {warning['source_segment_ids']}",
                          'Remaining digit tokens: ' + ', '.join(warning['tokens']),
                          'Original text: ' + warning['text'],
                          'Final synthesis text: ' + warning['synthesis_text']])
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as handle:
            handle.write('\n'.join(lines) + '\n')
    except OSError as error:
        return str(error)
    return None


