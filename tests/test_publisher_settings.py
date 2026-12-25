"""The settings of the page publisher have the form of tools/settings.py, and its browser test has none in the code."""

import json
from pathlib import Path
import unittest

from tests import test_literals as literals
from tools import settings

ROOT = Path(__file__).resolve().parents[1] / 'configuration'
FILES = ('publisher.json', 'publisher-test.json', 'host.example.json')
SCRIPT = 'tools/publisher-browser.cjs'


class PublisherSettingsTest(unittest.TestCase):
    def test_the_files_fit_their_schemas(self):
        for name in FILES:
            with self.subTest(name=name):
                settings.load(ROOT / name)

    def test_every_key_is_required_and_every_pattern_is_anchored(self):
        def walk(schema, where):
            if schema['type'] == 'object':
                self.assertEqual(sorted(schema['required']), sorted(schema['properties']), where)
                for key, part in schema['properties'].items():
                    walk(part, f'{where}.{key}')
                if schema['additionalProperties']:
                    walk(schema['additionalProperties'], f'{where}.*')
            elif schema['type'] == 'array':
                walk(schema['items'], f'{where}[]')
            elif schema['type'] == 'string':
                self.assertTrue(schema['pattern'].startswith('^(?:') and schema['pattern'].endswith(')$'), where)
        for name in FILES:
            walk(settings.read(ROOT / settings.read(ROOT / name)['$schema']), name)

    def test_no_settings_in_the_browser_test(self):
        known = set(literals.values(settings.load(ROOT / 'publisher-test.json')))
        code = (literals.ROOT / SCRIPT).read_text()
        self.assertEqual(literals.findings(SCRIPT, code, known), [])
        self.assertTrue(literals.findings(SCRIPT, code + "\nconst x = '/labs/market-intelligence-pulse/';", known))


if __name__ == '__main__':
    unittest.main()
