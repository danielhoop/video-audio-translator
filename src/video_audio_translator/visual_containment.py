"""Exclude OCR regions contained in a larger active region during each sample."""

import copy


def hide_regions_inside_merges(document):
    """Hide contained OCR duplicates only while an included merge is visible."""
    from .visual_timeline import display_spans, merge_spans, stored_spans, subtract_spans
    from .visual_frame_text import update_frame_text_lengths

    merges = [t for t in document['tracks'] if t.get('merged_from') and t.get('enabled', True)
              and display_spans(t)]
    updated = []
    changed = False
    for original in document['tracks']:
        spans = display_spans(original)
        if not original.get('enabled', True) or not spans or original.get('merged_from'):
            updated.append(original)
            continue
        box = original['bbox']
        hidden = []
        for merged in merges:
            outer = merged['bbox']
            if not (outer[0] <= box[0] < box[2] <= outer[2]
                    and outer[1] <= box[1] < box[3] <= outer[3]):
                continue
            hidden.extend((max(a, c), min(b, d)) for a, b in spans
                          for c, d in display_spans(merged) if max(a, c) < min(b, d))
        # Explicit local showing takes precedence over automatic containment.
        shown = [(r['start'], r['end']) for r in original.get('review_history', [])
                 if r.get('action') == 'show-in-frame' and 'start' in r and 'end' in r]
        hidden = subtract_spans(merge_spans(hidden), shown)
        if not hidden:
            updated.append(original)
            continue
        track = copy.deepcopy(original)
        existing = [(s['start'], s['end']) for s in track.get('hidden_spans', [])]
        track['hidden_spans'] = stored_spans(merge_spans([*existing, *hidden]))
        updated.append(track)
        changed = True
    return update_frame_text_lengths(dict(document, tracks=updated)) if changed else document


def exclude_contained_regions(document):
    from .visual_review import frame_index
    from .visual_timeline import display_spans, merge_spans, stored_spans, hidden_at
    from .visual_ids import next_numbered_id

    tracks = {t['id']: t for t in document['tracks']}
    frames = frame_index(document)
    times = sorted({frame['timestamp'] for frame in frames})
    following = dict(zip(times, times[1:] + [document['source']['duration']]))
    interval = document.get('processing', {}).get('interval', 1)
    if not isinstance(interval, (int, float)) or interval <= 0:
        interval = 1
    exclusions = {}
    for frame in frames:
        timestamp = frame['timestamp']
        active = []
        for identifier in frame['track_ids']:
            track = tracks[identifier]
            if not track.get('enabled', True) or track.get('merge_hidden') or track.get('copy_backup') or hidden_at(track, timestamp):
                continue
            obs = next((o for o in track.get('observations', []) if o.get('timestamp') == timestamp), None)
            box = (obs or {}).get('bbox', track['bbox'])
            area = max(0, box[2] - box[0]) * max(0, box[3] - box[1])
            if area:
                active.append((track, box, area))
        window = (timestamp, min(document['source']['duration'], timestamp + interval, following[timestamp]))
        for track, box, area in active:
            if track.get('reviewed') or track.get('manual_created') or track.get('merged_from'):
                continue
            for other, target, other_area in active:
                if other['id'] == track['id'] or other_area <= area:
                    continue
                width = max(0, min(box[2], target[2]) - max(box[0], target[0]))
                height = max(0, min(box[3], target[3]) - max(box[1], target[1]))
                if width * height / area > 0.95:
                    for start, end in display_spans(track):
                        left, right = max(start, window[0]), min(end, window[1])
                        if left < right:
                            exclusions.setdefault(track['id'], []).append((left, right))
                    break
    if not exclusions:
        return document
    number = int(next_numbered_id(document['tracks'], 't').split('-')[1])
    updated = []
    for original in document['tracks']:
        if original['id'] not in exclusions:
            updated.append(original)
            continue
        excluded = merge_spans(exclusions[original['id']])
        pieces = []
        for start, end in display_spans(original, include_hidden=True):
            cuts = sorted({start, end, *(v for pair in excluded for v in pair if start < v < end)})
            pieces.extend((a, b, any(a >= x and b <= y for x, y in excluded)) for a, b in zip(cuts, cuts[1:]))
        if len(pieces) == 1 and pieces[0][2]:
            track = copy.deepcopy(original)
            track['enabled'] = False
            track['automatic_discard'] = {'reason': 'contained-ocr-region', 'threshold': 0.95}
            track.setdefault('review_reasons', []).append('contained-ocr-region')
            updated.append(track)
            continue
        fragments = []
        for start, end, discard in pieces:
            track = copy.deepcopy(original)
            track.update(id=f't-{number:06d}', start=start, end=end, display_spans=stored_spans([(start, end)]),
                         merge_timing_source=original['id'])
            number += 1
            track['observations'] = [o for o in track.get('observations', []) if start <= o['timestamp'] < end]
            if discard:
                track['enabled'] = False
                track['automatic_discard'] = {'reason': 'contained-ocr-region', 'threshold': 0.95}
                track.setdefault('review_reasons', []).append('contained-ocr-region')
            fragments.append(track)
        updated.append(dict(copy.deepcopy(original), merge_hidden=True,
                            merge_timing_partitions=[t['id'] for t in fragments]))
        updated.extend(fragments)
    result = dict(document, tracks=updated)
    result.pop('frame_text_lengths', None)
    return result
