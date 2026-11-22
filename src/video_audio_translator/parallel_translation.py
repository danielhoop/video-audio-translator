"""Independent contiguous Codex blocks with per-block recovery journals."""
import copy
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

from .checkpoints import TranslationCheckpoint
from .progress import format_progress


def validate_threads(args, backend):
    count = getattr(args, 'translation_threads', 1)
    if type(count) is not int or count < 1:
        raise ValueError('--translation-threads must be a positive integer.')
    if count > 1 and backend != 'codex':
        raise ValueError('--translation-threads > 1 currently requires the codex translation backend.')
    return count


def translate_blocks(backend, units, *, threads, batch_size, checkpoint_path, signature, resume, start=0, visual=False, progress_label="Translation", progress_started=None):
    """Return global-indexed raw results; only worker-owned journals are mutated."""
    remaining = len(units) - start
    if remaining <= 0:
        return {}, []
    count = min(threads, remaining)
    # Partition by element count, differing by at most one; keep source order.
    ranges = []
    offset = start
    for worker in range(count):
        size = remaining // count + (worker < remaining % count)
        ranges.append((offset, offset + size))
        offset += size
    plan = {'signature': signature, 'ranges': ranges, 'start': start, 'visual': visual,
            'terminology': getattr(backend, 'terminology', ())}
    if visual:
        plan['batch_size'] = batch_size
    digest = hashlib.sha256(json.dumps(plan, sort_keys=True, default=str).encode()).hexdigest()[:20]
    journals, completed, lock = [], start, Lock()
    started = time.monotonic() if progress_started is None else progress_started
    checkpoints = {}
    # Load all cached work before estimating throughput, excluding reused units
    # from the work measured this run.
    for left, right in ranges:
        path = Path(str(checkpoint_path) + f'.threads-{digest}-{left}.jsonl')
        checkpoint = TranslationCheckpoint(path, {**signature, 'plan': plan, 'block': (left, right),
                                                 'batch_size': batch_size}, units[left:right], resume=resume)
        checkpoints[left] = checkpoint
        journals.append(path)
        completed += len(checkpoint.segments)
    initial_percent = completed * 100 / len(units)
    progress = [start * 100 // len(units)]

    def report(detail):
        percent = completed * 100 // len(units)
        if percent > progress[0]:
            progress[0] = percent
            print(format_progress(completed * 100 / len(units), time.monotonic() - started,
                                  progress_label, detail, initial_percent=initial_percent),
                  file=sys.stderr, flush=True)

    report(f'{completed}/{len(units)} units | cached')

    def work(bounds):
        nonlocal completed
        left, right = bounds
        local_units = units[left:right]
        checkpoint = checkpoints[left]
        engine = copy.copy(backend)
        engine.contexts = []
        engine.previous_text = ''
        try:
            for local in range(len(checkpoint.segments), len(local_units), batch_size):
                batch = local_units[local:local+batch_size]
                absolute = left + local
                engine.set_translation_contexts([{'source_block_text': item['source_text']} if visual else
                    {'before': units[absolute-1]['source_text'] if absolute else ''} for item in batch])
                values = engine.translate_batch([item['source_text'] for item in batch])
                if len(values) != len(batch) or any(not isinstance(v, str) or not v.strip() for v in values):
                    raise ValueError('Translation backend returned invalid block results.')
                checkpoint.add_batch([{'id': f'translation-{local+i+1:06d}', **item,
                                       'text': value, 'words': []} for i,(item,value) in enumerate(zip(batch,values))])
                checkpoint.preserve_pending()  # Preserve all workers, including later blocks.
                with lock:
                    completed += len(batch)
                    report(f'{completed}/{len(units)} units')
            checkpoint.finish()
            return {left+i: item['text'] for i,item in enumerate(checkpoint.segments)}
        except BaseException:
            checkpoint.preserve_pending()
            raise
    results = {}
    with ThreadPoolExecutor(max_workers=count, thread_name_prefix='translation') as pool:
        # Executor waits for running blocks on failure, so their completed work is retained.
        for result in pool.map(work, ranges):
            results.update(result)
    return results, journals


def remove_block_journals(paths):
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            print(f'Output saved; could not remove translation journal {path}: {error}', file=sys.stderr)


def remove_translation_journals(checkpoint_paths):
    """After successful publication, remove recovery files for these exact outputs.

    Include earlier worker plans, even when this run reused a complete canonical
    checkpoint and therefore did not open any worker journals.
    """
    for checkpoint in checkpoint_paths:
        checkpoint = Path(checkpoint)
        pattern = re.compile(re.escape(checkpoint.name) + r'\.threads-[0-9a-f]{20}-[0-9]+\.jsonl')
        candidates = [checkpoint]
        candidates.extend(path for path in checkpoint.parent.iterdir()
                          if pattern.fullmatch(path.name) and path.is_file())
        remove_block_journals(candidates)
