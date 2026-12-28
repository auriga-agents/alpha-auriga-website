"""Pack the TypeScript functions of a commit, twice, and write the packages if both runs have the same bytes.

python3 -m tools.pack_functions CONFIGURATION --host HOST --commit COMMIT --output DIRECTORY [--draft]

HOST is the private host file of cmd/sitepub. The packages of functions/package-lock.json must be in its npm cache:
npm and the tool of Netlify run in a sandbox without network. The tool of Netlify chooses the files of a package; this
program changes the ones that the configuration names and writes the zip itself, in one form only (archive). So its bytes
do not depend on Node, a compression or the rights of files. The output is DIGEST.zip for each function and, on the
standard output, a receipt for the review. --draft takes the functions that may never go to the live site.
"""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import signal
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import zipfile
import zlib

from tools import settings

ROOT = Path(__file__).resolve().parents[1]


class Refusal(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Refusal(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


# The zip

def archive(files):
    """The only form of a package: sorted names, no compression, the first time that a zip can have, mode 0644."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_STORED) as bundle:
        for name in sorted(files):
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system, entry.external_attr = 3, 0o100644 << 16
            bundle.writestr(entry, files[name])
    return output.getvalue()


def contents(data, names, stored):
    """The files of a zip, which must have exactly these names. stored: refuse a compressed one before anything is unpacked."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            entries = bundle.infolist()
            require(sorted(e.filename for e in entries) == sorted(names), 'Other files than expected in a package')
            require(not stored or all(e.compress_type == zipfile.ZIP_STORED and e.file_size <= len(data) for e in entries), 'A file in a package is compressed or larger than the package')
            return {e.filename: bundle.read(e) for e in entries}
    # RuntimeError: a file is marked as encrypted, or needs a method that Python does not have.
    except (zipfile.BadZipFile, RuntimeError, EOFError, ValueError, struct.error, zlib.error) as error:
        raise Refusal(f'Unreadable package: {error}') from None


def strict(data, names):
    """The files of a finished package. Written again they must give the same bytes, so there is no second way to read it."""
    files = contents(data, names, True)
    require(archive(files) == data, 'A package has another form than the one of this program')
    return files


# The rules

def changed(files, rules):
    """The files with the changes of the configuration in those of Netlify."""
    files = dict(files)
    for name in rules['empty']:
        require(name in files, f'{name} is missing')
        files[name] = b''
    for rule in rules['changes']:
        name, find = rule['file'], rule['find'].encode()
        require(name in files and digest(files[name]) == rule['sha256'], f'{name} is not the reviewed file; read it before you change the digest')
        require(files[name].count(find) == 1, f'The place to change is not exactly once in {name}')
        files[name] = files[name].replace(find, rule['replace'].encode())
    return files


def check_lock(package, lock, registry):
    require(package.keys() <= {'name', 'private', 'type', 'devDependencies'}, 'The list of packages may have only the packages for building')
    direct = package['devDependencies']
    require(lock['packages']['']['devDependencies'] == direct, 'The lock file does not belong to the list of packages')
    for name, version in direct.items():
        require(lock['packages'][f'node_modules/{name}']['version'] == version, f'{name} has no exact version')
    for name, entry in lock['packages'].items():
        if name:
            require({'resolved', 'integrity'} <= entry.keys() and 'link' not in entry and entry['resolved'].startswith(registry) and
                    entry['integrity'].startswith('sha512-'), f'{name} has another source or no digest')


def check_report(report, names, rules):
    """Settings of a function come from the configuration of the publisher, never from its source.

    Every field must be there, and no unknown one: the tool of Netlify leaves out what is empty, and a new version could
    give a field another name. Then its check would be gone without a word.
    """
    require(isinstance(report, dict) and sorted(report) == sorted(names), 'The tool of Netlify packed other functions')
    fields = {'config': dict, 'runtimeVersion': str, 'invocationMode': str, 'priority': int, 'buildData': dict, 'native': list, 'events': list, 'unknown': list}
    for name, entry in report.items():
        require(isinstance(entry, dict) and entry.keys() == fields.keys() and all(type(entry[field]) is kind for field, kind in fields.items()),
                f'The report about {name} is not complete')
        require(entry['config'] == {'nodeVersion': rules['nodeVersion']}, f'{name} has settings in its source')
        require(entry['runtimeVersion'] == rules['runtime'], f'{name} has another runtime')
        require(entry['invocationMode'] == rules['invocationMode'] and entry['buildData'].get('runtimeAPIVersion') == rules['apiVersion'],
                f'{name} is another kind of function')
        require(not entry['events'], f'{name} takes events of Netlify')
        require(not entry['native'], f'{name} needs a binary package')
        require(not entry['unknown'], f'{name}: the tool of Netlify gives fields that this program does not know: {entry["unknown"]}')


# The sandbox

def within(directory, path):
    return path == directory or directory in path.parents


def read_host(file, configuration):
    """The private host file, checked as cmd/sitepub does it."""
    handle = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(handle, encoding='utf-8') as opened:
        info = os.fstat(handle)
        require(stat.S_ISREG(info.st_mode) and not info.st_mode & 0o077, 'The host file must be a regular file that only its owner can read')
        host = json.load(opened, object_pairs_hook=settings.unique)
    schema = (configuration / host['$schema']).resolve()
    require(schema.parent == configuration.resolve(), 'The schema must be next to the configuration')
    settings.check(host, settings.read(schema), 'host')
    closed = [Path(host[name]).resolve() for name in ('state', 'packages', 'repository')]  # also no directory in them
    private = [*closed, *(Path(p).resolve() for p in (host['secret']['file'], file, Path.home()))]
    for name in [*host['sandbox']['read'], host['npmCache']]:
        directory = Path(name).resolve()
        require(not any(within(directory, p) for p in private) and not any(within(p, directory) for p in closed),
                f'The sandbox may not read {name}: it has private files')
    return host


def profile(own, read, values):
    """The same rules as in cmd/sitepub/render.go, where the reasons stand."""
    def place(directory):
        full = str(Path(directory).resolve())
        require(not re.search(r'["\\\n]', full), 'Unusable path for the sandbox')
        return f'(subpath "{full}")'
    return '\n'.join((
        '(version 1)',
        '(deny default)',
        '(allow process-exec* process-fork file-read-metadata)',
        '(deny process-info*)',
        '(allow process-info* (target same-sandbox))',
        '(allow sysctl-read' + ''.join(f' (sysctl-name "{name}")' for name in values) + ')',
        '(allow signal (target same-sandbox))',
        '(allow file-read* (literal "/") (literal "/dev/null") (literal "/dev/random") (literal "/dev/urandom"))',
        '(allow file-write-data (literal "/dev/null"))',
        '(allow file-read* ' + ' '.join(map(place, read)) + ')',
        '(allow file-read* file-write* ' + place(own) + ')',
    ))


def run(command, directory, own, host, seconds, cache):
    """Run a program that may write only below own. Only the installation reads the cache of npm."""
    box, home = host['sandbox'], own / 'home'
    home.mkdir(exist_ok=True)
    # Node is the one beside npm.
    env = {'PATH': os.pathsep.join((str(Path(host['programs']['npm']).parent), os.environ['PATH'])), 'HOME': str(home), 'TMPDIR': str(home),
           'LANG': 'en_US.UTF-8', 'LC_ALL': 'en_US.UTF-8', 'TZ': 'UTC', 'NO_COLOR': '1'}
    if cache:
        env['npm_config_cache'] = host['npmCache']
    rules = profile(own, box['read'] + ([host['npmCache']] if cache else []), box['sysctl'])
    child = subprocess.Popen([box['program'], '-p', rules, *command], cwd=directory, env=env, start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        output = child.communicate(timeout=seconds)[0].decode(errors='replace')
    except subprocess.TimeoutExpired:
        raise Refusal(f'{command[0]} takes too long') from None
    finally:
        try:
            os.killpg(child.pid, signal.SIGKILL)  # also what the program left behind
        except (ProcessLookupError, PermissionError):
            pass
        child.wait()
        child.stdout.close()
    require(child.returncode == 0, f'{command[0]} failed:\n{output}')
    return output


# One run

def git(*args):
    return subprocess.run(['git', '-C', ROOT, *args], check=True, capture_output=True).stdout


def check_program(commit):
    """The receipt names the commit, so the files that decide about the bytes must be those of the commit."""
    for file in (Path(__file__).resolve(), Path(settings.__file__).resolve()):
        name = file.relative_to(ROOT)
        require(git('show', f'{commit}:{name}') == file.read_bytes(), f'{name} is not the one of the commit')


def build(configuration, commit, host, kind):
    """Install and pack in a new directory with the files of the commit."""
    place = configuration.resolve().relative_to(ROOT)
    committed = json.loads(git('show', f'{commit}:{place}'))
    with tempfile.TemporaryDirectory() as tmp:
        own = Path(tmp).resolve()
        source, schema = committed['packer']['source'], place.parent / committed['$schema']
        with tarfile.open(fileobj=io.BytesIO(git('archive', '--format=tar', commit, '--', source, place, schema))) as bundle:
            bundle.extractall(own, filter='data')
        rules = settings.load(own / place)['packer']
        names = rules[kind]
        functions, output, report = own / source, own / 'output', own / 'report'
        check_lock(settings.read(functions / rules['package']), settings.read(functions / rules['lock']), rules['registry'])

        def command(line, cache):
            return run(line, functions, own, host, rules['seconds'], cache)

        command([host['programs']['npm'], *rules['install']], True)
        command(rules['check'], False)
        order = {'sources': {name: rules['entry'].replace('{name}', name) for name in names}, 'nodeVersion': rules['nodeVersion'], 'output': str(output), 'report': str(report),
                 'result': rules['result']}
        command([*rules['pack'], json.dumps(order)], False)
        found = json.loads(report.read_text(encoding='utf-8'))
        check_report(found, names, rules)
        packages, receipt = {}, {}
        for name in names:
            expected = [file.replace('{name}', name) for file in rules['files']]
            files = changed(contents((output / rules['raw'].replace('{name}', name)).read_bytes(), expected, False), rules)
            packages[name] = archive(files)
            require(strict(packages[name], expected) == files, 'The package cannot be read back')
            entry = found[name]
            receipt[name] = {'package': digest(packages[name]), 'runtime': entry['runtimeVersion'], 'invocationMode': entry['invocationMode'],
                             'priority': entry['priority'], 'buildData': entry['buildData'], 'files': {file: digest(data) for file, data in sorted(files.items())}}
        return packages, {'functions': receipt, 'node': command(['node', '--version'], False).strip(), 'system': platform.system(), 'architecture': platform.machine()}


def pack(configuration, commit, host, kind):
    """The packages of the functions for the live site ('live') or only for a draft ('draft'), and their receipt."""
    commit = git('rev-parse', '--verify', f'{commit}^{{commit}}').decode().strip()
    check_program(commit)
    packages, receipt = build(configuration, commit, host, kind)
    require(len(set(packages.values())) == len(packages), 'Two functions have the same package')
    require(build(configuration, commit, host, kind)[0] == packages, 'The second run gave other bytes')
    return packages, {'commit': commit, 'for': kind, **receipt}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('configuration', type=Path)
    parser.add_argument('--host', type=Path, required=True)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--draft', action='store_true')
    args = parser.parse_args()
    host = read_host(args.host, args.configuration.parent)
    packages, receipt = pack(args.configuration, args.commit, host, 'draft' if args.draft else 'live')
    args.output.mkdir(parents=True, exist_ok=True)
    for data in packages.values():
        (args.output / f'{digest(data)}.zip').write_bytes(data)
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (Refusal, subprocess.CalledProcessError, OSError, ValueError) as error:
        sys.exit(f'Refused: {error}')
