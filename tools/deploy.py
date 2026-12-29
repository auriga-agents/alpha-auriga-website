"""One site, one complete Netlify digest manifest: plan, draft, publish, roll back."""

import argparse
import calendar
from contextlib import contextmanager
import fcntl
import hashlib
from html import unescape
from html.parser import HTMLParser
import http.client
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
from urllib.parse import unquote, urlsplit
import zipfile

ROOT = Path(__file__).resolve().parents[1]
# The settings of cmd/sitepub. Its scopes, for example the market reports, stay here as they are live.
SETTINGS = json.loads((ROOT / 'configuration/publisher.json').read_text(encoding='utf-8'))
PREFIXES = tuple(scope['prefix'] for scope in SETTINGS['scopes'].values())
# This program runs with -I, so Python does not find the package of the tools.
CHECKED = importlib.util.spec_from_file_location('checked_settings', ROOT / 'tools/settings.py')
settings = importlib.util.module_from_spec(CHECKED)
CHECKED.loader.exec_module(settings)
# "files": the reviewed styles, search indexes and scripts of the build, except those in READING_SCRIPTS and COLLECTION_FILES.
# "kept": what only stays because an old address must live on. No build writes it.
SITE_FILES = settings.load(ROOT / 'configuration/site-files.json')
CODE = ('.js', '.mjs', '.css')
INDEX = '/search.json'  # in every directory
SITE = 'e2967374-4cb0-4ef7-beff-349d6878804c'
CORE = {'/index.html', '/de/index.html', '/results.html', '/de/results.html'}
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
# The production deploys of both tools since the survey answers were removed, as recorded in releases/README.md.
# The commit that records a release adds its ID. Every other deploy is refused: older ones can have survey answers.
SAFE_ROLLBACKS = frozenset({
    '6b2c4654d4ab3f86df99a3bb',  # 2026-12-24-interim
    '6b2c660002a88bde98a37d38',  # 2026-12-24-settings
    '6b2cf7c4c985eac52788bc64',  # 2026-12-24-reading
    '6b2d664f830c93c37c254ca3',  # 2026-12-24-navigation
    '6b2e59797e89a3fd5f5d4f02',  # 2026-12-24-portraits
    '6b2e7986857b388b35c8a473',  # 2026-12-25-history-library
    '6b2e991ae88cafd8dd05f511',  # 2026-12-25-results
    '6b2f80c9154096886a7b55cf',  # 2026-12-26-rings
    '6b2f9f5f3ec230330a1b8bc2',  # 2026-12-26-floating
    '6b300b1342e71ccad1d13a53',  # 2026-12-26-inanna-portrait
    '6b301be902a86bf8d7afede2',  # 2026-12-26-inanna-background
    '6b30f253f6d9115dd3fed688',  # 2026-12-27-projects, published by cmd/sitepub
    '6b3158c8bf560f97d6f9bf12',  # 2026-12-27-literature, published by cmd/sitepub
    '6b31c957ef7f593c0e8043af',  # 2026-12-28-complete
    '6b321d580fabb2020f22013e',  # 2026-12-28-survey-preview
    '6b331e499bad754b34ee24dc',  # 2026-12-29-soft-edges
    '6b33a488d09d960c7e5b92b2',  # 2026-12-29-survey-texts
})
# The releases of this tool from before it wrote a journal (merge of 2026-12-26 15:26). For every other deploy the
# journal must say who made it. This list never grows.
BEFORE_JOURNAL = frozenset({
    '6b2c4654d4ab3f86df99a3bb', '6b2c660002a88bde98a37d38', '6b2cf7c4c985eac52788bc64', '6b2d664f830c93c37c254ca3',
    '6b2e59797e89a3fd5f5d4f02', '6b2e7986857b388b35c8a473', '6b2e991ae88cafd8dd05f511', '6b2f80c9154096886a7b55cf',
    '6b2f9f5f3ec230330a1b8bc2',
})
FUNCTIONS = {'chat', 'submit_post', 'submit_survey', 'version'}
RUNTIME = 'provided.al2'
REGION = 'us-east-2'  # site default
DEFAULT_MEMORY = 1024  # MB, Netlify default
KNOWN_FUNCTION_FIELDS = set('n d dn g bd id a c m obl oblv oid r rg s'.split())
POLLS, POLL_SECONDS = 60, 5  # wait at most 5 minutes for a deploy
PAGE_SIZE = 100  # Netlify file-list page size
TIMEOUT = int(os.getenv('DEPLOY_TIMEOUT_SECONDS', '300'))


class Refusal(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Refusal(reason)


def encoded(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':')).encode()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(data):
    # Netlify specifies SHA-1 for static files and SHA-256 for function zips.
    return hashlib.sha1(data, usedforsecurity=False).hexdigest()


class Netlify:
    def __init__(self, mode):
        self.mode = mode
        self.draft = None  # the only deploy that may receive uploads
        try:
            self.token = json.loads(private_file(Path.home() / '.openclaw/secrets.json'))['netlify']['pat']
            require(isinstance(self.token, str) and self.token.strip(), 'Missing Netlify PAT')
        except (OSError, ValueError, TypeError, KeyError):
            raise Refusal('Cannot read netlify.pat') from None

    def request(self, path, method='GET', body=None):
        require(method == 'GET' or self.mode in ('draft', 'publish', 'rollback'), 'Read-only mode')
        if method == 'POST' and self.mode == 'rollback':
            require(body is None and path in {f'/sites/{SITE}/deploys/{target}/restore' for target in SAFE_ROLLBACKS},
                    'Restore of a listed deploy only')
        elif method == 'POST':
            require(path == f'/sites/{SITE}/deploys' and body.get('draft') is (self.mode == 'draft'),
                    'Request does not match the mode')
        elif method == 'PUT':
            require(self.mode != 'rollback' and self.draft and re.fullmatch(rf'/deploys/{self.draft}/(files|functions)/.+', path),
                    'Invalid upload')
        else:
            require(method == 'GET', 'Unsupported operation')
        headers = {'Authorization': 'Bearer ' + self.token, 'User-Agent': 'alpha-auriga-deployer'}
        if isinstance(body, dict):
            headers['Content-Type'] = 'application/json'
            body = encoded(body)
        elif body is not None:
            headers['Content-Type'] = 'application/octet-stream'
        # Fixed origin, no redirects, no server bodies or exception details in logs.
        conn = http.client.HTTPSConnection('api.netlify.com', timeout=TIMEOUT)
        try:
            conn.request(method, '/api/v1' + path, body=body, headers=headers)
            response = conn.getresponse()
            require(200 <= response.status < 300, f'Netlify {method} HTTP {response.status}')
            data = response.read()
            return json.loads(data) if method != 'PUT' else None
        finally:
            conn.close()


def published(api):
    site = api.request(f'/sites/{SITE}')
    require(site['id'] == SITE and site['name'] == 'alpha-auriga' and
            site['custom_domain'] == 'alpha-auriga.com', 'Unexpected site')
    require(site['functions_region'] == REGION and site['use_functions'] and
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


def function_inventory(info):
    require(info['site_id'] == SITE and info['state'] == 'ready' and
            info['functions_region'] == 'cmh' and not info['functions_region_overrides'] and
            not info['function_schedules'] and not info.get('edge_functions_present') and
            not info.get('functions_config'), 'Unsupported deploy settings')
    digests, config = {}, {}
    for fn in info['available_functions']:
        name = fn['n']
        require(name not in digests and fn['r'] == RUNTIME and
                re.fullmatch('[a-f0-9]{64}', fn['d']), 'Function metadata mismatch')
        digests[name] = fn['d']
        require(fn.keys() <= KNOWN_FUNCTION_FIELDS, f'Unknown setting of function {name}; review required')
        # The deploy lists effective values. Region and memory were never set for this site:
        # Netlify refuses an explicit region on this plan. Send neither, refuse any other value.
        require(fn.get('rg') in (None, REGION) and fn.get('m') in (None, DEFAULT_MEMORY),
                f'Function {name} has its own region or memory; review required')
        config[name] = {key: fn[field] for key, field in (
            ('display_name', 'dn'), ('generator', 'g'), ('build_data', 'bd'))
            if fn.get(field) is not None}
    require(digests.keys() == FUNCTIONS, 'Live function set changed; review required')
    return digests, config


def check_path(path):
    require(re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9._-]*(/[A-Za-z0-9_-][A-Za-z0-9._-]*)*', path)
            and Path(path).name not in {'_redirects', '_headers', 'netlify.toml'}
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


def state_directory(host):
    """The private directory with the lock and the journal of the site, from the host file of cmd/sitepub."""
    require(not Path(host).resolve().is_relative_to(ROOT.resolve()), 'The host file must be outside the repository')
    state = Path(json.loads(private_file(host))['state'])
    require(state.is_absolute() and not state.resolve().is_relative_to(ROOT.resolve()), 'The state must be outside the repository')
    return state


@contextmanager
def site_lock(state):
    """Only one program may change the site at a time. The system releases the lock when the process ends."""
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = os.open(state / SETTINGS['state']['lock'], os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refusal('Another release holds the site lock') from None
        yield
    finally:
        os.close(handle)


def note(state, action, result, **fields):
    """Add one line to the journal of the site."""
    line = {'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'tool': SETTINGS['state']['overlayTool'],
            'action': action, 'state': result, **fields}
    handle = os.open(state / SETTINGS['state']['journal'], os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        os.write(handle, encoded(line) + b'\n')
        os.fsync(handle)
    finally:
        os.close(handle)


def stop(state, reason):
    """Halt sitepub and this tool until a person has removed the file."""
    try:
        handle = os.open(state / SETTINGS['state']['stop'], os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(handle, 'w', encoding='utf-8') as file:
            file.write(time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()) + f' {reason}\n')
            file.flush()
            os.fsync(handle)
    except OSError:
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
    except BaseException:
        if action == 'draft' or not entry.sent:  # the live site is as it was
            entry.note('failed')
        else:
            stop(state, f'{SETTINGS["state"]["overlayTool"]}: {action} without a clear result')
        raise
    entry.note({'publish': 'live', 'rollback': 'rolled-back', 'draft': 'done'}[action])


def journal(state):
    """All entries of both programs, oldest first."""
    try:
        handle = os.open(state / SETTINGS['state']['journal'], os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return []
    with os.fdopen(handle, encoding='utf-8') as file:
        entries = [json.loads(line) for line in file if line.strip()]
    for number, entry in enumerate(entries, 1):
        require(entry['action'] == 'draft' or entry['state'] in STATES.get(entry['action'], ()), f'Line {number} of the journal is damaged')
    return entries


OPEN = {'started', 'created'}  # an entry without a result
IN_DOUBT = OPEN | {'unclear'}
STATES = {'publish': OPEN | {'live', 'abandoned', 'failed', 'unclear'},
          'rollback': {'started', 'rolled-back', 'abandoned', 'failed', 'unclear'}, 'resolve': {'accepted'}}


def operations(entries):
    """One entry for each release and rollback of both programs, in the state that counts now. The same as in cmd/sitepub."""
    result = []

    def take_back(back):
        for entry in result:
            if entry.get('deploy') == back.get('deploy') and (entry['action'] == 'publish' or entry['state'] == 'unclear'):
                entry['state'] = 'rolled-back'  # also a rollback of it that was in doubt
            elif entry['action'] == 'publish' and entry.get('deploy') == back.get('previous') and entry['state'] == 'rolled-back':
                entry['state'] = 'live'  # it is back

    for entry in entries:
        entry, deploy = dict(entry), entry.get('deploy')
        doubt = [old for old in result if old['tool'] == entry['tool'] and old['state'] in IN_DOUBT]
        if entry['action'] == 'draft':
            continue
        if entry['state'] == 'accepted':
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
            continue
        same = [old for old in doubt if old['action'] == entry['action'] and old.get('deploy') in (None, deploy)]
        if entry['state'] != 'started' and same:
            same[-1].update(entry)
        else:
            result.append(entry)
        if entry['state'] == 'rolled-back':
            take_back(entry)
    return [entry for entry in result if entry['state'] not in ('abandoned', 'failed')]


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


def claim(state, live):
    """Give an open release without an ID the live deploy, if that is not the one from before and has no other maker."""
    entries = journal(state)
    entry = open_entry(entries, SETTINGS['state']['overlayTool'])
    if entry and entry['action'] == 'publish' and not entry.get('deploy') and live != entry['previous'] and not maker(entries, live):
        note(state, 'publish', 'created', previous=entry['previous'], deploy=live, note='found live; the answer with the ID was lost')


def way_out(entry, commands, resolve):
    """The hint for an open entry. A rollback is not taken back, and nobody should accept a wrong site because of it."""
    if entry['action'] == 'rollback':
        return f'look at the site; start the same rollback again, or {resolve} only if the site is good'
    return f'look at the site, then {commands}'


def check_state(state, despite_stop, live, mode):
    """No release while another one has no result or is in doubt, or while watch is stopped and nobody has looked."""
    names, entries = SETTINGS['state'], journal(state)
    other = open_entry(entries, names['pageTool'])
    require(not other, other and f'The last {other["action"]} of {names["pageTool"]} has no result yet; let a run of it that may publish '
            'read the result, or ' + way_out(other, 'use its rollback or resolve', 'use its resolve'))
    own, doubt = open_entry(entries, names['overlayTool']), doubtful(entries)
    # The way back from an own release stays open. A request is never sent before the result of the last one is clear.
    back = mode == 'rollback' and own and own['action'] == 'publish' and own.get('deploy') == live
    require(not own or back, own and f'The last {own["action"]} of this tool has no result yet; ' +
            way_out(own, 'run resolve, or rollback if it is live', 'run resolve'))
    require(not doubt or mode == 'rollback', doubt and
            f'The site is in doubt since a {doubt["action"]} of {doubt["tool"]}; {live} is live; look at the site, then use '
            f'{"rollback or resolve" if doubt.get("deploy") == live else "resolve"} of {doubt["tool"]}')
    require(despite_stop or not os.path.lexists(state / names['stop']),
            f'{names["stop"]} is set; look into the cause first, then remove it or add --despite-stop')


def seconds(text):
    """A time of the shared configuration, for example 30m."""
    number, unit = re.fullmatch(r'(\d+)(ms|s|m|h)', text).groups()
    return int(number) * {'ms': 0.001, 's': 1, 'm': 60, 'h': 3600}[unit]


def wait_for_effect(entry):
    """Refuse while a request without an effect can still have one."""
    age = time.time() - calendar.timegm(time.strptime(entry['time'], '%Y-%m-%dT%H:%M:%SZ'))
    require(age >= seconds(SETTINGS['times']['unclearWait']), 'The last request can still have an effect; try again later')


def settle_rollback(state, live):
    """Close an own open rollback by the table. True says that it worked, so there is nothing left to do."""
    entry = open_entry(journal(state), SETTINGS['state']['overlayTool'])
    if not entry or entry['action'] != 'rollback':
        return False
    if live == entry['deploy']:
        wait_for_effect(entry)
    result = {entry['deploy']: 'abandoned', entry['previous']: 'rolled-back'}.get(live, 'unclear')
    if result == 'unclear':
        stop(state, f'{entry["tool"]}: {live} is live after a rollback without a clear result')
    note(state, 'rollback', result, deploy=entry['deploy'], previous=entry['previous'], note=f'found {live} live')
    require(result != 'unclear', f'The last rollback has no good result: {live} is live; look at the site, then run resolve')
    return result == 'rolled-back'


def resolve(state, live, named):
    """Close what is open or in doubt with the word of a person, who names the live deploy after looking at the site."""
    require(live == named, f'{live} is live, not {named}')
    own, entries = SETTINGS['state']['overlayTool'], journal(state)
    entry, other = open_entry(entries, own), doubtful(entries)
    if not entry and not doubtful(entries, own):
        require(not other, f'The site is in doubt since a {other and other["action"]} of {other and other["tool"]}; resolve it there')
        raise Refusal('Nothing is open or in doubt')
    if entry and live == entry.get('deploy' if entry['action'] == 'rollback' else 'previous'):
        wait_for_effect(entry)
    claim(state, live)
    note(state, 'resolve', 'accepted', deploy=live, note='a person looked at the site and accepted this deploy')
    return {'live': live, 'status': 'accepted'}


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
        tool = maker(entries, deploy) or (names['overlayTool'] if deploy in BEFORE_JOURNAL else None)
        require(tool, f'The journal does not name the program that made {deploy}, so no rollback')
        require(tool == names['overlayTool'], f'Deploy {deploy} belongs to {tool}; use the rollback of {tool}')
        require(before or expected in BEFORE_JOURNAL, f'The journal does not say what {expected} replaced, so no rollback')
    after = max((i for i, entry in enumerate(changes) if entry['action'] == 'publish' and entry.get('deploy') == target), default=-1)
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


def build_functions():
    def git(*args):
        return subprocess.run(['git', '-C', ROOT, *args], check=True, capture_output=True).stdout.decode()

    require(not git('status', '--porcelain', '--', 'netlify', 'go.mod', 'go.sum'),
            'Uncommitted function source')
    commit = git('rev-parse', 'HEAD').strip()
    result = {}
    env = dict(os.environ, GOOS='linux', GOARCH='amd64', CGO_ENABLED='0',
               GOTOOLCHAIN='local', GOPROXY='off', GOMAXPROCS='2')
    with tempfile.TemporaryDirectory() as tmp:
        for name in sorted(FUNCTIONS):
            executable = Path(tmp) / 'bootstrap'
            subprocess.run(['go', 'build', '-mod=readonly', '-trimpath', '-buildvcs=false',
                            '-ldflags=-s -w', '-o', executable, './netlify/functions/' + name],
                           cwd=ROOT, env=env, check=True, capture_output=True)
            binary = executable.read_bytes()
            require(binary.startswith(b'\x7fELF'), 'Non-executable function')
            output = io.BytesIO()
            with zipfile.ZipFile(output, 'w') as bundle:
                entry = zipfile.ZipInfo('bootstrap')  # fixed timestamp for repeatable digests
                entry.create_system = 3
                entry.external_attr = 0o100755 << 16
                bundle.writestr(entry, binary, compress_type=zipfile.ZIP_DEFLATED)
            result[name] = output.getvalue()
    return commit, result


def preserve(live, files, functions, deletions=None):
    deletions = {} if deletions is None else deletions
    missing = live.keys() - files.keys()
    require(missing == deletions.keys(), 'Missing live paths or unused deletions: ' +
            ', '.join(sorted(missing ^ deletions.keys())))
    for path, digest in deletions.items():
        require(path not in CORE and not path.startswith(PREFIXES) and live[path] == digest,
                f'Protected path or incorrect deletion digest: {path}')
    require(functions.keys() == FUNCTIONS, 'Missing or unexpected function')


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


def plan(api, source, patch=None, publish=False, expect=None):
    previous = published(api)
    require(expect in (None, previous), f'{previous} is live, not {expect}; review the release again for the site that is live now')
    info = api.request('/deploys/' + previous)
    require(info['id'] == previous, 'Wrong deploy')
    functions, config = function_inventory(info)
    live = inventory(api, previous)
    require(source == 'live' or patch is None, 'Overlay needs --source live')
    assets = {}
    spec = {'replace': {}, 'delete': {}}
    if patch is not None:
        replacements, spec = overlay(patch, previous, live)
        assets.update(replacements)
    files = dict(live)
    # Netlify asks for the bytes of every function again (seen on 2026-12-23), so the digests
    # of the published packages cannot be reused. Build all four from one clean commit.
    commit, zips = build_functions()
    if source == 'build':
        local = rendered()
        # Keep older asset URLs alive, but every HTML page must really be present.
        # The market reports are not part of the build and stay as they are.
        files = {p: d for p, d in files.items() if p.startswith(PREFIXES) or not p.lower().endswith(('.htm', '.html'))}
        assets.update(local)
    published_functions = functions
    functions = {name: sha256(data) for name, data in zips.items()}
    files.update({path: file_digest(data) for path, data in assets.items()})
    for path in spec['delete']:
        del files[path]
    check_site_files(files, assets)
    if source == 'build':
        check_build({path: file_digest(data) for path, data in local.items()}, live)
        for path in sorted(COLLECTION_ROOTS):
            check_collection(path, local[path])
    preserve(live, files, functions, spec['delete'])
    payload = {'draft': not publish, 'async': False, 'files': files, 'functions': functions,
               'functions_config': config, 'function_schedules': []}
    review = {'site': SITE, 'source': source, 'publish': publish, 'overlay': patch is not None, 'previous': previous,
              'replacements': spec['replace'], 'deletions': spec['delete'],
              'runtime': RUNTIME, 'functionsCommit': commit,
              'publishedFunctions': published_functions, 'manifest': payload}
    if 'add' in spec:
        review['additions'] = spec['add']
    review['planSha256'] = sha256(encoded(review))
    review['counts'] = {'liveFiles': len(live), 'files': len(files),
                        'mipFiles': sum(p.startswith(PREFIXES) for p in files),
                        'functions': len(functions),
                        'newVsLiveDigests': len(set(files.values()) - set(live.values()))}
    return review, assets, zips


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
    for _ in range(POLLS):
        current = published(api)
        if current == target:
            return
        require(current == previous, f'Unexpected production deploy {current}')
        time.sleep(POLL_SECONDS)
    raise Refusal('Publication not confirmed')


def send(api, review, assets, zips, approval, entry=None):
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
        functions = uploads(response['required_functions'], payload['functions'], zips)
        print(f'Uploads: {len(files)} files, {len(functions)} functions', file=sys.stderr)
        for path in files:
            api.request(f'/deploys/{deploy}/files{path}', 'PUT', assets[path])
        for name in functions:
            api.request(f'/deploys/{deploy}/functions/{name}?runtime={RUNTIME}', 'PUT', zips[name])
        check(api, review, deploy)
        if publish:
            wait_for_publication(api, deploy, review['previous'])
        else:
            require(published(api) == review['previous'], 'Production moved during draft')
    return {'deploy': deploy, 'previous': review['previous'], 'published': publish,
            'status': 'awaiting read-back'}


def check(api, review, deploy):
    """Wait for the deploy and compare its complete inventory with the plan."""
    for _ in range(POLLS):
        info = api.request('/deploys/' + deploy)
        if info['state'] in ('ready', 'error'):
            break
        time.sleep(POLL_SECONDS)
    require(info['state'] == 'ready', f'Deploy state {info["state"]}')
    digests, _ = function_inventory(info)
    require(digests == review['manifest']['functions'], 'Function digests differ from the plan')
    require(inventory(api, deploy) == review['manifest']['files'], 'File digests differ from the plan')


def rollback(api, target, expected, entry=None):
    """Restore an earlier production deploy, only if the expected deploy is live now."""
    require(re.fullmatch('[a-f0-9]{24}', target) and target != expected, 'Invalid rollback target')
    require(target in SAFE_ROLLBACKS,
            'Unsafe rollback: not a listed deploy, could expose survey answers. Redeploy reviewed files instead.')
    require(published(api) == expected, 'Another deploy is live; stop')
    info = api.request('/deploys/' + target)
    require(info.get('id') == target and info['site_id'] == SITE and
            info['state'] == 'ready' and info['context'] == 'production',
            'Target is not a finished production deploy')
    with report_live_on_failure(api):
        (entry or Entry()).sending()
        api.request(f'/sites/{SITE}/deploys/{target}/restore', 'POST')
        wait_for_publication(api, target, expected)
    return {'deploy': target, 'replaced': expected, 'status': 'rolled back'}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_subparsers(dest='mode', required=True)
    for name in ('plan', 'draft', 'publish'):
        cmd = modes.add_parser(name, allow_abbrev=False)
        cmd.add_argument('--source', choices=['live', 'build'], default='live')
        cmd.add_argument('--overlay', metavar='DIR', help='reviewed replacements and deletions, or reviewed additions')
        cmd.add_argument('--expect', metavar='DEPLOY', help='the live deploy that the release was reviewed for; required with --source build')
        if name == 'plan':
            cmd.add_argument('--for-publish', action='store_true', help='plan a production deploy')
        else:
            cmd.add_argument('--confirm-plan', required=True, metavar='SHA256')
            cmd.add_argument('--host', required=True, metavar='FILE', help='private host file of cmd/sitepub')
    restore = modes.add_parser('rollback', allow_abbrev=False)
    restore.add_argument('--to', required=True, metavar='DEPLOY', help='rollback target')
    restore.add_argument('--expect', required=True, metavar='DEPLOY', help='expected live deploy')
    restore.add_argument('--host', required=True, metavar='FILE', help='private host file of cmd/sitepub')
    accept = modes.add_parser('resolve', allow_abbrev=False, help='accept the live deploy after a person has looked at the site')
    accept.add_argument('--live', required=True, metavar='DEPLOY', help='the live deploy')
    accept.add_argument('--host', required=True, metavar='FILE', help='private host file of cmd/sitepub')
    for name in ('draft', 'publish', 'rollback'):
        modes.choices[name].add_argument('--despite-stop', action='store_true', help='a person has looked into the cause of the stop file')
    args = parser.parse_args(argv)
    if args.mode in ('plan', 'draft', 'publish') and args.source == 'build' and args.overlay is not None:
        parser.error('Overlay needs --source live')
    if args.mode in ('plan', 'draft', 'publish') and args.source == 'build' and args.expect is None:
        parser.error('--source build needs --expect')
    return args


def change(api, args, state):
    """Run a command that changes the site. The caller holds the site lock."""
    live = published(api)
    if args.mode == 'resolve':
        return resolve(state, live, args.live)
    if args.mode == 'rollback':
        if settle_rollback(state, live):
            return {'deploy': live, 'status': 'the earlier rollback worked; nothing was sent now'}
        claim(state, live)
    check_state(state, args.despite_stop, live, args.mode)
    if args.mode == 'rollback':
        check_owner(state, args.expect, args.to)
        with recorded(state, 'rollback', deploy=args.expect, previous=args.to) as entry:
            return rollback(api, args.to, args.expect, entry)
    review, assets, zips = plan(api, args.source, args.overlay, args.mode == 'publish', args.expect)
    require(args.confirm_plan == review['planSha256'], 'Plan changed or not confirmed')
    with recorded(state, args.mode, previous=review['previous'], fingerprint=review['planSha256']) as entry:
        return send(api, review, assets, zips, args.confirm_plan, entry)


def main():
    args = parse_args()
    api = Netlify(args.mode)
    if args.mode == 'plan':
        result = plan(api, args.source, args.overlay, args.for_publish, args.expect)[0]
    else:
        state = state_directory(args.host)
        if args.mode == 'rollback':
            check_journal(state)
        with site_lock(state):
            result = change(api, args, state)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except Refusal as error:
        sys.exit(f'Refused: {error}')
    except (OSError, subprocess.SubprocessError, http.client.HTTPException, LookupError,
            ValueError, TypeError) as error:
        sys.exit(f'Refused: {type(error).__name__}; check build and API metadata')
