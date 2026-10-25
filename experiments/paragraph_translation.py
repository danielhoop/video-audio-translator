"""Offline Marian paragraph experiment; deliberately separate from the CLI pipeline.

Run from the repository root:
  .venv/Scripts/python.exe -m experiments.paragraph_translation --output doc/paragraph-translation-results.json

Uses existing local weights only. Does not edit transcripts, subtitles or config.
Count matching is a diagnostic, never proof of semantic/timing alignment.
"""

import argparse
import gc
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path


CASES = [
    {'id': 'pronoun_context', 'de': [
        'Die Kraniche stehen am Ufer.', 'Sie haben lange Beine.', 'Im Herbst fliegen sie nach Süden.'],
     'en': ['The cranes stand by the river.', 'They have long legs.', 'In autumn they fly south.']},
    {'id': 'ambiguous_noun', 'de': [
        'Am Fluss steht eine alte Bank.', 'Sie ist aus Holz.', 'Dort ruht sich der Forscher aus.'],
     'en': ['There is an old bank beside the river.', 'It is covered with grass.', 'The researcher sits on it.']},
    {'id': 'titles_abbreviations', 'de': [
        'Prof. Dr. Weber untersucht Sterne.', 'Er benutzt z. B. das Hubble-Teleskop.', 'Die Messung dauert ca. zehn Minuten.'],
     'en': ['Prof. Dr. Weber studies stars.', 'He uses e.g. the Hubble telescope.', 'The measurement takes approx. ten minutes.']},
    {'id': 'numbers_and_decimals', 'de': [
        "Der erste Messwert beträgt 10'000,34 Meter.", 'Der zweite Wert beträgt 100.345 Meter.',
        'Die Temperatur liegt bei 3,14 Grad.'],
     'en': ['The first measurement is 10,000.34 metres.', 'The second measurement is 100,345 metres.',
            'The temperature is 3.14 degrees.']},
    {'id': 'quoted_question', 'de': [
        '„Warum bewegt sich der Stern?“, fragt die Forscherin.', '„Weil er einen Begleiter hat!“, antwortet ihr Kollege.',
        'Die Messung bestätigt ihre Vermutung.'],
     'en': ['“Why is the star moving?” asks the researcher.', '“Because it has a companion!” replies her colleague.',
            'The measurement confirms their suspicion.']},
    {'id': 'ellipsis', 'de': [
        'Das war ... unerwartet.', 'Vielleicht ... war die Messung falsch.', 'Wir müssen sie wiederholen.'],
     'en': ['That was ... unexpected.', 'Perhaps ... the measurement was wrong.', 'We must repeat it.']},
    {'id': 'initials', 'de': [
        'E. P. Hubble beobachtete ferne Galaxien.', 'J. R. R. Tolkien schrieb Geschichten.', 'Beide wurden berühmt.'],
     'en': ['E. P. Hubble observed distant galaxies.', 'J. R. R. Tolkien wrote stories.', 'Both became famous.']},
    {'id': 'short_sentences', 'de': ['Ja.', 'Nein.', 'Vielleicht.', 'Wir wissen es noch nicht.'],
     'en': ['Yes.', 'No.', 'Perhaps.', 'We do not know yet.']},
    {'id': 'dates_and_attribution', 'de': [
        '1929 veröffentlichte Hubble seine Ergebnisse.', '1931 widersprach ein Kollege.', '1932 wurde die Messung wiederholt.'],
     'en': ['In 1929 Hubble published his results.', 'In 1931 a colleague disagreed.', 'In 1932 the measurement was repeated.']},
    {'id': 'urls_and_versions', 'de': [
        'Die Daten stehen unter https://example.org/data.', 'Schreiben Sie an team@example.org.',
        'Version 2.3.1 behebt den Fehler.'],
     'en': ['The data is at https://example.org/data.', 'Write to team@example.org.',
            'Version 2.3.1 fixes the error.']},
    {'id': 'dialogue', 'de': ['Ist das ein Stern?', 'Nein, ein Planet!', 'Bist du sicher?', 'Ja.'],
     'en': ['Is that a star?', 'No, a planet!', 'Are you sure?', 'Yes.']},
    {'id': 'negation_and_repetition', 'de': [
        'Der erste Stern ist nicht blau.', 'Der zweite Stern ist blau.', 'Der dritte Stern ist ebenfalls nicht blau.'],
     'en': ['The first star is not blue.', 'The second star is blue.', 'The third star is not blue either.']},
]


def naive_sentences(text):
    return [part.strip() for part in re.split(r'(?<=[.!?])\s+', text) if part.strip()]


def sentences(text, language):
    """A small language-aware experimental splitter, not a general NLP tokenizer."""
    protected = set()
    patterns = [r'\d[.,]\d', r'\b(?:[A-ZА-ЯІЇЄ]\.[ \t]*)+(?=[A-ZА-ЯІЇЄ][a-zа-яіїє])',
                r'https?://[^\s]+', r'[\w.+-]+@[\w.-]+\.[A-Za-z]+']
    abbreviations = {
        'de': r'\b(?:Prof|Dr|Hr|Fr|Nr|ca|bzw|vgl|Abb)\.|\bz\.\s*B\.|\bu\.\s*a\.',
        'en': r'\b(?:Prof|Dr|Mr|Mrs|Ms|St|approx|vs)\.|\bNo\.(?=\s*\d)|\be\.\s*g\.|\bi\.\s*e\.',
        'ru': r'\b(?:проф|д-р|рис|им|т|д|е)\.',
        'uk': r'\b(?:проф|д-р|рис|ім|т|д|ін)\.',
    }
    patterns.append(abbreviations.get(language, r'(?!)'))
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            end = match.end()
            if pattern.startswith('https?'):
                end = len(text[:end].rstrip('.!?,”»”\"'))
            protected.update(range(match.start(), end))
    result, start, index = [], 0, 0
    closers = '\"\'”’»)]}'
    while index < len(text):
        if text[index] not in '.!?…' or index in protected:
            index += 1
            continue
        end = index + 1
        while end < len(text) and text[end] in '.!?…':
            end += 1
        punctuation_end = end
        while end < len(text) and text[end] in closers:
            end += 1
        following = text[end:].lstrip()
        # Quoted questions followed by attribution and unfinished ellipses are
        # not separate sentences. Commas/colons also signal continuation.
        continuation = following and (following[0].islower() or following[0] in ',;:')
        if not continuation and (end == len(text) or text[end].isspace()):
            result.append(text[start:end].strip())
            start = end
        index = max(end, punctuation_end)
    if text[start:].strip():
        result.append(text[start:].strip())
    return result


def mapping_diagnostic(source_units, translated, source, target):
    """Return conservative rejection reasons and a tentative ordinal mapping.

    Even a non-rejected result requires semantic review: equal counts, lengths
    and numeric anchors cannot detect reordered meanings or dropped negation.
    """
    source_parts = sentences(' '.join(source_units), source)
    target_parts = sentences(translated, target)
    reasons = []
    if len(source_parts) != len(source_units):
        reasons.append('source_interval_boundary_ambiguous')
    if len(source_parts) != len(target_parts):
        reasons.append('sentence_count_mismatch')
    pairs = list(zip(source_units, target_parts)) if not reasons else []
    for left, right in pairs:
        # Ignore punctuation within numbers; spelled-out or converted values
        # conservatively reject an otherwise potentially valid mapping.
        from video_audio_translator.number_harmonization import number_matches
        def digits(value):
            return [('negative' if match.group('number').startswith('-') else 'positive',
                     re.sub(r'\D', '', match.group('number'))) for match in number_matches(value, {})]
        if digits(left) != digits(right):
            reasons.append('numeric_anchor_mismatch')
            break
    if any('...' in unit or '…' in unit for unit in source_units):
        reasons.append('ellipsis_boundary_uncertain')
    return {'source_sentence_count': len(source_parts), 'target_sentence_count': len(target_parts),
            'naive_target_sentence_count': len(naive_sentences(translated)),
            'target_sentences': target_parts, 'rejection_reasons': reasons,
            'candidate_only': not reasons, 'semantic_alignment_verified': False}


def make_segments(units):
    return [{'id': f's{index}', 'start': index * 5.0, 'end': index * 5.0 + 4.0,
             'speaker_id': 0, 'text': text} for index, text in enumerate(units)]


def project_to_intervals(units, baseline, diagnostic):
    """Research-only ordinal projection, preserving the current interval contract.

    Accepted candidates remain unverified; the production translator does not
    call this function. A rejected paragraph reuses every complete baseline unit.
    """
    fallback = bool(diagnostic['rejection_reasons'])
    texts = baseline if fallback else diagnostic['target_sentences']
    if len(texts) != len(units) or any(not text.strip() for text in texts):
        raise ValueError('Projection must retain one nonempty result per source interval.')
    return [dict(unit, text=text, paragraph_alignment='baseline_fallback' if fallback else 'unverified_candidate')
            for unit, text in zip(units, texts)]


def run(pairs, output, max_units=None):
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    import torch
    import transformers
    from video_audio_translator.backend_registry import backend_class
    from video_audio_translator.models import model_config
    from video_audio_translator.translation import translation_units

    torch.set_num_threads(min(4, os.cpu_count() or 1))
    report = {'created_at': datetime.now(timezone.utc).isoformat(), 'torch': torch.__version__,
              'transformers': transformers.__version__, 'device': 'cpu',
              'max_source_units_per_case': max_units,
              'note': 'Synthetic adversarial examples, no reference quality scores; candidates are not proven alignments.',
              'results': []}
    output.parent.mkdir(parents=True, exist_ok=True)
    def save():
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for pair in pairs:
        source, target = pair.split('-')
        model = model_config('translate', source_language=source, target_language=target)
        adapter = backend_class('translate', 'marian', model=model)
        path = Path(model['directory']).resolve()
        adapter.validate_model(path)
        print(f'Loading {pair} from {path}', flush=True)
        engine = adapter(path, {}, target_prefix=model.get('target_prefix', ''), device='cpu')
        for case in CASES:
            units = translation_units(make_segments(case[source]), engine, source)
            if max_units is not None:
                units = units[:max_units]
            baseline_inputs = [unit['source_text'] for unit in units]
            paragraph = ' '.join(baseline_inputs)
            row = {'pair': pair, 'case': case['id'], 'source_intervals': units,
                   'input_tokens': engine.token_count(paragraph), 'settings': engine.settings,
                   'model': str(path), 'paragraph_input': paragraph}
            started = time.monotonic()
            baseline = []
            for offset in range(0, len(units), 4):
                baseline.extend(engine.translate_batch(baseline_inputs[offset:offset + 4]))
            row['baseline_seconds'] = round(time.monotonic() - started, 3)
            row['baseline_translations'] = baseline
            started = time.monotonic()
            try:
                if row['input_tokens'] > engine.settings['max_input_tokens']:
                    raise ValueError('Paragraph exceeds configured max_input_tokens; use current translation units.')
                translated = engine.translate_batch([paragraph])[0]
                row['paragraph_translation'] = translated
                row.update(mapping_diagnostic(baseline_inputs, translated, source, target))
            except ValueError as error:
                row.update(error=str(error), candidate_only=False, rejection_reasons=['model_or_token_limit'])
            row['paragraph_seconds'] = round(time.monotonic() - started, 3)
            row['projected_segments'] = project_to_intervals(units, baseline, row)
            report['results'].append(row)
            save()
            print(f"{pair} {case['id']}: " + (','.join(row['rejection_reasons']) or 'candidate; semantics unverified'), flush=True)
        del engine
        gc.collect()
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pairs', nargs='+', default=['de-en', 'en-ru', 'en-uk'])
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--max-units', type=int, choices=range(2, 11))
    args = parser.parse_args()
    run(args.pairs, args.output, args.max_units)
