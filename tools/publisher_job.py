"""One pass of the page publisher for a schedule, and a message if a person has to look.

python3 -I tools/publisher_job.py pass   --config FILE   # what the LaunchAgent starts
python3 -I tools/publisher_job.py state  --config FILE   # for the daily report; exit code 1 if somebody has to look
python3 -I tools/publisher_job.py digest --config FILE   # the digest of the copy, for the configuration
python3 -I tools/publisher_job.py agent  --config FILE   # the LaunchAgent as a property list

cmd/sitepub raises an alarm once, with an exit code of its own. After that its stop file makes every pass end like a good
one. So this program looks for the stop file itself. See docs/PUBLISHER-JOB.md.
"""

import argparse
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import stat
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True  # the copy stays as it was reviewed
# This program runs with -I, so Python does not find the package of the tools.
CHECKED = importlib.util.spec_from_file_location('checked_settings', Path(__file__).resolve().with_name('settings.py'))
settings = importlib.util.module_from_spec(CHECKED)
CHECKED.loader.exec_module(settings)
require = settings.require

# What a pass leaves behind. Times are seconds since 1970, 0 is "not".
# passed: end of the last pass; fine, failing: since when all passes are good, or none is; told: what a person knows of the
# trouble that is not over; tried: the last message that could not be sent.
NOTHING = {'passed': 0, 'kind': '', 'reason': '', 'fine': 0, 'failing': 0, 'told': [], 'tried': 0}


def load(file):
    c = settings.load(file)
    require(sum('{text}' in part for part in c['alarm']['command']) == 1, 'alarm.command needs {text} in exactly one argument')
    require(c['lateSeconds'] > c['limitSeconds'] + c['endSeconds'] + c['alarm']['limitSeconds'] + c['agent']['intervalSeconds'],
            'lateSeconds must be longer than one pass with its end, its message and the interval')
    codes = [code for group in c['codes'].values() for code in group]
    require(len(codes) == len(set(codes)), 'codes names an exit code twice')
    for part in (c['copy']['program'], c['copy']['configuration'], c['copy']['job']):
        require(any(Path(part) == Path(p) or Path(p) in Path(part).parents for p in c['copy']['parts']), f'copy.parts does not cover {part}')
    return c


def digest(copy):
    """One digest over the names and the content of all parts. A link could lead out of the copy, so there is none."""
    root, lines = Path(copy['directory']), []
    for part in copy['parts']:
        start = root / part
        files = sorted(p for p in start.rglob('*') if p.is_symlink() or not p.is_dir()) if start.is_dir() else [start]
        require(files and not start.is_symlink(), f'Empty or a link: {start}')
        for file in files:
            require(file.is_file() and not file.is_symlink(), f'Missing or not a plain file: {file}')
            lines.append(f'{hashlib.sha256(file.read_bytes()).hexdigest()} {file.relative_to(root).as_posix()}\n')
    return hashlib.sha256(''.join(lines).encode()).hexdigest()


def execute(command, environment, limit, end, length):
    """The exit code, or None after the limit, and the end of the output. A file instead of a pipe: a process that is left over cannot hold it open."""
    with tempfile.TemporaryFile() as out:
        child = subprocess.Popen(command, env=environment, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        try:
            code = child.wait(limit)
        except subprocess.TimeoutExpired:
            code = None
            child.terminate()
            try:
                child.wait(end)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        out.seek(0)
        return code, out.read().decode(errors='replace').strip()[-length:]


def attempt(c):
    """Start the publisher once. The kind of the result, and its reason."""
    copy, root = c['copy'], Path(c['copy']['directory'])
    try:
        found = digest(copy)
        require(found == copy['digest'], f'The copy is not the reviewed one, its digest is {found}')
        # The place of the stop file comes from the files of the publisher: a second setting could name another one.
        stop = Path(settings.read(Path(c['host']))['state']) / settings.read(root / copy['configuration'])['state']['stop']
        require(stop.parent.is_dir(), f'No state directory: {stop.parent}')
        code, text = execute([str(root / copy['program']), *c['arguments'], '--config', str(root / copy['configuration']), '--host', c['host']],
                             c['environment'], c['limitSeconds'], c['endSeconds'], c['reasonLength'])
        if code is None:
            return 'broken', f'No end after {c["limitSeconds"]} seconds. {text}'
        if os.path.lexists(stop):
            return 'stopped', stop.read_bytes().decode(errors='replace').strip()[:c['reasonLength']]
    except (OSError, ValueError, KeyError, TypeError) as error:
        return 'broken', f'{type(error).__name__}: {error}'[:c['reasonLength']]
    for kind, codes in c['codes'].items():
        if code in codes:
            return kind, text
    return 'broken', f'Exit code {code}. {text}'


def remembered(file):
    """The state of the last pass. If it is damaged, nothing is known: then a person is told once more, never once less."""
    with contextlib.suppress(OSError, ValueError):
        data = settings.read(file)
        if isinstance(data, dict) and data.keys() == NOTHING.keys() and all(type(data[key]) is type(NOTHING[key]) for key in NOTHING):
            return data
    return dict(NOTHING)


def follow(before, kind, reason, now):
    """The state after this pass. A time in the future counts from now on, so it cannot hold a message back for ever."""
    good = kind == 'fine'
    since = min(before['fine' if good else 'failing'], now) or now
    return {'passed': now, 'kind': kind, 'reason': reason, 'fine': since if good else 0, 'failing': 0 if good else since,
            'told': before['told'], 'tried': min(before['tried'], now)}


def due(c, state):
    """What a person must be told now: the name of the matter, or nothing."""
    now, kind = state['passed'], state['kind']
    if state['tried'] and now - state['tried'] < c['alarm']['retrySeconds']:
        return None
    if now - (state['fine'] or state['failing']) < c['patienceSeconds'][kind]:
        return None
    if kind == 'fine':
        return kind if state['told'] else None
    # Each kind once until the all-clear. A stop file is a matter of its own each time: only a person takes it away.
    matter = f'{kind}: {state["reason"]}' if kind == 'stopped' else kind
    return None if matter in state['told'] else matter


def tell(c, state):
    text = c['texts'][state['kind']].replace('{reason}', state['reason'])
    alarm = c['alarm']
    try:
        code, answer = execute([part.replace('{text}', text) for part in alarm['command']], alarm['environment'], alarm['limitSeconds'], c['endSeconds'], c['reasonLength'])
    except (OSError, ValueError) as error:
        code, answer = None, str(error)
    if code != 0:
        print(f'The message was not sent ({code}): {answer}', file=sys.stderr)
    return code == 0


def write(file, data):
    descriptor, name = tempfile.mkstemp(dir=file.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as out:
            json.dump(data, out, ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, file)
    except BaseException:
        os.unlink(name)
        raise


def log(c, line):
    directory = Path(c['state']['directory'])
    file = directory / c['state']['log']
    if file.exists() and file.stat().st_size >= c['state']['logBytes']:
        os.replace(file, directory / c['state']['olderLog'])
    with file.open('a', encoding='utf-8') as out:
        out.write(json.dumps(line, ensure_ascii=False) + '\n')


def one_pass(c, clock):
    directory = Path(c['state']['directory'])
    directory.mkdir(mode=stat.S_IRWXU, parents=True, exist_ok=True)
    with (directory / c['state']['lock']).open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('Another pass is running', file=sys.stderr)
            return 1
        file = directory / c['state']['status']
        before, begin = remembered(file), int(clock())
        kind, reason = attempt(c)
        now = int(clock())
        state = follow(before, kind, reason, now)
        write(file, state)  # before the message: the time since when it fails must outlive an end in between
        if (kind, reason) != (before['kind'], before['reason']):
            log(c, {'end': now, 'seconds': now - begin, 'kind': kind, 'text': reason})
        matter = due(c, state)
        if matter:
            if not tell(c, state):
                state['tried'] = now
            else:
                state['tried'] = 0
                state['told'] = [] if kind == 'fine' else [*state['told'], matter]
            write(file, state)
        return 0 if kind == 'fine' else 1


def show(c, now):
    state = remembered(Path(c['state']['directory']) / c['state']['status'])
    late = abs(now - state['passed']) > c['lateSeconds']
    print(json.dumps({'late': late, **state}, ensure_ascii=False))
    return 1 if late or state['kind'] != 'fine' or state['told'] else 0


def agent(c, file):
    a = c['agent']
    return plistlib.dumps({
        'Label': a['label'], 'StartInterval': a['intervalSeconds'], 'RunAtLoad': True, 'ProcessType': a['processType'],
        'ProgramArguments': [*a['interpreter'], str(Path(c['copy']['directory']) / c['copy']['job']), 'pass', '--config', str(file)],
        'StandardOutPath': a['output'], 'StandardErrorPath': a['output']})


def main(arguments):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('pass', 'state', 'digest', 'agent'))
    parser.add_argument('--config', type=Path, required=True)
    options = parser.parse_args(arguments)
    os.umask(stat.S_IRWXG | stat.S_IRWXO)
    c = load(options.config)
    if options.command == 'pass':
        return one_pass(c, time.time)
    if options.command == 'state':
        return show(c, int(time.time()))
    if options.command == 'digest':
        print(digest(c['copy']))
    else:
        sys.stdout.buffer.write(agent(c, options.config.resolve()))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
