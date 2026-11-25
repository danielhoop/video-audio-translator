"""Fresh-process inference stages with inherited terminal I/O and small JSON IPC."""

import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile


class StageWorkerError(ValueError):
    pass


def encode(value):
    if type(value) is float and not math.isfinite(value):
        return {'kind': 'float', 'value': str(value)}
    if isinstance(value, Path):
        return {'kind': 'path', 'value': str(value)}
    if isinstance(value, dict):
        return {'kind': 'dict', 'value': [[key, encode(item)] for key, item in value.items()]}
    if isinstance(value, (tuple, set)):
        return {'kind': 'tuple' if isinstance(value, tuple) else 'set', 'value': [encode(item) for item in value]}
    if isinstance(value, list):
        return [encode(item) for item in value]
    if value is None or type(value) in (str, bool, int, float):
        return value
    raise TypeError(f'Cannot pass {type(value).__name__} to a stage worker.')


def decode(value):
    if isinstance(value, list):
        return [decode(item) for item in value]
    if isinstance(value, dict):
        kind, data = value['kind'], value['value']
        if kind == 'path':
            return Path(data)
        if kind == 'float' and data in ('inf', '-inf', 'nan'):
            return float(data)
        if kind == 'dict':
            return {key: decode(item) for key, item in data}
        if kind == 'tuple':
            return tuple(decode(item) for item in data)
        if kind == 'set':
            return set(decode(item) for item in data)
        raise ValueError('Invalid worker value type.')
    return value


def run_stage_in_worker(stage, parser=None):
    from .backend_registry import _CONFIG_SOURCES
    temporary_root = Path.cwd() / '.tmp'
    temporary_root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='pipeline-stage-', dir=temporary_root) as directory:
        request, result = Path(directory) / 'request.json', Path(directory) / 'result.json'
        request.write_text(json.dumps(encode({'stage': vars(stage), 'config_sources': _CONFIG_SOURCES.get()}), allow_nan=False), encoding='utf-8')
        command = [sys.executable, '-m', 'video_audio_translator.stage_worker', str(request), str(result)]
        # No pipes for terminal streams: progress, consent and GUI prompt bridges
        # retain the same behavior as standalone commands.
        process = subprocess.Popen(command)
        try:
            status = process.wait()
        except BaseException:
            if process.poll() is None:
                process.terminate()
            process.wait()
            raise
        if not result.is_file():
            raise StageWorkerError(f'{stage.command} worker exited with code {status} without a result. Completed artifacts and caches are retained.')
        response = decode(json.loads(result.read_text(encoding='utf-8')))
        if response.get('error'):
            from .output import OperationCancelled
            if response.get('cancelled'):
                raise OperationCancelled(response['error'])
            raise StageWorkerError(f"{stage.command} worker: {response['error']}")
        if status:
            raise StageWorkerError(f'{stage.command} worker exited with code {status}.')
        vars(stage).update(response['results'])
        return response['status']


def main():
    request, result = map(Path, sys.argv[1:])
    payload = decode(json.loads(request.read_text(encoding='utf-8')))
    stage = argparse.Namespace(**payload['stage'])
    if stage.command not in ('transcribe', 'translate', 'synthesize'):
        raise ValueError('Unsupported isolated inference stage.')
    from .backend_registry import set_config_sources
    if payload['config_sources'] is not None:
        set_config_sources(*payload['config_sources'])
    # Package installation must restart this stage, not the original run command.
    os.environ['VIDEO_AUDIO_TRANSLATOR_STAGE_REQUEST'] = str(request.resolve())
    os.environ['VIDEO_AUDIO_TRANSLATOR_STAGE_RESULT'] = str(result.resolve())
    from .cli import build_parser, run
    from .output import OperationCancelled
    try:
        status = run(stage, build_parser(stage.config_path))
        results = {key: value for key, value in vars(stage).items()
                   if key.startswith('result_') or key in ('gpu_info', 'warning_summary')}
        response = {'status': status, 'results': results}
    except Exception as error:
        if getattr(stage, 'verbose', False):
            import traceback
            traceback.print_exc()
        response = {'error': str(error), 'cancelled': isinstance(error, OperationCancelled)}
    result.write_text(json.dumps(encode(response), allow_nan=False), encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
