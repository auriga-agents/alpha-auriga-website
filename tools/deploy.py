"""One site, one complete Netlify digest manifest: plan, draft, publish, roll back."""

import argparse
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MIP = Path.home() / 'Workspaces/gitea/auriga-agents/market-intelligence-pulse'
BASE = 'b006ed55921684d06b0bb31716b050be63fcad58c9ca2c95f74b950989aff39c'
REF = 'refs/remotes/origin/pages'
PREFIX = '/labs/market-intelligence-pulse/'
SITE = 'e2967374-4cb0-4ef7-beff-349d6878804c'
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
            self.token = json.loads((Path.home() / '.openclaw/secrets.json').read_text())['netlify']['pat']
            require(isinstance(self.token, str) and self.token.strip(), 'Missing Netlify PAT')
        except (OSError, ValueError, TypeError, KeyError):
            raise Refusal('Cannot read netlify.pat') from None

    def request(self, path, method='GET', body=None):
        require(method == 'GET' or self.mode in ('draft', 'publish', 'rollback'), 'Read-only mode')
        if method == 'POST' and self.mode == 'rollback':
            require(re.fullmatch(rf'/sites/{SITE}/deploys/[a-f0-9]{{24}}/restore', path) and body is None,
                    'Restore only')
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
    require({'/index.html', '/de/index.html', '/results.html', '/de/results.html',
             '/results_fixed.html'} <= files.keys(), 'Incomplete live inventory')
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


def pages():
    def git(*args, data=None):
        return subprocess.run(['git', '--no-replace-objects', '-C', MIP, *args],
                              check=True, input=data, capture_output=True).stdout

    head = git('rev-parse', '--verify', REF).decode().strip()
    git('merge-base', '--is-ancestor', BASE, head)
    files = {}
    for entry in git('ls-tree', '-rz', head).split(b'\0'):
        if not entry:
            continue
        meta, path = entry.decode().split('\t', 1)
        if path.startswith('.forgejo/'):
            continue
        mode, kind, oid = meta.split()
        require(kind == 'blob' and mode in ('100644', '100755'), 'Not a regular MIP file')
        check_path(path)
        require(path == 'index.html' or path.startswith('reports/'), 'Unexpected MIP root')
        files[PREFIX + path] = oid
    require(PREFIX + 'index.html' in files and any(p.endswith('/index.html') for p in
            files if p.startswith(PREFIX + 'reports/')), 'Missing MIP landing or reports')
    stream = io.BytesIO(git('cat-file', '--batch', data=''.join(v + '\n' for v in files.values()).encode()))
    for path, oid in files.items():
        actual, kind, size = stream.readline().decode().split()
        data = stream.read(int(size))
        require(actual == oid and kind == 'blob' and len(data) == int(size) and
                stream.read(1) == b'\n', 'Corrupt Git input')
        files[path] = data
    return head, files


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
        require(file.is_file() and not ('/' + path).startswith(PREFIX), 'Invalid file or MIP collision')
        result['/' + path] = file.read_bytes()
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


def preserve(live, files, functions):
    missing = live.keys() - files.keys()
    require(not missing, 'Missing live paths: ' + ', '.join(sorted(missing)))
    require(functions.keys() == FUNCTIONS, 'Missing or unexpected function')


def overlay(directory, live):
    """Replacement bytes for existing live files; nothing else may be in the directory."""
    root = Path(directory).resolve()
    result = {}
    for file in sorted(root.rglob('*')):
        require(not file.is_symlink(), 'Symlink in overlay')
        if file.is_dir():
            continue
        path = file.relative_to(root).as_posix()
        check_path(path)
        data = file.read_bytes()
        require('/' + path in live and file_digest(data) != live['/' + path],
                f'Overlay must change an existing live file: {path}')
        result['/' + path] = data
    require(result, 'Empty overlay')
    return result


def plan(api, source, patch=None, mip=True, publish=False):
    previous = published(api)
    info = api.request('/deploys/' + previous)
    require(info['id'] == previous, 'Wrong deploy')
    functions, config = function_inventory(info)
    live = inventory(api, previous)
    require(source == 'live' or (patch is None and mip), 'Overlay and --without-mip need --source live')
    head, assets = pages() if mip else (None, {})
    if patch is not None:
        assets.update(overlay(patch, live))
    # Never carry forward a removed MIP report by accident. Test coverage below.
    files = {path: digest for path, digest in live.items() if not path.startswith(PREFIX)}
    # Netlify asks for the bytes of every function again (seen on 2026-12-23), so the digests
    # of the published packages cannot be reused. Build all four from one clean commit.
    commit, zips = build_functions()
    if source == 'build':
        local = rendered()
        # Keep older asset URLs alive, but every HTML page must really be present.
        files = {p: d for p, d in files.items() if not p.lower().endswith(('.htm', '.html'))}
        assets.update(local)
    published_functions = functions
    functions = {name: sha256(data) for name, data in zips.items()}
    files.update({path: file_digest(data) for path, data in assets.items()})
    preserve(live, files, functions)
    payload = {'draft': not publish, 'async': False, 'files': files, 'functions': functions,
               'functions_config': config, 'function_schedules': []}
    review = {'site': SITE, 'source': source, 'publish': publish, 'overlay': patch is not None, 'previous': previous, 'pages': head,
              'runtime': RUNTIME, 'functionsCommit': commit,
              'publishedFunctions': published_functions, 'manifest': payload}
    review['planSha256'] = sha256(encoded(review))
    review['counts'] = {'liveFiles': len(live), 'files': len(files),
                        'mipFiles': sum(p.startswith(PREFIX) for p in files),
                        'functions': len(functions),
                        'newVsLiveDigests': len(set(files.values()) - set(live.values()))}
    return review, assets, zips


def uploads(required, digests, data):
    require(isinstance(required, list), 'No required digest list')
    by_digest = {digests[p]: p for p in data}
    require(set(required) <= by_digest.keys(), 'Server needs unknown or unavailable bytes; stop')
    return [by_digest[digest] for digest in sorted(set(required))]


def send(api, review, assets, zips, approval):
    """Create the deploy of a confirmed plan. A production deploy goes live when all uploads are done."""
    payload = review['manifest']
    publish = review['publish']
    require(payload['draft'] is not publish and approval == review['planSha256'],
            'Plan changed or not confirmed')
    require(published(api) == review['previous'], 'Production moved; re-plan')
    response = api.request(f'/sites/{SITE}/deploys', 'POST', payload)
    deploy = response['id']
    print(f'Deploy created: {deploy!r}, before: {review["previous"]}', file=sys.stderr)  # needed for the check after a failure
    # The API returns no `draft` field; the context tells a draft from a production deploy.
    require(response.get('draft') in (None, not publish) and
            response['context'] == ('production' if publish else 'deploy-preview') and
            response['site_id'] == SITE and
            re.fullmatch('[a-f0-9]{24}', deploy) and deploy != review['previous'] and
            not response.get('published_at'), 'Server did not confirm the requested kind of deploy')
    api.draft = deploy
    files = uploads(response['required'], payload['files'], assets)
    functions = uploads(response['required_functions'], payload['functions'], zips)
    print(f'Uploads: {len(files)} files, {len(functions)} functions', file=sys.stderr)
    for path in files:
        api.request(f'/deploys/{deploy}/files{path}', 'PUT', assets[path])
    for name in functions:
        api.request(f'/deploys/{deploy}/functions/{name}?runtime={RUNTIME}', 'PUT', zips[name])
    check(api, review, deploy)
    current = published(api)
    require(current == (deploy if publish else review['previous']),
            f'Unexpected production deploy {current}; previous was {review["previous"]}')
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


def rollback(api, target, expected):
    """Restore an earlier production deploy, only if the expected deploy is live now."""
    require(re.fullmatch('[a-f0-9]{24}', target) and target != expected, 'Invalid rollback target')
    require(published(api) == expected, 'Another deploy is live; stop')
    info = api.request('/deploys/' + target)
    require(info['site_id'] == SITE and info['state'] == 'ready' and info['context'] == 'production',
            'Target is not a finished production deploy')
    api.request(f'/sites/{SITE}/deploys/{target}/restore', 'POST')
    for _ in range(POLLS):
        if published(api) == target:
            return {'deploy': target, 'replaced': expected, 'status': 'rolled back'}
        time.sleep(POLL_SECONDS)
    raise Refusal('Rollback not confirmed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['plan', 'draft', 'publish', 'rollback'])
    parser.add_argument('--source', choices=['live', 'build'], default='live')
    parser.add_argument('--overlay', metavar='DIR', help='replace existing live files with these bytes')
    parser.add_argument('--without-mip', action='store_true', help='website release without the MIP pages')
    parser.add_argument('--for-publish', action='store_true', help='plan a production deploy')
    parser.add_argument('--confirm-plan', metavar='SHA256', help='reviewed plan; required for draft and publish')
    parser.add_argument('--to', metavar='DEPLOY', help='rollback target')
    parser.add_argument('--expect', metavar='DEPLOY', help='deploy that must be live before the rollback')
    args = parser.parse_args()
    if (args.mode in ('draft', 'publish')) != bool(args.confirm_plan):
        parser.error('Exactly draft and publish require --confirm-plan SHA256')
    if (args.mode == 'rollback') != bool(args.to and args.expect):
        parser.error('Exactly rollback requires --to and --expect')
    if args.for_publish and args.mode != 'plan':
        parser.error('--for-publish belongs to plan')
    api = Netlify(args.mode)
    if args.mode == 'rollback':
        result = rollback(api, args.to, args.expect)
    else:
        review, assets, zips = plan(api, args.source, args.overlay, not args.without_mip,
                                    args.for_publish or args.mode == 'publish')
        result = review if args.mode == 'plan' else send(api, review, assets, zips, args.confirm_plan)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except Refusal as error:
        sys.exit(f'Refused: {error}')
    except (OSError, subprocess.SubprocessError, http.client.HTTPException, LookupError,
            ValueError, TypeError) as error:
        sys.exit(f'Refused: {type(error).__name__}; check build, pages ancestry and API metadata')
