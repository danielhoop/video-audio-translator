"""Offline experiment: replace non-question sentence endings with rare markers.

Never imported by the production pipeline. Only existing local Marian files are
used. Exact marker survival is not proof of complete/correct translation.
"""

import argparse
import gc
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from .paragraph_translation import CASES, sentences


MARKERS = {
    'pilcrow': ('¶', None),
    'section': ('§', None),
    'pipes': ('|||', None),
    'record_symbol': ('␞', None),
    'bracket_ids': ('[[SENT_{index:03d}]]', r'\[\[SENT_\d+\]\]'),
    'ascii_ids': ('ZXQSEP{index:03d}ZXQ', r'ZXQSEP\d+ZXQ'),
    'section_ids': ('§{index:03d}§', r'§\d+§'),
}


def marker_for(kind, index):
    return MARKERS[kind][0].format(index=index)


def marker_pattern(kind):
    template, pattern = MARKERS[kind]
    return pattern or re.escape(template)


def mark_sentences(units, kind):
    """Replace only final . or !, retaining questions and internal punctuation.

    Any unit containing ? is conservatively excluded, including quoted questions
    followed by attribution. Ellipsis endings and unterminated fragments are left
    intact. Check for source collisions before adding any markers.
    """
    if any(re.search(marker_pattern(kind), text) for text in units):
        raise ValueError('The proposed marker already occurs in the source.')
    plan = []
    for index, text in enumerate(units, 1):
        match = re.search(r'(?<![.!?…])(?P<ending>[.!])(?P<closers>[\"\u0027”’»)}\]]*)\s*$', text)
        eligible = '?' not in text and bool(match)
        marker = marker_for(kind, index) if eligible else None
        marked = text[:match.start('ending')] + marker + text[match.end('ending'):] if eligible else text
        plan.append({'source': text, 'marked': marked, 'marker': marker,
                     'ending': match.group('ending') if eligible else None})
    return ' '.join(item['marked'] for item in plan), plan


def analyze_output(plan, translated, kind, target):
    expected = [item['marker'] for item in plan if item['marker']]
    found = list(re.finditer(marker_pattern(kind), translated))
    actual = [match.group() for match in found]
    reasons = []
    if not expected:
        reasons.append('no_eligible_sentence_endings')
    if actual != expected:
        reasons.append('marker_sequence_not_retained')
    result = {'expected_markers': expected, 'observed_markers': actual,
              'exact_sequence_retained': bool(expected) and actual == expected,
              'indexed_boundaries': MARKERS[kind][1] is not None,
              'mapped_sentences': [], 'semantic_alignment_verified': False}
    mapped = []
    if not reasons:
        source_index, offset = 0, 0
        for match in found:
            anchor = next(index for index in range(source_index, len(plan)) if plan[index]['marker'])
            block = translated[offset:match.start()].strip()
            # A marker already provides the boundary for a single non-question
            # unit. Only intervening unchanged questions need punctuation parsing.
            pieces = [block] if anchor == source_index else sentences(block, target)
            if len(pieces) != anchor - source_index + 1:
                reasons.append('unmarked_question_boundaries_ambiguous')
                break
            for position, piece in enumerate(pieces, source_index):
                if not any(character.isalnum() for character in piece):
                    reasons.append('empty_marked_sentence')
                    break
                ending = plan[position]['ending'] or ''
                mapped.append(piece.rstrip() + (ending if ending and not piece.endswith(('.', '!', '?')) else ''))
            if reasons:
                break
            source_index, offset = anchor + 1, match.end()
        if not reasons:
            tail = translated[offset:].strip()
            if source_index < len(plan):
                remaining = sentences(tail, target)
                if len(remaining) != len(plan) - source_index or any(not any(c.isalnum() for c in part) for part in remaining):
                    reasons.append('unmarked_question_boundaries_ambiguous')
                else:
                    mapped.extend(remaining)
            elif any(character.isalnum() for character in tail):
                reasons.append('unexpected_text_after_last_marker')
            elif tail and mapped:
                mapped[-1] += tail  # Retain trailing quotation/closing punctuation.
        if not reasons and len(mapped) != len(plan):
            reasons.append('interval_count_mismatch')
    if not reasons:
        from video_audio_translator.number_harmonization import number_matches
        def digits(text):
            return [('negative' if match.group('number').startswith('-') else 'positive',
                     re.sub(r'\D', '', match.group('number'))) for match in number_matches(text, {})]
        if any(digits(item['source']) != digits(text) for item, text in zip(plan, mapped)):
            reasons.append('numeric_anchor_mismatch')
    result.update(mapped_sentences=mapped, rejection_reasons=reasons, structural_candidate=not reasons)
    return result


def summarize(rows):
    summary = []
    for pair, kind in sorted({(row['pair'], row['kind']) for row in rows}):
        for cohort in ('non_questions_only', 'all_cases'):
            selected = [row for row in rows if row['pair'] == pair and row['kind'] == kind
                        and (cohort == 'all_cases' or not any('?' in text for text in row['source_sentences']))]
            summary.append({'pair': pair, 'kind': kind, 'cohort': cohort, 'cases': len(selected),
                            'tokenizer_rejected': sum(row.get('skipped', False) for row in selected),
                            'exact_sequence_retained': sum(row['exact_sequence_retained'] for row in selected),
                            'structural_candidates': sum(row['structural_candidate'] for row in selected)})
    return summary


def run(pairs, kinds, output):
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    import torch
    import transformers
    from video_audio_translator.backend_registry import backend_class
    from video_audio_translator.models import model_config

    torch.set_num_threads(min(4, os.cpu_count() or 1))
    report = {'created_at': datetime.now(timezone.utc).isoformat(), 'device': 'cpu',
              'torch': torch.__version__, 'transformers': transformers.__version__,
              'mode': 'replace_final_period_or_exclamation; preserve_question_units',
              'note': 'Exact marker retention and structural mapping do not prove semantic alignment.',
              'markers': {kind: MARKERS[kind][0] for kind in kinds}, 'tokenizer_probes': [], 'results': []}
    output.parent.mkdir(parents=True, exist_ok=True)
    def save():
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for pair in pairs:
        source, target = pair.split('-')
        model = model_config('translate', source_language=source, target_language=target)
        adapter = backend_class('translate', 'marian', model=model)
        path = Path(model['directory']).resolve()
        adapter.validate_model(path)
        print('Loading ' + pair, flush=True)
        engine = adapter(path, {}, target_prefix=model.get('target_prefix', ''), device='cpu')
        for kind in kinds:
            marker = marker_for(kind, 1)
            tokens = engine.tokenizer.encode(marker, add_special_tokens=False)
            decoded = engine.tokenizer.decode(tokens, skip_special_tokens=True).strip()
            unknown = engine.tokenizer.unk_token_id in tokens
            lossless = decoded == marker and not unknown
            report['tokenizer_probes'].append({'pair': pair, 'kind': kind, 'marker': marker,
                'token_ids': tokens, 'decoded': decoded, 'has_unknown': unknown, 'lossless': lossless})
            print(f'{pair} {kind}: tokenizer lossless={lossless}', flush=True)
            for case in CASES:
                text, plan = mark_sentences(case[source], kind)
                row = {'pair': pair, 'kind': kind, 'case': case['id'], 'source_sentences': case[source],
                       'marked_input': text, 'plan': plan, 'input_tokens': engine.token_count(text),
                       'settings': engine.settings, 'model': str(path), 'tokenizer_lossless': lossless}
                if not lossless:
                    row.update(skipped=True, rejection_reasons=['marker_lost_in_tokenizer'],
                               exact_sequence_retained=False, structural_candidate=False)
                else:
                    started = time.monotonic()
                    try:
                        if row['input_tokens'] > engine.settings['max_input_tokens']:
                            raise ValueError('Marked paragraph exceeds the input token budget.')
                        translated = engine.translate_batch([text])[0]
                        row.update(translation=translated, **analyze_output(plan, translated, kind, target))
                    except ValueError as error:
                        row.update(error=str(error), rejection_reasons=['model_or_token_limit'],
                                   exact_sequence_retained=False, structural_candidate=False)
                    row['seconds'] = round(time.monotonic() - started, 3)
                report['results'].append(row)
                save()
            rows = [row for row in report['results'] if row['pair'] == pair and row['kind'] == kind]
            print(f"{pair} {kind}: exact {sum(r['exact_sequence_retained'] for r in rows)}/{len(rows)}, "
                  f"structural {sum(r['structural_candidate'] for r in rows)}/{len(rows)}", flush=True)
        del engine
        gc.collect()
    report['summary'] = summarize(report['results'])
    save()
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pairs', nargs='+', default=['de-en', 'en-ru', 'en-uk'])
    parser.add_argument('--markers', nargs='+', choices=MARKERS, default=list(MARKERS))
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    run(args.pairs, args.markers, args.output)
