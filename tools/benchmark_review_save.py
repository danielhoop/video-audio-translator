"""Measure review JSON costs using disposable files beside the input.

Run from the repository root, for example:
    python tools/benchmark_review_save.py --input path/to/film.visual.en.json
No model loading or inference; the input document is never written.
"""

import argparse
import hashlib
import json
import os
import statistics
import tempfile
import time
from pathlib import Path

from video_audio_translator.output import millisecond_timestamps
from video_audio_translator.video_translation import stage_json
from video_audio_translator.visual_frame_text import update_frame_text_lengths
from video_audio_translator.visual_review_serialization import ReviewTimestampCache


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--repeats', type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('--repeats must be positive')
    source = args.input.expanduser().resolve()
    raw = source.read_bytes()
    document = json.loads(raw)
    if not isinstance(document.get('tracks'), list):
        parser.error('--input must contain a visual review tracks array')
    print(f'{source}\n{len(raw) / 1_000_000:.2f} MB; {len(document["tracks"])} tracks')

    def measure(label, operation):
        durations = []
        for _ in range(args.repeats):
            started = time.perf_counter()
            result = operation()
            durations.append(time.perf_counter() - started)
            del result
        median = statistics.median(durations)
        print(f'{label:40} {median:8.4f} s', flush=True)
        return median

    with tempfile.TemporaryDirectory(prefix='review-benchmark-', dir=source.parent) as folder:
        output = Path(folder) / 'benchmark.json'

        def write_bytes():
            with output.open('wb') as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())

        seconds = measure('Raw bytes + flush + fsync', write_bytes)
        print(f'  Small-file write rate: {len(raw) / 1_000_000 / seconds:.0f} MB/s '
              '(includes OS/device caching; not sustained drive throughput)')
        measure('Read + SHA-256 fingerprint', lambda: hashlib.sha256(source.read_bytes()).digest())
        measure('Compact JSON serialization only', lambda: json.dumps(
            document, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
        measure('Uncached timestamp normalization', lambda: millisecond_timestamps(document))

        def stage(snapshot, cache=None):
            temporary = stage_json(output, snapshot, timestamp_cache=cache)
            temporary.unlink()

        measure('Uncached JSON staging + fsync', lambda: stage(document))
        cache = ReviewTimestampCache()
        cache.normalize(document)
        measure('Warm unchanged timestamp normalization', lambda: cache.normalize(document))
        snapshot = document

        def edit_and_stage():
            nonlocal snapshot
            if snapshot['tracks']:
                tracks = list(snapshot['tracks'])
                tracks[0] = dict(tracks[0], text=tracks[0]['text'] + '.')
                snapshot = dict(snapshot, tracks=tracks)
            stage(snapshot, cache)

        measure('Warm staging after one track edit', edit_and_stage)
        measure('Frame text-length recalculation', lambda: update_frame_text_lengths(document))


if __name__ == '__main__':
    main()
