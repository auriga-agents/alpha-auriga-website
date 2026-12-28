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
CODE = ('tools/seal_script.py', 'functions/page/seal.ts', *(str(p.relative_to(ROOT)) for p in sorted((ROOT / 'functions/survey').glob('*.ts'))))
PACKED = (ROOT / 'functions/node_modules/.bin/esbuild').exists() and (ROOT / 'functions/node_modules/hpke').exists()


def configuration(directory, **changes):
    """The configuration with the proposed settings, checked by the schema with the proposed part."""
    config, schema = settings.read(CONFIGURATION), settings.read(ROOT / 'configuration/survey-2027.schema.json')
    more, part = settings.read(PROPOSED), settings.read(PROPOSED.with_suffix('.schema.json'))
    schema['properties'] |= {name: rule for name, rule in part['properties'].items() if name not in schema['properties']}
    schema['required'] = list(schema['properties'])
    (Path(directory) / 'schema.json').write_text(json.dumps(schema))
    file = Path(directory) / 'survey.json'
    file.write_text(json.dumps(config | more | {'$schema': 'schema.json', 'sealingKey': KEY} | changes))
    return file


class SettingsTest(unittest.TestCase):
    def test_no_settings_in_the_code(self):
        known = set(literals.values(settings.read(CONFIGURATION))) | set(literals.values(settings.read(PROPOSED)))
        # Also names of fields and of results inside the code, which no visitor and no other program sees.
        known -= {'survey', 'network', 'size', 'form', 'method', 'again', 'arrived', 'closed', 'paused', 'permit', 'open', 'human', 'none', 'POST', 'other', 'format', 'total', 'entry', 'random', 'sealingKey', 'tooLong',
                  'denied', 'nothing', 'gone', 'kept'}
        hours = {24: 'hours of a day'}
        signs = {8: 'bits of a byte; groups of an IPv6 address', 16: 'hexadecimal; bits of a group', 10: 'decimal', 3: 'base64', 4: 'base64', 1000: 'milliseconds', 96: 'IPv4 inside IPv6', 80: 'IPv4 inside IPv6'}
        words = {'application/json': 'given with every request of the page', 'content-type': 'HTTP', 'no-store': 'fetch', 'http://[]': 'form of an address that is only read, never opened'}
        for file in CODE:
            code = re.sub(r'^import .*$', '', (ROOT / file).read_text(), flags=re.M)
            code = re.sub(r'^\s*\*.*$|/\*\*.*?\*/', '', code, flags=re.M | re.S if file.endswith('.ts') else 0)
            with self.subTest(file=file):
                found = [x for x in literals.findings(file, code, known) if not (x[0] == 'number' and float(x[1]) in signs) and x[1] not in words and x[1] not in hours]
                self.assertEqual(found, [])

    def test_the_types(self):
        if not PACKED:
            self.skipTest('needs npm ci in functions/')
        done = subprocess.run(['functions/node_modules/.bin/tsc', '-p', 'functions'], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout), (0, ''))

    def test_exactly_the_libraries_of_the_design(self):
        package, lock = settings.read(ROOT / 'functions/package.json')['devDependencies'], settings.read(ROOT / 'functions/package-lock.json')['packages']
        self.assertEqual({name: package.get(name) for name in ('@panva/hpke-noble', 'hpke')}, {'@panva/hpke-noble': '1.1.9', 'hpke': '1.1.10'})
        self.assertEqual(lock['node_modules/@noble/post-quantum']['version'], '0.7.1')
        self.assertEqual({name.split('node_modules/')[-1] for name in lock if '/@noble/' in name}, {f'@noble/{name}' for name in ('post-quantum', 'curves', 'hashes', 'ciphers')})
        # The publisher of the pages installs the packages of the website without a network. It needs none of these.
        self.assertNotIn('hpke', (ROOT / 'package-lock.json').read_text())

    def test_the_results_are_those_of_the_page(self):
        page, more = settings.read(CONFIGURATION)['page'], settings.read(PROPOSED)
        results = {reply['page'] for reply in more['replies'].values()} | {page['returns'], page['unclear'], more['unsealed']}
        self.assertEqual(results, set(page['results']) | {'outdated'})  # the page learns it with outdated.patch


@unittest.skipUnless(PACKED, 'needs npm ci in functions/')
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

    def test_the_finished_script_is_the_one_of_its_sources(self):
        """With the key in the configuration the script lies in the repository. Without a key there must be none."""
        config, more = settings.read(CONFIGURATION), settings.read(PROPOSED)
        self.check_finished(ROOT / more['sealScript']['output'], config['sealingKey'])

    def check_finished(self, file, key):
        self.assertEqual(file.exists(), bool(key), 'python3 -m tools.seal_script makes it')
        if key:
            self.assertEqual(file.read_bytes(), seal_script.script(configuration(self.tmp, sealingKey=key)))

    def test_an_old_script_is_noticed(self):
        file = self.tmp / 'seal.js'
        self.check_finished(file, '')
        file.write_bytes(seal_script.script(configuration(self.tmp)))
        self.check_finished(file, KEY)
        for key in ('', KEY.replace('A', 'B', 1)):
            with self.subTest(key=key[:1]), self.assertRaises(AssertionError):
                self.check_finished(file, key)

    def test_the_times_of_the_cleaning_fit_together(self):
        whole = settings.load(configuration(self.tmp))
        seal_script.check(whole)
        for change in ({'cleanCounterHours': 48}, {'cleanCounterHours': 24}, {'cleanEntryDays': 30}, {'cleanEntryDays': 2}, {'drainHours': 24 * 28}, {'counterHours': 25}, {'holdingDays': 29}):
            with self.subTest(change=change):
                with self.assertRaisesRegex(settings.ConfigurationError, 'cleanCounterHours|cleanEntryDays'):
                    seal_script.check(whole | change)
                with self.assertRaises(settings.ConfigurationError):
                    seal_script.script(configuration(self.tmp, **change))

    def refused(self, reason, whole, changes):
        for change in changes:
            with self.subTest(change=change):
                with self.assertRaisesRegex(settings.ConfigurationError, reason):
                    seal_script.check(whole | change)
                with self.assertRaisesRegex(settings.ConfigurationError, reason):
                    seal_script.script(configuration(self.tmp, **change))

    def test_the_limits_fit_together(self):
        whole = settings.load(configuration(self.tmp))
        most = whole['blockNetworks'] * whole['dayLimit']
        self.refused('dayLimit must be below oddDayLeast', whole, ({'dayLimit': whole['oddDayLeast']}, {'oddDayLeast': whole['dayLimit']}))
        self.refused('dayTotal must be above', whole, ({'dayTotal': most}, {'dayLimit': whole['dayLimit'] + 14}, {'blockNetworks': 300}))
        seal_script.check(whole | {'dayTotal': most + 1, 'oddDayLeast': whole['dayLimit'] + 1})

    def test_no_name_stands_for_two_things(self):
        whole = settings.load(configuration(self.tmp))
        names, collector = whole['names'], whole['collector']
        self.refused('names must differ', whole, [{'names': names | {'total': names[other]}} for other in names if other != 'total'])
        self.refused('paths must differ', whole, ({'collector': collector | {'permitPath': collector['entriesPath']}}, {'collector': collector | {'entriesPath': whole['answersPath']}}, {'answersPath': collector['permitPath']}))

    def test_without_a_key_there_is_no_script(self):
        with self.assertRaisesRegex(settings.ConfigurationError, 'needs the setting sealingKey'):
            seal_script.script(configuration(self.tmp, sealingKey=''))


if __name__ == '__main__':
    unittest.main()
