"""Offline controls: no credentials, deployment or function invocations."""

import contextlib
import errno
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile

from tools import deploy as d, kept


DEPLOY = '6b2c4654d4ab3f86df99a3bb'  # the live deploy, and a rollback target
NEW = 'b' * 24
# The releases of this tool from before there was a journal, as recorded in releases/README.md.
BEFORE_JOURNAL = ('6b2c4654d4ab3f86df99a3bb', '6b2c660002a88bde98a37d38', '6b2cf7c4c985eac52788bc64', '6b2d664f830c93c37c254ca3', '6b2e59797e89a3fd5f5d4f02',
                  '6b2e7986857b388b35c8a473', '6b2e991ae88cafd8dd05f511', '6b2f80c9154096886a7b55cf', '6b2f9f5f3ec230330a1b8bc2')
EXPOSED = ('6877b611cf3e9333a431d8c4', '6b2c3663dc57e89e77762e3d')  # published single survey answers
LEGACY = ['/index.html', '/de/index.html', '/results.html', '/de/results.html',
          '/results_fixed.html', '/timeline.html', '/styles.css']
PREFIX = d.PREFIXES[0]
MIP = [PREFIX + 'index.html', PREFIX + 'reports/day/index.html']  # live, published by cmd/sitepub
OLD = {'files': {}, 'kept': {'/styles.css': 'f' * 40}}  # the reviewed files of this small site
# A build without reading pages, history page and bibliography.
SMALL = patch.multiple(d, SITE_FILES=OLD, READING_SHELL={}, COLLECTION_ROOTS={}, COLLECTION_FILES={})
REVIEWED = d.SITE_FILES
FILES = {path: 'f' * 40 for path in LEGACY + MIP}  # of the live deploy
RUNTIME = 'provided.al2'


def program(name):
    """A package as the functions in Go have it."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as bundle:
        entry = zipfile.ZipInfo('bootstrap')
        entry.create_system, entry.external_attr = 3, 0o100755 << 16
        bundle.writestr(entry, b'\x7fELF ' + name.encode())
    return output.getvalue()


def function(package, **changes):
    """An entry of the configuration for a function in Go."""
    return dict(package=d.sha256(package), runtime=RUNTIME, invocationMode='', bootstrapVersion='', apiVersion=0, priority=0,
                routes=[], limit=[], schedule='', keepUntil='', probe=[]) | changes


ZIPS = {name: program(name) for name in d.SETTINGS['functions']['approved']}
LIVE = {name: function(data) for name, data in ZIPS.items()}


class Computer:
    """The private directories of a computer, with the approved packages and a host file."""

    def __init__(self, test):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state, self.file = self.root / 'state', self.root / 'host.json'
        (self.root / 'packages').mkdir()
        for data in ZIPS.values():
            (self.root / f'packages/{d.sha256(data)}.zip').write_bytes(data)
        self.host = json.loads((d.ROOT / 'configuration/host.example.json').read_text()) | {'state': str(self.state), 'packages': str(self.root / 'packages')}
        self.file.write_text(json.dumps(self.host))
        self.file.chmod(0o600)

    def known(self, files, deploy=DEPLOY, functions=LIVE):
        """What the program knows when only this state is kept, without the disk."""
        known = kept.Known(d.SETTINGS, d.SCHEMA, self.host, [], [], None, ())
        known.kept[deploy] = known.new('sitepub', '', files, functions) | {'deploy': deploy}
        return known

    def keep(self, files, deploy=DEPLOY, functions=LIVE):
        """The state of a deploy on the disk, and the line of the journal that names it."""
        self.state.mkdir(mode=0o700, exist_ok=True)
        known = self.known(files, deploy, functions)
        good = known.save_good(known.kept[deploy])
        d.note(self.state, 'resolve', 'accepted', deploy=deploy, good=good, manifest=kept.manifest(known.kept[deploy]), settings=kept.settings_digest(functions))


class Closed(io.StringIO):
    """A stream that nobody reads any more."""

    def write(self, _text):
        raise BrokenPipeError


class ReadOnlyAPI:
    def __init__(self):
        self.paths = LEGACY + MIP
        self.info = dict(id=DEPLOY, site_id=d.SITE, state='ready', functions_region='cmh', created_at=d.SETTINGS['site']['oldestDeploy'],
                         functions_region_overrides=[], function_schedules=[],
                         available_functions=[dict(n=n, r=RUNTIME, d=d.sha256(ZIPS[n]), m=1024, rg='us-east-2') for n in sorted(ZIPS)])

    def request(self, path):  # intentionally no method or request body
        if path == '/sites/' + d.SITE:
            return dict(id=d.SITE, name='alpha-auriga', custom_domain='alpha-auriga.com',
                        functions_region='us-east-2', use_functions=True,
                        processing_settings={'html': {'pretty_urls': False}},
                        published_deploy={'id': DEPLOY})
        if path == '/deploys/' + DEPLOY:
            return self.info
        if path.startswith('/deploys/' + DEPLOY + '/files?page='):
            page = int(path.split('page=')[1].split('&')[0])
            return [dict(id=p, path=p, site_id=d.SITE, deploy_id=DEPLOY, sha='f' * 40)
                    for p in self.paths[(page-1)*d.PAGE_SIZE:page*d.PAGE_SIZE]]
        raise AssertionError(path)


class Server(ReadOnlyAPI):
    """A site that finishes a deploy after the uploads and then publishes a production deploy."""

    def __init__(self, review, **changes):
        super().__init__()
        self.manifest, self.live, self.writes, self.lost = review['manifest'], DEPLOY, [], None
        self.reply = {'id': NEW, 'site_id': d.SITE, 'context': None,
                      'required': [],
                      'required_functions': [d.sha256(b) for b in ZIPS.values()], **changes}

    def request(self, path, method='GET', body=None):
        if method != 'GET':
            self.writes.append((method, path))
            if path.endswith('/restore'):
                self.live = path.split('/')[-2]
            elif method == 'PUT' and self.reply['context'] == 'production':
                self.live = NEW
            return self.reply if method == 'POST' else None
        if path == '/sites/' + d.SITE:
            return dict(super().request(path), published_deploy={'id': self.live})
        if path == '/deploys/' + NEW:
            return dict(self.info, id=NEW, available_functions=[dict(n=n, r=RUNTIME, d=v) for n, v in self.manifest['functions'].items()])
        if path == '/deploys/' + DEPLOY:
            return dict(self.info, context='production')
        if path.startswith(f'/deploys/{NEW}/files?page='):
            return [] if not path.split('page=')[1].startswith('1&') else [
                dict(id=p, path=p, site_id=d.SITE, deploy_id=NEW, sha=v)
                for p, v in self.manifest['files'].items() if p != self.lost]
        return super().request(path)


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.api, self.computer = ReadOnlyAPI(), Computer(self)
        for part in (patch.dict(d.SETTINGS['functions'], approved={name: [f] for name, f in LIVE.items()}), patch.object(d, 'SITE_FILES', {'files': {}, 'kept': {}})):
            part.start()
            self.addCleanup(part.stop)

    def known(self):
        """The live deploy has a kept state with the files that it has now."""
        return self.computer.known(d.inventory(self.api, DEPLOY))

    def plan(self, source='live', **kwargs):
        return d.plan(self.api, self.known(), source, **kwargs)

    @patch.object(d, 'PAGE_SIZE', 2)
    def test_complete_plan_and_deterministic_approval(self):
        report, assets, zips = self.plan()
        manifest = report['manifest']
        self.assertIs(manifest['draft'], True)
        self.assertEqual(set(manifest['files']), set(LEGACY) | set(MIP))
        self.assertEqual(manifest['functions_config']['chat'], {})
        self.assertEqual({manifest['files'][p] for p in MIP}, {'f' * 40})
        self.assertEqual(assets, {})
        self.assertEqual(zips, ZIPS)
        self.assertEqual(manifest['functions'], {n: d.sha256(b) for n, b in ZIPS.items()})
        self.assertEqual(report['functions'], LIVE)
        self.assertEqual(self.plan()[0]['planSha256'], report['planSha256'])
        known = self.known()
        known.kept[DEPLOY]['functions'] = LIVE | {'chat': LIVE['chat'] | {'keepUntil': '2020-01-01T00:00:00Z'}}  # Netlify does not know it
        self.assertNotEqual(d.plan(self.api, known, 'live')[0]['planSha256'], report['planSha256'])

    def test_missing_function(self):
        self.api.info['available_functions'].pop()
        with self.assertRaisesRegex(d.Refusal, 'a function is missing'):
            self.plan()

    @SMALL
    @patch.object(d, 'rendered', return_value={'/index.html': b'en'})
    def test_incomplete_render(self, *_):
        with self.assertRaisesRegex(d.Refusal, '/results_fixed.html'):
            self.plan('build')

    def test_no_unreviewed_settings(self):
        self.api.info['function_schedules'] = [{'name': 'chat', 'cron': '@hourly'}]
        with self.assertRaises(d.Refusal):
            self.plan()
        self.api.info['function_schedules'] = []
        for key, value in [('rg', 'eu-central-1'), ('m', 2048), ('im', 'stream'), ('p', 1), ('tr', {}), ('dn', 'x'), ('g', 'x')]:
            with self.subTest(key=key), patch.dict(self.api.info['available_functions'][0], {key: value}):
                with self.assertRaises(d.Refusal):
                    self.plan()

    @patch.object(d, 'PAGE_SIZE', 100)
    def test_short_page_does_not_end_the_inventory(self):
        pages = {1: LEGACY[:5], 2: LEGACY[5:]}

        class Short(ReadOnlyAPI):
            def request(self, path):
                if '/files?page=' not in path:
                    return super().request(path)
                page = int(path.split('page=')[1].split('&')[0])
                return [dict(id=p, path=p, site_id=d.SITE, deploy_id=DEPLOY, sha='f' * 40)
                        for p in pages.get(page, [])]

        self.assertEqual(set(d.inventory(Short(), DEPLOY)), set(LEGACY))

    def test_draft_and_publish_are_confirmed_by_their_context(self):
        for publish in (False, True):
            review, assets, zips = self.plan(publish=publish)
            context = 'production' if publish else 'deploy-preview'
            server = Server(review, context=context)
            result = d.send(server, self.known(), review, assets, zips, review['planSha256'])
            self.assertEqual((result['deploy'], result['published']), (NEW, publish))
            self.assertEqual(server.live, NEW if publish else DEPLOY)
            self.assertEqual([m for m, _ in server.writes], ['POST'] + ['PUT'] * 4)
            other = 'deploy-preview' if publish else 'production'
            for changes in ({'context': other}, {'published_at': 'now'}, {'draft': publish}, {'id': DEPLOY}):
                server = Server(review, **{'context': context, **changes})
                with self.subTest(publish=publish, changes=changes), self.assertRaises(d.Refusal):
                    d.send(server, self.known(), review, assets, zips, review['planSha256'])
                self.assertEqual([m for m, _ in server.writes], ['POST'])

    def test_a_draft_approval_never_publishes(self):
        draft, assets, zips = self.plan()
        release = self.plan(publish=True)[0]
        self.assertNotEqual(draft['planSha256'], release['planSha256'])
        server = Server(release, context='production')
        with self.assertRaises(d.Refusal):
            d.send(server, self.known(), release, assets, zips, draft['planSha256'])
        self.assertEqual(server.writes, [])

    def test_wrong_inventory_is_reported_after_the_upload(self):
        review, assets, zips = self.plan()
        server = Server(review, context='deploy-preview')
        server.lost = '/timeline.html'
        with self.assertRaisesRegex(d.Refusal, 'File digests differ'):
            d.send(server, self.known(), review, assets, zips, review['planSha256'])

    def overlay_dir(self, replace=None, delete=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        spec = dict(baseDeploy=DEPLOY, replace=replace or {}, delete=delete or {})
        (root / d.OVERLAY_METADATA).write_bytes(d.encoded(spec))
        return root

    def test_overlay_changes_only_existing_live_files(self):
        # An arbitrary byte change to an HTML file now needs separate review.
        root = self.overlay_dir({'/styles.css': 'f' * 40})
        with self.assertRaisesRegex(d.Refusal, 'Missing overlay replacement'):
            self.plan(patch=root)
        (root / 'styles.css').write_bytes(b'new')
        for known in ({}, {DEPLOY: '0' * 64}):  # no approval for this base, or one for other files
            with patch.dict(d.REVIEWED_FILES, known, clear=True), self.assertRaisesRegex(
                    d.Refusal, 'Unreviewed HTML or other file in overlay: /styles.css'):
                self.plan(patch=root)
        approval = {DEPLOY: d.sha256(d.encoded({'/styles.css': d.sha256(b'new')}))}
        approved = patch.dict(d.REVIEWED_FILES, approval)
        approved.start()
        self.addCleanup(approved.stop)
        with patch.dict(d.SITE_FILES, files={'/styles.css': d.file_digest(b'new')}):
            review, assets, _ = self.plan(patch=root)
        files = review['manifest']['files']
        self.assertEqual(set(files), set(LEGACY + MIP))
        self.assertEqual([p for p in LEGACY if files[p] != 'f' * 40], ['/styles.css'])
        self.assertEqual(assets, {'/styles.css': b'new'})
        self.assertEqual(review['replacements'], {'/styles.css': 'f' * 40})
        (root / 'unknown.html').write_bytes(b'x')
        with self.assertRaisesRegex(d.Refusal, 'Unlisted'):
            self.plan(patch=root)
        with self.assertRaisesRegex(d.Refusal, 'Empty'):
            self.plan(patch=self.overlay_dir())

    def test_reading_additions_are_bound_to_absence_bytes_and_plan(self):
        root = self.overlay_dir()
        meta = root / d.OVERLAY_METADATA
        data = b'<main>Reading</main>'
        spec = dict(json.loads(meta.read_bytes()), add={'/events.html': d.file_digest(data)})
        meta.write_bytes(d.encoded(spec))
        with self.assertRaises(d.Refusal):
            self.plan(patch=root)
        page = root / 'events.html'
        page.write_bytes(data)
        review, assets, _ = self.plan(patch=root)
        self.assertEqual(assets, {'/events.html': data})
        self.assertEqual(review['additions'], spec['add'])
        self.assertEqual(review['manifest']['files'], {**dict.fromkeys(LEGACY + MIP, 'f' * 40), **spec['add']})
        self.assertNotIn('additions', review['manifest'])
        signed = {k:v for k,v in review.items() if k not in ('planSha256', 'counts')}
        signed.pop('additions')
        self.assertNotEqual(review['planSha256'], d.sha256(d.encoded(signed)))
        for bad in [dict(spec, add=[]), dict(spec, baseDeploy=NEW), dict(spec, delete={'/timeline.html':'f'*40}),
                    dict(spec, replace={'/events.html':'f'*40})]:
            meta.write_bytes(d.encoded(bad))
            with self.assertRaises(d.Refusal):
                self.plan(patch=root)
        meta.write_bytes(d.encoded(spec))
        page.write_bytes(b'changed')
        with self.assertRaises(d.Refusal):
            self.plan(patch=root)
        page.write_bytes(data)
        self.api.paths.append('/events.html')
        with self.assertRaises(d.Refusal):
            self.plan(patch=root)

    def test_reading_files_carry_only_text_and_links(self):
        for path, good in [('/events.html', '<!doctype html><a href="timeline.html">x</a><a href="https://a.org/?q=1">y</a>'),
                           ('/events.html', '<script type="application/ld+json">{"name": "x", "citation": ["https://a.org/"]}</script>'
                            '<link rel="stylesheet" href="styles.css">'),
                           ('/meet.md', '[x](https://a.org/) <https://a.org/> <a@b.org> [m](mailto:a@b.org)')]:
            d.check_reading(path, good.encode())
        uuid = '1b4e28ba-2fa1-41d2-883f-0016d3cca427'  # invented
        private = [uuid, uuid.upper(), uuid.replace('-', '%2D'), 'fid', 'client_fid', 'aaFid', 'visitor-id', '| fid | x |',
                   # A percent sign before the name: decoding alone would eat its first letters.
                   '%1' + 'client_id', '%1' + 'browser_id', '%' + uuid, '&#37;' + uuid, '%2' + 'aaFid']
        html = ['<script>x</script>', '<script type="application/ld+json" src="x.js"></script>', '<form></form>', '<img src="x">',
                '<svg></svg>', '<p onclick="x">', '<p style="x">', '<meta http-equiv="refresh" content="0;url=https://a.org">',
                '<link rel="stylesheet" href="https://a.org/x.css">', '<link rel="stylesheet" href="//a.org/x.css">',
                '<a href="javascript:x">', '<a href="java&#10;script:x">', '<a href="data:text/html,x">', '<a href="vbscript:x">',
                '<a href="file:///etc/hosts">', '<a href="http://a.org/">', '<a href="//a.org/">',
                '<a href="/.netlify/functions/chat">', '<a href="/&#46;netlify/functions/chat">',
                '<a href="/%2Enetlify/functions/chat">', '<a href="/x" href="/y">', '<!-- x -->', 'client_id', 'a\u200bb', 'a&#8203;b', '',
                # Each of these is held by one rule only.
                '<link rel="stylesheet" href="///a.org/x.css">', '/.netlify/functions/chat', '/&#46;netlify/functions/chat',
                '<script src="x.js" type="application/ld+json">{}</script>', '<p src="x">', '<img>', '<p href="/x">',
                '<a href="">', '<a href>', '<a href="/.net&#10;lify/functions/chat">', '<a href="/.net&Tab;lify/functions/chat">', '<link href="styles.css">', '<link rel="alternate">', '<link rel="modulepreload" href="/x.js">',
                '<link rel="import" href="/x.html">', '<script type="application/ld+json">{"name": "x"}',
                *(f'<script type="application/ld+json">{data}</script>' for data in (
                    'x', '[]', '{"dataset": "x"}', '{"name": {"x": "y"}}', '{"citation": [1]}', '{"name": "x", "name": "y"}',
                    r'{"name": "\u0066id"}', r'{"name": "%2\u0061aFid"}', '{"citation": ["%' + uuid + '"]}')), *private]
        markdown = ['<script>', '</p>', '[x](javascript:x)', '[x](/.netlify/functions/chat)', '[x](file:///etc/hosts)',
                    '[x]: https://a.org/', 'browser_id', 'a\u202eb', 'a&#x202e;b', ' ',
                    *(mark + '[x]: https://a.org/' for mark in ('- ', '* ', '+ ', '> ', '1. ', '> - ')), '[a\\]b]: https://a.org/',
                    '[x](&#106;avascript:x)', '[x](java&#115;cript&#58;x)', '[x](&#47;.netlify&#47;functions&#47;chat)',
                    '[x](&#46;netlify/functions/chat)', '[x](&#37;2Enetlify/functions/chat)',
                    '<https://alpha-auriga.com/%2Enetlify/functions/chat>', '<https://>', '<https:///a.org>', '<https://a.org',
                    '[x](/.net&#9;lify/functions/chat)', '[x](/\\a.org/)', '[x]([](data:x)', '<a@b.org x=y>',
                    '![x](https://a.org/p.png)', '![x](/p.png)', '![x][y]', *private]
        for path, bad in [('/events.html', text) for text in html] + [('/llms.txt', text) for text in markdown]:
            with self.subTest(path=path, bad=bad), self.assertRaises(d.Refusal):
                d.check_reading(path, bad.encode())
        with self.assertRaises(d.Refusal):
            d.check_reading('/meet.md', b'\xff')
        with self.assertRaisesRegex(d.Refusal, r'U\+00AD .*/meet\.md, line 2'):
            d.check_reading('/meet.md', 'a\nb\u00adc'.encode())

    def test_no_markup_that_only_a_browser_sees(self):
        run = '<script>run()</script>'
        page = '<!doctype html><html lang="en"><head><title>T</title></head><body><main>{}</main></body></html>'
        d.check_reading('/events.html', page.format('<p>a &lt; b<br/>c</p><a href="https://a.org/%22%3Cb%3E%20c">x</a>').encode())
        for bad in (f'<title /><a href="https://a.org/</title>{run}">x</a>',  # a browser ignores the slash and reads a title
                    f'<title /><p class="</title>{run}">x</p>', '<p/>x', '<a href="https://a.org/"/>x',
                    # The comment start keeps the script open in a browser, up to the end tag in the attribute.
                    f'<script type="application/ld+json">{{"name": "<!--<script>"}}</script><p class="</script></script>{run}">x</p>',
                    f'<p class="{run}">x</p>', f'<p>x</p class="{run}">', '<title><b></title>', 'x</>',
                    *(f'<a href="https://a.org/{c}b">x</a>' for c in (' ', '&#32;', '<', '&lt;', '>', "'", '&quot;', '`', '&nbsp;'))):
            with self.subTest(bad=bad), self.assertRaises(d.Refusal):
                d.check_reading('/events.html', page.format(bad).encode())
        for bad in ('[x](https://a.org/"b)', '[x](https://a.org/<b)', '[x](https://a.org/&#32;b)', '<https://a.org/`b>'):
            with self.subTest(bad=bad), self.assertRaises(d.Refusal):
                d.check_reading('/meet.md', bad.encode())

    def test_overlay_checks_the_bytes_of_reading_files(self):
        root = self.overlay_dir()
        meta = root / d.OVERLAY_METADATA
        base = json.loads(meta.read_bytes())
        for data in (b'', b'<form></form>'):
            (root / 'meet.html').write_bytes(data)
            meta.write_bytes(d.encoded(dict(base, add={'/meet.html': d.file_digest(data)})))
            with self.subTest(data=data), self.assertRaisesRegex(d.Refusal, 'reading'):
                self.plan(patch=root)
        # A later update of a published reading page passes the same check.
        self.api.paths.append('/meet.html')
        meta.write_bytes(d.encoded(dict(base, replace={'/meet.html': 'f' * 40})))
        with self.assertRaisesRegex(d.Refusal, 'reading page'):
            self.plan(patch=root)

    def test_overlay_checks_every_kind_of_reading_file(self):
        # The introductions have a branch of their own, so the other pages and the text copies need their own proof.
        for path, bad in (('/events.html', b'<form action="https://example.org"></form>'), ('/de/timeline.md', b'![x](https://example.org/p.png)'),
                          ('/about.md', b'<script>run()</script>'), ('/llms.txt', b'<img src="https://example.org/p.png">')):
            for kind in ('add', 'replace'):
                live = {'/index.html': 'e' * 40}
                spec = dict(baseDeploy=DEPLOY, replace={}, delete={})
                if kind == 'add':
                    spec['add'] = {path: d.file_digest(bad)}
                else:
                    live[path] = 'f' * 40
                    spec['replace'] = {path: 'f' * 40}
                root = self.overlay_dir()
                (root / d.OVERLAY_METADATA).write_bytes(d.encoded(spec))
                (root / path[1:]).parent.mkdir(exist_ok=True)
                (root / path[1:]).write_bytes(bad)
                with self.subTest(path=path, kind=kind), self.assertRaisesRegex(d.Refusal, 'reading|Markdown|Markup|Unsafe|HTML'):
                    d.overlay(root, DEPLOY, live)

    def test_additions_are_not_an_arbitrary_upload_channel(self):
        for name in ('_headers', 'index.html', 'results_fixed.html', 'new.js', 'survey.html',
                     'data.json', 'de/chat.html', 'en/events.html', 'labs/market-intelligence-pulse/index.md'):
            with self.subTest(name=name):
                root = self.overlay_dir()
                page = root / name
                page.parent.mkdir(parents=True, exist_ok=True)
                page.write_bytes(b'new')
                meta = root / d.OVERLAY_METADATA
                spec = dict(json.loads(meta.read_bytes()), add={'/' + name: d.file_digest(b'new')})
                meta.write_bytes(d.encoded(spec))
                with self.assertRaises(d.Refusal):
                    self.plan(patch=root)

    def test_stale_overlay_or_bad_metadata_is_rejected(self):
        root = self.overlay_dir({'/timeline.html': 'f' * 40})
        (root / 'timeline.html').write_bytes(b'new')
        meta = root / d.OVERLAY_METADATA
        valid = json.loads(meta.read_bytes())
        meta.unlink()
        with self.assertRaises(d.Refusal):
            self.plan(patch=root)
        for bad in [dict(valid, baseDeploy=NEW), dict(valid, replace={'/timeline.html':'0'*40}),
                    dict(valid, replace={'/new.html':'f'*40}), dict(valid, delete=valid['replace']),
                    dict(valid, extra={}), dict(valid, delete=[]), dict(valid, delete={'/../x':'f'*40})]:
            meta.write_bytes(d.encoded(bad))
            with self.subTest(bad=bad), self.assertRaises(d.Refusal):
                self.plan(patch=root)
        for raw in ['{', '{"delete":{},"delete":{}}']:
            meta.write_text(raw)
            with self.assertRaises(d.Refusal):
                self.plan(patch=root)
        meta.write_bytes(d.encoded(valid))
        (root / 'link').symlink_to(meta)
        with self.assertRaisesRegex(d.Refusal, 'Symlink'):
            self.plan(patch=root)

    def test_approved_deletion_is_fingerprinted_not_uploaded(self):
        deletion = {'/results_fixed.html': 'f' * 40}
        root = self.overlay_dir(delete=deletion)
        review, assets, zips = self.plan(patch=root)
        self.assertEqual(review['deletions'], deletion)
        self.assertEqual(set(review['manifest']['files']), set(LEGACY + MIP) - deletion.keys())
        self.assertNotIn('deletions', review['manifest'])
        self.assertEqual(assets, {})
        signed = {k:v for k,v in review.items() if k not in ('planSha256', 'counts')}
        self.assertEqual(review['planSha256'], d.sha256(d.encoded(signed)))
        signed['deletions'] = {}
        self.assertNotEqual(review['planSha256'], d.sha256(d.encoded(signed)))
        server = Server(review, context='deploy-preview', required=[])
        d.send(server, self.known(), review, assets, zips, review['planSha256'])
        self.api.paths.remove('/results_fixed.html')
        self.assertNotIn('/results_fixed.html', self.plan()[0]['manifest']['files'])
        with self.assertRaises(d.Refusal):
            self.plan(patch=root)

    def test_deletion_must_exactly_match_missing_paths_and_digests(self):
        live = {p:'f'*40 for p in LEGACY}
        deletion = {'/results_fixed.html':'f'*40}
        for missing,allowed in [([], deletion), (list(deletion), {}),
                                (list(deletion), {'/results_fixed.html':'a'*40}),
                                (list(deletion)+['/timeline.html'], deletion)]:
            files = {p:v for p,v in live.items() if p not in missing}
            with self.subTest(missing=missing,allowed=allowed), self.assertRaises(d.Refusal):
                d.preserve(live, files, allowed)
        for p in ('/index.html', '/unknown.html', PREFIX+'index.html', '/netlify.toml'):
            with self.subTest(path=p), self.assertRaises(d.Refusal):
                self.plan(patch=self.overlay_dir(delete={p:'f'*40}))
        with self.assertRaises(d.Refusal):
            self.plan(patch=self.overlay_dir(delete={'/results_fixed.html':'a'*40}))

    @patch.object(d.time, 'sleep')
    def test_production_publication_waits_for_control_plane(self, sleep):
        review, assets, zips = self.plan(publish=True)
        server = Server(review, context='production')
        with patch.object(d, 'published', side_effect=[DEPLOY, DEPLOY, NEW, NEW]):
            self.assertTrue(d.send(server, self.known(), review, assets, zips, review['planSha256'])['published'])
        sleep.assert_called_once_with(d.wait('deployPause'))
        with patch.dict(d.SETTINGS['times'], deployWait='0s'), patch.object(d, 'published', return_value=DEPLOY):
            with self.assertRaisesRegex(d.Refusal, 'not confirmed'):
                d.wait_for_publication(server, NEW, DEPLOY)
        with patch.object(d, 'published', return_value='c'*24), self.assertRaisesRegex(d.Refusal, 'Unexpected'):
            d.wait_for_publication(server, NEW, DEPLOY)

    def test_lost_reply_reports_live_deploy_and_never_retries(self):
        review, assets, zips = self.plan(publish=True)
        for stage in ('POST', 'last PUT', 'inventory', 'unreadable'):
            server = Server(review, context='production')
            original = server.request

            def fail(path, method='GET', body=None):
                if stage == 'unreadable' and server.live == NEW:
                    raise OSError('private')
                reply = original(path, method, body)
                if ((stage == 'POST' and method == 'POST') or
                        (stage == 'last PUT' and method == 'PUT' and len(server.writes) == 5)):
                    raise OSError('private')
                return reply

            server.request = fail
            if stage == 'inventory':
                server.lost = '/timeline.html'
            out = io.StringIO()
            with self.subTest(stage=stage), redirect_stderr(out), self.assertRaises((OSError,d.Refusal)):
                d.send(server, self.known(), review, assets, zips, review['planSha256'])
            expected = 'unknown' if stage == 'unreadable' else server.live
            self.assertIn('Published deploy now: '+expected, out.getvalue())
            self.assertNotIn('private', out.getvalue())
            self.assertEqual(sum(m == 'POST' for m,_ in server.writes), 1)

    def test_rollback_error_reports_live_deploy(self):
        server = Server(self.plan()[0])
        server.live = NEW
        out = io.StringIO()
        with patch.object(d, 'wait_for_publication', side_effect=OSError()), redirect_stderr(out), self.assertRaises(OSError):
            d.rollback(server, self.known(), DEPLOY, NEW)
        self.assertIn('Published deploy now: '+DEPLOY, out.getvalue())

    def test_only_mode_specific_options_are_accepted(self):
        confirm = ['--confirm-plan', '0'*64, '--host', 'file']
        rollback = ['rollback','--to',DEPLOY,'--expect',NEW,'--host','file']
        self.assertEqual(d.parse_args([*rollback, '--back-despite', 'chat']).back_despite, 'chat')
        valid = [['plan','--overlay','dir','--for-publish','--host','file'],
                 ['draft',*confirm],['publish',*confirm],rollback]
        for args in valid:
            self.assertEqual(d.parse_args(args).mode,args[0])
        bad = [['plan',*confirm],['plan'],['publish',*confirm,'--back-despite','chat'],['draft'],['publish'],['rollback'],['rollback','--to',DEPLOY],
               ['plan','--host','file','--source','build','--overlay','dir'],['plan','--host','file','--without-mip'],['plan','--host','file','--for-pub']]
        for opt in (['--overlay','dir'],['--source','live'],['--for-publish'],confirm):
            bad.append(rollback+opt)
        for args in valid[:3]:
            bad.append(args+['--to',DEPLOY])
        bad.extend([args+['--for-publish'] for args in valid[1:3]])
        for args in bad:
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                d.parse_args(args)

    def released(self, **changes):
        """A live site with every reviewed style, script and search index, and the values of the repository."""
        files = {p: 'f' * 40 for p in LEGACY + MIP} | REVIEWED['files'] | REVIEWED['kept'] | changes
        request = self.api.request

        def answer(path):
            if '/files?page=' not in path:
                return request(path)
            page = int(path.split('page=')[1].split('&')[0])
            listed = sorted(p for p in files if files[p])
            return [dict(id=p, path=p, site_id=d.SITE, deploy_id=DEPLOY, sha=files[p]) for p in listed[(page - 1) * d.PAGE_SIZE:page * d.PAGE_SIZE]]
        both = contextlib.ExitStack()
        both.enter_context(patch.object(self.api, 'request', answer))
        both.enter_context(patch.object(d, 'SITE_FILES', REVIEWED))
        return both

    def test_every_style_script_and_search_index_is_reviewed(self):
        pinned = REVIEWED['files']
        self.assertLessEqual({*d.SEARCH_PATHS, '/chatbot.js', '/survey.js', '/discussion.js', '/meta.js', '/helpers.js', '/de/chatbot.js', '/choices-utils.js'},
                             pinned.keys())
        self.assertFalse(pinned.keys() & (d.reading_scripts(d.READING_SHELL).keys() | d.COLLECTION_FILES.keys() | REVIEWED['kept'].keys()))
        every = pinned | REVIEWED['kept']
        with self.released():
            self.assertLessEqual(every.items(), self.plan()[0]['manifest']['files'].items())
        for path in every:
            with self.subTest(path=path), self.released(**{path: 'a' * 40}), self.assertRaisesRegex(d.Refusal, f'Changed site file .*: {re.escape(path)}$'):
                self.plan()
            with self.subTest(missing=path), self.released(**{path: None}), self.assertRaisesRegex(d.Refusal, f'Missing site file: {re.escape(path)}$'):
                self.plan()

    def test_no_page_switches_the_check_of_the_files_off(self):
        """The check once counted only for a site with the projects page. Now: the page missing before, afterwards, and both."""
        page = '/projects.html'
        for name, live, deleted in (('before and afterwards', None, {}), ('afterwards', 'f' * 40, {page: 'f' * 40}), ('at no time', 'f' * 40, {})):
            with self.subTest(missing=name), self.released(**{page: live, '/survey.js': 'a' * 40}), self.assertRaisesRegex(d.Refusal, 'Changed site file .*/survey.js'):
                self.plan(patch=self.overlay_dir(delete=deleted) if deleted else None)
        # Before, but not afterwards: a build brings it.
        with self.released(**{page: None, '/survey.js': 'a' * 40}), patch.object(d, 'rendered', return_value={page: b'new'}):
            with self.assertRaisesRegex(d.Refusal, 'Changed site file .*/survey.js'):
                self.plan('build')

    def test_a_build_and_an_overlay_cannot_change_a_reviewed_file(self):
        with self.released():
            for path in ('/search.json', '/survey.js', *list(REVIEWED['kept'])[:1]):
                page = {p: b'new' for p in LEGACY if p.endswith('.html')} | {path: b'other'}
                with self.subTest(path=path), patch.object(d, 'rendered', return_value=page), self.assertRaisesRegex(d.Refusal, 'Changed site file'):
                    self.plan('build')
            root = self.overlay_dir({'/survey.js': REVIEWED['files']['/survey.js']})
            (root / 'survey.js').write_bytes(b'new')
            approval = {DEPLOY: d.sha256(d.encoded({'/survey.js': d.sha256(b'new')}))}
            with patch.dict(d.REVIEWED_FILES, approval), self.assertRaisesRegex(d.Refusal, 'Changed site file'):
                self.plan(patch=root)

    @SMALL
    def test_a_build_brings_its_own_files(self):
        self.api.paths = self.api.paths + ['/app.js', '/image.png']
        page = {p: b'new' for p in LEGACY if p.endswith('.html')}
        own, live = {'/app.js': b'code'}, {'/app.js': 'f' * 40}
        code = {'/app.js': d.file_digest(b'code')}
        kept = OLD['kept'] | {'/image.png': 'f' * 40}

        def build(files, listed, stays):
            with patch.object(d, 'rendered', return_value=files), patch.object(d, 'SITE_FILES', {'files': listed, 'kept': stays}):
                return self.plan('build')[0]['manifest']['files']
        self.assertEqual(build(page | own, code, kept)['/app.js'], code['/app.js'])
        for name, files, listed, stays, reason in (
                ('only the live file has it', page, live, kept, 'Missing site file in the build: /app.js'),
                ('a live file that nobody names', page | own, code, OLD['kept'], 'Missing live paths in the build: /image.png'),
                ('a new style', page | own | {'/new.css': b'a {}'}, code, kept, 'without a review: /new.css'),
                ('a new script', page | own | {'/lib/new.mjs': b'1'}, code, kept, 'without a review: /lib/new.mjs'),
                ('a new search index', page | own | {'/search.json': b'[]'}, code, kept, 'without a review: /search.json'),
                ('a search index of a third language', page | own | {'/fr/search.json': b'[]'}, code, kept, 'without a review: /fr/search.json'),
                ('a search index somewhere else', page | own | {'/data/x/search.json': b'[]'}, code, kept, 'without a review: /data/x/search.json'),
                ('an old address that is written again', page | own | {'/image.png': b'x'}, code, kept | {'/image.png': d.file_digest(b'x')}, 'written again: /image.png')):
            with self.subTest(name), self.assertRaisesRegex(d.Refusal, reason):
                build(files, listed, stays)
        for part, value in (('READING_SHELL', {'/meet.html': 'x'}), ('COLLECTION_ROOTS', {'/events.html': 'x'})):
            with self.subTest(part), patch.object(d, part, value), self.assertRaisesRegex(d.Refusal, f'Missing reading page.*: {list(value)[0]}'):
                build(page | own, code, kept)
        with patch.object(d, 'COLLECTION_FILES', {'/assets/x.css': 'f' * 40}), self.assertRaisesRegex(d.Refusal, 'in the build: /assets/x.css'):
            build(page | own, code, kept)

    def test_an_overlay_cannot_bring_a_script_without_a_review(self):
        with self.released(**{'/old.js': 'f' * 40}):
            root = self.overlay_dir({'/old.js': 'f' * 40})
            (root / 'old.js').write_bytes(b'new')
            approval = {DEPLOY: d.sha256(d.encoded({'/old.js': d.sha256(b'new')}))}
            with patch.dict(d.REVIEWED_FILES, approval), self.assertRaisesRegex(d.Refusal, 'without a review: /old.js'):
                self.plan(patch=root)

    def test_the_list_of_reviewed_files_cannot_be_empty(self):
        folder = d.ROOT / 'configuration'
        for name, key in (('site-files', 'files'), ('page-shells', 'scripts'), ('page-shells', 'reading')):
            whole = json.loads((folder / f'{name}.json').read_text())
            with self.subTest(name=name, key=key), tempfile.TemporaryDirectory() as tmp:
                file = Path(tmp) / 'values.json'
                (Path(tmp) / whole['$schema']).write_text((folder / whole['$schema']).read_text())
                for value, reason in (({}, 'Too few entries'), (None, 'must be of type')):
                    file.write_text(json.dumps(whole | {key: value}))
                    with self.assertRaisesRegex(ValueError, reason):
                        d.settings.load(file)

    @SMALL
    def test_the_market_reports_stay_as_they_are(self):
        """A new report of cmd/sitepub and its shared files survive an overlay and a website build."""
        extra = {PREFIX + 'reports/2026/12/28/index.html', '/shared/0123456789abcdef/styles.css'}
        self.api.paths = self.api.paths + sorted(extra)
        page = {p: b'new' for p in LEGACY if p.endswith('.html')}
        with patch.object(d, 'rendered', return_value=page):
            build = self.plan('build')[0]['manifest']['files']
        for files in (self.plan()[0]['manifest']['files'], build):
            self.assertEqual({p: files.get(p) for p in extra | set(MIP)}, {p: 'f' * 40 for p in extra | set(MIP)})
        self.assertEqual(build['/index.html'], d.file_digest(b'new'))

    def test_rollback_names_the_tool_of_a_deploy(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            other = 'c' * 24
            d.note(state, 'publish', 'live', deploy=NEW, previous=DEPLOY)
            d.check_owner(state, NEW, DEPLOY)
            with self.assertRaisesRegex(d.Refusal, f'does not name the program that made {DEPLOY}'):
                d.check_owner(state, DEPLOY, NEW)
            self.entry(state, 'pageTool', other, 'live')
            # A person who accepts a deploy does not become its maker.
            self.entry(state, 'overlayTool', other, 'accepted', 'resolve')
            with self.assertRaisesRegex(d.Refusal, f'{other} belongs to sitepub; use the rollback of sitepub'):
                d.check_owner(state, NEW, other)

    def test_an_own_release_on_one_of_the_other_tool_can_be_taken_back(self):
        other = 'c' * 24
        names = d.SETTINGS['state']
        for late, refused in ((False, False), (True, True)):
            with self.subTest(late=late), tempfile.TemporaryDirectory() as tmp:
                state = Path(tmp)
                self.entry(state, 'pageTool', other, 'live')
                for result in ('created', 'live'):
                    d.note(state, 'publish', result, deploy=NEW, previous=other)
                if late:  # sitepub published on top: this release would be lost
                    self.entry(state, 'pageTool', 'd' * 24, 'live')
                    with self.assertRaisesRegex(d.Refusal, 'would remove releases of sitepub'):
                        d.check_owner(state, NEW, other)
                    continue
                d.check_state({'state': str(state)}, False, NEW, 'rollback')
                d.check_owner(state, NEW, other)
                d.note(state, 'rollback', 'rolled-back', deploy=NEW, previous=other)
                states = {(entry['tool'], entry.get('deploy')): entry['state'] for entry in d.operations(d.journal(state)) if entry['action'] == 'publish'}
                self.assertEqual(states, {(names['pageTool'], other): 'live', (names['overlayTool'], NEW): 'rolled-back'})
                d.check_state({'state': str(state)}, False, other, 'publish')
                with self.assertRaisesRegex(d.Refusal, 'belongs to sitepub'):  # never the release of the other tool itself
                    d.check_owner(state, other, NEW)

    def test_the_deploy_that_comes_back_was_replaced(self):
        other, another = 'c' * 24, 'd' * 24
        for replaced, target, refused in ((another, another, None), (other, another, f'{another} belongs to sitepub')):
            with self.subTest(replaced=replaced, target=target):
                computer = Computer(self)
                state, host = computer.state, computer.file
                state.mkdir(mode=0o700)
                self.entry(state, 'pageTool', target, 'live')
                for result in ('created', 'live'):
                    d.note(state, 'publish', result, deploy=NEW, previous=replaced)
                if not refused:
                    computer.keep(FILES, target)
                server = self.target(NEW, target)
                with (patch.object(d, 'Netlify', return_value=server), patch.object(d.time, 'sleep'), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()),
                      patch('sys.argv', ['deploy.py', 'rollback', '--to', target, '--expect', NEW, '--host', str(host)])):
                    if refused:
                        with self.assertRaisesRegex(d.Refusal, refused):
                            d.main()
                    else:
                        d.main()
                self.assertEqual((server.live, len(server.writes)), (NEW, 0) if refused else (target, 1))

    def entry(self, state, tool, deploy, result, action='publish', **fields):
        if result in ('started', 'created') or action == 'rollback':  # both programs always write it
            fields = {'previous': DEPLOY} | fields
        if result == 'created':
            deploy = deploy or NEW
        with patch.dict(d.SETTINGS['state'], overlayTool=d.SETTINGS['state'][tool]):
            d.note(state, action, result, **({'deploy': deploy} if deploy else {}), **fields)

    def target(self, live, target):
        """A server with this live deploy and an older one with the usual files."""
        server = Server(self.plan()[0])
        server.live, original = live, server.request

        def request(path, *rest):
            if path == '/deploys/' + target:
                return dict(server.info, id=target, context='production')
            if path.startswith(f'/deploys/{target}/files?page='):
                return [dict(file, deploy_id=target) for file in original(path.replace(target, DEPLOY), *rest)]
            return original(path, *rest)
        server.request = request
        return server

    def rollback(self, host, live, target):
        server = self.target(live, target)
        with (patch.object(d, 'Netlify', return_value=server), patch.object(d.time, 'sleep'), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()),
              patch('sys.argv', ['deploy.py', 'rollback', '--to', target, '--expect', live, '--host', str(host)])):
            try:
                d.main()
            finally:
                self.assertEqual(len(server.writes), int(server.live == target))
        return server.live

    def test_no_rollback_without_a_journal_that_names_the_live_release(self):
        projects, literature = '6b30f253f6d9115dd3fed688', '6b3158c8bf560f97d6f9bf12'  # 2026-12-27, both by sitepub
        old, older = BEFORE_JOURNAL[-2], BEFORE_JOURNAL[-3]
        for name, lines, live, target, refused in (
                ('no directory', None, literature, projects, 'journal is missing or empty'),
                ('no journal', [], literature, projects, 'journal is missing or empty'),
                ('an empty journal', [''], literature, projects, 'journal is missing or empty'),
                ('no directory, old release', None, old, older, 'journal is missing or empty'),
                ('another journal', [('pageTool', 'e' * 24, {})], literature, projects, f'does not name the program that made {literature}'),
                ('the maker, but not what it replaced', [('overlayTool', literature, {})], literature, projects, f'does not say what {literature} replaced'),
                ('a person accepted it', [('overlayTool', literature, {'action': 'resolve', 'result': 'accepted'})], literature, projects, 'does not say what'),
                ('an unknown target', [('overlayTool', NEW, {'previous': literature})], NEW, projects, f'does not name the program that made {projects}'),
                ('both lines', [('pageTool', literature, {}), ('overlayTool', NEW, {'previous': literature})], NEW, literature, None),
                # The journal began on 2026-12-26. Nobody has kept a state of an older release, so none of them is a way back.
                *((f'a release from before the journal: {deploy}', [('pageTool', 'e' * 24, {'result': 'failed'})], deploy, older if deploy != older else old, f'does not name the program that made {deploy}')
                  for deploy in BEFORE_JOURNAL)):
            with self.subTest(name):
                computer = Computer(self)
                state, host = computer.state, computer.file
                if lines is not None:
                    state.mkdir(mode=0o700)
                for line in lines or ():
                    if line:
                        tool, deploy, fields = line
                        fields = dict(fields)
                        self.entry(state, tool, deploy, fields.pop('result', 'live'), fields.pop('action', 'publish'), **fields)
                    else:
                        (state / d.SETTINGS['state']['journal']).write_text('\n')
                if refused:
                    with self.assertRaisesRegex(d.Refusal, refused):
                        self.rollback(host, live, target)
                    self.assertEqual(state.exists(), lines is not None)  # a wrong path stays as it is
                else:
                    with self.assertRaisesRegex(d.Refusal, f'no kept state of deploy {target}'):  # the lists alone are no way back
                        self.rollback(host, live, target)
                    computer.keep(FILES, target)
                    self.assertEqual(self.rollback(host, live, target), target)

    def test_the_releases_from_before_the_journal_are_recorded_ones_of_this_tool(self):
        text = (d.ROOT / 'releases/README.md').read_text()
        for deploy in BEFORE_JOURNAL:
            record = text.split(f'as deploy `{deploy}`.')[1].split('\nRelease `')[0]
            self.assertNotIn('cmd/sitepub', record)
            self.assertLess(re.search(rf'is live since (\S+ \S+) CET as deploy `{deploy}`', text)[1], '2026-12-26 15:26')  # the merge that brought the journal

    def test_a_release_is_bound_to_the_deploy_that_it_was_reviewed_for(self):
        confirm = ['--confirm-plan', '0' * 64, '--host', 'file']
        for args in (['plan', '--host', 'file'], ['draft', *confirm], ['publish', *confirm]):
            with self.subTest(args=args[0]), redirect_stderr(io.StringIO()) as out, self.assertRaises(SystemExit):
                d.parse_args([*args, '--source', 'build'])
            self.assertIn('--source build needs --expect', out.getvalue())
            self.assertEqual(d.parse_args([*args, '--source', 'build', '--expect', DEPLOY]).expect, DEPLOY)
            self.assertIsNone(d.parse_args(args).expect)
        computer = Computer(self)
        host = computer.file
        computer.keep(FILES)
        for publish, mode in ((False, 'plan'), (False, 'draft'), (True, 'publish')):
            review = self.plan(publish=publish)[0]
            given = ['--host', str(host)] + ([] if mode == 'plan' else ['--confirm-plan', review['planSha256']])
            for expect, refused in ((NEW, True), (DEPLOY, False)):
                server = Server(review, context='production' if publish else 'deploy-preview')
                with (self.subTest(mode=mode, expect=expect), patch.object(d, 'Netlify', return_value=server), redirect_stderr(io.StringIO()),
                      redirect_stdout(io.StringIO()), patch('sys.argv', ['deploy.py', mode, *given, '--expect', expect])):
                    if refused:
                        with self.assertRaisesRegex(d.Refusal, f'{DEPLOY} is live, not {NEW}'):
                            d.main()
                        self.assertEqual(server.writes, [])
                    else:
                        d.main()

    def test_no_rollback_across_a_release_of_the_other_tool(self):
        other = 'c' * 24
        for result, action, lost in (('live', 'publish', True), ('created', 'publish', True), ('unclear', 'publish', True),
                                     ('rolled-back', 'rollback', False), ('abandoned', 'publish', False)):
            with self.subTest(result=result), tempfile.TemporaryDirectory() as tmp:
                state = Path(tmp)
                self.entry(state, 'overlayTool', DEPLOY, 'live')
                self.entry(state, 'pageTool', other, 'created' if action == 'publish' else 'live')
                self.entry(state, 'pageTool', other, result, action)
                self.entry(state, 'overlayTool', NEW, 'live', previous=other)
                if lost:
                    with self.assertRaisesRegex(d.Refusal, f'would remove releases of sitepub: {other}'):
                        d.check_owner(state, NEW, DEPLOY)
                else:
                    d.check_owner(state, NEW, DEPLOY)
        with tempfile.TemporaryDirectory() as tmp:  # a target from before the journal
            self.entry(Path(tmp), 'pageTool', other, 'live')
            self.entry(Path(tmp), 'overlayTool', NEW, 'live', previous=other)
            with self.assertRaisesRegex(d.Refusal, f'does not name the program that made {DEPLOY}'):
                d.check_owner(Path(tmp), NEW, DEPLOY)

    def test_an_open_entry_or_the_stop_file_blocks_every_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            d.check_state({'state': str(state)}, False, DEPLOY, 'publish')
            for tool, hint in (('pageTool', 'The last publish of sitepub .* let a run of it .* use its rollback or resolve'), ('overlayTool', 'The last publish of this tool .* run resolve, or rollback')):
                for result in ('started', 'created'):
                    self.entry(state, tool, None, result)
                    for despite in (False, True):
                        with self.subTest(tool=tool, result=result), self.assertRaisesRegex(d.Refusal, hint):
                            d.check_state({'state': str(state)}, despite, DEPLOY, 'publish')
                    self.entry(state, tool, NEW, 'live')
                    d.check_state({'state': str(state)}, False, DEPLOY, 'publish')
            self.entry(state, 'pageTool', None, 'started', 'draft')  # a draft changes nothing
            d.check_state({'state': str(state)}, False, DEPLOY, 'publish')
            (state / d.SETTINGS['state']['stop']).symlink_to(state / 'nowhere')
            with self.assertRaisesRegex(d.Refusal, 'STOP is set'):
                d.check_state({'state': str(state)}, False, DEPLOY, 'publish')
            d.check_state({'state': str(state)}, True, DEPLOY, 'publish')

    def test_commands_respect_the_state(self):
        computer = Computer(self)
        state, host = computer.state, computer.file
        computer.keep(FILES)
        review = self.plan(publish=True)[0]
        server = Server(review, context='production')

        def run(*args):
            with (patch.object(d, 'Netlify', return_value=server), patch('sys.argv', ['deploy.py', *args, '--host', str(host)]),
                  redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()) as out):
                d.main()
            return out.getvalue()
        publish = ('publish', '--confirm-plan', review['planSha256'])
        resolve = ('resolve', '--live', DEPLOY)
        with self.assertRaisesRegex(d.Refusal, 'Nothing is open'):
            run(*resolve)
        d.note(state, 'publish', 'started', previous=DEPLOY)
        with self.assertRaisesRegex(d.Refusal, 'run resolve'):
            run(*publish)
        with self.assertRaisesRegex(d.Refusal, f'{DEPLOY} is live, not {NEW}'):
            run('resolve', '--live', NEW)
        with self.assertRaisesRegex(d.Refusal, 'can still have an effect'):
            run(*resolve)
        with patch.dict(d.SETTINGS['times'], unclearWait='0s'):
            self.assertIn(DEPLOY, run(*resolve))
        (state / 'STOP').write_text('x')
        with self.assertRaisesRegex(d.Refusal, 'STOP is set'):
            run(*publish)
        self.assertEqual(server.writes, [])
        self.assertIn(NEW, run(*publish, '--despite-stop'))

    def test_after_the_first_write_every_error_leaves_the_entry_open(self):
        """TestStates of cmd/sitepub has the lost answers. Here: Ctrl-C, errors before a write, and drafts."""
        for stage, error, mode, states, stopped in (
                ('POST', KeyboardInterrupt, 'publish', ['started'], True),
                ('PUT', KeyboardInterrupt, 'publish', ['started', 'created'], True),
                ('PUT', OSError, 'publish', ['started', 'created'], True),
                ('before', OSError, 'publish', ['started', 'failed'], False),
                ('PUT', OSError, 'draft', ['started', 'created', 'failed'], False),
                ('POST', KeyboardInterrupt, 'draft', ['started', 'failed'], False)):
            with self.subTest(stage=stage, error=error.__name__, mode=mode), tempfile.TemporaryDirectory() as tmp:
                state = Path(tmp)
                review, assets, zips = self.plan(publish=mode == 'publish')
                server = Server(review, context='production' if mode == 'publish' else 'deploy-preview')
                original = server.request

                def fail(path, method='GET', body=None):
                    if method == stage or stage == 'before':
                        raise error()
                    return original(path, method, body)

                server.request = fail
                with redirect_stderr(io.StringIO()), self.assertRaises(error):
                    with d.recorded(state, mode, previous=DEPLOY) as entry:
                        d.send(server, self.known(), review, assets, zips, review['planSha256'], entry)
                lines = d.journal(state)
                self.assertEqual([line['state'] for line in lines], states)
                self.assertEqual([line.get('deploy') for line in lines if line['state'] == 'created'], [NEW] * states.count('created'))
                self.assertEqual((state / d.SETTINGS['state']['stop']).exists(), stopped)
                self.assertEqual(bool(d.open_entry(lines, 'tools/deploy.py')), stopped)

    def test_nothing_builds_on_a_deploy_in_doubt(self):
        for tool, mode, allowed in (('pageTool', 'publish', False), ('pageTool', 'draft', False), ('overlayTool', 'publish', False),
                                    ('overlayTool', 'draft', False), ('overlayTool', 'rollback', True), ('pageTool', 'rollback', False)):
            for despite in (False, True):
                with self.subTest(tool=tool, mode=mode, despite=despite), tempfile.TemporaryDirectory() as tmp:
                    state = Path(tmp)
                    self.entry(state, tool, NEW, 'started')
                    self.entry(state, tool, NEW, 'unclear')
                    if not allowed:  # it does not matter which deploy is live
                        with self.assertRaisesRegex(d.Refusal, 'is in doubt'):
                            d.check_state({'state': str(state)}, despite, DEPLOY, mode)
                    if allowed:
                        d.check_state({'state': str(state)}, despite, NEW, mode)
                        continue
                    with self.assertRaisesRegex(d.Refusal, 'is in doubt since a publish of ' + d.SETTINGS['state'][tool]):
                        d.check_state({'state': str(state)}, despite, NEW, mode)
                    if tool == 'pageTool':
                        with self.assertRaisesRegex(d.Refusal, 'since a publish of sitepub; resolve it there'):
                            d.resolve(None, {'state': tmp}, NEW, NEW, False, (), False, False, False, False)
                    self.entry(state, tool, NEW, 'accepted', 'resolve')
                    d.check_state({'state': str(state)}, despite, NEW, mode)

    def test_a_text_does_not_hide_the_doubt(self):
        """Only a rollback reads the kept states for its words, and if it cannot, the doubt is still the message."""
        computer = Computer(self)
        computer.keep(FILES)
        host = {'state': str(computer.state)}
        self.entry(computer.state, 'pageTool', NEW, 'started')
        self.entry(computer.state, 'pageTool', NEW, 'unclear')
        for mode, live in (('plan', DEPLOY), ('plan', ''), ('publish', DEPLOY), ('draft', DEPLOY)):
            with self.subTest(mode=mode, live=live), patch.object(d, 'knowledge', side_effect=AssertionError), self.assertRaisesRegex(d.Refusal, 'is in doubt since a publish of sitepub') as caught:
                d.check_state(host, True, live, mode)
            self.assertEqual(f'{live} is live; ' in str(caught.exception), bool(live))
            self.assertNotIn(';  is', str(caught.exception))
        for error in (OSError(errno.EIO, 'Input/output error'), PermissionError(errno.EPERM, 'Operation not permitted')):
            with self.subTest(error=error), patch.object(kept.Known, 'read', side_effect=error), self.assertRaisesRegex(d.Refusal, 'is in doubt since a publish of sitepub.* cannot be read') as caught:
                d.check_state(host, True, DEPLOY, 'rollback')
            self.assertNotIn('--live', str(caught.exception))
        with self.assertRaisesRegex(d.Refusal, f'then use sitepub resolve --live {DEPLOY}$'):
            d.check_state(host, True, DEPLOY, 'rollback')

    def test_an_open_rollback_is_settled_first(self):
        for live, wait, result, message in ((NEW, '1h', None, 'can still have an effect'), (NEW, '0s', 'abandoned', None),
                                            (DEPLOY, '1h', 'rolled-back', None), ('c' * 24, '1h', 'unclear', 'c' * 24 + ' is live')):
            with self.subTest(live=live, wait=wait), patch.dict(d.SETTINGS['times'], unclearWait=wait):
                computer = Computer(self)
                state, server = computer.state, Server(self.plan()[0])
                computer.keep(FILES)
                server.live = live
                self.entry(state, 'overlayTool', NEW, 'created')
                d.note(state, 'rollback', 'started', deploy=NEW, previous=DEPLOY)
                if message:
                    with self.assertRaisesRegex(d.Refusal, message):
                        d.settle_rollback(server, computer.host, live)
                else:
                    self.assertIs(d.settle_rollback(server, computer.host, live), result == 'rolled-back')
                self.assertEqual(d.journal(state)[-1]['state'], result or 'started')
                self.assertEqual((state / d.SETTINGS['state']['stop']).exists(), result == 'unclear')
                still_open = d.open_entry(d.journal(state), 'tools/deploy.py')
                self.assertEqual(still_open and still_open['action'], {'abandoned': 'publish', 'unclear': 'publish', None: 'rollback'}.get(result))

    def test_private_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            host, link, whole = Path(tmp) / 'host.json', Path(tmp) / 'link.json', self.computer.host
            host.write_text(json.dumps(whole))
            host.chmod(0o640)
            with self.assertRaisesRegex(d.Refusal, 'only its owner'):
                d.host_file(host)
            host.chmod(0o600)
            self.assertEqual(d.host_file(host), whole)
            link.symlink_to(host)
            with self.assertRaisesRegex(d.Refusal, 'Cannot open the private file'):
                d.host_file(link)
            for text, reason in ((json.dumps(whole | {'x': 1}), 'Unknown key: host.x'), (json.dumps({k: v for k, v in whole.items() if k != 'secret'}), 'Missing key: host.secret'),
                                 (json.dumps(whole)[:-1] + ',"state":"/x"}', 'Repeated key: state'), ('{', 'The host file'),
                                 (json.dumps(whole | {'packages': whole['state'] + '/packages'}), 'directory of their own'), (json.dumps(whole | {'packages': whole['state']}), 'directory of their own'),
                                 (json.dumps(whole | {'packages': whole['state'] + '/packages/x'}), 'directory of their own'), (json.dumps(whole | {'packages': str(d.ROOT / 'x')}), 'outside the repository')):
                host.write_text(text)
                with self.subTest(reason=reason), self.assertRaisesRegex(d.Refusal, reason):
                    d.host_file(host)
            host.write_text(json.dumps(whole))
            pipe = Path(tmp) / 'pipe'
            os.mkfifo(pipe, 0o600)
            before = signal.signal(signal.SIGALRM, lambda *_: self.fail('waits for a writer'))
            signal.alarm(10)
            try:
                with self.assertRaisesRegex(d.Refusal, 'regular file'):
                    d.private_file(pipe)
            finally:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, before)
            with patch.object(d, 'ROOT', Path(tmp)), self.assertRaisesRegex(d.Refusal, 'host file must be outside the repository'):
                d.host_file(host)
            inside = Path(tmp) / 'inside'
            inside.symlink_to(d.ROOT)
            host.write_text(json.dumps(whole | {'state': str(inside / 'state')}))
            with self.assertRaisesRegex(d.Refusal, 'outside the repository'):
                d.host_file(host)
            host.write_text(json.dumps(whole | {'secret': whole['secret'] | {'file': str(inside / 'secrets.json')}}))
            with self.assertRaisesRegex(d.Refusal, 'the token must be outside the repository'):
                d.host_file(host)

    def test_a_full_disk_leaves_the_older_reason_to_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            d.stop(state, 'the older reason')
            before = (state / 'STOP').read_bytes()

            def full(handle, data):
                os.write(handle, data[:5])
                raise OSError(28, 'No space left on device')
            with patch.object(kept, 'fill', full), redirect_stderr(io.StringIO()) as out:
                d.stop(state, 'the newer reason')
            self.assertIn('Cannot write the stop file', out.getvalue())
            self.assertEqual((os.listdir(state), (state / 'STOP').read_bytes()), (['STOP'], before))

    def test_the_configuration_is_checked_before_anything_else(self):
        """A copy of the program with an hourly function whose address is not closed does not even start."""
        with tempfile.TemporaryDirectory() as tmp:
            for part in ('tools', 'configuration'):
                shutil.copytree(d.ROOT / part, Path(tmp) / part, ignore=shutil.ignore_patterns('__pycache__'))
            file = Path(tmp) / 'configuration/publisher.json'
            config = json.loads(file.read_text())
            for schedule, code in (('', 2), ('@hourly', 1)):
                config['functions']['approved']['chat'][0]['schedule'] = schedule
                file.write_text(json.dumps(config))
                done = subprocess.run([sys.executable, '-I', '-B', str(Path(tmp) / 'tools/deploy.py')], capture_output=True, text=True, check=False)
                with self.subTest(schedule=schedule):
                    self.assertEqual((done.returncode, 'function chat has a schedule and needs exactly one probe' in done.stderr), (code, code == 1))

    def test_a_token_is_never_in_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / 'secrets.json'
            for token in ('secret\n', 'secret\r\nX: y', 'a secret', 'sécret', '', ' ', 1, None):
                file.write_text(json.dumps({'netlify': {'pat': token}}))
                file.chmod(0o600)
                with self.subTest(token=token), self.assertRaisesRegex(d.Refusal, '^Cannot read the token$'):
                    d.Netlify('plan', {'address': d.SETTINGS['service']['api'], 'file': str(file), 'field': ['netlify', 'pat']})

    def test_the_name_of_a_function_stays_a_name_in_the_address(self):
        review = self.plan(publish=True)[0]
        server = Server(review, context='production')
        name = 'a/../b?c'
        functions = {name: LIVE['chat']}
        server.reply['required_functions'] = [LIVE['chat']['package']]
        review['functions'], review['manifest']['functions'] = functions, {name: LIVE['chat']['package']}
        with patch.object(d, 'check'), patch.object(d, 'verify'), redirect_stderr(io.StringIO()):
            d.send(server, self.known(), review, {}, {name: ZIPS['chat']}, review['planSha256'])
        self.assertIn(('PUT', f'/deploys/{NEW}/functions/a%2F..%2Fb%3Fc?runtime={RUNTIME}'), server.writes)

    def test_the_shared_settings_are_not_in_the_source(self):
        text = (d.ROOT / 'tools/deploy.py').read_text()
        words = {'packages', 'good'}  # also names of fields
        site, service, functions = (d.SETTINGS[name] for name in ('site', 'service', 'functions'))
        for value in (*d.PREFIXES, *(str(v) for k, v in d.SETTINGS['state'].items() if k != 'pageTool' and v not in words and k != 'goodStates'), 'SITE_STATE_DIR', '.local/state', '.openclaw',
                      site['id'], site['name'], site['domain'], site['region'], site['deployRegion'], *service.values(), *functions['kinds'], *functions['approved'],
                      str(functions['memory']), 'getenv', 'environ'):
            self.assertNotIn(value if '/' in value or 'env' in value else f"'{value}'", text)

    def test_a_build_with_market_reports_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(d, 'ROOT', Path(tmp)):
            file = Path(tmp) / '_site' / (PREFIX[1:] + 'index.html')
            file.parent.mkdir(parents=True)
            file.write_text('x')
            with self.assertRaisesRegex(d.Refusal, 'MIP collision'):
                d.rendered()

    def test_only_one_release_at_a_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'state'
            with d.site_lock(state):
                with self.assertRaisesRegex(d.Refusal, 'site lock'), d.site_lock(state):
                    self.fail('Two locks')
            with d.site_lock(state):
                file = (state / d.SETTINGS['state']['lock']).stat()
                # As a process that starts at this moment: it has a copy of the open file.
                copied = [os.dup(fd) for fd in range(3, 256) if self.is_open(fd) and os.path.samestat(os.fstat(fd), file)]
            try:
                self.assertTrue(copied)
                with d.site_lock(state):
                    pass
            finally:
                for fd in copied:
                    os.close(fd)

    def is_open(self, fd):
        try:
            os.fstat(fd)
            return True
        except OSError:
            return False

    def test_no_stream_keeps_the_result_of_a_rollback_out_of_the_journal(self):
        """It ends before its request. The journal gets the result first, and the first error stays the one that everybody sees."""
        gone = io.StringIO()
        gone.close()
        for name, stream in (('open', io.StringIO()), ('nobody reads it', Closed()), ('closed', gone)):
            with self.subTest(name):
                computer = Computer(self)
                computer.state.mkdir(mode=0o700)
                with redirect_stderr(stream), self.assertRaisesRegex(d.Refusal, 'the first error'), d.recorded(computer.state, 'rollback', deploy=NEW, previous=DEPLOY):
                    raise d.Refusal('the first error')
                self.assertEqual([entry['state'] for entry in d.journal(computer.state)], ['started', 'failed'])
                self.assertIsNone(d.open_entry(d.journal(computer.state), d.SETTINGS['state']['overlayTool']))
                if name == 'open':
                    self.assertEqual(stream.getvalue().splitlines(), ['This rollback sent no restore request. The attempt is recorded and counts as a decision.', d.FROM_NOW_ON])

    def test_a_result_that_cannot_be_recorded(self):
        """The journal still shows an open rollback, and the program says so. The error of the storage has the first one as its cause."""
        real = d.append

        def full(state, line):
            if line['state'] == 'failed':
                raise OSError('no space')
            real(state, line)
        for name, stream in (('open', io.StringIO()), ('nobody reads it', Closed())):
            with self.subTest(name):
                computer = Computer(self)
                computer.state.mkdir(mode=0o700)
                with redirect_stderr(stream), patch.object(d, 'append', full), self.assertRaisesRegex(OSError, 'no space') as caught:
                    with d.recorded(computer.state, 'rollback', deploy=NEW, previous=DEPLOY):
                        raise d.Refusal('the first error')
                self.assertEqual(str(caught.exception.__cause__), 'the first error')
                self.assertEqual([entry['state'] for entry in d.journal(computer.state)], ['started'])
                if name == 'open':
                    self.assertEqual(stream.getvalue().splitlines(), ['This rollback sent no restore request, but its result could not be recorded: the journal may still show an open rollback. '
                                                                      'The first error was: the first error'])

    def test_a_line_of_the_journal_does_not_wait_for_a_stream(self):
        """The last line has lost its end, or is only half there. A run that writes its result repairs that and says so, if anybody can hear it."""
        for cut in (1, 9):
            with self.subTest(cut):
                computer = Computer(self)
                computer.state.mkdir(mode=0o700)
                d.note(computer.state, 'draft', 'started')
                d.note(computer.state, 'draft', 'done')
                journal = computer.state / d.SETTINGS['state']['journal']
                journal.write_bytes(journal.read_bytes()[:-cut])
                with redirect_stderr(Closed()):
                    d.note(computer.state, 'draft', 'failed')
                self.assertEqual([entry['state'] for entry in d.journal(computer.state)], ['started', *(['done'] if cut == 1 else []), 'failed'])

    def test_every_change_takes_the_lock_and_the_journal(self):
        computer = Computer(self)
        state, host = computer.state, computer.file
        review = self.plan(publish=True)[0]
        confirm = ['--confirm-plan', review['planSha256']]
        for args, server, states in (
                (['publish', *confirm], Server(review, context='production'), ['started', 'created', 'live']),
                (['publish', *confirm], Server(review, context='wrong'), ['started']),
                (['rollback', '--to', DEPLOY, '--expect', NEW], Server(review), ['started', 'rolled-back'])):
            if args[0] == 'rollback':
                server.live = NEW
            journal = state / d.SETTINGS['state']['journal']
            journal.unlink(missing_ok=True)
            (state / 'STOP').unlink(missing_ok=True)
            computer.keep(FILES)
            before = 1
            if args[0] == 'rollback':
                before = 2
                d.note(state, 'publish', 'live', deploy=NEW, previous=DEPLOY)
            with (self.subTest(args=args[0], states=states), patch.object(d, 'Netlify', return_value=server),
                  patch('sys.argv', ['deploy.py', *args, '--host', str(host)]), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO())):
                with d.site_lock(state), self.assertRaisesRegex(d.Refusal, 'site lock'):
                    d.main()
                self.assertEqual(server.writes, [])
                if states == ['started']:
                    with self.assertRaises(d.Refusal):
                        d.main()
                else:
                    d.main()
                lines = [json.loads(line) for line in journal.read_text().splitlines()][before:]
                self.assertEqual([line['state'] for line in lines], states)
                self.assertEqual({(line['tool'], line['action']) for line in lines}, {('tools/deploy.py', args[0])})

    def test_the_age_separates_the_recorded_releases_with_answers_from_all_others(self):
        text = (d.ROOT / 'releases/README.md').read_text()
        records = re.findall(r'^Release `[^`]+` is live since .* as deploy `([a-f0-9]{24})`\.$', text, re.M)
        self.assertEqual(len(records), len(set(records)))
        self.assertIn(EXPOSED[1], records)
        # No deploy may be named without such a record, and every approved base was live once.
        self.assertEqual(set(re.findall(r'\b[a-f0-9]{24}\b', text)), set(records) | set(EXPOSED))
        self.assertLessEqual(d.REVIEWED_FILES.keys(), set(records) | set(EXPOSED))
        # An ID of Netlify begins with the time when it was made.
        for deploy in set(records) | set(EXPOSED):
            made = d.time.strftime('%Y-%m-%dT%H:%M:%SZ', d.time.gmtime(int(deploy[:8], 16)))
            with self.subTest(deploy=deploy):
                info = {'id': deploy, 'created_at': made}
                if deploy in EXPOSED:
                    with self.assertRaisesRegex(kept.TooOld, f'deploy {deploy} is from before'):
                        kept.check_age(d.SETTINGS['site'], info)
                else:
                    kept.check_age(d.SETTINGS['site'], info)

    def test_only_the_checked_deploy_passes_the_request_guard(self):
        api = object.__new__(d.Netlify)
        api.mode, api.token = 'rollback', 'invented'
        for back, target, body in ((None, DEPLOY, None), (None, None, None), (NEW, DEPLOY, None), (DEPLOY, DEPLOY, {}), (DEPLOY, EXPOSED[0], None)):
            api.back = back
            with self.subTest(back=back, target=target, body=body), patch.object(d.http.client, 'HTTPSConnection') as connection:
                with self.assertRaisesRegex(d.Refusal, 'Restore of the checked deploy only'):
                    api.request(f'/sites/{d.SITE}/deploys/{target}/restore', 'POST', body)
                connection.assert_not_called()
        api.back = DEPLOY
        with patch.object(d.http.client, 'HTTPSConnection') as connection:
            reply = connection.return_value.getresponse.return_value
            reply.status, reply.read.return_value = 200, b'{}'
            api.request(f'/sites/{d.SITE}/deploys/{DEPLOY}/restore', 'POST')
            connection.return_value.request.assert_called_once()

    def test_no_restore_of_an_old_deploy(self):
        """The rules see its age first; this is the last look before the request."""
        for made in (None, '2026-12-23T21:01:00Z'):
            server = Server(self.plan()[0], context='production')
            server.live, server.info['created_at'] = NEW, made
            with self.subTest(made=made), self.assertRaises(kept.TooOld):
                d.rollback(server, self.known(), DEPLOY, NEW)
            self.assertEqual(server.writes, [])

    def test_rollback_needs_the_answer_for_its_target(self):
        for field in ('id', 'site_id', 'state'):
            server = Server(self.plan()[0])
            server.live = NEW
            server.info[field] = 'c' * 24
            with self.subTest(field=field), self.assertRaisesRegex(d.Refusal, 'Target is not'):
                d.rollback(server, self.known(), DEPLOY, NEW)
            self.assertEqual(server.writes, [])

    def test_rollback_only_from_the_expected_deploy(self):
        server = Server(self.plan()[0], context='production')
        server.live = NEW
        with self.assertRaisesRegex(d.Refusal, 'Another deploy'):
            d.rollback(server, self.known(), DEPLOY, 'c' * 24)
        self.assertEqual(server.writes, [])
        self.assertEqual(d.rollback(server, self.known(), DEPLOY, NEW)['status'], 'rolled back')
        self.assertEqual(server.live, DEPLOY)

    def test_each_mode_sends_only_its_own_request(self):
        api = object.__new__(d.Netlify)
        api.draft = None
        create, restore = f'/sites/{d.SITE}/deploys', f'/sites/{d.SITE}/deploys/{DEPLOY}/restore'
        for mode, path, body in (('draft', create, {'draft': False}), ('draft', restore, None),
                                 ('publish', create, {'draft': True}), ('publish', restore, None),
                                 ('rollback', create, {'draft': False}), ('rollback', restore, {}),
                                 ('plan', restore, None)):
            api.mode = mode
            with self.subTest(mode=mode, path=path), self.assertRaises((d.Refusal, AttributeError)):
                api.request(path, 'POST', body)

    def test_uploads_only_to_the_new_draft(self):
        api = object.__new__(d.Netlify)
        api.mode, api.draft = 'draft', None
        with self.assertRaisesRegex(d.Refusal, 'Invalid upload'):
            api.request(f'/deploys/{DEPLOY}/files/index.html', 'PUT', b'x')
        api.draft = 'b' * 24
        with self.assertRaisesRegex(d.Refusal, 'Invalid upload'):
            api.request(f'/deploys/{DEPLOY}/files/index.html', 'PUT', b'x')

    def test_no_unavailable_bytes_or_duplicate_upload(self):
        self.assertEqual(len(d.uploads(['x', 'x'], {'a': 'x', 'b': 'x'}, ['a', 'b'])), 1)
        with self.assertRaises(d.Refusal):
            d.uploads(['missing'], {}, [])

    def test_no_special_files(self):
        for path in ['../x', 'a//b', '.forgejo/x', 'a/_redirects', 'a/.git/x', 'results.qmd', '_headers', 'x/_Headers', 'NETLIFY.TOML', 'de/_REDIRECTS']:
            with self.subTest(path=path), self.assertRaises(d.Refusal):
                d.check_path(path)

    def test_read_only_transport(self):
        api = object.__new__(d.Netlify)  # deliberately no token
        api.mode = 'plan'
        for method in ['POST', 'PUT', 'DELETE']:
            with self.assertRaisesRegex(d.Refusal, 'Read-only'):
                api.request('/', method)
