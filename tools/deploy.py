"""One site, one complete Netlify digest manifest: plan, draft, publish, roll back."""

import argparse
from contextlib import contextmanager, suppress
import datetime
from email.utils import parsedate_to_datetime
import fcntl
import hashlib
from html import unescape
from html.parser import HTMLParser
import http.client
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import time
import types
import unicodedata
from urllib.parse import quote, unquote, urlencode, urlsplit

ROOT = Path(__file__).resolve().parents[1]
if 'tools' not in sys.modules:  # this program runs with -I, so Python does not find the package of the tools
    sys.modules['tools'] = types.ModuleType('tools')
    sys.modules['tools'].__path__ = [str(ROOT / 'tools')]
from tools import kept, settings  # noqa: E402

# The settings of cmd/sitepub. Its scopes, for example the market reports, stay here as they are live.
SETTINGS = settings.load(ROOT / 'configuration/publisher.json')
kept.check_configuration(SETTINGS)
SCHEMA = settings.read(ROOT / 'configuration' / SETTINGS['$schema'])
HOST_SCHEMA = settings.read(ROOT / 'configuration' / SETTINGS['hostSchema'])
PREFIXES = tuple(scope['prefix'] for scope in SETTINGS['scopes'].values())
# "files": the reviewed styles, search indexes and scripts of the build, except those in READING_SCRIPTS and COLLECTION_FILES.
# "kept": what only stays because an old address must live on. No build writes it.
SITE_FILES = settings.load(ROOT / 'configuration/site-files.json')
CODE = ('.js', '.mjs', '.css')
INDEX = '/search.json'  # in every directory
SITE = SETTINGS['site']['id']
CORE = set(SETTINGS['site']['requiredFiles'])
PAGE_SIZE = SETTINGS['limits']['listPage']
OVERLAY_METADATA = '.overlay.json'
# No new scripts, configuration, interactive HTML, or paths in other projects.
READING_PATH = re.compile(r'/(?:llms\.txt|(?:de/)?(?:events|development|meet)\.(?:html|md)|'
                          r'(?:de/)?(?:index|about|bibliography|discussion|results|survey|timeline)\.md|'
                          r'(?:404|survey-concept|survey-presentation)\.md)')
READING_TAGS = set('html head meta title link script body div main header section h1 h2 p strong em a span br'.split())
READING_RELS = {'stylesheet', 'canonical', 'alternate'}
READING_DATA = {'@context', '@type', 'url', 'name', 'inLanguage', 'genre', 'citation', 'temporalCoverage'}
READING_ATTRIBUTES = set('lang data-bs-theme charset name content rel href hreflang type class id tabindex data-anchor-id'.split())
# Function addresses, and the names and the form (UUID) of the visitor ID in ts/meta.ts.
READING_PRIVATE = re.compile(r'\.netlify/|client_id|browser_id|client\.fid|aaFid|visitor-id|(?<![a-z0-9])fid(?![a-z0-9])|'
                             r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', re.I)
Refusal, require, sha256 = kept.Refusal, kept.require, kept.sha256


def encoded(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':')).encode()


def file_digest(data):
    # Netlify specifies SHA-1 for static files and SHA-256 for function zips.
    return hashlib.sha1(data, usedforsecurity=False).hexdigest()


class NoAnswer(Refusal):
    """Netlify did not answer as it should. This says nothing about a deploy."""


class NotAsKept(Refusal):
    """A deploy is live again and not as it was kept, so its rollback is in doubt."""


class Netlify:
    def __init__(self, mode, secret):
        self.mode = mode
        self.draft = None  # the only deploy that may receive uploads
        self.ahead = None  # so many seconds this computer is ahead of the clock of Netlify, by the last answer
        self.back = None  # the only deploy that may come back: the rules have checked it, see take_back
        # The private file of the host names the address that may receive the token. A change of the public configuration
        # alone cannot send it anywhere else.
        require(secret['address'] == SETTINGS['service']['api'], 'the host file does not allow the token for this service address')
        try:
            self.token = json.loads(private_file(secret['file']))
            for name in secret['field']:
                self.token = self.token[name]
            require(isinstance(self.token, str) and re.fullmatch('[!-~]+', self.token), 'Cannot read the token')  # what a header can have
        except (OSError, ValueError, TypeError, KeyError):
            raise Refusal('Cannot read the token') from None

    def request(self, path, method='GET', body=None):
        require(method == 'GET' or self.mode in ('draft', 'publish', 'rollback'), 'Read-only mode')
        if method == 'POST' and self.mode == 'rollback':
            require(body is None and self.back and path == f'/sites/{SITE}/deploys/{self.back}/restore', 'Restore of the checked deploy only')
        elif method == 'POST':
            require(path == f'/sites/{SITE}/deploys' and body.get('draft') is (self.mode == 'draft'),
                    'Request does not match the mode')
        elif method == 'PUT':
            require(self.mode != 'rollback' and self.draft and re.fullmatch(rf'/deploys/{self.draft}/(files|functions)/.+', path),
                    'Invalid upload')
        else:
            require(method == 'GET', 'Unsupported operation')
        headers = {'Authorization': 'Bearer ' + self.token, 'User-Agent': SETTINGS['service']['agent']}
        if isinstance(body, dict):
            headers['Content-Type'] = 'application/json'
            body = encoded(body)
        elif body is not None:
            headers['Content-Type'] = 'application/octet-stream'
        # Fixed origin, no redirects, no server bodies or exception details in logs.
        service = urlsplit(SETTINGS['service']['api'])
        conn = http.client.HTTPSConnection(service.netloc, timeout=wait('request'))
        try:
            conn.request(method, service.path + path, body=body, headers=headers)
            response = conn.getresponse()
            try:
                self.ahead = time.time() - parsedate_to_datetime(response.getheader('Date')).timestamp()
            except (TypeError, ValueError):
                self.ahead = None
            if not 200 <= response.status < 300:
                raise NoAnswer(f'Netlify {method} HTTP {response.status}')
            data = response.read()
            return json.loads(data) if method != 'PUT' else None
        finally:
            conn.close()


def published(api):
    site, want = api.request(f'/sites/{SITE}'), SETTINGS['site']
    require(site['id'] == SITE and site['name'] == want['name'] and
            site['custom_domain'] == want['domain'], 'Unexpected site')
    require(site['functions_region'] == want['region'] and site['use_functions'] and
            site['processing_settings']['html']['pretty_urls'] is False,
            'Site settings changed; review required')
    deploy = site['published_deploy']['id']
    require(re.fullmatch('[a-f0-9]{24}', deploy), 'Invalid deploy ID')
    return deploy


def inventory(api, deploy):
    files = {}
    page = 1
    while True:
        batch = api.request(f'/deploys/{deploy}/files?page={page}&per_page={PAGE_SIZE}')
        require(isinstance(batch, list), 'Missing file inventory')
        for item in batch:
            path = item['id']
            require(item['deploy_id'] == deploy and item['site_id'] == SITE and
                    path == item['path'] and path.startswith('/') and path not in files and
                    re.fullmatch('[a-f0-9]{40}', item['sha']), 'Invalid or duplicate live file')
            files[path] = item['sha']
        if not batch:  # a short page is not proof of the end
            break
        page += 1
    require(CORE <= files.keys(), 'Incomplete live inventory')
    return files


def served(api, deploy, known):
    """All files and functions of a finished deploy. A deploy with a kept state must be what the state says."""
    functions = known.listed(api.request('/deploys/' + deploy), deploy)
    files = inventory(api, deploy)
    known.check_files(files, deploy)
    return files, functions


def ask(base, probe):
    """Send one probe, without the token, and compare the answer."""
    address = urlsplit(base)
    conn = http.client.HTTPSConnection(address.netloc, timeout=wait('request'))
    try:
        conn.request('GET', address.path.rstrip('/') + probe['address'])
        response = conn.getresponse()
        body = response.read(SETTINGS['limits']['file'])
    except (OSError, http.client.HTTPException):
        raise Refusal('no answer') from None
    finally:
        conn.close()
    require(response.status == probe['status'], f'HTTP {response.status}')
    for name, value in probe['headers'].items():
        require(response.headers.get(name) == value, f'header {name} is {response.headers.get(name)!r}')
    require(body in [one.encode() for one in probe['bodies']], 'another body')


def verify(base, functions):
    """Ask the functions of a deploy what the configuration says about their answers. One can need a moment."""
    end = time.monotonic() + wait('readBackWait')
    for name in sorted(functions):
        for probe in functions[name]['probe']:
            while True:
                try:
                    ask(base, probe)
                    break
                except Refusal as error:
                    require(time.monotonic() < end, f'function {name}: {probe["address"]}: {error}')
                    time.sleep(wait('readBackPause'))


def check_path(path):
    require(re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9._-]*(/[A-Za-z0-9_-][A-Za-z0-9._-]*)*', path)
            and not re.search(SETTINGS['site']['forbiddenPaths'], path)
            and not path.endswith('.qmd'), f'Unexpected public file: {path!r}')


def private_file(path):
    """The bytes of a regular file that only its owner can read. No link is followed."""
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)  # a pipe must not block
    except OSError:
        raise Refusal(f'Cannot open the private file {Path(path).name}') from None
    with os.fdopen(handle, 'rb') as file:
        info = os.fstat(handle)
        require(stat.S_ISREG(info.st_mode) and not info.st_mode & 0o077,
                f'{Path(path).name} must be a regular file that only its owner can read')
        return file.read()


def host_file(path):
    """The private file of this computer, the same as for cmd/sitepub: state directory, approved packages, and the token."""
    require(not Path(path).resolve().is_relative_to(ROOT.resolve()), 'The host file must be outside the repository')
    try:
        host = json.loads(private_file(path), object_pairs_hook=settings.unique)
        settings.check(host, HOST_SCHEMA, 'host')
    except ValueError as error:
        raise Refusal(f'The host file: {error}') from None
    state, approved = Path(host['state']), Path(host['packages']).resolve()
    for place in (state, approved, Path(host['secret']['file'])):
        require(not place.resolve().is_relative_to(ROOT.resolve()), 'The state, the packages and the token must be outside the repository')
    own = (state / SETTINGS['state']['packages']).resolve()  # tidying up takes files away there
    require(not own.is_relative_to(approved) and not approved.is_relative_to(own),
            'the approved packages need a directory of their own, not the one of the program in the state directory')
    return host


def knowledge(host, despite=(), entries=None):
    """What this computer knows now: the kept states and the journal. entries is the journal while a person mends it."""
    entries = journal(Path(host['state'])) if entries is None else entries
    return kept.Known(SETTINGS, SCHEMA, host, entries, operations(entries), baseline(entries), despite)


def tidy(host, current):
    """Take away what nobody needs any more. The result is good without it, so a failure is only a line."""
    try:
        knowledge(host).tidy(current)
    except (Refusal, OSError) as error:
        print(f'Cannot tidy up the kept states: {error}', file=sys.stderr)


@contextmanager
def site_lock(state):
    """Only one program may change the site at a time. The system releases the lock when the process ends."""
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = open_state(state, SETTINGS['state']['lock'], os.O_CREAT | os.O_RDWR)
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refusal('Another release holds the site lock') from None
        try:
            yield
        finally:
            # Closing alone frees the lock only when nobody has a copy of the file, for example a process that starts now.
            fcntl.flock(handle, fcntl.LOCK_UN)
    finally:
        os.close(handle)


def open_state(state, name, flags):
    """Open a file directly in the state directory, which cmd/sitepub shares."""
    place = kept.state_directory(state)
    try:
        return kept.open_own(place, name, flags)
    finally:
        os.close(place)


def new_line(action, result, **fields):
    return {'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'tool': SETTINGS['state']['overlayTool'],
            'action': action, 'state': result, **fields}


def sum_of(data):
    """The end of a line: its last field is the SHA-256 of all bytes before it."""
    return f',"sum":"{sha256(data)}"}}'.encode()


def sealed(line):
    """The bytes of a new line. A name of the system with wrong bytes can bring half of a surrogate pair into a text."""
    data = encoded({field: HALF.sub('\N{REPLACEMENT CHARACTER}', value) if isinstance(value, str) else value for field, value in line.items()})[:-1]
    return data + sum_of(data)


def tell(text):
    """Words for a person, if anybody can hear them. Only for places where a stream that is closed must not change what the program does."""
    with suppress(OSError, ValueError):
        print(text, file=sys.stderr, flush=True)


def note(state, action, result, **fields):
    """Add one line to the journal of the site. The caller holds the site lock."""
    append(state, new_line(action, result, **fields))


def append(state, line):
    kept.step('write ' + SETTINGS['state']['journal'])
    handle = open_state(state, SETTINGS['state']['journal'], os.O_CREAT | os.O_APPEND | os.O_RDWR)
    try:
        with os.fdopen(handle, 'rb', closefd=False) as file:
            data = file.read()
        whole, end = data.rfind(b'\n') + 1, b''
        if WHOLE.match(data, whole):  # since this run has read it. Nothing takes it away, and the run can still write how it ends
            tell('The last line of the journal had lost its end, and gets it back')
            whole, end = len(data), b'\n'
        elif whole < len(data):  # it was never written: every step comes only after its line is on the disk
            os.ftruncate(handle, whole)
            tell(f'The journal ended in the middle of a line; these {len(data) - whole} bytes were never valid and are gone now')
        try:
            kept.fill(handle, end + sealed(line) + b'\n')
        except OSError:  # for example a full disk: the line is there as a whole or not at all
            os.ftruncate(handle, whole)
            kept.sync(handle)
            raise
    finally:
        os.close(handle)


def replace_file(state, name, data):
    """Put a file of the state directory into its place as a whole, so that a full disk never takes anything from an older one."""
    place = kept.state_directory(state)
    try:
        kept.put(place, name, SETTINGS['state']['temporary'].replace('{name}', name), data)
    finally:
        os.close(place)


def stop(state, reason):
    """Halt sitepub and this tool until a person has removed the file."""
    try:
        replace_file(state, SETTINGS['state']['stop'], (time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()) + f' {reason}\n').encode())
    except (OSError, Refusal):
        print('Cannot write the stop file', file=sys.stderr)


class Entry:
    """The journal lines of one change. Without a state directory it writes nothing."""

    def __init__(self, state=None, action='', **fields):
        self.state, self.action, self.fields, self.sent = state, action, fields, False

    def note(self, result):
        if self.state is not None:
            note(self.state, self.action, result, **self.fields)

    def sending(self):
        """Call this before the first request that writes. From then on only a clear result closes the entry."""
        self.sent = True

    def created(self, deploy):
        self.fields['deploy'] = deploy
        self.note('created')


@contextmanager
def recorded(state, action, **fields):
    """Write the start and the result of a change into the journal, by the table in DEPLOYER-DESIGN.md."""
    entry = Entry(state, action, **fields)
    entry.note('started')
    try:
        yield entry
    except NotAsKept as error:
        doubt_back(state, entry.fields, error)
        raise
    except BaseException as error:
        if action == 'draft' or not entry.sent:  # the live site is as it was
            back = action == 'rollback'
            try:  # the result comes first, and then the words
                entry.note('failed')
            except Exception as unwritten:
                if back:
                    tell('This rollback sent no restore request, but its result could not be recorded: the journal may still show an open rollback. '
                         f'The first error was: {error if isinstance(error, Refusal) else type(error).__name__}')
                raise unwritten from error
            if back:
                tell('This rollback sent no restore request. The attempt is recorded and counts as a decision.')
                tell(FROM_NOW_ON)
        else:
            stop(state, f'{SETTINGS["state"]["overlayTool"]}: {action} without a clear result')
        raise
    entry.note({'publish': 'live', 'rollback': 'rolled-back', 'draft': 'done'}[action])


def measure(state, anew, goes_on):
    """Look at the size of the journal, once at the start: a run that has begun may always write how it ends.

    Returns whether a new journal makes sense, if a person wants one. goes_on is for rollback: a release can itself take the
    journal over the limit, and the way back from a bad one may not depend on a person calling it good first.
    """
    size, limits = 0, SETTINGS['limits']
    try:
        handle = open_state(state, SETTINGS['state']['journal'], os.O_RDONLY)
    except FileNotFoundError:
        pass
    else:
        size = os.fstat(handle).st_size
        os.close(handle)
    limit = limits['journal']
    early = size * kept.PERCENT < limit * limits['journalShare']
    if early and anew:
        print('--new-journal was not needed', file=sys.stderr)
    elif not early and not anew:
        require(size <= limit or goes_on, f'the journal has {size} bytes, and {limit} are possible; look at the site, then use resolve --live DEPLOY --new-journal')
        print(f'The journal has {size} of {limit} bytes; look at the site, then use resolve --live DEPLOY --new-journal', file=sys.stderr)
    return anew and not early


def what_counts(entries, lines):
    """The lines of a new journal: without drafts, and without a step whose next line says what became of it.

    It takes nothing else away, and says the same as the old one.
    """
    steps = [(entry, line) for entry, line in zip(entries, lines, strict=True) if entry['action'] != 'draft']
    left = [step for i, step in enumerate(steps) if i + 1 == len(steps) or not overtaken(step[0], steps[i + 1][0])]
    if operations([entry for entry, _line in left]) != operations([entry for entry, _line in steps]):
        left = steps
    return [line for _entry, line in left]


def overtaken(entry, after):
    return (entry['state'] in IN_DOUBT and all(after.get(name) == entry.get(name) for name in ('tool', 'action', 'previous')) and
            after['state'] != 'started' and entry.get('deploy') in (None, '', after.get('deploy')))


def journal_bytes(state):
    """The bytes of the journal, and when it was written last."""
    try:
        handle = open_state(state, SETTINGS['state']['journal'], os.O_RDONLY)
    except FileNotFoundError:
        return b'', kept.now()
    with os.fdopen(handle, 'rb') as file:
        written = datetime.datetime.fromtimestamp(os.fstat(handle).st_mtime, datetime.timezone.utc)
        return file.read(), written


def read_journal(data):
    """The entries, their lines, and the numbers of the damaged lines.

    Lines without a check of their bytes are from the time before the kept states: one behind a line that has a check, or had one
    before its damage, is damaged.
    The beginning of a last line was never written, but a whole one that only lacks its end is damaged: its request can be on its way.
    """
    entries, lines, lost, checked = [], [], [], False
    *whole, rest = data.split(b'\n')
    for number, line in enumerate(whole, 1):
        if line.strip():
            try:
                entry, with_sum = read_line(line)
                require(with_sum or not checked, 'no check of its bytes')
                entries.append(entry)
                lines.append(line)
                checked = with_sum
            except (ValueError, Refusal):
                lost.append(number)
                checked = checked or bool(HAD_SUM.search(line))
    if WHOLE.match(rest):
        lost.append(len(whole) + 1)
    return entries, lines, lost


def read_line(line):
    """One entry, without its empty fields, and whether it has the right check of its bytes. Both programs refuse the same lines, see TestSameLines: one that only one of them can read would stop the other one."""
    def wrong(_text):
        raise ValueError('no number of JSON')

    if not PAIRS.fullmatch(line):
        raise ValueError('half of a surrogate pair')
    entry, texts = json.loads(line.decode(), object_pairs_hook=settings.unique, parse_constant=wrong), {**TEXTS, 'time': TIME}
    if not isinstance(entry, dict):
        raise ValueError('no object')
    checked = 'sum' in entry
    at = max(len(line) - len(sum_of(b'')), 0)
    if checked and line[at:] != sum_of(line[:at]):
        raise ValueError('other bytes than written')
    entry.pop('sum', None)
    for field, value in entry.items():
        good = (field in texts or field in MAPS or field == 'clockIsRight') if value is None else (isinstance(value, str) and texts[field].fullmatch(value) if field in texts else
                                 isinstance(value, dict) and all(isinstance(one, str) for one in value.values()) if field in MAPS else
                                 field == 'clockIsRight' and isinstance(value, bool))
        if not good:
            raise ValueError(f'unexpected {field}')
    kept.moment(entry.get('time'))
    entry = {field: value for field, value in entry.items() if value not in (None, '')}
    if not entry.keys() >= {'tool', 'action', 'state'} or entry['action'] != 'draft' and entry['state'] not in STATES.get(entry['action'], ()):
        raise ValueError('no known entry')
    if entry['tool'] not in (SETTINGS['state']['pageTool'], SETTINGS['state']['overlayTool']) or 'time' not in entry or 'good' in entry and not checked:
        raise ValueError('not a line of the two programs')
    if not usable(entry):
        raise ValueError('a field is missing')
    return entry, checked


def usable(entry):
    """Whether an entry has the fields without which no later step can use it. One from before the kept states has no digest of one."""
    def has(form, *fields):
        return all(form.fullmatch(entry.get(field, '')) for field in fields)

    action, state = entry['action'], entry['state']
    if not has(kept.DEPLOY, *(field for field in ('deploy', 'previous') if field in entry)):
        return False
    if action == 'draft':
        return True
    if (action == 'rollback' and not has(kept.DEPLOY, 'deploy', 'previous') or action == 'publish' and state in OPEN and not has(kept.DEPLOY, 'previous') or
            state in ('created', 'live', 'accepted') and not has(kept.DEPLOY, 'deploy')):
        return False
    return 'good' not in entry or has(kept.FINGERPRINT, 'good', 'manifest', 'settings') and (state not in IN_DOUBT or has(kept.FINGERPRINT, 'fingerprint'))


def damaged_lines(lost):
    return f'line {lost[0]} of the journal is damaged' if len(lost) == 1 else f'lines {", ".join(map(str, lost))} of the journal are damaged'


# What every decision of a person and every rollback says, see waits in cmd/sitepub, which has the same text.
FROM_NOW_ON = 'From now on watch publishes nothing new of a scope by itself, until a person has used publish --scope for it'


def behind_damage(data, lost):
    """The number of the first line without a check behind a damaged one of which nobody can say that it had one, or 0.

    If that was the first new line, this one may not count: only a person can see that. Otherwise one damaged old line would
    take all old lines behind it along.
    """
    seen = False
    for number, line in enumerate(data.split(b'\n')[:-1], 1):
        if number in lost:
            seen = True
            if HAD_SUM.search(line):
                return 0
        elif line.strip():
            if read_line(line)[1]:
                return 0
            if seen:
                return number
    return 0


def damage_in(data, lost):
    """Which lines cannot be read, and which one a person has to look at because of that."""
    behind = behind_damage(data, lost)
    return damaged_lines(lost) + (f'; line {behind} behind it has no check of its bytes, so it counts as one of the older programs: look at whether it may stand there' if behind else '')


def journal(state):
    """All entries of both programs, oldest first."""
    data = journal_bytes(state)[0]
    entries, _lines, lost = read_journal(data)
    require(not lost, lost and f'{damage_in(data, lost)}; look at the site, then use resolve --live DEPLOY --mend-journal')
    return entries


TEXTS = dict.fromkeys(('tool', 'action', 'state', 'deploy', 'previous', 'commit', 'fingerprint', 'manifest', 'settings', 'good', 'scope', 'tree', 'despite', 'also', 'note'),
                      re.compile('.*', re.S))  # the fields of an entry
MAPS = ('sources', 'files')
# A whole line in what stands behind the last end of a line: an object that is closed, or the check at its end. A program that
# ended while it wrote leaves less, because the last bracket and the end of the line come last. The same rule as in cmd/sitepub.
WHOLE = re.compile(rb'[ \t\r]*\{(?:[^"{}]|"(?:[^"\\]|\\.)*"|\{(?:[^"{}]|"(?:[^"\\]|\\.)*")*\})*\}|.*,"sum":"[0-9a-f]{64}"\}', re.S)
HAD_SUM = re.compile(rb'"sum"|:"[0-9a-f]{64}"\}[ \t\r]*$')  # a damaged line that had a check: its name is there, or the line still ends like one
# A line without half of a surrogate pair (\ud800 to \udfff), on its bytes and so before every question about names: the two languages would read such a half as different letters.
PAIRS = re.compile(rb'[^\\]*(?:\\(?:[^u]|u(?:[^dD]...|[dD][0-7]..|[dD][89abAB]..\\u[dD][c-fC-F]..))[^\\]*)*', re.S)
HALF = re.compile('[\ud800-\udfff]')
TIME = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T(?!24)[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z')  # the one form in which both programs write a time
OPEN = {'started', 'created'}  # an entry without a result
IN_DOUBT = OPEN | {'unclear'}
STATES = {'publish': OPEN | {'live', 'abandoned', 'failed', 'unclear'},
          'rollback': {'started', 'rolled-back', 'abandoned', 'failed', 'unclear'}, 'resolve': {'accepted'}}


def operations(entries):
    """One entry for each release and rollback of both programs, in the state that counts now. The same as in cmd/sitepub.

    planned has the files of its first line. Nothing replaces them: they say which scopes of cmd/sitepub it was about.
    """
    return fold(entries)[0]


def baseline(entries):
    """The deploy that was live at the last decision, or None. The same rule as in cmd/sitepub.

    Its kept state says what must be live from then on. Only the lines say which one it is, so tidying up can keep its state.
    Behind a missing result it is the first release that is live.
    """
    deploy, wanted = None, False
    for entry, decided in zip(entries, fold(entries)[1], strict=True):
        if decided:  # a rollback without an effect leaves its deploy live
            wanted = entry['action'] == 'publish'
            deploy = None if wanted else entry.get('previous' if entry['state'] == 'rolled-back' else 'deploy')
        if wanted and entry['action'] == 'publish' and entry['state'] == 'live':
            deploy, wanted = entry.get('deploy'), False
    return deploy or None


def fold(entries):
    """The operations, and for each line whether it is a decision about what is live.

    Such a line is every word of a person and every rollback. The result of a release can be missing, and a later one is built on it.
    The missing line can have been the word of a person, so the first line of the later release counts as one.
    """
    result, decided = [], [entry['state'] == 'accepted' or entry['action'] == 'rollback' for entry in entries]

    def take_back(back):
        for entry in result:
            if entry.get('deploy') == back.get('deploy') and (entry['action'] == 'publish' or entry['state'] == 'unclear'):
                entry['state'] = 'rolled-back'  # also a rollback of it that was in doubt
            elif entry['action'] == 'publish' and entry.get('deploy') == back.get('previous') and entry['state'] == 'rolled-back':
                entry['state'] = 'live'  # it is back

    for line, entry in enumerate(entries):
        entry = {field: value for field, value in entry.items() if value not in (None, '')}  # an empty field is none, as in Go
        deploy = entry.get('deploy')
        if entry['action'] == 'draft':
            continue
        # Nobody releases on top of a deploy in doubt. So if one stands here, the line with its good result is lost. That is
        # all that is known: a person may have accepted other files than the planned ones. So the content counts as unknown,
        # and the files of this release have no digests.
        for old in result:
            if entry['action'] == old['action'] == 'publish' and old['state'] in IN_DOUBT and old.get('deploy') and old['deploy'] == entry.get('previous'):
                old |= {'state': 'live', 'inferred': True, 'good': None, 'manifest': None, 'settings': None, 'files': dict.fromkeys(old.get('files') or (), '')}
                decided[line] = True
        doubt = [old for old in result if old['tool'] == entry['tool'] and old['state'] in IN_DOUBT]
        if entry['state'] == 'accepted':
            doubt = [old for old in result if old['tool'] in (entry['tool'], entry.get('also')) and old['state'] in IN_DOUBT]
            for old in doubt:
                if old['state'] not in IN_DOUBT:
                    continue
                if old['action'] == 'publish' and old.get('deploy') == deploy:
                    old['state'] = 'live'
                elif old['action'] == 'rollback' and old.get('previous') == deploy:
                    old['state'] = 'rolled-back'
                    take_back(old)
                else:
                    old['state'] = 'abandoned'
            if entry.get('good'):  # not from before the kept states
                own = [old for old in result if old.get('deploy') == deploy and old['action'] != 'rollback' and old['state'] not in ('abandoned', 'failed')]
                if not own:  # live, but no release: a rollback never takes it back
                    own = [{'time': entry.get('time'), 'tool': entry['tool'], 'action': 'resolve', 'state': 'live', 'deploy': deploy, 'planned': {}}]
                    result.extend(own)
                if own[-1]['state'] not in IN_DOUBT:  # otherwise it names the pending state, until its own program closes it
                    # other: accepted with other files than the planned ones; watch of cmd/sitepub reads it
                    other = own[-1].get('other') or (own[-1].get('inferred') or 'files' in entry) and (entry.get('files') or {}) != own[-1]['planned']
                    own[-1].update({field: entry.get(field) for field in ('good', 'manifest', 'settings')} | {'inferred': False, 'other': bool(other)})
                    if 'files' in entry:  # accepted as it is served; an empty list says that there are none
                        own[-1]['files'] = entry['files']
                    if own[-1]['state'] == 'rolled-back':
                        own[-1]['state'] = 'live'
                    at = next(i for i, old in enumerate(result) if old is own[-1])
                    for old in result[at + 1:]:  # a person went back behind these releases
                        if old['action'] == 'publish' and old['state'] == 'live':
                            old['state'] = 'rolled-back'
            continue
        same = [old for old in doubt if old['action'] == entry['action'] and old.get('deploy') in (None, '', deploy)]
        if entry['state'] != 'started' and same:
            planned = same[-1]['planned']
            same[-1].clear()
            same[-1].update({**entry, 'planned': planned})
        else:
            result.append({**entry, 'planned': entry.get('files') or {}})
        if entry['state'] == 'rolled-back':
            take_back(entry)
    return [entry for entry in result if entry['state'] not in ('abandoned', 'failed')], decided


def again(entry):
    """The fields of an operation for its next line: without those that every line gets anew, and without what only the fold knows."""
    return {field: value for field, value in entry.items() if (field in TEXTS or field in MAPS) and field not in ('tool', 'action', 'state')}


def name_unknown(changes, live):
    """Name each release whose content nobody knows, see operations."""
    for entry in changes:
        if entry.get('inferred'):
            print(f'The content of release {entry["deploy"]} is not known, because the line with its result is lost; what is live comes from the kept state of {live}', file=sys.stderr)


def open_entry(entries, tool):
    """The last release or rollback of a program that has no result yet."""
    return next((entry for entry in reversed(operations(entries)) if entry['tool'] == tool and entry['state'] in OPEN), None)


def doubtful(entries, tool=None):
    """The last release or rollback that a person still has to look at, of one program or of both. What is live does not matter."""
    return next((entry for entry in reversed(operations(entries))
                 if entry['state'] == 'unclear' and tool in (None, entry['tool'])), None)


def maker(entries, deploy):
    """The program that made a deploy, or None."""
    return next((entry['tool'] for action in ('publish', 'resolve') for entry in entries
                 if entry['action'] == action and entry.get('deploy') == deploy), None)


def claimed(api, host, entries, live):
    """The line that gives an open release without an ID the live deploy.

    Only if that is not the one from before, has no other maker, and has exactly the files and functions of this release.
    Otherwise somebody else could have made it.
    """
    entry = open_entry(entries, SETTINGS['state']['overlayTool'])
    if entry and entry['action'] == 'publish' and not entry.get('deploy') and live != entry['previous'] and not maker(entries, live):
        try:
            files, functions = served(api, live, knowledge(host, (), entries))
        except kept.OtherFunction:
            return None
        if (kept.manifest({'files': files, 'functions': functions}), kept.settings_digest(functions)) != (entry.get('manifest'), entry.get('settings')):
            return None
        own = again(entry)
        return new_line('publish', 'created', **{**own, 'deploy': live, 'note': 'found live; the answer with the ID was lost'})
    return None


def way_out(entry, commands, resolve):
    """The hint for an open entry. A rollback is not taken back, and nobody should accept a wrong site because of it."""
    if entry['action'] == 'rollback':
        return f'look at the site; start the same rollback again, or {resolve} only if the site is good'
    return f'look at the site, then {commands}'


def check_state(host, despite_stop, live, mode):
    """No release while another one has no result or is in doubt, or while watch is stopped and nobody has looked."""
    state, names = Path(host['state']), SETTINGS['state']
    entries = journal(state)
    other = open_entry(entries, names['pageTool'])
    require(not other, other and f'The last {other["action"]} of {names["pageTool"]} has no result yet; let a run of it that may publish '
            'read the result, or ' + way_out(other, 'use its rollback or resolve', 'use its resolve'))
    own, doubt = open_entry(entries, names['overlayTool']), doubtful(entries)
    theirs = doubtful(entries, names['pageTool'])
    if mode == 'rollback' and theirs:
        reason = f'The site is in doubt since a {theirs["action"]} of {theirs["tool"]}'
        try:  # only for the words, so an error here must not hide the reason
            way = knowledge(host, (), entries).command('resolve', live)
        except (Refusal, OSError) as error:
            raise Refusal(f'{reason}. The kept states on this computer cannot be read ({error}), so nobody can say here which program settles it: look into this first') from None
        raise Refusal(f'{reason}; look at the site, put a good deploy live if this one is wrong, then use {way}')
    # The way back from an own release stays open. A request is never sent before the result of the last one is clear.
    back = mode == 'rollback' and own and own['action'] == 'publish' and own.get('deploy') == live
    require(not own or back, own and f'The last {own["action"]} of this tool has no result yet; ' +
            way_out(own, 'run resolve, or rollback if it is live', 'run resolve'))
    require(not doubt or mode == 'rollback', doubt and
            f'The site is in doubt since a {doubt["action"]} of {doubt["tool"]}; {f"{live} is live; " if live else ""}look at the site, then use '
            f'{"rollback or resolve" if doubt.get("deploy") == live else "resolve"} of {doubt["tool"]}')
    require(despite_stop or not os.path.lexists(state / names['stop']),
            f'{names["stop"]} is set; look into the cause first, then remove it or add --despite-stop')


def wait(name):
    """A time of the shared configuration in seconds, for example 30m."""
    number, unit = re.fullmatch(r'(\d+)(ms|s|m|h)', SETTINGS['times'][name]).groups()
    return int(number) * {'ms': 0.001, 's': 1, 'm': 60, 'h': 3600}[unit]


def wait_for_effect(entry):
    """Refuse while a request without an effect can still have one."""
    at = kept.moment(entry.get('time'))
    # The clock was compared before: an entry with a time in the future is from another clock, and nobody waits for it.
    require(not at or at.replace(microsecond=0) > kept.now() or (kept.now() - at).total_seconds() >= wait('unclearWait'), 'The last request can still have an effect; try again later')


def running(api, known, deploy):
    """What a deploy has: as the service shows it, or else as it was planned. None: nobody knows."""
    try:
        files, functions = served(api, deploy, known)
        return {'files': files, 'functions': functions}
    except (Refusal, OSError, http.client.HTTPException, LookupError, ValueError, TypeError):
        return known.kept.get(deploy) or known.pending.get(known.last_operation(deploy).get('fingerprint'))


def look_back(api, known, deploy):
    """Compare a deploy that a rollback has put live with its kept state, and ask its functions.

    Nobody knows whether Netlify brings everything back. Another error than NotAsKept says nothing about the deploy.
    """
    try:
        functions = served(api, deploy, known)[1]
        verify(SETTINGS['service']['publicAddress'], functions)
    except NoAnswer:
        raise
    except Refusal as error:
        raise NotAsKept(f'{deploy} is live again, but it is not as it was kept: {error}') from None
    require(published(api) == deploy, 'Production moved after the rollback')


def doubt_back(state, back, reason):
    """Close a rollback whose deploy is live and not as it was kept: a person has to look.

    The release that it took away was live, so nothing of it is still to come.
    """
    own = SETTINGS['state']['overlayTool']
    stop(state, f'{own}: {reason}')
    for entry in operations(journal(state)):
        if entry['tool'] == own and entry['action'] == 'publish' and entry.get('deploy') == back['deploy'] and entry['state'] in OPEN:
            note(state, 'publish', 'unclear', **{**again(entry), 'note': 'it was live, and a rollback took it away'})
    note(state, 'rollback', 'unclear', **{**back, 'note': f'not as it was kept: {reason}'})


def settle_rollback(api, host, live):
    """Close an own open rollback by the table. True says that it worked, so there is nothing left to do."""
    state = Path(host['state'])
    entry = open_entry(journal(state), SETTINGS['state']['overlayTool'])
    if not entry or entry['action'] != 'rollback':
        return False
    knowledge(host).check_clock()
    if live == entry['deploy']:
        wait_for_effect(entry)
    result = {entry['deploy']: 'abandoned', entry['previous']: 'rolled-back'}.get(live, 'unclear')
    if result == 'unclear':
        stop(state, f'{entry["tool"]}: {live} is live after a rollback without a clear result')
    despite = {'despite': entry['despite']} if entry.get('despite') else {}
    if result == 'rolled-back':
        try:  # the person of that run allowed the function
            look_back(api, knowledge(host, entry.get('despite', '').split(',') if despite else ()), live)
        except NotAsKept as error:
            doubt_back(state, {'deploy': entry['deploy'], 'previous': entry['previous'], **despite}, error)
            raise
    note(state, 'rollback', result, deploy=entry['deploy'], previous=entry['previous'], **despite, note=f'found {live} live')
    if result == 'abandoned':  # it counts as a decision, too
        print(FROM_NOW_ON, file=sys.stderr)
    require(result != 'unclear', f'The last rollback has no good result: {live} is live; look at the site, then run resolve')
    return result == 'rolled-back'


def compare_clock(api):
    """A person says that the clock is right. The hosting service has to say the same."""
    require(api.ahead is not None, 'Netlify does not say what time it is, so nobody can compare the clock of this computer')
    require(abs(api.ahead) <= wait('clockDifference'), f'the clock of this computer differs by {round(abs(api.ahead or 0))}s from the one of Netlify; correct the clock')


def new_journal(entries, lines, anew):
    return b''.join(line + b'\n' for line in (what_counts(entries, lines) if anew else lines))


def too_early_to_mend(written):
    """A damaged line can be the one of a request that can still have an effect, and with it its time is lost.

    The journal was written last after it. A time in the future is from another clock, which was compared before.
    """
    rest = wait('unclearWait') - (kept.now() - written).total_seconds()
    require(written.replace(microsecond=0) > kept.now() or rest <= 0, 'a damaged line can be from a request that can still have an effect; the journal was written last at '
            f'{written:%Y-%m-%dT%H:%M:%SZ}, so try again in {math.ceil(rest)}s')


def read_again(host, data, live, closes):
    """Read a new journal as the next run would, with the states that it names."""
    entries, _lines, lost = read_journal(data)
    require(not lost, damaged_lines(lost or [0]))
    known = knowledge(host, (), entries)
    known.sound(live)
    require(live in known.kept, f'no kept state of deploy {live}')
    known.check_clock()
    for tool in (SETTINGS['state']['pageTool'], SETTINGS['state']['overlayTool']) if closes else ():  # otherwise the other one still has to
        require(not open_entry(entries, tool) and not doubtful(entries, tool), f'an entry of {tool} is open or in doubt')


def resolve(api, host, live, named, as_served, despite, mends, clock, full, anew):
    """Close what is open or in doubt with the word of a person, who names the live deploy after looking at the site.

    It is the way out that always works, so it refuses only what is wrong with the live deploy itself. The live deploy has a
    kept state afterwards, the journal names it, and files that cannot be trusted are moved away. Nothing is sent to the
    hosting service.
    """
    require(live == named, f'{live} is live, not {named}')
    state, names = Path(host['state']), SETTINGS['state']
    own, other, (old, written) = names['overlayTool'], names['pageTool'], journal_bytes(state)
    entries, lines, lost = read_journal(old)
    require(mends or not lost, lost and f'{damage_in(old, lost)}; look at the site, then use resolve --live DEPLOY --mend-journal')
    if mends and not lost:
        print('--mend-journal was not needed', file=sys.stderr)
    known, confirmed = knowledge(host, despite, entries), False
    known.written = written if lost else None
    if clock:
        compare_clock(api)
        confirmed = known.latest() > kept.now()
        if not confirmed:
            print('--clock-is-right was not needed', file=sys.stderr)
    known.clock_is_right = confirmed
    known.check_clock()
    if lost:
        too_early_to_mend(written)
    mine, theirs = (open_entry(entries, tool) or doubtful(entries, tool) for tool in (own, other))
    # Without a kept state only the program that made the release knows what the live deploy should be. But a damaged line could
    # have been the result of a release of either program, so mending closes everything.
    closes = bool(theirs and live in known.kept or lost)
    if not mine and not closes:
        require(not theirs, f'The site is in doubt since a {theirs and theirs["action"]} of {theirs and theirs["tool"]}; resolve it there')
        require(as_served or despite or mends or clock or full, 'Nothing is open or in doubt')
    for entry in (mine, theirs if closes else None):
        if entry and entry['state'] in OPEN and live == entry.get('deploy' if entry['action'] == 'rollback' else 'previous'):
            wait_for_effect(entry)
    line = claimed(api, host, entries, live)
    if line:  # it goes to the disk at the end
        entries, lines = [*entries, line], [*lines, sealed(line)]
    known = knowledge(host, despite, entries)
    known.clock_is_right, known.written = confirmed, written if lost else None
    last = known.kept.get(live)
    if as_served:
        known.unplanned = live  # otherwise reading it would refuse the difference
    given = ''.join([*(' ' + option for option, used in (('--mend-journal', lost), ('--new-journal', anew), ('--clock-is-right', confirmed)) if used), *(f' --back-despite {name}' for name in despite)])
    try:
        files, functions = served(api, live, known)
    except kept.TooOld:  # no option helps
        raise
    except Refusal as error:
        name = getattr(error, 'name', None)
        if name not in despite and any(name in one['functions'] and not known.allows(name, one['functions'][name]) for one in known.states()):
            raise Refusal(f'{error}; if function {name} may stay although it is not approved any more: resolve --live {live} --back-despite {name}') from None
        raise Refusal(f'{error}; use resolve --live {live}{given} --as-served if the site is good as it is' if last and not as_served else str(error)) from None
    accepted, difference = known.accept(own, live, files, functions, last, as_served, given)
    text, fields = 'a person looked at the site and accepted this deploy', {}
    needed = known.breaks(accepted['functions'])
    for name in despite:
        if name not in needed:
            print(f'--back-despite {name} was not needed', file=sys.stderr)
    if needed:
        text, fields['despite'] = f'{text} despite the rules for {", ".join(needed)}', ','.join(needed)
    if closes:
        fields['also'] = other
    if closes and theirs:
        text = f'{text}; it also closes the {theirs["action"]} of {other}'
    if confirmed:
        text, fields['clockIsRight'] = f'{text}; the clock is right, and the times before this line do not count', True
    if difference:
        text = f'{text} as it is served: {difference}'
    made = known.last_operation(live)
    if made.get('action') == 'publish' and (difference or made.get('inferred')):  # from now on the files of the release are the served ones
        fields['files'] = {file: files[file] for file in made.get('files') or {} if file in files}
    copy, place, former, archived = known.plan_aside(old, bool(lost)) if lost or anew else (None, None, [], [])
    words = '; '.join([*([damage_in(old, lost)] if lost else []), *(['the journal begins anew with the lines that still count'] if anew else []),
                       *([f'the whole old journal is {place}'] if place else [])])
    text = f'{text}; {words}' if words else text
    wrong = [(file, reason, *known.look_at(names['good'], file)) for tool, file, reason in known.wrong if tool != other or closes]
    for name, times in [(name, times) for name, times, _unread in (*former, *archived)] + [(file, times) for file, _reason, times, _unread in wrong]:
        text = ''.join([text, *(f'; in {name}, {words}' for words in times)])
    keeps = not last or bool(difference)
    fields = {'deploy': live, 'good': known.good_digest(accepted) if keeps else known.lines[live]['good'], 'manifest': kept.manifest(accepted),
              'settings': kept.settings_digest(accepted['functions']), **fields, 'note': text}
    word = new_line('resolve', 'accepted', **fields)
    entries, lines, added = [*entries, word], [*lines, sealed(word)], [*([line] if line else []), word]
    new, limit = new_journal(entries, lines, anew), SETTINGS['limits']['journal']
    require(not anew or len(new) <= limit, f'the lines that still count have {len(new)} bytes, and {limit} are possible, so the old journal stays; raise limits.journal in the configuration')
    # Until here nothing on the disk has changed. Somebody could have put another deploy live in the meantime.
    now = published(api)
    require(now == live, f'{live} was live, and now {now} is; look at the site again')
    known.save_live_packages(accepted['functions'])
    if copy:
        known.write(names['wrongStates'], copy, old)
    if words:
        print(words, file=sys.stderr, flush=True)
    for name, times, unread in archived:
        print(f'{name} was put there earlier', file=sys.stderr)
        kept.say(times, unread)
    for one in former:
        known.move_former(*one)
    for tool, _file, reason in known.wrong:
        if tool == other and not closes:
            print(f'Not touched, because {tool} still has to close its release: {reason}', file=sys.stderr)
    for file, reason, times, unread in wrong:
        # First the words, and then the change: after it, the times in this state protect nothing.
        print(f'Not used any more: {reason}', file=sys.stderr)
        kept.say(times, unread)
        moved = known.set_aside(file)
        if moved:
            print(f'The file is now {state / moved}', file=sys.stderr)
    if keeps:
        known.save_good(accepted)
    if lost or anew:  # the new journal takes the place of the old one, as a whole
        try:
            read_again(host, new, live, closes)
        except (Refusal, LookupError, ValueError, TypeError) as error:
            raise Refusal(f'the next run could not use the new journal ({error}), so the old one stays') from None
        replace_file(state, names['journal'], new)
    else:
        for one in added:
            append(state, one)
    tidy(host, live)
    print(FROM_NOW_ON, file=sys.stderr)
    name_unknown(operations(journal(state)), live)
    if theirs and not closes:
        print(f'The last {theirs["action"]} of {other} is still open or in doubt; use resolve once more', file=sys.stderr)
    return {'live': live, 'status': 'accepted', **({'asServed': difference} if difference else {})}


def check_journal(state):
    """Without the shared journal nobody knows whose releases a rollback would remove. This creates nothing."""
    require(journal(state), 'The journal is missing or empty, so no rollback; does the host file name the state directory of the site?')


def check_owner(state, expected, target):
    """Each tool takes back only its own releases, and not across a release of the other one.

    The journal must name the maker of the live release and what it replaced. The deploy that comes back can be one of
    the other tool, if it is the one that the own release replaced.
    """
    names, entries = SETTINGS['state'], journal(state)
    changes = operations(entries)
    before = {entry['previous'] for entry in entries if entry['tool'] == names['overlayTool'] and entry['action'] == 'publish' and
              entry.get('deploy') == expected and entry.get('previous')}
    for deploy in (expected, *({target} - before)):
        tool = maker(entries, deploy)
        require(tool, f'The journal does not name the program that made {deploy}, so no rollback')
        require(tool == names['overlayTool'], f'Deploy {deploy} belongs to {tool}; use the rollback of {tool}')
        require(before, f'The journal does not say what {expected} replaced, so no rollback')
    after = max((i for i, entry in enumerate(changes) if entry['action'] != 'rollback' and entry.get('deploy') == target), default=-1)
    lost = sorted({entry['deploy'] for entry in changes[after + 1:] if entry['tool'] == names['pageTool'] and
                   entry['action'] == 'publish' and entry.get('deploy') and entry['state'] != 'rolled-back'})
    require(not lost, f'This rollback would remove releases of {names["pageTool"]}: {", ".join(lost)}')


def rendered():
    site = ROOT / '_site'
    require(site.is_dir() and not site.is_symlink(), 'Build _site first')
    result = {}
    for file in site.rglob('*'):
        require(not file.is_symlink(), 'Symlink in _site')
        if file.is_dir():
            continue
        path = file.relative_to(site).as_posix()
        check_path(path)
        require(path == path.lower(), f'Netlify keeps names in lower case only: {path}')
        require(file.is_file() and not ('/' + path).startswith(PREFIXES), 'Invalid file or MIP collision')
        result['/' + path] = file.read_bytes()
        # The source of the bibliography has only this form; the events also have the older, plain one.
        if '/' + path in COLLECTION_ROOTS and (b'/assets/' in result['/' + path] or not READING_PATH.fullmatch('/' + path)):
            check_collection('/' + path, result['/' + path])
        elif '/' + path in PORTRAIT_TEXTS:
            check_introduction('/' + path, result['/' + path], True)
        elif READING_PATH.fullmatch('/' + path):
            check_reading('/' + path, result['/' + path])
        if '/' + path in CURRENT_PORTRAITS:
            check_portrait('/' + path, result['/' + path])
    return result


def preserve(live, files, deletions):
    missing = live.keys() - files.keys()
    require(missing == deletions.keys(), 'Missing live paths or unused deletions: ' +
            ', '.join(sorted(missing ^ deletions.keys())))
    for path, digest in deletions.items():
        require(path not in CORE and not path.startswith(PREFIXES) and live[path] == digest,
                f'Protected path or incorrect deletion digest: {path}')


def unique_fields(pairs):
    require(len(dict(pairs)) == len(pairs), 'Duplicate overlay metadata key')
    return dict(pairs)


# The two home pages supply the shared shell. Pin the complete markup (including
# inline scripts, attributes, order, paths and search options) per page, not
# just a set of allowed tags. Only the JSON-LD and article can change weekly.
# The scripts have their published inventory SHA-1, also the module imports. Relative resources have identical bytes
# under / and /de/. tools/pins.py computes all values from a clean build, without this program.
SHELLS = settings.load(ROOT / 'configuration/page-shells.json')
READING_SHELL, COLLECTION_SHELL, READING_SCRIPTS = SHELLS['reading'], SHELLS['collection'], SHELLS['scripts']


def shell_and_article(path, text, shells):
    """Split a page at the structured data and <main>. Everything around them must be the reviewed shell."""
    try:
        start, rest = text.split('<script type="application/ld+json">')
        info, rest = rest.split('</script>', 1)
        middle, rest = rest.split('<main ')
        body, end = rest.split('</main>', 1)
    except ValueError:
        raise Refusal('Unexpected shell in a reading page') from None
    require(sha256(encoded([start, middle, end])) == shells.get(path),
            f'Unreviewed shell in a reading page: {path}')
    require('<' not in info, 'Markup in reading page structured data')
    check_data(info)
    return '<main ' + body + '</main>'


def reading_article(path, text, shells=None):
    article = shell_and_article(path, text, READING_SHELL if shells is None else shells)
    require(not re.search(r'<(?!/?(?:main|header|div|section|h[12]|p|strong|em|a|span|br)\b)', article),
            'Unexpected markup in a reading page article')
    return article


def reading_scripts(pages):
    """The scripts of these reading pages. A name without a slash at the start counts in the directory of each language."""
    prefixes = {path.rsplit('/', 1)[0] + '/' for path in pages}
    return {name if name.startswith('/') else prefix + name: digest for prefix in sorted(prefixes) for name, digest in READING_SCRIPTS.items()}


def check_reading_scripts(files):
    for path, digest in reading_scripts(READING_SHELL.keys() & files.keys()).items():
        require(files.get(path) == digest, f'Missing or unreviewed reading script: {path}')


def check_site_files(files, written):
    """Every plan has the reviewed styles, scripts and search indexes, and writes no other ones. No page and no deploy is an exception."""
    for path, digest in (SITE_FILES['files'] | SITE_FILES['kept']).items():
        require(path in files, f'Missing site file: {path}')
        require(files[path] == digest, f'Changed site file without a review in configuration/site-files.json: {path}')
    reviewed = SITE_FILES['files'].keys() | COLLECTION_FILES.keys() | reading_scripts(READING_SHELL).keys()
    for path in sorted(written):
        require(path not in SITE_FILES['kept'], f'Old address that is written again: {path}')
        require(path in reviewed or not path.endswith((*CODE, INDEX)), f'Style, script or search index without a review: {path}')


def check_build(built, live):
    """What the website uses comes from the build. A live file must not stand in for a missing one, unless "kept" names it."""
    for path in SITE_FILES['files']:
        require(path in built, f'Missing site file in the build: {path}')
    for path in sorted(READING_SHELL.keys() | COLLECTION_ROOTS.keys()):
        require(path in built, f'Missing reading page, history page or bibliography in the build: {path}')
    check_reading_scripts(built)
    for path, digest in COLLECTION_FILES.items():
        require(built.get(path) == digest, f'Missing or unreviewed file of the history page or bibliography in the build: {path}')
    # The market reports and their shared files are not part of the build and stay as they are.
    others = {path for path in live.keys() - built.keys() - SITE_FILES['kept'].keys() if not path.startswith((*PREFIXES, SETTINGS['shared']['prefix']))}
    require(not others, 'Missing live paths in the build: ' + ', '.join(sorted(others)))


class StrictPage(HTMLParser):
    """A browser can read a page differently from this parser: it ignores the slash in <title />, for example.

    So every "<" must start a tag that this parser reports. Then no difference can turn an attribute or a text
    into markup.
    """

    empty = set()  # elements that may end with />
    brackets = 0

    def handle_starttag(self, tag, attrs):
        self.brackets += 1

    def handle_endtag(self, tag):
        self.brackets += 1

    def handle_decl(self, decl):
        self.brackets += 1

    def handle_startendtag(self, tag, attrs):
        require(tag in self.empty, f'Only an empty element may end with a slash: <{tag}/>')
        self.handle_starttag(tag, attrs)

    def read(self, text):
        self.feed(text)
        self.close()
        require(text.count('<') == self.brackets, 'Bracket inside a tag or a text')


class ReadingPage(StrictPage):
    """Accept only text, links, structured data and the styles of this site."""

    empty = {'meta', 'link', 'br'}
    script = None  # text of the open structured data block

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        names = [name for name, _ in attrs]
        attrs = dict(attrs)
        require(tag in READING_TAGS and set(names) <= READING_ATTRIBUTES and len(names) == len(attrs),
                f'Unexpected markup in a reading page: <{tag}>')
        if tag == 'script':
            require(attrs == {'type': 'application/ld+json'}, 'Script in a reading page')
            self.script = ''
        if tag == 'link':
            require(attrs.get('rel') in READING_RELS and 'href' in attrs, 'Unexpected link element in a reading page')
        if 'href' in attrs:
            require(tag in ('a', 'link'), 'Unexpected address in a reading page')
            check_link(attrs['href'] or '', load=attrs.get('rel') == 'stylesheet')

    def handle_data(self, data):
        if self.script is not None:
            self.script += data

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        if tag == 'script' and self.script is not None:
            check_data(self.script)
            self.script = None

    def close(self):
        super().close()
        require(self.script is None, 'Script in a reading page')

    def refuse(self, data):
        raise Refusal('Comment or instruction in a reading page')

    handle_comment = handle_pi = unknown_decl = refuse


def decoded(text):
    # Entities and percent codes hide a character from a pattern, not from a browser.
    return unquote(unescape(text))


def private(text):
    # Decoding can also eat the first letters of a name after a percent sign, so read every form.
    return any(READING_PRIVATE.search(form) for form in (text, unescape(text), decoded(text)))


def check_data(text):
    try:
        info = json.loads(text, object_pairs_hook=unique_fields)
    except ValueError:
        raise Refusal('Invalid structured data in a reading page') from None
    require(isinstance(info, dict) and info.keys() <= READING_DATA and
            all(isinstance(v, str) or isinstance(v, list) and all(isinstance(x, str) for x in v) for v in info.values()),
            'Unexpected structured data in a reading page')
    require(not private(json.dumps(info, ensure_ascii=False)),
            'Function or visitor ID in structured data')


def check_link(url, load=False):
    url = unescape(url)
    try:
        parts = urlsplit(url)
    except ValueError:
        raise Refusal('Invalid link in a reading file') from None
    local = not parts.scheme and not parts.netloc and not url.startswith('//')
    # Some of these characters end an attribute or a tag. An address can always have them as percent codes.
    require(url and not re.search(r'[\\\s<>"\'`]', url) and (local or not load and (parts.scheme == 'mailto' or
            parts.scheme == 'https' and parts.netloc)), f'Unexpected link in a reading file: {url[:80]}')


def reading_text(path, data):
    """The text of a reading file, without invisible characters, function addresses and visitor IDs."""
    try:
        text = data.decode()
    except UnicodeDecodeError:
        raise Refusal(f'Reading file is not UTF-8: {path}') from None
    require(text.strip(), f'Empty reading file: {path}')
    # Reading programs see invisible characters, a reviewer does not. A browser drops an
    # encoded line break or tab from an address, which would hide a function address.
    for number, line in enumerate(text.split('\n'), 1):
        for c in unescape(line):
            require(unicodedata.category(c) not in ('Cc', 'Cf'),
                    f'Invisible character U+{ord(c):04X} in a reading file: {path}, line {number}')
    require(not private(text),
            f'Function or visitor ID in a reading file: {path}')
    return text


def check_reading(path, data, shells=None):
    """The plan lists only digests, so the bytes of a reading file are checked here. The builders of the closed releases bring their own shells."""
    text = reading_text(path, data)
    if path.endswith('.html'):
        if '<script src="/auto-lang-redirect.js"></script>' in text:
            text = reading_article(path, text, shells)
        ReadingPage().read(text)
    else:
        # Complete autolinks are the only use of "<". An image loads its address, and a
        # reference definition ("]:", also in a list or a quote) hides it.
        require(not re.search(r'<(?!https://[^\s<>]+>|[\w.+-]+@[\w.-]+>)|!\[|\]:', text),
                f'Markup in a reading file: {path}')
        # The lookahead also finds a link inside the address of another one.
        for url in re.findall(r'(?=\]\(\s*<?([^\s)>]*))', text) + re.findall(r'<(https://[^>]+)>', text):
            check_link(url)


SEARCH_PATHS = {'/search.json', '/de/search.json'}
SEARCH_FIELDS = {'objectID', 'href', 'title', 'section', 'text'}
# A pattern for every word.word would refuse ordinary prose, so bare domains are found by common endings only.
SEARCH_ADDRESS = re.compile(r'//|\bwww\.|\b(?:https?|mailto|tel|data|javascript):(?=\S)|\w\.[a-z]{2,}/|[\w.+-]+@[\w-]+\.\w|'
                            r'\w\.(?:com|org|net|de|io|ai|co|dev|app|info|biz|eu|edu|gov)(?!\w)', re.I)


def check_search(path, data, published):
    """The search dialog writes entries into the page as HTML and follows their addresses."""
    try:
        rows = json.loads(data.decode(), object_pairs_hook=unique_fields)
    except ValueError:
        raise Refusal(f'Invalid search index: {path}') from None
    require(isinstance(rows, list) and rows, f'Empty or invalid search index: {path}')
    seen = set()
    for number, row in enumerate(rows, 1):
        where = f'in search index {path}, entry {number}'
        require(isinstance(row, dict) and row.keys() == SEARCH_FIELDS and
                all(isinstance(value, str) for value in row.values()), f'Unexpected field {where}')
        page = re.fullmatch(r'([A-Za-z0-9_-]+\.html)(?:#[\w.:-]+)?', row['href'])
        require(page and path.removesuffix('search.json') + page[1] in published,
                f'Address is not a page of this site {where}')
        require(row['objectID'] == row['href'] and row['href'] not in seen, f'Wrong or repeated ID {where}')
        seen.add(row['href'])
        require(row['title'].strip() and row['text'].strip(), f'Empty text {where}')
        for field, value in row.items():
            require(not private(value), f'Function or visitor ID {where}')
            for form in (value, unescape(value), decoded(value)):
                require('<' not in form, f'Markup {where}')
                require(field == 'text' or not SEARCH_ADDRESS.search(form), f'Address outside the text {where}')
            for c in unescape(value):
                require(unicodedata.category(c) not in ('Cc', 'Cf', 'Zl', 'Zp') or c == '\n' and field == 'text',
                        f'Invisible character U+{ord(c):04X} {where}')


# The published portrait release.
COLLECTION_BASE = '6b2e59797e89a3fd5f5d4f02'
PORTRAIT_BASE = '6b2d664f830c93c37c254ca3'
PORTRAITS = {
    '/images/dione.webp': '58c4e310d8cf9bc4a286bbbbdcf6a7f07799d3562293949512729c089adc311e',
    '/images/inanna.webp': '92932a5eb8eab730a3a60d87905958979d67efe87a4bdde2c1719a684358581c',
    '/images/nisaba.webp': '3b9945c84ab46fd452e872ce5755cfc76417ea4d78bcfb6cbf2ad3ea6fc6049f',
}
# The new portrait of Inanna, chosen by the design authority on 26 December 2026. Only the overlay on this base may
# replace a portrait, and only this one. PORTRAITS stays as it is, so the first portrait release can be rebuilt.
PORTRAIT_CHANGE_BASE = '6b2f9f5f3ec230330a1b8bc2'
PORTRAIT_CHANGE = {'/images/inanna.webp': 'fd1a2e82b1fc8f5a4ee1f38aa6c4306505b401f1e6d10371919dcc9924482f0f'}
CURRENT_PORTRAITS = PORTRAITS | PORTRAIT_CHANGE
# The disclosure and the alternative text on the two introduction pages.
PORTRAIT_TEXTS = {
    '/meet.html': ('These AI-generated portraits show AI agents.', 'AI-generated portrait of {}, an AI agent'),
    '/de/meet.html': ('Die Bilder zeigen KI-Agentinnen und wurden mit KI erzeugt.', 'KI-generiertes Bild der KI-Agentin {}'),
}


def check_portrait(path, data, approved=CURRENT_PORTRAITS):
    require(sha256(data) == approved[path], f'Unreviewed portrait: {path}')


def portrait_lines(path):
    """Yield each anchor on an introduction page and the anchor with its approved line."""
    note, alt = PORTRAIT_TEXTS[path]
    anchor = '<section id="dione"'
    yield anchor.encode(), f'<p><em>{note}</em></p>\n{anchor}'.encode()
    for name in ('Dione', 'Inanna', 'Nisaba'):
        key = name.lower()
        anchor = f'<h2 data-anchor-id="{key}">{name}</h2>'
        yield anchor.encode(), (f'{anchor}\n<img src="/images/{key}.webp" alt="{alt.format(name)}" width="160" height="160" '
                                'style="float:left;width:min(34%,160px);height:auto;margin:.25rem 1rem .5rem 0;'
                                'border-radius:12px">').encode()


def with_portraits(path, data, shells=None):
    """Add the disclosure and the three pictures to a plain introduction page that passes the reading checks."""
    check_reading(path, data, shells)
    for anchor, line in portrait_lines(path):
        require(data.count(anchor) == 1, f'No single place for the portraits: {path}')
        data = data.replace(anchor, line)
    return data


def check_introduction(path, data, pictures):
    """Images are refused on reading pages. Only these exact lines are allowed, and only with the published pictures."""
    plain = data
    for anchor, line in portrait_lines(path):
        plain = plain.replace(line, anchor)
    check_reading(path, plain)
    require((plain != data) is pictures, f'Page and published portraits do not match: {path}')
    require(not pictures or with_portraits(path, plain) == data, f'Unexpected portrait markup: {path}')


# The history page and the bibliography. They have drawings, folds, filters and one style and one script each,
# which the other reading pages must not have. So they have their own shell pins and their own rule, and like
# the introductions they need an approval for each base as well.
COLLECTION_ROOTS = {'/events.html': 'aa-history', '/de/events.html': 'aa-history',
                    '/bibliography.html': 'aa-library', '/de/bibliography.html': 'aa-library'}
# Published inventory SHA-1 of the styles and scripts, as for READING_SCRIPTS.
COLLECTION_FILES = {
    '/assets/history.css': 'bcaea21c56e7827d0db566e6a85927fb61bc6934',
    '/assets/history.js': 'a13c84e6ff86cc7407c06835b56813ebf4ad72d6',
    '/assets/library.css': 'c2f5d7675255fe2f8236022627cf76839dadd260',
    '/assets/library.js': '37c3539ad28f8f0fd4f5fb4874ae5dfaa6a8678c',
}
# The first release adds these files and replaces exactly these paths.
COLLECTION_CHANGES = COLLECTION_ROOTS.keys() | {path.replace('.html', '.md') for path in COLLECTION_ROOTS} | {
    '/search.json', '/de/search.json', '/llms.txt'}
COLLECTION_TAGS = {
    'aa-history': set('main h1 h2 h3 h4 p a b strong small sup br span i ul li div section article aside figure figcaption '
                      'details summary blockquote button table caption thead tbody tr th td '
                      'svg g defs radialgradient stop title text tspan path line rect circle'.split()),
    'aa-library': set('main h1 h2 h3 h4 p a b em small br span i ul ol li dl dt dd div section details summary button '
                      'label input select option table thead tbody tr th td'.split()),
}
NUMBER = r'-?(?:\d+\.?\d*|\.\d+)'
COLLECTION_VALUES = {name: re.compile(pattern) for names, pattern in (
    ('id aria-labelledby aria-describedby', r'[\w./() -]+'),
    ('class', r'[a-z][a-z0-9 -]*'),
    ('lang hreflang', r'[a-z]{2}'),
    ('role', 'cell|columnheader|group|heading|img|list|listitem|navigation|row|rowgroup|rowheader|search|status|table'),
    ('type', 'button|search'), ('name', '[qtp]'), ('scope', 'col|row'), ('tabindex', '-1'),
    ('autocomplete', 'off'), ('spellcheck', 'false'), ('aria-hidden aria-pressed', 'true|false'), ('aria-live', 'polite'),
    ('aria-level', '[34]'), ('value', r'[a-z0-9:-]*'), ('overflow', 'visible'),
    ('fill stroke', r'#[0-9a-f]{6}|none|url\(#g-[a-z]+\)'),
    ('text-anchor', 'start|middle|end'), ('font-weight', '700'), ('font-family', 'Roboto, sans-serif'),
    ('x y x1 y1 x2 y2 cx cy r rx dy width height offset font-size stroke-width pathlength', NUMBER + '%?'),
    ('viewbox stroke-dasharray', f'{NUMBER}(?: {NUMBER})*'),
    ('d', r'M[MLHVCQAZmlhvcqaz\d. -]*'), ('transform', rf'translate\({NUMBER} {NUMBER}\)(?: rotate\({NUMBER}\))?'),
    ('data-star data-a data-b data-t data-p data-k data-kind', r'[a-z0-9-]*'),
    ('data-year data-from data-to data-top data-bottom', r'\d+'),
    ('data-entry-spacing data-line-spacing', r'\d'),
    # Sentences for screen readers and for the script, which sets them as text only.
    ('aria-label data-l data-text data-count data-none data-shown data-hit data-close data-before data-after data-alone data-to-entry',
     r'[^<>]+'),
) for name in names.split()}
COLLECTION_FLAGS = {'hidden', 'open', 'data-e'}
COLLECTION_ONLY = {'href': {'a'}, 'hreflang': {'a'}, 'type': {'button', 'input'}, 'name': {'input', 'select'},
                   'value': {'button', 'option'}, 'open': {'details'}}
VOID = {'br', 'input'}
# Only inside a drawing, and nothing else but links there: an HTML element such as <p> ends a drawing in a browser.
DRAWING_TAGS = set('svg g defs radialgradient stop title text tspan path line rect circle'.split())


class CollectionPage(StrictPage):
    """Text, links, tables, drawings and the controls of the filters. Nothing that loads, sends or runs."""

    empty = VOID | DRAWING_TAGS - {'svg', 'title'}

    def __init__(self, tags):
        super().__init__()
        self.tags, self.open, self.ids, self.targets = tags, [], set(), set()

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        allowed = DRAWING_TAGS | {'a'} if 'svg' in self.open else self.tags - DRAWING_TAGS | {'svg'}
        require(tag in self.tags & allowed, f'Unexpected markup in the history page or bibliography: <{tag}>')
        require(len(dict(attrs)) == len(attrs), f'Repeated attribute: <{tag}>')
        for name, value in attrs:
            where = f'in the history page or bibliography: <{tag} {name}>'
            require(tag in COLLECTION_ONLY.get(name, self.tags), f'Unexpected attribute {where}')
            if name == 'href':
                check_link(value or '')
                if value.startswith('#'):
                    self.targets.add(value[1:])
                else:
                    require(value.startswith('https://') or value == 'timeline.html', f'Unexpected address {where}')
            elif name in COLLECTION_FLAGS:
                require(not value, f'Unexpected value {where}')
            else:
                require(name in COLLECTION_VALUES and COLLECTION_VALUES[name].fullmatch(value or ''),
                        f'Unexpected attribute or value {where}')
            if name == 'id':
                require(value not in self.ids, f'Repeated ID {where}: {value[:40]}')
                self.ids.add(value)
        if tag == 'button':
            require(dict(attrs).get('type') == 'button', 'A button must not submit anything')
        if tag == 'a':
            require('href' in dict(attrs), 'Link without an address')
        if tag not in VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        super().handle_startendtag(tag, attrs)
        if tag not in VOID:
            self.open.pop()

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        require(self.open and self.open.pop() == tag, f'Unbalanced markup: </{tag}>')

    def handle_data(self, data):
        # This parser reads <title> as plain text. In a drawing a browser reads markup there.
        require('<' not in data, 'Markup or a bracket in the text of the history page or bibliography')

    def close(self):
        super().close()
        require(self.targets <= self.ids, 'Jump without a target: ' + ', '.join(sorted(self.targets - self.ids)[:3]))

    def refuse(self, data):
        raise Refusal('Comment or instruction in the history page or bibliography')

    handle_comment = handle_pi = handle_decl = unknown_decl = refuse


def check_collection(path, data):
    """The new history page and bibliography, in both languages."""
    root = COLLECTION_ROOTS[path]
    article = shell_and_article(path, reading_text(path, data), COLLECTION_SHELL)
    require(article.startswith(f'<main class="content {root}" id="quarto-document-content" tabindex="-1">'),
            f'Unexpected article: {path}')
    CollectionPage(COLLECTION_TAGS[root]).read(article)


def check_collection_files(published):
    """From the first release on, the four pages, their styles and scripts exist only together."""
    if published.keys() & COLLECTION_FILES.keys():
        for path, digest in COLLECTION_FILES.items():
            require(published.get(path) == digest, f'Missing or unreviewed file of the history page or bibliography: {path}')
        require(COLLECTION_ROOTS.keys() <= published.keys(), 'Missing history page or bibliography')


# Every other file needs a review: a page with inline code, a script or a style can do anything,
# and no pattern can tell one survey answer from ordinary prose. For each base deploy, pin the
# whole set of these files: SHA-256 of encoded({absolute path: SHA-256 of the bytes}).
# An approval is only valid against its own base deploy.
REVIEWED_FILES = {
    '6877b611cf3e9333a431d8c4': '8c7c79d8d28e75e74b77ae9ceab3d1b03e1577a61f448d0f7664cb555cf08533',
    '6b2c3663dc57e89e77762e3d': '74b98757aff511556e4190592f6fd2e86bdf780b7f834911126054fca3cd3627',
    '6b2c4654d4ab3f86df99a3bb': 'a145ce3b78b73c11b167029f997b01ec78a31ff27256fea585a3ddc2e21ddead',
    '6b2c660002a88bde98a37d38': '10fbfe5f1928ee6c58c99ca1d2a880dd4c80963f605b65b7aaf117f8b79ddde9',
    '6b2cf7c4c985eac52788bc64': '423db94ac4c5459a2d6b04a70717a9b2d5c86a3e975c55a3df21ad3f424cc630',
    COLLECTION_BASE: '96e3763385d5c2252b5aa244d0dcdd00fa8a7f97161b57ea0c101214e61dfaa9',
    PORTRAIT_BASE: 'bc9ad74e8450d87cbc70b628c4c407fbc93d78ad601f9c6d8b660b97cb458111',
    '6b2e7986857b388b35c8a473': 'b461f3260651eb0355530ce4ed21ebca20287ae730c47a4a03782c50a400e170',
    '6b2e991ae88cafd8dd05f511': '9d1e5b4c8e38b6ba97e1cb3306aea562af35a84856c1e7e0f7dd8f216941c48a',
    '6b2f80c9154096886a7b55cf': '52f7d130aede76893efba76aab707de713d52763a2a57b1f2ab1f529673c9701',
    PORTRAIT_CHANGE_BASE: '54315d47de8d97ce16dec4460984f137c9e7497d00d69589de2f7596054ee8f0',
    '6b300b1342e71ccad1d13a53': '2e7b2896c19f6a9806cb5f8e6622c8c61352779f0539429e343f3e78b07cb3af',
}


def check_contents(files, published):
    """Check each file of an overlay by its content. Return the digests of all files that need a review."""
    review = {}
    pictures = PORTRAITS.keys() <= published.keys()
    collection = bool(published.keys() & COLLECTION_FILES.keys())
    for path, data in files.items():
        if path in SEARCH_PATHS:
            check_search(path, data, published)
        elif path in PORTRAIT_TEXTS:
            check_introduction(path, data, pictures)
            if pictures:
                review[path] = sha256(data)
        elif path in COLLECTION_ROOTS and collection:
            check_collection(path, data)
            review[path] = sha256(data)
        elif READING_PATH.fullmatch(path):
            check_reading(path, data)
        else:
            review[path] = sha256(data)
    return review


def overlay(directory, previous, live):
    """Bind every replacement and deletion to the reviewed production inventory."""
    root = Path(directory)
    metadata = root / OVERLAY_METADATA
    require(root.is_dir() and not root.is_symlink() and metadata.is_file() and
            not metadata.is_symlink(), 'Missing or unsafe overlay metadata')
    try:
        spec = json.loads(metadata.read_text(encoding='utf-8'), object_pairs_hook=unique_fields)
    except ValueError:
        raise Refusal('Invalid overlay JSON') from None
    require(isinstance(spec, dict) and spec.keys() - {'add'} == {'baseDeploy', 'replace', 'delete'} and
            spec['baseDeploy'] == previous, 'Invalid overlay metadata or wrong base deploy')
    changes, deletions = spec['replace'], spec['delete']
    require(isinstance(changes, dict) and isinstance(deletions, dict) and
            not changes.keys() & deletions.keys(), 'Invalid or overlapping overlay lists')
    additions = spec.get('add', {})
    portraits = isinstance(additions, dict) and additions.keys() == PORTRAITS.keys()
    collection = isinstance(additions, dict) and additions.keys() == COLLECTION_FILES.keys()
    portrait_change = (previous == PORTRAIT_CHANGE_BASE and changes.keys() == PORTRAIT_CHANGE.keys() and
                       not deletions and 'add' not in spec)
    require(portrait_change or not (changes.keys() | deletions.keys()) & PORTRAITS.keys(), 'Protected portrait path')
    # Without all four styles and scripts nothing would ask for them any more, so no deletion at all.
    require(not deletions.keys() & (COLLECTION_FILES.keys() | COLLECTION_ROOTS.keys()),
            'Protected path of the history page or bibliography')
    if portraits:
        require(previous == PORTRAIT_BASE and not deletions and not live.keys() & additions.keys()
                and changes.keys() == PORTRAIT_TEXTS.keys() | {'/survey-concept.html', '/survey-presentation.html'},
                'Unexpected portrait overlay')
    elif collection:
        require(previous == COLLECTION_BASE and not deletions and not live.keys() & additions.keys()
                and changes.keys() == COLLECTION_CHANGES, 'Unexpected overlay of the history page and bibliography')
    elif 'add' in spec:
        require(isinstance(additions, dict) and additions and not changes and not deletions,
                'Reading overlay must contain only additions')
        for path in additions:
            require(READING_PATH.fullmatch(path) and path not in live,
                    f'Unexpected or already published reading path: {path}')
    require(changes or deletions or additions, 'Empty overlay')
    for path, digest in (changes | deletions).items():
        require(path.startswith('/') and not path.startswith(PREFIXES), 'Invalid overlay path')
        check_path(path[1:])
        require(path in live and digest == live[path], f'Overlay base digest mismatch: {path}')
    result = {}
    for file in sorted(root.rglob('*')):
        require(not file.is_symlink(), 'Symlink in overlay')
        if file.is_dir() or file == metadata:
            continue
        path = '/' + file.relative_to(root).as_posix()
        require(file.is_file() and (path in changes or path in additions), f'Unlisted overlay file: {path}')
        data = file.read_bytes()
        if path in additions:
            require(file_digest(data) == additions[path], f'Digest mismatch of an added file: {path}')
        else:
            require(file_digest(data) != changes[path], f'Overlay must change the file: {path}')
        if portrait_change:
            check_portrait(path, data)
        result[path] = data
    require(result.keys() == changes.keys() | additions.keys(), 'Missing overlay replacement or addition')
    published = {p: d for p, d in (live | {p: file_digest(data) for p, data in result.items()}).items()
                 if p not in deletions}
    review = check_contents(result, published)
    check_collection_files(published)
    # A script-only follow-up must not change code already loaded by these pages.
    # The original addition-only release has no executable shell or dependencies.
    new_shell = any(b'<script src=' in result[p] for p in result.keys() & READING_SHELL.keys())
    if live.keys() & READING_SHELL.keys() or new_shell:
        check_reading_scripts(published)
    require(not review or sha256(encoded(review)) == REVIEWED_FILES.get(previous),
            'Unreviewed HTML or other file in overlay: ' + ', '.join(sorted(review)))
    return result, spec


def plan(api, known, source, patch=None, publish=False, expect=None):
    previous = published(api)
    require(expect in (None, previous), f'{previous} is live, not {expect}; review the release again for the site that is live now')
    known.check_live(previous)
    live, functions = served(api, previous, known)
    name_unknown(known.changes, previous)
    # Netlify can ask for the bytes of every function again (seen on 2026-12-23), so all of them must be there.
    packages = known.packages(functions)
    require(source == 'live' or patch is None, 'Overlay needs --source live')
    assets = {}
    spec = {'replace': {}, 'delete': {}}
    if patch is not None:
        replacements, spec = overlay(patch, previous, live)
        assets.update(replacements)
    files = dict(live)
    if source == 'build':
        local = rendered()
        # Keep older asset URLs alive, but every HTML page must really be present.
        # The market reports are not part of the build and stay as they are.
        files = {p: d for p, d in files.items() if p.startswith(PREFIXES) or not p.lower().endswith(('.htm', '.html'))}
        assets.update(local)
    files.update({path: file_digest(data) for path, data in assets.items()})
    for path in spec['delete']:
        del files[path]
    check_site_files(files, assets)
    if source == 'build':
        check_build({path: file_digest(data) for path, data in local.items()}, live)
        for path in sorted(COLLECTION_ROOTS):
            check_collection(path, local[path])
    preserve(live, files, spec['delete'])
    known.check_release(files, functions)
    payload = {'draft': not publish, 'async': False, 'files': files, 'functions': {name: f['package'] for name, f in functions.items()},
               'functions_config': {name: kept.sent(f) for name, f in functions.items()},
               'function_schedules': [{'name': name, 'cron': f['schedule']} for name, f in sorted(functions.items()) if f['schedule']]}
    review = {'site': SITE, 'source': source, 'publish': publish, 'overlay': patch is not None, 'previous': previous,
              'replacements': spec['replace'], 'deletions': spec['delete'],
              'functions': functions, 'manifest': payload}
    if 'add' in spec:
        review['additions'] = spec['add']
    review['planSha256'] = sha256(encoded(review))
    review['counts'] = {'liveFiles': len(live), 'files': len(files),
                        'mipFiles': sum(p.startswith(PREFIXES) for p in files),
                        'functions': len(functions),
                        'newVsLiveDigests': len(set(files.values()) - set(live.values()))}
    return review, assets, packages


def uploads(required, digests, data):
    require(isinstance(required, list), 'No required digest list')
    by_digest = {digests[p]: p for p in data}
    require(set(required) <= by_digest.keys(), 'Server needs unknown or unavailable bytes; stop')
    return [by_digest[digest] for digest in sorted(set(required))]


@contextmanager
def report_live_on_failure(api):
    # Even a lost POST reply may mean a zero-upload production release is live.
    try:
        yield
    except BaseException:
        try:
            current = published(api)
        except Exception:
            current = 'unknown (read-back failed)'
        print(f'Published deploy now: {current}; verify before any further write. Do not retry.',
              file=sys.stderr)
        raise


def wait_for_publication(api, target, previous):
    end = time.monotonic() + wait('deployWait')
    while (current := published(api)) != target:
        require(current == previous, f'Unexpected production deploy {current}')
        require(time.monotonic() < end, 'Publication not confirmed')
        time.sleep(wait('deployPause'))


def send(api, known, review, assets, packages, approval, entry=None):
    """Create the deploy of a confirmed plan. A production deploy goes live when all uploads are done."""
    entry = entry or Entry()
    payload = review['manifest']
    publish = review['publish']
    require(payload['draft'] is not publish and approval == review['planSha256'],
            'Plan changed or not confirmed')
    require(published(api) == review['previous'], 'Production moved; re-plan')
    with report_live_on_failure(api):
        entry.sending()
        response = api.request(f'/sites/{SITE}/deploys', 'POST', payload)
        deploy = response['id']
        print(f'Deploy created: {deploy!r}, before: {review["previous"]}', file=sys.stderr)  # needed for the check after a failure
        # The API returns no `draft` field; the context tells a draft from a production deploy.
        require(response.get('draft') in (None, not publish) and
                response['context'] == ('production' if publish else 'deploy-preview') and
                response['site_id'] == SITE and
                re.fullmatch('[a-f0-9]{24}', deploy) and deploy != review['previous'] and
                not response.get('published_at'), 'Server did not confirm the requested kind of deploy')
        entry.created(deploy)
        api.draft = deploy
        files = uploads(response['required'], payload['files'], assets)
        functions = uploads(response['required_functions'], payload['functions'], packages)
        print(f'Uploads: {len(files)} files, {len(functions)} functions', file=sys.stderr)
        for path in files:
            api.request(f'/deploys/{deploy}/files{path}', 'PUT', assets[path])
        for name in functions:
            f = review['functions'][name]
            query = {'runtime': f['runtime']} | ({'invocation_mode': f['invocationMode']} if f['invocationMode'] else {})
            api.request(f'/deploys/{deploy}/functions/{quote(name, safe="")}?{urlencode(query)}', 'PUT', packages[name])
        check(api, known, review, deploy)
        if publish:
            wait_for_publication(api, deploy, review['previous'])
        service = SETTINGS['service']
        verify(service['publicAddress'] if publish else service['draftAddress'].replace('{deploy}', deploy), review['functions'])
        # Once more: the answers could be those of a deploy that came in between.
        require(published(api) == (deploy if publish else review['previous']), 'Production moved during the release')
    return {'deploy': deploy, 'previous': review['previous'], 'published': publish,
            'status': 'awaiting read-back'}


def check(api, known, review, deploy):
    """Wait for the deploy and compare its complete inventory with the plan."""
    end = time.monotonic() + wait('deployWait')
    while (state := api.request('/deploys/' + deploy)['state']) not in ('ready', 'error') and time.monotonic() < end:
        time.sleep(wait('deployPause'))
    require(state == 'ready', f'Deploy state {state}')
    files, functions = served(api, deploy, known)
    want = review['functions']
    require(functions.keys() == want.keys() and all(kept.same(functions[name], want[name]) for name in want), 'Functions differ from the plan')
    require(files == review['manifest']['files'], 'File digests differ from the plan')


def check_target(target, expected):
    require(re.fullmatch('[a-f0-9]{24}', target) and target != expected, 'Invalid rollback target')


def rollback(api, known, target, expected, entry=None):
    """Restore an earlier production deploy, only if the expected deploy is live now, and compare it with its kept state."""
    check_target(target, expected)
    require(published(api) == expected, 'Another deploy is live; stop')
    info = api.request('/deploys/' + target)
    require(info.get('id') == target and info['site_id'] == SITE and
            info['state'] == 'ready' and info['context'] == 'production',
            'Target is not a finished production deploy')
    kept.check_age(SETTINGS['site'], info)
    with report_live_on_failure(api):
        (entry or Entry()).sending()
        api.request(f'/sites/{SITE}/deploys/{target}/restore', 'POST')
        wait_for_publication(api, target, expected)
        look_back(api, known, target)
    return {'deploy': target, 'replaced': expected, 'status': 'rolled back'}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_subparsers(dest='mode', required=True)
    for name in ('plan', 'draft', 'publish'):
        cmd = modes.add_parser(name, allow_abbrev=False)
        cmd.add_argument('--source', choices=['live', 'build'], default='live')
        cmd.add_argument('--overlay', metavar='DIR', help='reviewed replacements and deletions, or reviewed additions')
        cmd.add_argument('--expect', metavar='DEPLOY', help='the live deploy that the release was reviewed for; required with --source build')
        cmd.add_argument('--host', required=True, metavar='FILE', help='private host file of cmd/sitepub')
        if name == 'plan':
            cmd.add_argument('--for-publish', action='store_true', help='plan a production deploy')
        else:
            cmd.add_argument('--confirm-plan', required=True, metavar='SHA256')
    restore = modes.add_parser('rollback', allow_abbrev=False)
    restore.add_argument('--to', required=True, metavar='DEPLOY', help='rollback target')
    restore.add_argument('--expect', required=True, metavar='DEPLOY', help='expected live deploy')
    restore.add_argument('--host', required=True, metavar='FILE', help='private host file of cmd/sitepub')
    restore.add_argument('--back-despite', metavar='FUNCTION', help='this function may come back although it is not approved any more')
    accept = modes.add_parser('resolve', allow_abbrev=False, help='accept the live deploy after a person has looked at the site')
    accept.add_argument('--live', required=True, metavar='DEPLOY', help='the live deploy')
    accept.add_argument('--as-served', action='store_true', help='also if it is not what was planned; the site is good as it is')
    accept.add_argument('--back-despite', metavar='FUNCTION', action='append', default=[],
                        help='this function may be live although it is not approved any more, or missing before its time; can be repeated')
    accept.add_argument('--mend-journal', action='store_true', help='go on without the damaged lines of the journal; the old one is kept')
    accept.add_argument('--new-journal', action='store_true', help='begin a new journal with the lines that still count, because this one is too large; the old one is kept')
    accept.add_argument('--clock-is-right', action='store_true', help='a line of the journal has a time in the future, and the clock is right now')
    accept.add_argument('--host', required=True, metavar='FILE', help='private host file of cmd/sitepub')
    for name in ('draft', 'publish', 'rollback'):
        modes.choices[name].add_argument('--despite-stop', action='store_true', help='a person has looked into the cause of the stop file')
    args = parser.parse_args(argv)
    if args.mode in ('plan', 'draft', 'publish') and args.source == 'build' and args.overlay is not None:
        parser.error('Overlay needs --source live')
    if args.mode in ('plan', 'draft', 'publish') and args.source == 'build' and args.expect is None:
        parser.error('--source build needs --expect')
    return args


def change(api, args, host, anew):
    """Run a command that changes the site. The caller holds the site lock."""
    state, live = Path(host['state']), published(api)
    if args.mode == 'resolve':
        return resolve(api, host, live, args.live, args.as_served, args.back_despite, args.mend_journal, args.clock_is_right, args.new_journal, anew)
    if args.mode == 'rollback':
        if settle_rollback(api, host, live):
            tidy(host, live)
            print(FROM_NOW_ON, file=sys.stderr)
            return {'deploy': live, 'status': 'the earlier rollback worked; nothing was sent now'}
        line = claimed(api, host, journal(state), live)
        if line:
            append(state, line)
    check_state(host, args.despite_stop, live, args.mode)
    if args.mode == 'rollback':
        return take_back(api, args, host, live)
    known = knowledge(host)
    review, assets, packages = plan(api, known, args.source, args.overlay, args.mode == 'publish', args.expect)
    require(args.confirm_plan == review['planSha256'], 'Plan changed or not confirmed')
    made = known.new(SETTINGS['state']['overlayTool'], review['previous'], review['manifest']['files'], review['functions'])
    fields = {'manifest': kept.manifest(made), 'settings': kept.settings_digest(made['functions'])}
    if review['publish']:
        fields = known.prepare(made, packages, review['planSha256'])
    with recorded(state, args.mode, previous=review['previous'], fingerprint=review['planSha256'], **fields) as entry:
        result = send(api, known, review, assets, packages, args.confirm_plan, entry)
        if review['publish']:  # the state is on the disk before the journal says `live`
            entry.fields['good'] = known.keep(made, result['deploy'])
    if review['publish']:
        tidy(host, result['deploy'])
    return result


def take_back(api, args, host, live):
    """The rollback of an own release, if the kept state of the target allows it."""
    state = Path(host['state'])
    check_target(args.to, args.expect)
    check_owner(state, args.expect, args.to)
    require(live == args.expect, 'Another deploy is live; stop')
    known = knowledge(host, [args.back_despite] if args.back_despite else ())
    now = running(api, known, live)
    known.check_way_back(args.to, now['functions'] if now else {}, live)
    served(api, args.to, known)
    api.back = args.to
    despite = {'despite': args.back_despite} if args.back_despite else {}
    print(*known.changes_back(now, known.kept[args.to]), sep='\n', file=sys.stderr)
    with recorded(state, 'rollback', deploy=args.expect, previous=args.to, **despite) as entry:
        result = rollback(api, known, args.to, args.expect, entry)
    tidy(host, args.to)
    print(FROM_NOW_ON, file=sys.stderr)
    return result


def main():
    args = parse_args()
    host = host_file(args.host)
    state = Path(host['state'])
    api = Netlify(args.mode, host['secret'])
    anew = measure(state, args.mode == 'resolve' and args.new_journal, args.mode == 'rollback')
    if args.mode == 'plan':
        check_state(host, True, published(api), args.mode)
        result = plan(api, knowledge(host), args.source, args.overlay, args.for_publish, args.expect)[0]
    else:
        if args.mode == 'rollback':
            check_journal(state)
        with site_lock(state):
            result = change(api, args, host, anew)
    print(json.dumps(result, indent=2, sort_keys=True))


def start():
    try:
        main()
    except Refusal as error:
        sys.exit(f'Refused: {error}')
    except (OSError, http.client.HTTPException, LookupError, ValueError, TypeError) as error:
        sys.exit(f'Refused: {type(error).__name__}; check build and API metadata')


if __name__ == '__main__':
    start()
