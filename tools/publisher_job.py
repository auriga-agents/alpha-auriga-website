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
import copy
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
READER = Path(__file__).resolve().with_name('settings.py')
CHECKED = importlib.util.spec_from_file_location('checked_settings', READER)
settings = importlib.util.module_from_spec(CHECKED)
CHECKED.loader.exec_module(settings)
require = settings.require

# What a pass leaves behind. Times are seconds since 1970, 0 is "not".
# passed: end of the last pass; fine, failing: since when all passes are good, or none is; told: what a person knows of the
# trouble that is not over; owed: matter and text of each message that was not sent yet, the next one first; clear: the all-clear
# was not sent yet; tried: the last message of which nobody knows that it was sent. The file also has a check of these fields.
NOTHING = {'passed': 0, 'kind': '', 'reason': '', 'fine': 0, 'failing': 0, 'told': [], 'owed': [], 'clear': False, 'tried': 0}


def load(file):
    c = settings.load(file)
    require(sum('{text}' in part for part in c['alarm']['command']) == 1, 'alarm.command needs {text} in exactly one argument')
    require(c['lateSeconds'] > c['limitSeconds'] + c['alarm']['limitSeconds'] + 2 * c['endSeconds'] + c['agent']['intervalSeconds'],
            'lateSeconds must be longer than one pass, its message, the end of both and the interval')
    codes = [code for group in c['codes'].values() for code in group]
    require(len(codes) == len(set(codes)), 'codes names an exit code twice')
    reviewed, state = c['copy'], c['state']
    # The publisher reads its schemas and styles beside its settings, and this program its reader of settings beside itself.
    for part in (Path(reviewed['program']), Path(reviewed['configuration']).parent, Path(reviewed['job']), Path(reviewed['job']).with_name(READER.name)):
        require(any(part == Path(p) or Path(p) in part.parents for p in reviewed['parts']), f'copy.parts does not cover {part}')
    names = [state[key].casefold() for key in ('status', 'lock', 'log', 'olderLog')]  # for macOS, a and A are one file
    require(len(names) == len(set(names)), 'state gives one name to two files')
    return c


def clean(text, length):
    """The end of a text that fits into a message, an argument and a file: a zero byte, for example, would stop every message."""
    return ''.join(c if c.isprintable() or c in '\n\t' else '\N{REPLACEMENT CHARACTER}' for c in text.strip()[-length:])


def content(file):
    """The bytes of a plain file. Anything else could block the pass, for example a pipe."""
    require(file.is_file(), f'Missing or not a plain file: {file}')
    return file.read_bytes()


def digest(reviewed):
    """One digest over the names and the content of all parts. A link could lead out of the copy, so there is none."""
    root, lines = Path(reviewed['directory']), []
    for part in reviewed['parts']:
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
        widest = len(chr(sys.maxunicode).encode())  # bytes of one character
        out.seek(max(0, out.seek(0, os.SEEK_END) - length * widest))
        return code, clean(out.read().decode(errors='replace'), length)


def present(file):
    """The entry in the directory, or None. Only "not there" is None: every other answer is an error that a person must hear of."""
    try:
        return file.lstat()
    except FileNotFoundError:
        return None


def attempt(c):
    """Start the publisher once. The kind of the result, its reason, and the name of the matter."""
    reviewed, root, length = c['copy'], Path(c['copy']['directory']), c['reasonLength']
    try:
        found = digest(reviewed)
        require(found == reviewed['digest'], f'The copy is not the reviewed one, its digest is {found}')
        # The place of the stop file comes from the files of the publisher: a second setting could name another one.
        host, publisher = (json.loads(content(file)) for file in (Path(c['host']), root / reviewed['configuration']))
        name = publisher['state']['stop']
        require(name and name == Path(name).name, f'The stop file must be a name without a directory: {name}')
        stop = Path(host['state']) / name
        require(stop.parent.is_dir(), f'No state directory: {stop.parent}')
        present(stop)  # an impossible name ends here, before anything starts
        code, text = execute([str(root / reviewed['program']), *c['arguments'], '--config', str(root / reviewed['configuration']), '--host', c['host']],
                             c['environment'], c['limitSeconds'], c['endSeconds'], length)
        if code is None:
            return 'broken', f'No end after {c["limitSeconds"]} seconds. {text}', 'broken'
        info = present(stop)
        if info:
            # Only a person takes it away, so each file is a matter of its own, also with the same text. What the publisher
            # says beside it stays visible: the file can be a pause that somebody else has made.
            said = clean(content(stop).decode(errors='replace'), length)
            return 'stopped', said if code in c['codes']['fine'] else f'{said}\nExit code {code}. {text}'.strip(), f'stopped {info.st_ino} {info.st_mtime_ns}'
        kind = next((kind for kind, codes in c['codes'].items() if code in codes), 'broken')
        return kind, f'Exit code {code}. {text}' if kind == 'broken' else text, kind
    except Exception as error:  # whatever it is: without this, nobody would hear of it
        return 'broken', clean(f'{type(error).__name__}: {error}', length), 'broken'


def seal(state):
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def remembered(file):
    """The state of the last pass. If it is damaged, nothing is known: then a person is told once more, never once less."""
    with contextlib.suppress(Exception):
        data = json.loads(content(file))
        if data.pop('check') == seal(data) and data.keys() == NOTHING.keys():
            return data
    return copy.deepcopy(NOTHING)


def follow(before, kind, reason, now):
    """The state after this pass. A time in the future counts from now on, so it cannot hold a message back for ever."""
    good = kind == 'fine'
    since = min(before['fine' if good else 'failing'], now) or now
    return {'passed': now, 'kind': kind, 'reason': reason, 'fine': since if good else 0, 'failing': 0 if good else since,
            'told': before['told'], 'owed': before['owed'], 'clear': before['clear'], 'tried': min(before['tried'], now)}


def note(c, state, matter):
    """Write down what a person must be told, and return the next text: each matter once until the all-clear, then the all-clear."""
    kind = state['kind']
    long = state['passed'] - (state['fine'] or state['failing']) >= c['patienceSeconds'][kind]
    if long and kind != 'fine' and matter not in state['told'] and matter not in (owed for owed, _ in state['owed']):
        state['owed'].append([matter, c['texts'][kind].replace('{reason}', state['reason'])])
        state['clear'] = False
    if state['owed']:
        return state['owed'][0][1]
    if long and kind == 'fine' and (state['told'] or state['clear']):
        # From here on nothing counts as told: nobody knows whether an all-clear arrives, and the next trouble must be told.
        state |= {'told': [], 'clear': True}
        return c['texts'][kind]
    return None


def send(c, text):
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
            json.dump({**data, 'check': seal(data)}, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, file)
    except BaseException:
        os.unlink(name)
        raise


def log(c, line):
    """It comes last in a pass: a log that cannot be written must not hold a message back."""
    directory = Path(c['state']['directory'])
    file = directory / c['state']['log']
    require(file.is_file() or not present(file), f'Not a plain file: {file}')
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
        kind, reason, matter = attempt(c)
        now = int(clock())
        state = follow(before, kind, reason, now)
        text = note(c, state, matter)
        ready = text and (not state['tried'] or now - state['tried'] >= c['alarm']['retrySeconds'])
        if ready:
            state['tried'] = now
        write(file, state)  # before the message: if this pass ends now, the next one knows what is owed, and waits
        if ready:
            sent, first = send(c, text), state['owed'][:1]
            del state['owed'][:1]
            if sent:
                state |= {'tried': 0, 'told': state['told'] + [matter for matter, _ in first], 'clear': state['clear'] and bool(first)}
            else:
                state['owed'] += first  # now the last one: a text that is never accepted must not hold back the others
            write(file, state)
        if (kind, reason) != (before['kind'], before['reason']):
            log(c, {'end': now, 'seconds': now - begin, 'kind': kind, 'text': reason})
        return 0 if kind == 'fine' else 1


def show(c, now):
    state = remembered(Path(c['state']['directory']) / c['state']['status'])
    late = abs(now - state['passed']) > c['lateSeconds']
    print(json.dumps({'late': late, **state}))
    return 1 if late or state['kind'] != 'fine' or state['told'] or state['owed'] or state['clear'] else 0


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
