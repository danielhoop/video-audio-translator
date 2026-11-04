"""Run migration tasks sequentially through Codex workers and reviewers.

Run from the repository: python web/task_orchestrator.py --help
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
from video_audio_translator.assessment_adapters.codex import executable_command

TASK = re.compile(r'^(?P<id>[a-zA-Z]*\d+)-.+\.md$', re.IGNORECASE)


def run(command, *, input=None, check=True):
    result = subprocess.run(command, cwd=ROOT, input=input, text=True, encoding='utf-8',
                            errors='replace', check=False)
    if check and result.returncode:
        raise RuntimeError(f'Command failed ({result.returncode}): {command[0]}')
    return result


def git(*args, capture=False):
    result = subprocess.run(['git', *args], cwd=ROOT, text=True, encoding='utf-8',
                            errors='replace', capture_output=capture, check=False)
    if result.returncode:
        raise RuntimeError(f'git {args[0]} failed: {result.stderr or result.returncode}')
    return result.stdout if capture else ''


def task_list(folder):
    tasks = []
    for path in folder.iterdir():
        match = TASK.fullmatch(path.name)
        if path.is_file() and match and not path.name.endswith('-feedback.md'):
            identifier = match['id']
            number = int(re.search(r'\d+$', identifier).group())
            prefix = identifier[:-len(str(number))].rstrip('0123456789').casefold()
            tasks.append((prefix, number, path.name, identifier, path))
    return sorted(tasks)


def completed_names(path):
    if not path.exists():
        return set()
    return {line.strip() for line in path.read_text(encoding='utf-8-sig').splitlines() if line.strip()}


def feedback(path):
    if not path.exists():
        return None, ''
    lines = path.read_text(encoding='utf-8-sig').splitlines()
    return (lines[0].strip() if lines else '', '\n'.join(lines[1:]).strip())


def save_state(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def invoke(command, model, effort, prompt):
    argv = command + ['exec', '--ephemeral', '--sandbox', 'workspace-write', '--color', 'never',
                      '--json', '--model', model, '-c', 'model_reasoning_effort=' + json.dumps(effort), '-']
    argv[-1:-1] = ['-c', 'project_doc_max_bytes=0']
    process = subprocess.Popen(argv, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               text=True, encoding='utf-8', errors='replace', bufsize=1)
    try:
        process.stdin.write(prompt)
        process.stdin.close()
        for line in process.stdout:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                print(line, end='', flush=True)
                continue
            item = event.get('item', {})
            if event.get('type') == 'item.completed' and item.get('type') == 'agent_message':
                print(item.get('text', ''), flush=True)
            elif event.get('type') in ('error', 'turn.failed'):
                print(json.dumps(event, ensure_ascii=False), file=sys.stderr, flush=True)
        if process.wait():
            raise RuntimeError(f'Codex {model} failed with exit code {process.returncode}.')
    except BaseException:
        if process.poll() is None:
            process.terminate()
            process.wait()
        raise


def prompt(task, feedback_path, role):
    context = (f'Task file: {task}\n'
               'Work in the current repository. Read the task and the relevant sections of its referenced documents. '
               'Search or read only the source sections needed; do not print entire large source files or guides. '
               'Consult README.md when you need the CLI arguments. '
               'Preserve unrelated work. Do not commit, stage changes, or edit _completed.md. ')
    if role == 'implement':
        return context + 'Implement the task and run appropriate tests.'
    context += f'Feedback file: {feedback_path}\n'
    if role == 'fix':
        return context + 'Read the existing feedback, fix its findings, and run appropriate tests. Do not write the feedback file.'
    if role == 'review':
        return context + ('Independently inspect the implementation and run appropriate tests. '
            'Write the feedback file in UTF-8. If correct, the first line must be exactly OK and the remaining lines '
            'must contain a nonempty Git commit message. Otherwise the first line must be FEEDBACK (without quotes), followed by '
            'specific actionable findings and validation evidence. Do not modify implementation files.')
    return context + ('Independently review the revised implementation. If anything remains wrong, fix it yourself '
        'and rerun appropriate tests. Write the feedback file in UTF-8: first line exactly OK followed by a nonempty '
        'Git commit message if the task passes, otherwise first line exactly PROBLEM followed by the unresolved problem '
        'and evidence. Never declare success if required work or verification remains incomplete.')


def execute(args):
    folder = Path(args.tasks_dir).expanduser().resolve()
    if not folder.is_dir() or not folder.is_relative_to(ROOT):
        raise ValueError('The task directory must exist inside the repository.')
    if args.max_tasks is not None and args.max_tasks < 1:
        raise ValueError('--max-tasks must be positive.')
    command = executable_command(args.codex)
    gitdir = Path(git('rev-parse', '--absolute-git-dir', capture=True).strip())
    import hashlib
    key = hashlib.sha256(str(folder).encode()).hexdigest()[:16]
    state_file = gitdir / f'codex-task-orchestrator-{key}.json'
    state = json.loads(state_file.read_text(encoding='utf-8')) if state_file.exists() else None
    completed_file = folder / '_completed.md'
    tasks = task_list(folder)
    if not state and git('status', '--porcelain', '--untracked-files=all', capture=True).strip():
        raise RuntimeError('The working tree or index contains existing changes. Start from a clean checkout so task commits cannot include unrelated work.')
    count = 0
    for _, _, _, identifier, task in tasks:
        if task.name in completed_names(completed_file) and not (state and state['task'] == task.name):
            continue
        if args.max_tasks is not None and count >= args.max_tasks:
            break
        report = folder / f'{identifier}-feedback.md'
        if state and state['task'] != task.name:
            raise RuntimeError(f"Pending interrupted task {state['task']} must be resolved before {task.name}.")
        if not state:
            status, _ = feedback(report)
            state = {'task': task.name, 'phase': 'commit' if status == 'OK' else
                     'stop' if status == 'PROBLEM' else 'fix' if status is not None else 'implement'}
            save_state(state_file, state)
        print(f"{task.name}: {state['phase']}", flush=True)
        while True:
            phase = state['phase']
            if phase == 'stop':
                raise RuntimeError(f'PROBLEM reported in {report}; resolve it before continuing.')
            if phase in ('implement', 'fix'):
                invoke(command, args.worker_model, args.worker_effort, prompt(task, report, phase))
                state['phase'] = 'review_final' if phase == 'fix' else 'review'
            elif phase in ('review', 'review_final'):
                # A stale OK must never be accepted after a failed or interrupted review.
                before = report.read_bytes() if report.exists() else None
                invoke(command, args.reviewer_model, args.reviewer_effort, prompt(task, report, phase))
                if not report.exists() or report.read_bytes() == before:
                    raise RuntimeError(f'Reviewer did not write new feedback: {report}')
                status, message = feedback(report)
                if status == 'OK':
                    if not message:
                        raise RuntimeError(f'OK feedback needs a commit message: {report}')
                    state['phase'] = 'commit'
                elif status == 'PROBLEM':
                    state['phase'] = 'stop'
                elif phase == 'review':
                    state['phase'] = 'fix'
                else:
                    raise RuntimeError(f'Final reviewer must write OK or PROBLEM: {report}')
            elif phase == 'commit':
                status, message = feedback(report)
                if status != 'OK' or not message:
                    raise RuntimeError(f'Expected OK and a commit message in {report}')
                # A crash after git commit but before state cleanup must not make a second commit.
                if (task.name in completed_names(completed_file)
                        and not git('status', '--porcelain', '--untracked-files=all', capture=True).strip()):
                    state_file.unlink(missing_ok=True)
                    state = None
                    count += 1
                    break
                existing = completed_names(completed_file)
                if task.name not in existing:
                    with completed_file.open('a', encoding='utf-8', newline='\n') as output:
                        output.write(task.name + '\n')
                git('add', '-A', '--', '.')
                run(['git', 'commit', '-F', '-'], input=message + '\n')
                state_file.unlink(missing_ok=True)
                state = None
                count += 1
                break
            else:
                raise RuntimeError(f'Unknown saved phase: {phase}')
            save_state(state_file, state)
    print(f'Finished {count} task(s).', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tasks-dir', default=str(ROOT / 'web/migration-plan/tasks'))
    parser.add_argument('--codex', default='codex')
    parser.add_argument('--worker-model', default='gpt-6-luna')
    parser.add_argument('--worker-effort', default='medium')
    parser.add_argument('--reviewer-model', default='gpt-6.1-terra')
    parser.add_argument('--reviewer-effort', default='medium')
    parser.add_argument('--max-tasks', type=int, help='Stop after this many completed tasks.')
    args = parser.parse_args()
    try:
        execute(args)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as error:
        print(f'Orchestrator stopped: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
