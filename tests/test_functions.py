"""The packer of the TypeScript functions, and the packed functions themselves.

The tests that really pack need npm with the packages of functions/package-lock.json in its cache, and sandbox-exec.
FUNCTIONS_OTHER_NPM names an npm beside another version of Node, for a comparison of the bytes.
"""

import copy
import hashlib
import http.server
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

from tests import test_literals as literals
from tools import pack_functions as packer, settings

ROOT = Path(__file__).resolve().parents[1]
CONFIGURATION = ROOT / 'configuration/functions.json'
SETTINGS = settings.load(CONFIGURATION)
PACKER = SETTINGS['packer']
SOURCE = ROOT / PACKER['source']
EXAMPLE = settings.read(ROOT / 'configuration/host.example.json')
NAMES = ['a.mjs', 'src/b.mjs']
FILES = {'a.mjs': b'', 'src/b.mjs': b'export default 1\n'}


def tool(name):
    return Path(shutil.which(name)).absolute()


def host(directory, npm=None, **changes):
    """A host file for this computer. Its private files do not exist and are not needed."""
    npm = npm or tool('npm')
    programs = {Path(p).resolve().parents[1] for p in (npm, npm.parent / 'node')} | {npm.parent}
    brew = [Path('/opt/homebrew') / name for name in ('bin', 'lib', 'opt', 'Cellar', 'etc/openssl@4')]
    system = [name for name in EXAMPLE['sandbox']['read'] if not name.startswith('/path/')]
    cache = subprocess.run([tool('npm'), 'config', 'get', 'cache'], check=True, capture_output=True, text=True).stdout.strip()
    data = EXAMPLE | {'$schema': str(ROOT / 'configuration/host.schema.json'), 'npmCache': cache, 'programs': EXAMPLE['programs'] | {'npm': str(npm)},
                      'sandbox': EXAMPLE['sandbox'] | {'read': system + [str(p) for p in [*programs, *brew] if p.exists()]}} | changes
    file = Path(directory) / 'host.json'
    file.write_text(json.dumps(data))
    file.chmod(0o600)
    return file


def raw(entries, **changes):
    """A package as another program could write it."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as bundle:
        for name, data in entries:
            entry = zipfile.ZipInfo(name)
            entry.create_system, entry.external_attr = 3, 0o100644 << 16
            for key, value in changes.items():
                setattr(entry, key, value)
            bundle.writestr(entry, data)
    return output.getvalue()


class ArchiveTest(unittest.TestCase):
    def test_the_bytes_have_one_form(self):
        data = packer.archive(FILES)
        self.assertEqual(data, packer.archive(dict(reversed(FILES.items()))))
        self.assertEqual(packer.strict(data, NAMES), FILES)
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            for entry in bundle.infolist():
                self.assertEqual((entry.external_attr >> 16, entry.create_system, entry.compress_type, entry.date_time, entry.extra, entry.flag_bits),
                                 (0o100644, 3, zipfile.ZIP_STORED, (1980, 1, 1, 0, 0, 0), b'', 0))

    def test_every_other_form_is_refused(self):
        entries, good = list(FILES.items()), packer.archive(FILES)
        central = good.index(b'PK\x01\x02')
        cases = {
            'not a zip': b'x', 'other order': raw(reversed(entries)), 'missing': raw(entries[:1]), 'additional': raw([*entries, ('c.mjs', b'')]),
            'other name': raw([('a.mjs', b''), ('src/c.mjs', b'')]), 'capitals': raw([('A.mjs', b''), entries[1]]),
            'outside': raw([('../a.mjs', b''), entries[1]]),
            'link': raw(entries, external_attr=(stat.S_IFLNK | 0o644) << 16), 'mode': raw(entries, external_attr=0o100600 << 16),
            'system': raw(entries, create_system=0), 'time': raw(entries, date_time=(2026, 1, 1, 0, 0, 0)),
            'compressed': raw(entries, compress_type=zipfile.ZIP_DEFLATED), 'comment': raw(entries, comment=b'x'), 'extra': raw(entries, extra=b'\x01\x00\x00\x00'),
            'before': b'x' + good, 'after': good + b'x',
            'headers differ': good[:30] + b'b' + good[31:], 'central name differs': good[:central + 46] + b'b' + good[central + 47:],
            'contents differ': good.replace(b'default 1', b'default 2'),
        }
        with self.assertWarns(UserWarning):
            cases['twice'] = raw([entries[0], entries[0], entries[1]])
        for name, data in cases.items():
            with self.subTest(name=name), self.assertRaises(packer.Refusal):
                packer.strict(data, NAMES)
        self.assertEqual(raw(entries), good)  # so every case above differs in one thing only

    def test_nothing_is_unpacked_before_the_form_is_known(self):
        large = [('a.mjs', b''), ('src/b.mjs', bytes(10_000_000))]
        for name, data in {'compressed': raw(large, compress_type=zipfile.ZIP_DEFLATED), 'wrong size': packer.archive(FILES).replace(b'\x11\0\0\0\x11\0\0\0', b'\x11\0\0\0\xff\xff\xff\0')}.items():
            with self.subTest(name=name), patch.object(zipfile.ZipFile, 'read') as read, self.assertRaisesRegex(packer.Refusal, 'compressed or larger'):
                packer.strict(data, NAMES)
            read.assert_not_called()

    def test_every_damage_is_a_refusal(self):
        """Also for a later caller: never another error of the zip reader, for example RuntimeError at the flag "encrypted"."""
        good = packer.archive(FILES)
        encrypted = bytearray(good)
        encrypted[good.rindex(b'PK\x01\x02') + 8] |= 1
        with self.assertRaises(packer.Refusal):
            packer.strict(bytes(encrypted), NAMES)
        packed = raw(FILES.items(), compress_type=zipfile.ZIP_DEFLATED)
        self.assertEqual(packer.contents(packed, NAMES, False), FILES)
        for place in range(len(good)):
            for change in (1, 8, 128, 255):
                data = bytearray(good)
                data[place] ^= change
                with self.subTest(place=place, change=change), self.assertRaises(packer.Refusal):
                    packer.strict(bytes(data), NAMES)
        for place in range(len(packed)):  # what the tool of Netlify writes: some damage does not matter there
            for change in (1, 8, 128, 255):
                data = bytearray(packed)
                data[place] ^= change
                with self.subTest(packed=place, change=change):
                    try:
                        packer.contents(bytes(data), NAMES, False)
                    except packer.Refusal:
                        pass


class ChangeTest(unittest.TestCase):
    rules = {'empty': ['t.mjs'], 'changes': [{'file': 'b.mjs', 'sha256': hashlib.sha256(b'if(x)y()').hexdigest(), 'find': 'if(x)', 'replace': 'if(!1)'}]}

    def test_the_files_of_netlify_are_changed(self):
        self.assertEqual(packer.changed({'t.mjs': b'start()', 'b.mjs': b'if(x)y()', 'c': b'x'}, self.rules), {'t.mjs': b'', 'b.mjs': b'if(!1)y()', 'c': b'x'})

    def test_a_file_that_looks_different_stops_the_packer(self):
        twice = b'if(x)if(x)y()'
        both = {**self.rules, 'changes': [{**self.rules['changes'][0], 'sha256': hashlib.sha256(twice).hexdigest()}]}
        none = {**self.rules, 'changes': [{**self.rules['changes'][0], 'find': 'if(z)'}]}
        for files, rules in (({'t.mjs': b'', 'b.mjs': b'if(x)y();z()'}, self.rules), ({'t.mjs': b'', 'b.mjs': twice}, both),
                             ({'t.mjs': b'', 'b.mjs': b'if(x)y()'}, none), ({'t.mjs': b''}, self.rules), ({'b.mjs': b'if(x)y()'}, self.rules)):
            with self.subTest(files=files), self.assertRaises(packer.Refusal):
                packer.changed(files, rules)


class LockTest(unittest.TestCase):
    def setUp(self):
        self.package, self.lock = settings.read(SOURCE / PACKER['package']), settings.read(SOURCE / PACKER['lock'])

    def test_the_lock_file_is_accepted(self):
        packer.check_lock(self.package, self.lock, PACKER['registry'])

    def test_every_package_comes_from_the_registry_with_a_digest(self):
        name = 'node_modules/typescript'
        for key, value in (('resolved', 'https://example.org/typescript.tgz'), ('resolved', None), ('integrity', 'sha1-x'), ('integrity', None), ('link', True),
                           ('resolved', 'git+ssh://git@github.com/x/y.git'), ('resolved', PACKER['registry'].rstrip('/') + '.example.org/x.tgz')):
            lock = copy.deepcopy(self.lock)
            if value is None:
                del lock['packages'][name][key]
            else:
                lock['packages'][name][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(packer.Refusal):
                packer.check_lock(self.package, lock, PACKER['registry'])

    def test_a_direct_package_has_an_exact_version(self):
        for version in ('^5.8.3', '5.8.4', 'latest', '*'):
            package, lock = copy.deepcopy(self.package), copy.deepcopy(self.lock)
            package['devDependencies']['typescript'] = lock['packages']['']['devDependencies']['typescript'] = version
            with self.subTest(version=version), self.assertRaisesRegex(packer.Refusal, 'no exact version'):
                packer.check_lock(package, lock, PACKER['registry'])

    def test_the_lock_file_belongs_to_the_list(self):
        package = copy.deepcopy(self.package)
        del package['devDependencies']['typescript']
        with self.assertRaisesRegex(packer.Refusal, 'does not belong'):
            packer.check_lock(package, self.lock, PACKER['registry'])

    def test_no_other_list_of_packages(self):
        for name in ('dependencies', 'optionalDependencies', 'overrides', 'scripts'):
            with self.subTest(name=name), self.assertRaisesRegex(packer.Refusal, 'only the packages for building'):
                packer.check_lock(self.package | {name: {}}, self.lock, PACKER['registry'])

    def test_npm_gets_no_network_and_starts_no_script(self):
        self.assertLessEqual({'ci', '--offline', '--ignore-scripts'}, set(PACKER['install']))


class SettingsTest(unittest.TestCase):
    def test_no_settings_in_the_code(self):
        known = set(literals.values(SETTINGS)) - {'version', 'node', 'functions', *PACKER['result']}  # also names of fields and of a program
        modes = {0o100644: 'mode of a file', 0o077: 'rights of others', 3: 'Unix, in a zip', 16: 'place of the mode in a zip', 1980: 'first year of a zip'}
        for file in ('tools/pack_functions.py', 'functions/pack.mjs', *(str(p.relative_to(ROOT)) for p in sorted((SOURCE / 'src').rglob('*.ts')))):
            code = (ROOT / file).read_text()
            code = re.sub(r'^import .* from "[^"]+"$', '', code, flags=re.M)
            with self.subTest(file=file):
                self.assertEqual([x for x in literals.findings(file, code, known) if x[1] not in modes], [])

    def test_every_source_has_an_entry_and_is_for_the_live_site_or_for_a_draft(self):
        names = PACKER['live'] + PACKER['draft']
        self.assertEqual(sorted(names), sorted(p.name for p in (SOURCE / 'src').iterdir()))
        self.assertEqual(len(set(names)), len(names))

    def test_the_schema_has_no_optional_key_and_anchored_patterns(self):
        schema = settings.read(CONFIGURATION.parent / SETTINGS['$schema'])

        def walk(part):
            if part['type'] == 'object':
                self.assertEqual(sorted(part['required']), sorted(part['properties']))
                for inner in [*part['properties'].values(), *([part['additionalProperties']] if part['additionalProperties'] else [])]:
                    walk(inner)
            elif part['type'] == 'array':
                walk(part['items'])
            elif part['type'] == 'string':
                self.assertTrue(part['pattern'].startswith('^(?:') and part['pattern'].endswith(')$'), part)
        walk(schema)

    def test_a_private_host_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = host(tmp)
            self.assertEqual(packer.read_host(file, CONFIGURATION.parent)['npmCache'], settings.read(file)['npmCache'])
            file.chmod(0o644)
            with self.assertRaisesRegex(packer.Refusal, 'only its owner'):
                packer.read_host(file, CONFIGURATION.parent)
            link = Path(tmp) / 'link.json'
            file.chmod(0o600)
            link.symlink_to(file)
            with self.assertRaises((packer.Refusal, OSError)):
                packer.read_host(link, CONFIGURATION.parent)
            for name, change in {'home': {'sandbox': EXAMPLE['sandbox'] | {'read': [str(Path.home().parent)]}}, 'cache': {'npmCache': tmp},
                                 'secret': {'secret': EXAMPLE['secret'] | {'file': '/usr/lib/secrets.json'}}}.items():
                with self.subTest(name=name), self.assertRaisesRegex(packer.Refusal, 'sandbox may not read'):
                    packer.read_host(host(tmp, **change), CONFIGURATION.parent)
            for name in ('state', 'packages', 'repository'):
                below = EXAMPLE['sandbox'] | {'read': [f'{tmp}/private/part']}
                with self.subTest(below=name), self.assertRaisesRegex(packer.Refusal, 'sandbox may not read'):
                    packer.read_host(host(tmp, **{name: f'{tmp}/private', 'sandbox': below}), CONFIGURATION.parent)
            shutil.copy(ROOT / 'configuration/host.schema.json', tmp)
            for schema in (f'{tmp}/host.schema.json', '../configuration/../tests/functions-answers.json'):
                with self.subTest(schema=schema), self.assertRaisesRegex(packer.Refusal, 'schema must be next to'):
                    packer.read_host(host(tmp, **{'$schema': schema}), CONFIGURATION.parent)
            file = host(tmp)
            file.write_text(file.read_text().replace('{', '{"npmCache": "/usr/lib", ', 1))
            with self.assertRaisesRegex(settings.ConfigurationError, 'Repeated key: npmCache'):
                packer.read_host(file, CONFIGURATION.parent)

    def test_the_sandbox_has_the_rules_of_the_publisher(self):
        go = (ROOT / 'cmd/sitepub/render.go').read_text()
        rules = go[go.index('(version 1)'):]
        rules = [line for line in rules[:rules.index(', nil')].splitlines() if line.startswith('(') and '`' not in line]
        self.assertGreater(len(rules), 6)
        self.assertLessEqual(set(rules), set(packer.profile('/x', ['/y'], ['z']).splitlines()))


@unittest.skipUnless(shutil.which('npm') and Path(EXAMPLE['sandbox']['program']).exists(), 'needs npm and sandbox-exec')
class PackedTest(unittest.TestCase):
    """One real run for all tests. The source is the last commit."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.home = Path(cls.tmp.name)
        cls.host = host(cls.home)
        cls.packages, cls.receipt = cls.pack('live', cls.host)

    @staticmethod
    def pack(kind, file):
        return packer.pack(CONFIGURATION, 'HEAD', packer.read_host(file, CONFIGURATION.parent), kind)

    def unpacked(self, name, data=None):
        target = Path(tempfile.mkdtemp(dir=self.home))
        for file, content in packer.strict(data or self.packages[name], [f.replace('{name}', name) for f in PACKER['files']]).items():
            (target / file).parent.mkdir(parents=True, exist_ok=True)
            (target / file).write_bytes(content)
        return target

    def call(self, directory, requests):
        result = directory / 'result.json'
        done = subprocess.run([tool('node'), ROOT / 'tests/functions-call.mjs', directory, json.dumps(requests), result],
                              env={'PATH': os.environ['PATH']}, capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return json.loads(result.read_text()), done.stdout + done.stderr

    def test_the_receipt(self):
        entry = self.receipt['functions']['version']
        self.assertEqual(entry['package'], hashlib.sha256(self.packages['version']).hexdigest())
        self.assertEqual(entry['runtime'], PACKER['runtime'])
        self.assertEqual(set(entry['files']), {f.replace('{name}', 'version') for f in PACKER['files']})
        self.assertRegex(self.receipt['commit'], r'^[0-9a-f]{40,64}$')
        self.assertTrue(self.receipt['for'] == 'live' and self.receipt['node'] and self.receipt['system'] and self.receipt['architecture'])

    def test_the_package_of_this_commit_is_approved(self):
        """A change of functions/ gives every function another digest. Without this, a release would send the one before."""
        approved = settings.read(ROOT / 'configuration/publisher.json')['functions']['approved']
        for name, data in self.packages.items():
            self.assertIn(hashlib.sha256(data).hexdigest(), [entry['package'] for entry in approved[name]], name)

    def test_no_place_of_this_computer(self):
        whole = json.dumps(self.receipt).encode() + b''.join(self.packages.values())
        for part in (str(Path.home()), tempfile.gettempdir(), os.path.realpath(tempfile.gettempdir()), str(ROOT)):
            self.assertNotIn(part.encode(), whole)

    def test_another_umask_gives_the_same_bytes(self):
        before = os.umask(0o077)
        try:
            self.assertEqual(self.pack('live', self.host)[0], self.packages)
        finally:
            os.umask(before)

    @unittest.skipUnless(os.environ.get('FUNCTIONS_OTHER_NPM'), 'FUNCTIONS_OTHER_NPM names no other npm')
    def test_another_node_gives_the_same_bytes(self):
        (self.home / 'other').mkdir()
        packages, receipt = self.pack('live', host(self.home / 'other', Path(os.environ['FUNCTIONS_OTHER_NPM'])))
        self.assertNotEqual(receipt['node'], self.receipt['node'])
        self.assertEqual(packages, self.packages)

    def test_the_answers_are_those_of_the_go_function(self):
        recorded = settings.read(ROOT / 'tests/functions-answers.json')
        requests = [{'method': m, 'url': 'https://example.org/.netlify/functions/version', 'headers': {}} for m in recorded]
        found, written = self.call(self.unpacked('version'), requests)
        self.assertEqual(written, b'')
        self.assertGreater(len(recorded), 6)
        for method, answer in zip(recorded, found['answers'], strict=True):
            want = recorded[method]
            with self.subTest(method=method):
                self.assertEqual((answer['status'], answer['body']), (want['status'], want['body']))
                own = {k: v for k, v in answer['headers'].items() if not k.startswith('x-nf-')}  # these are for Netlify
                self.assertEqual(own, {k.lower(): [v] for k, v in want['headers'].items()} | {'cache-control': ['no-cache']})

    def test_the_version_is_the_one_of_the_go_function(self):
        file = ROOT / 'netlify/functions/shared/VERSION'
        if file.exists():
            self.assertEqual(SETTINGS['version']['answer']['body']['version'], file.read_text().strip())

    def server(self):
        """The address of a server on this computer, and the paths that it was asked for."""
        hits = []

        class Server(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                self.send_response(200)
                self.send_header('content-length', '0')
                self.end_headers()

            def log_message(self, *_):
                pass

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f'127.0.0.1:{server.server_port}', hits

    def test_no_header_starts_a_record_of_the_requests(self):
        address, hits = self.server()
        request = {'method': 'GET', 'url': 'https://example.org/', 'headers': {'x-nf-enable-otel': '1', 'X-NF-Enable-Otel': '1'}}

        def run(directory):
            (directory / 'src/version/version.mjs').write_text(f'export default async () => {{ await fetch("http://{address}/entry"); return new Response("ok") }}')
            hits.clear()
            return self.call(directory, [request, request | {'headers': {}}])

        found, written = run(self.unpacked('version'))
        self.assertEqual((written, hits, set(found['connections'])), (b'', ['/entry'] * 2, {address}))
        # The file of Netlify without the change must write the record, or this test would see nothing. One such request
        # is enough for all later ones.
        directory = self.unpacked('version')
        file = directory / PACKER['changes'][0]['file']
        rule = PACKER['changes'][0]
        file.write_text(file.read_text().replace(rule['replace'], rule['find']))
        self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(), rule['sha256'])
        self.assertEqual(run(directory)[1].count(b'__nfOTLPTrace'), 2)

    def test_a_field_that_the_tool_of_netlify_leaves_out_or_renames(self):
        """pack.mjs with a stand-in for the tool. JSON has no undefined, so without a value the check would be gone."""
        known = {name: 1 for name in PACKER['result']} | {'config': {}, 'buildData': {}}
        for more, want in (({}, ([], [], [])), ({'eventSubscriptions': ['deploySucceeded']}, ([], ['deploySucceeded'], [])),
                           ({'nativeNodeModules': {'sharp': {}}}, (['sharp'], [], [])), ({'subscriptions': ['deploySucceeded']}, ([], [], ['subscriptions']))):
            with self.subTest(more=more), tempfile.TemporaryDirectory() as tmp:
                tool_of_netlify = Path(tmp) / 'node_modules/@netlify/zip-it-and-ship-it'
                tool_of_netlify.mkdir(parents=True)
                (tool_of_netlify / 'package.json').write_text('{"type": "module", "exports": "./main.js"}')
                (tool_of_netlify / 'main.js').write_text(f'export const zipFunction = async () => ({json.dumps(known | more)})')
                shutil.copy(SOURCE / 'pack.mjs', tmp)
                order = {'sources': {'x': 'x.ts'}, 'nodeVersion': '1', 'output': tmp, 'report': f'{tmp}/report', 'result': PACKER['result']}
                subprocess.run([tool('node'), 'pack.mjs', json.dumps(order)], cwd=tmp, check=True)
                entry = json.loads((Path(tmp) / 'report').read_text())['x']
                self.assertEqual((entry['native'], entry['events'], entry['unknown']), want)

    def test_the_functions_of_the_draft(self):
        packages, receipt = self.pack('draft', self.host)
        self.assertEqual(set(packages), set(PACKER['draft']))
        self.assertEqual(len({*packages.values(), *self.packages.values()}), 3)
        address, hits = self.server()
        requests = [{'method': m, 'url': f'http://{address}/api/probe', 'headers': {}} for m in ('POST', 'GET')]
        # Only the accepted method asks for the file. A route that also took the file would otherwise call itself for ever.
        for name, status, asked in (('probe_route', [202, 405], [SETTINGS['probeRoute']['file']]), ('probe_schedule', [200, 200], [])):
            hits.clear()
            found, written = self.call(self.unpacked(name, packages[name]), requests)
            self.assertEqual(([a['status'] for a in found['answers']], written, hits), (status, b'', asked))
            timing = [a['headers'].get('x-nf-fetch-timing') for a in found['answers']]
            self.assertEqual([bool(t) for t in timing], [bool(asked), False])
            if asked:
                self.assertEqual(json.loads(found['answers'][0]['body'])['file'], 200)
                self.assertTrue(timing[0][0].startswith(f'{address};'), timing)

    def test_the_sandbox(self):
        """The same small program reads, writes and connects outside, and can do nothing of it inside."""
        secret = self.home / 'secret.txt'
        secret.write_text('SECRET')
        server = http.server.HTTPServer(('127.0.0.1', 0), http.server.BaseHTTPRequestHandler)
        self.addCleanup(server.server_close)
        program = ('const fs = require("fs"), net = require("net"), found = [];'
                   f'try {{ fs.readFileSync({json.dumps(str(secret))}); found.push("read") }} catch {{}}'
                   f'try {{ fs.writeFileSync({json.dumps(str(self.home / "new.txt"))}, "x"); found.push("write") }} catch {{}}'
                   f'const s = net.connect({server.server_port}, "127.0.0.1"); const end = () => {{ fs.writeFileSync("found.json", JSON.stringify(found)); process.exit() }};'
                   's.on("connect", () => { found.push("connect"); end() }); s.on("error", end)')
        for inside, want in ((False, ['read', 'write', 'connect']), (True, [])):
            with tempfile.TemporaryDirectory() as own:
                if inside:
                    packer.run(['node', '-e', program], Path(own), Path(own), packer.read_host(self.host, CONFIGURATION.parent), PACKER['seconds'], False)
                else:
                    subprocess.run([tool('node'), '-e', program], cwd=own, check=True)
                self.assertEqual(json.loads((Path(own) / 'found.json').read_text()), want)

    def test_a_command_that_takes_too_long_ends(self):
        start = time.monotonic()
        with tempfile.TemporaryDirectory() as own, self.assertRaisesRegex(packer.Refusal, 'too long'):
            packer.run(['node', '-e', 'setTimeout(() => {}, 60000)'], Path(own), Path(own), packer.read_host(self.host, CONFIGURATION.parent), 1, False)
        self.assertLess(time.monotonic() - start, 15)


class ResultTest(unittest.TestCase):
    """What the packer does with the answers of the tool of Netlify, without npm."""

    def report(self, **changes):
        return {'x': {'config': {'nodeVersion': PACKER['nodeVersion']}, 'runtimeVersion': PACKER['runtime'], 'invocationMode': 'stream', 'priority': 10,
                      'buildData': {'runtimeAPIVersion': 2}, 'native': [], 'events': [], 'unknown': []} | changes}

    def test_a_function_brings_no_settings_and_no_binary(self):
        packer.check_report(self.report(), ['x'], PACKER)
        for change in ({'config': {'nodeVersion': PACKER['nodeVersion'], 'path': ['/x']}}, {'config': {'nodeVersion': PACKER['nodeVersion'], 'schedule': '@hourly'}},
                       {'runtimeVersion': 'nodejs22.x'}, {'native': ['sharp']}, {'unknown': ['subscriptions']},
                       {'events': ['deploySucceeded']}, {'invocationMode': 'background'}, {'buildData': {'runtimeAPIVersion': 1}}, {'buildData': {}}):
            with self.subTest(change=change), self.assertRaises(packer.Refusal):
                packer.check_report(self.report(**change), ['x'], PACKER)
        with self.assertRaises(packer.Refusal):
            packer.check_report({}, ['x'], PACKER)

    def test_a_report_without_a_field_is_refused(self):
        for name in self.report()['x']:
            for kind, report in (('missing', self.report()), ('null', self.report(**{name: None}))):
                if kind == 'missing':
                    del report['x'][name]
                with self.subTest(name=name, kind=kind), self.assertRaises(packer.Refusal):
                    packer.check_report(report, ['x'], PACKER)
        for report in ([], ['x'], {'x': None}, {'x': []}, None):
            with self.subTest(report=report), self.assertRaises(packer.Refusal):
                packer.check_report(report, ['x'], PACKER)

    def test_two_runs_must_be_equal(self):
        runs = iter([({'x': b'1'}, {}), ({'x': b'2'}, {})])
        self.enterContext(patch.object(packer, 'build', lambda *_: next(runs)))
        with self.assertRaisesRegex(packer.Refusal, 'other bytes'):
            packer.pack(CONFIGURATION, 'HEAD', {}, 'live')

    def test_two_functions_never_have_the_same_package(self):
        with patch.object(packer, 'build', lambda *_: ({'x': b'1', 'y': b'1'}, {})), self.assertRaisesRegex(packer.Refusal, 'the same package'):
            packer.pack(CONFIGURATION, 'HEAD', {}, 'live')

    def test_the_program_is_the_one_of_the_commit(self):
        """The receipt names the commit, so a changed packer must not write one."""
        git = packer.git
        for name in ('tools/pack_functions.py', 'tools/settings.py'):
            def other(*args, name=name):
                return git(*args) + (b'# changed' if args[0] == 'show' and args[1].endswith(':' + name) else b'')
            with self.subTest(name=name), patch.object(packer, 'git', other), patch.object(packer, 'build') as build:
                with self.assertRaisesRegex(packer.Refusal, f'{name} is not the one of the commit'):
                    packer.pack(CONFIGURATION, 'HEAD', {}, 'live')
                build.assert_not_called()


if __name__ == '__main__':
    unittest.main()
