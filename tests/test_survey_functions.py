"""The sealing of the survey and the function that takes entries: settings, script, types. What they do is tested in
tests/seal.test.mjs and tests/survey-functions.test.mjs."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from tests import test_literals as literals
from tools import seal_script, settings

ROOT = Path(__file__).resolve().parents[1]
CONFIGURATION = ROOT / 'configuration/survey-2027.json'
PROPOSED = ROOT / 'tests/survey-proposed.json'  # until these settings are in the configuration
KEY = 'A' * 1621 + 'Q'
CODE = ('tools/seal_script.py', 'ts/seal.ts', *(str(p.relative_to(ROOT)) for p in sorted((ROOT / 'functions/survey').glob('*.ts'))))
PACKED = (ROOT / 'functions/node_modules/.bin/esbuild').exists() and (ROOT / 'node_modules/hpke').exists()


def configuration(directory, **changes):
    """The configuration with the proposed settings, checked by the schema with the proposed part."""
    config, schema = settings.read(CONFIGURATION), settings.read(ROOT / 'configuration/survey-2027.schema.json')
    more, part = settings.read(PROPOSED), settings.read(PROPOSED.with_suffix('.schema.json'))
    schema['properties'] |= {name: rule for name, rule in part['properties'].items() if name not in schema['properties']}
    schema['required'] = list(schema['properties'])
    (Path(directory) / 'schema.json').write_text(json.dumps(schema))
    file = Path(directory) / 'survey.json'
    file.write_text(json.dumps(more | config | {'$schema': 'schema.json', 'sealingKey': KEY} | changes))
    return file


class SettingsTest(unittest.TestCase):
    def test_no_settings_in_the_code(self):
        known = set(literals.values(settings.read(CONFIGURATION))) | set(literals.values(settings.read(PROPOSED)))
        # Also names of fields and of results inside the code, which no visitor and no other program sees.
        known -= {'survey', 'network', 'size', 'form', 'method', 'again', 'arrived', 'closed', 'paused', 'permit', 'open', 'human', 'none', 'POST', 'other', 'format', 'total', 'entry', 'random', 'sealingKey', 'tooLong'}
        signs = {8: 'bits of a byte; groups of an IPv6 address', 16: 'hexadecimal; bits of a group', 10: 'decimal', 3: 'base64', 4: 'base64', 1000: 'milliseconds', 96: 'IPv4 inside IPv6', 80: 'IPv4 inside IPv6'}
        words = {'application/json': 'given with every request of the page', 'content-type': 'HTTP', 'no-store': 'fetch', 'http://[]': 'form of an address that is only read, never opened'}
        for file in CODE:
            code = re.sub(r'^import .*$', '', (ROOT / file).read_text(), flags=re.M)
            code = re.sub(r'^\s*\*.*$|/\*\*.*?\*/', '', code, flags=re.M | re.S if file.endswith('.ts') else 0)
            with self.subTest(file=file):
                found = [x for x in literals.findings(file, code, known) if not (x[0] == 'number' and float(x[1]) in signs) and x[1] not in words]
                self.assertEqual(found, [])

    def test_the_types(self):
        if not PACKED:
            self.skipTest('needs npm ci here and in functions/')
        for command in (['node_modules/.bin/tsc', '-p', 'tsconfig.json', '--noEmit'], ['functions/node_modules/.bin/tsc', '-p', 'functions']):
            done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stdout), (0, ''))

    def test_exactly_the_libraries_of_the_design(self):
        package, lock = settings.read(ROOT / 'package.json'), settings.read(ROOT / 'package-lock.json')['packages']
        self.assertEqual(package['dependencies'], {'@panva/hpke-noble': '1.1.9', 'hpke': '1.1.10'})
        self.assertEqual(lock['node_modules/@noble/post-quantum']['version'], '0.7.1')
        self.assertEqual({name.split('node_modules/')[-1] for name, entry in lock.items() if name and not entry.get('dev')},
                         {'hpke', '@panva/hpke-noble', '@noble/post-quantum', '@noble/curves', '@noble/hashes', '@noble/ciphers'})

    def test_the_results_are_those_of_the_page(self):
        page, more = settings.read(CONFIGURATION)['page'], settings.read(PROPOSED)
        results = {reply['page'] for reply in more['replies'].values()} | {page['returns'], page['unclear']}
        self.assertEqual(results, set(page['results']))


@unittest.skipUnless(PACKED, 'needs npm ci here and in functions/')
class ScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_one_file_without_a_foreign_host(self):
        script = seal_script.script(configuration(self.tmp)).decode()
        self.assertEqual(seal_script.script(configuration(self.tmp)).decode(), script)
        self.assertNotRegex(script, r'https?:|\bimport\b|\brequire\(|\beval\(|new Function|localStorage|sessionStorage|document\.cookie|indexedDB')
        self.assertIn(KEY, script)
        self.assertIn(settings.read(PROPOSED)['sealScript']['notice'], script)
        self.assertIn('Paul Miller', script)
        self.assertLess(len(script), 80_000)

    def test_without_a_key_there_is_no_script(self):
        with self.assertRaisesRegex(settings.ConfigurationError, 'needs the setting sealingKey'):
            seal_script.script(configuration(self.tmp, sealingKey=''))


if __name__ == '__main__':
    unittest.main()
