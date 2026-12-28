"""Compute the reviewed values of a complete website build: shells, scripts, styles and search indexes.

python3 -I tools/pins.py BUILD COMMIT LIVE PUBLISHER SHELLS SITE_FILES

BUILD is the clean output of build-all.sh in a fresh clone of COMMIT. LIVE is the file list of the live deploy
(releases/live-files.json), and PUBLISHER names the address of the market reports (configuration/publisher.json). SHELLS
and SITE_FILES are the two files with the values (configuration/page-shells.json and configuration/site-files.json);
they also say for which pages and search indexes there are values, and the program writes the new values into them. It
uses nothing of tools/deploy.py, which compares a release with these values. A second person computes them again before
a release.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re

SCRIPT = re.compile(r'<script\b[^>]*\bsrc="([^"]+)"')
IMPORT = re.compile(r'(?:\bfrom|\bimport)\s*\(?\s*["\'](\.{1,2}/[^"\']+)["\']')
KINDS = {'.js', '.mjs', '.css'}
PAGES = {'.html', '.md'}


def sha1(data):
    return hashlib.sha1(data, usedforsecurity=False).hexdigest()


def cut(text, mark):
    """The parts of a text before and after a mark that is there exactly once."""
    parts = text.split(mark)
    if len(parts) != 2:
        raise ValueError(f'Expected one {mark}')
    return parts


def shell(text):
    """SHA-256 of the canonical JSON array of the three parts of a page around its structured data and its article."""
    start, rest = cut(text, '<script type="application/ld+json">')
    rest = rest[rest.index('</script>') + len('</script>'):]
    middle, rest = cut(rest, '<main ')
    end = cut(rest, '</main>')[1]
    return hashlib.sha256(json.dumps([start, middle, end], separators=(',', ':')).encode()).hexdigest()


def scripts(build, page):
    """Every script that a page loads, by its address in the page. Imports count from the script that has them."""
    folder, found = (build / page[1:]).parent, {}
    todo = SCRIPT.findall((build / page[1:]).read_text(encoding='utf-8'))
    while todo:
        address = todo.pop()
        if address in found:
            continue
        file = build / address[1:] if address.startswith('/') else folder / address
        data = file.read_bytes()
        found[address] = sha1(data)
        for name in IMPORT.findall(data.decode()):
            target = (file.parent / name).resolve()
            todo.append('/' + target.relative_to(build).as_posix() if address.startswith('/') else target.relative_to(folder).as_posix())
    return found


def compute(build, commit, live, publisher, shells, site):
    build = build.resolve()
    reading = {page: shell((build / page[1:]).read_text(encoding='utf-8')) for page in shells['reading']}
    collection = {page: shell((build / page[1:]).read_text(encoding='utf-8')) for page in shells['collection']}
    # The history page and the introductions load the same scripts, except those of the collection itself.
    own, common = {}, {}
    for page in reading:
        for address, digest in scripts(build, page).items():
            target = own if page in collection and address not in shells['scripts'] and address.startswith('/') else common
            if address in target and target[address] != digest:
                raise ValueError(f'Different bytes in the languages: {address}')
            target[address] = digest
    for page in collection.keys() - reading.keys():
        for address, digest in scripts(build, page).items():
            if common.get(address) != digest:
                own[address] = digest
    prefixes = {page[:page.rindex('/') + 1] for page in reading}
    covered = {address if address.startswith('/') else prefix + address for address in common for prefix in prefixes} | own.keys()
    files = {'/' + file.relative_to(build).as_posix(): file for file in build.rglob('*') if file.is_file()}
    # The styles of the collection have their values in the planner, like its scripts.
    covered |= {path for path in files if path.rsplit('.', 1)[0] in {address.rsplit('.', 1)[0] for address in own}}
    names = {path for path in site['files'] if Path(path).suffix not in KINDS}
    built = {path: sha1(file.read_bytes()) for path, file in files.items() if (file.suffix in KINDS or path in names) and path not in covered}
    # Live, and no build writes them. The market reports have releases of their own.
    reports = tuple(scope['prefix'] for scope in publisher['scopes'].values())
    kept = {path: digest for path, digest in live['files'].items() if path not in files and not path.startswith(reports)}
    pages = [path for path in kept if Path(path).suffix in PAGES]
    if pages:
        raise ValueError('Live pages that the build does not have: ' + ', '.join(sorted(pages)))
    return (shells | dict(commit=commit, reading=reading, collection=collection, scripts=dict(sorted(common.items()))),
            site | dict(files=dict(sorted(built.items())), kept=dict(sorted(kept.items()))))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('build', type=Path)
    parser.add_argument('commit')
    parser.add_argument('live', type=Path)
    parser.add_argument('publisher', type=Path)
    parser.add_argument('shells', type=Path)
    parser.add_argument('site', type=Path)
    args = parser.parse_args()
    values = compute(args.build, args.commit, *(json.loads(path.read_bytes()) for path in (args.live, args.publisher, args.shells, args.site)))
    for path, value in zip((args.shells, args.site), values):
        path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
