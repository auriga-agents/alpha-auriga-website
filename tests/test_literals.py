"""The tools for the survey results have no settings in their code: no address, ID, path, name, text, colour, limit or default."""

import ast
import copy
import json
from pathlib import Path
import re
import tempfile
import unittest

from tools import settings

ROOT = Path(__file__).resolve().parents[1]
CONFIGURATION = ROOT / 'configuration/survey-2025.json'
CODE = ('tools/results.py', 'tools/settings.py', 'tools/results-browser.cjs')
SETTING = re.compile(r'''https?://|\b\d{1,3}(?:\.\d{1,3}){3}\b|\#[0-9a-f]{6}\b|rgba?\(|\b[0-9a-f]{24,}\b|\d(?:px|rem|em)\b|
                         \w\.(?:json|md|html|qmd|txt|js|css|webp)\b|\b\d{4}-\d{2}-\d{2}\b|^(?:en|de)$''', re.X | re.I)
NUMBERS = {0, 1, 2, 100}  # nothing, one, half or an indentation, percent
# Words of the configuration that are also names of keys or parts of HTML and of the command line.
SHARED = {'results', 'answers', 'answer', 'people', 'participants', 'date', 'development', 'title'}


def values(data):
    """Every text and name that the configuration sets."""
    if isinstance(data, dict):
        for value in data.values():
            yield from values(value)
    elif isinstance(data, list):
        for value in data:
            yield from values(value)
    elif isinstance(data, str) and len(data) > 3 and data not in SHARED:
        yield data


def wrong_text(text, known):
    return bool(SETTING.search(text)) or any(re.search(rf'(?<!\w){re.escape(value)}(?!\w)', text) for value in known)


def in_python(code, known):
    tree, found = ast.parse(code), []
    notes = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and id(node) not in notes:
            value = node.value
            if isinstance(value, str) and wrong_text(value, known) or type(value) in (int, float) and value not in NUMBERS:
                found.append((node.lineno, value))
        elif isinstance(node, (ast.FunctionDef, ast.Lambda)) and (node.args.defaults or any(node.args.kw_defaults)):
            found.append((node.lineno, 'default of an argument'))
        elif isinstance(node, ast.Call):
            name = getattr(node.func, 'attr', getattr(node.func, 'id', ''))
            if name in ('get', 'getenv', 'setdefault') and len(node.args) > 1 or any(k.arg == 'default' for k in node.keywords):
                found.append((node.lineno, 'default value'))
    return found


def in_script(code, known):
    found = []
    code = re.sub(r'^\s*//.*$', '', code, flags=re.M)
    strings = r"""'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`"""
    for m in re.finditer(strings, code):
        text = re.sub(r'\$\{[^}]*\}', '', m[1] or m[2] or m[3] or '')
        if wrong_text(text, known):
            found.append((code[:m.start()].count('\n') + 1, text))
    bare = re.sub(strings, lambda m: "''" if m[3] is None else ' '.join(re.findall(r'\$\{([^}]*)\}', m[3])), code)
    found += [('number', n) for n in re.findall(r'(?<![\w.])(?:\d+\.?\d*|\.\d+)(?![\w.])', bare) if float(n) not in NUMBERS]
    found += [('default', m) for m in re.findall(r'\?\?|\|\|\s*[\'"`\d]|[({,]\s*\{?\w+ = (?:true|false|[\'"`\d{])', bare)]
    return found


def findings(name, code, known):
    return (in_python if name.endswith('.py') else in_script)(code, known)


class LiteralTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.known = set(values(settings.read(CONFIGURATION)))

    def test_no_settings_in_the_code(self):
        for name in CODE:
            with self.subTest(name=name):
                self.assertEqual(findings(name, (ROOT / name).read_text(), self.known), [])

    def test_a_setting_in_the_code_is_found(self):
        for line in ("BASE = '6b2e7986857b388b35c8a473'", "SMALLEST = 3", "SITE = 'https://example.org/'", "FILE = ROOT / 'data/other.json'",
                     "COLOR = '#66bb6a'", "GROUPS = ('female', 'male')", "x = c.get('limit', 1)", "def f(limit=1): pass", "f = lambda limit=1: limit",
                     "parser.add_argument('--limit', default=1)", "x = f'<h1>Survey results</h1>'", "lang = 'de'", "HOLD = .65", "DAY = '2026-12-25'"):
            with self.subTest(line=line):
                self.assertTrue(findings('x.py', line, self.known))
        for line in ("const root = 'http://127.0.0.1:39188';", 'const wait = 8000;', "click('.cc-nb-okagree')", 'const root = "http://127.0.0.1:39188";', 'click(".cc-nb-okagree")', 'const f = (page, js = true) => js;',
                     'const x = c.limit ?? 1;', "const name = c.name || 'x';", 'goto(`${root}/results.html`)'):
            with self.subTest(line=line):
                self.assertTrue(findings('x.cjs', line, self.known))


class SettingsTest(unittest.TestCase):
    def load(self, data, schema=None):
        with tempfile.TemporaryDirectory() as tmp:
            schema = schema or settings.read(CONFIGURATION.parent / settings.read(CONFIGURATION)['$schema'])
            (Path(tmp) / 'schema.json').write_text(json.dumps(schema))
            file = Path(tmp) / 'configuration.json'
            file.write_text(data if isinstance(data, str) else json.dumps(data | {'$schema': 'schema.json'}))
            return settings.load(file)

    def test_every_missing_key_is_refused_by_name(self):
        whole = settings.read(CONFIGURATION)
        self.load(whole)

        def places(value, schema, path=()):
            if schema['type'] == 'object':
                for key in value:
                    if key in schema['properties'] and key != '$schema':
                        yield *path, key
                    yield from places(value[key], schema['properties'][key] if key in schema['properties'] else schema['additionalProperties'], (*path, key))
            elif schema['type'] == 'array':
                yield from places(value[0], schema['items'], (*path, 0))

        found = list(places(whole, settings.read(CONFIGURATION.parent / whole['$schema'])))
        self.assertGreater(len(found), 70)
        for path in found:
            data = copy.deepcopy(whole)
            parent = data
            for step in path[:-1]:
                parent = parent[step]
            del parent[path[-1]]
            with self.subTest(path=path), self.assertRaisesRegex(settings.ConfigurationError, rf'^Missing key: .*\.{path[-1]}$'):
                self.load(data)

    def test_unknown_repeated_and_wrong_entries_are_refused_by_name(self):
        whole = settings.read(CONFIGURATION)
        for change, reason in (({'extra': 1}, r'Unknown key: configuration\.extra'), ({'smallestGroup': 2}, 'Too small: configuration.smallestGroup'),
                               ({'smallestGroup': '3'}, 'smallestGroup must be of type integer'), ({'smallestGroup': True}, 'must be of type integer'),
                               ({'counts': '../other'}, 'Unexpected value: configuration.counts'), ({'groups': []}, 'Too few entries: configuration.groups'),
                               ({'release': whole['release'] | {'extra': 1}}, r'Unknown key: configuration\.release\.extra')):
            with self.subTest(change=change), self.assertRaisesRegex(settings.ConfigurationError, reason):
                self.load(whole | change)
        with self.assertRaisesRegex(settings.ConfigurationError, 'Repeated key: counts'):
            self.load('{"counts": 1, "counts": 2}')
        with self.assertRaisesRegex(settings.ConfigurationError, 'Missing key: \\$schema'):
            self.load('{}')
        with self.assertRaisesRegex(settings.ConfigurationError, 'Unknown keyword in the schema of configuration: default'):
            self.load({}, {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': False, 'default': {}})

    def test_every_pattern_covers_the_whole_value(self):
        # JSON Schema searches for a pattern anywhere in the value, so other checkers need the anchors.
        text = (CONFIGURATION.parent / settings.read(CONFIGURATION)['$schema']).read_text()
        patterns = re.findall(r'"pattern": "(.*)"', text)
        self.assertTrue(patterns)
        self.assertEqual([p for p in patterns if not (p.startswith('^(?:') and p.endswith(')$'))], [])

    def test_the_schema_has_no_optional_key(self):
        def walk(schema):
            if schema['type'] == 'object':
                self.assertEqual(sorted(schema['required']), sorted(schema['properties']))
                for part in [*schema['properties'].values(), *([schema['additionalProperties']] if schema['additionalProperties'] else [])]:
                    walk(part)
            elif schema['type'] == 'array':
                walk(schema['items'])
        walk(settings.read(CONFIGURATION.parent / settings.read(CONFIGURATION)['$schema']))


if __name__ == '__main__':
    unittest.main()
