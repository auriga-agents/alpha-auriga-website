"""Projects page (AW-PRJ-01 to 04): schema, zero literals, layout, completeness, accessibility and redaction."""

import copy
from html import unescape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import tempfile
import unittest

from tests import test_foreign as foreign, test_literals as literals
from tools import projects_page as pp, settings

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'configuration/projects.json'
DATA = ROOT / 'data/projects/projects.json'
CODE = ('tools/projects_page.py', 'assets/projects.js', 'assets/projects.css')


class HtmlCheck(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.ids, self.attrs, self.heads = [], [], []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id'):
            self.ids.append(attrs['id'])
        self.attrs.append((tag, attrs))
        if re.fullmatch(r'h[1-6]', tag):
            self.heads.append(int(tag[1]))


class ProjectsSchemaAndLiteralsTest(unittest.TestCase):
    def check_schema_strict(self, path):
        raw = settings.read(path)
        schema = settings.read(path.parent / raw['$schema'])
        settings.load(path)

        def walk(node, where):
            if node['type'] == 'object':
                self.assertEqual(sorted(node['required']), sorted(node['properties']), where)
                for key, part in node['properties'].items():
                    walk(part, f'{where}.{key}')
                if node['additionalProperties']:
                    walk(node['additionalProperties'], f'{where}.*')
            elif node['type'] == 'array':
                walk(node['items'], f'{where}[]')
            elif node['type'] == 'string':
                self.assertTrue(node['pattern'].startswith('^(?:') and node['pattern'].endswith(')$'), where)

        walk(schema, path.name)

    def test_both_files_fit_strict_schemas_and_refuse_missing_or_unknown_keys(self):
        for file in (CONFIG, DATA):
            with self.subTest(file=file.name):
                self.check_schema_strict(file)
                whole = settings.read(file)
                schema = settings.read(file.parent / whole['$schema'])
                with tempfile.TemporaryDirectory() as tmp:
                    (Path(tmp) / 'probe.schema.json').write_text(json.dumps(schema))
                    probe = Path(tmp) / 'probe.json'
                    probe.write_text(json.dumps(whole | {'$schema': './probe.schema.json', 'unexpectedKey': 1}))
                    with self.assertRaisesRegex(settings.ConfigurationError, r'Unknown key: configuration\.unexpectedKey'):
                        settings.load(probe)
                    for key in list(whole):
                        if key == '$schema':
                            continue
                        reduced = copy.deepcopy(whole)
                        del reduced[key]
                        probe.write_text(json.dumps(reduced | {'$schema': './probe.schema.json'}))
                        with self.assertRaisesRegex(settings.ConfigurationError, rf'^Missing key: configuration\.{re.escape(key)}$'):
                            settings.load(probe)

    def test_no_settings_or_defaults_in_projects_code(self):
        known = set(literals.values(settings.read(CONFIG)))
        for name in CODE:
            with self.subTest(name=name):
                self.assertEqual(literals.findings(name, (ROOT / name).read_text(encoding='utf-8'), known), [])
        # Negative controls prove planted literals or defaults are found.
        self.assertTrue(literals.findings('x.py', "LIMIT = 14\n", known))
        self.assertTrue(literals.findings('x.py', "def f(x=1): return x\n", known))
        self.assertTrue(literals.findings('x.js', "const q = '(max-width: 900px)'\n", known))
        self.assertTrue(literals.findings('x.js', "const x = a ?? 1\n", known))
        self.assertTrue(literals.findings('x.css', ".aa-projects { color: #ffffff; }\n", known))
        self.assertTrue(literals.findings('x.css', ".aa-projects { gap: 1rem; }\n", known))


class ProjectsPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = pp.Catalog(CONFIG)

    def test_pages_match_sources_and_are_deterministic(self):
        second = pp.Catalog(CONFIG)
        for lang, t in self.catalog.config['languages'].items():
            qmd = self.catalog.qmd(lang)
            self.assertEqual(qmd, second.qmd(lang))
            self.assertEqual((ROOT / t['source']).read_text(encoding='utf-8'), qmd)

    def test_all_projects_and_relations_present_in_html_and_markdown(self):
        self.assertEqual(len(self.catalog.galaxies), 4)
        self.assertEqual(len(self.catalog.items), 20)
        with tempfile.TemporaryDirectory() as tmp:
            self.catalog.write_markdown(Path(tmp))
            for lang, t in self.catalog.config['languages'].items():
                html = self.catalog.html_body(lang)
                md = (Path(tmp) / t['markdown']).read_text(encoding='utf-8')
                parsed = HtmlCheck(html)
                self.assertEqual(len(parsed.ids), len(set(parsed.ids)), lang)
                id_set = set(parsed.ids)
                for _, attrs in parsed.attrs:
                    for key in ('aria-labelledby', 'aria-describedby'):
                        if attrs.get(key):
                            self.assertLessEqual(set(attrs[key].split()), id_set)
                    for ref in re.findall(r'url\(#([^)]+)\)', attrs.get('fill', '')):
                        self.assertIn(ref, id_set)
                # Heading hierarchy inside the article (title h1 comes from Quarto)
                self.assertEqual(parsed.heads[0], 2)
                for a, b in zip(parsed.heads, parsed.heads[1:]):
                    self.assertLessEqual(b - a, 1, lang)
                # Complete content in both HTML text section and standalone Markdown
                plain_html = unescape(html)
                for p in self.catalog.items:
                    tx = p['texts'][lang]
                    self.assertEqual(html.count(f'id="p-{p["id"]}"'), 1)
                    self.assertEqual(html.count(f'data-project="{p["id"]}"'), 3)  # wide SVG, phone SVG, text card
                    for field in ('name', 'purpose', 'relations', 'state'):
                        self.assertIn(tx[field], plain_html)
                        self.assertIn(tx[field], md)
                    for link in p['publicLinks']:
                        self.assertIn(link['url'], html)
                        self.assertIn(link['url'], md)

    def test_no_foreign_loads_storage_network_or_leaked_internals(self):
        files = [ROOT / 'en/projects.qmd', ROOT / 'de/projects.qmd', ROOT / 'assets/projects.css', ROOT / 'assets/projects.js']
        self.assertEqual(foreign.scan(ROOT, files), {})
        js = (ROOT / 'assets/projects.js').read_text(encoding='utf-8')
        self.assertNotRegex(js, r'fetch\(|XMLHttp|Storage|cookie|sendBeacon|innerHTML|outerHTML|insertAdjacent|eval\(|import\(')
        # CSS stays strictly scoped to .aa-projects
        css = re.sub(r'/\*.*?\*/', '', self.catalog.style_text(), flags=re.S)
        rules = [s.strip() for s in re.findall(r'([^{}]+)\{', css) if not s.strip().startswith('@')]
        self.assertGreater(len(rules), 30)
        for rule in rules:
            for part in re.split(r',(?![^(]*\))', rule):
                self.assertRegex(part.strip(), r'^\.aa-projects\b')
        # Privacy / redaction checks: no local paths, hostnames, accounts, financial figures or Telegram IDs
        forbidden = re.compile(r'/Users/|~/Workspaces|127\.0\.0\.1|uranus-2|\bu2(?:ai|bamaup|knowledge|db)\b|\bingoadm\b|\$\d|\bEUR\b|€|Telegram\s+\d', re.I)
        for path in (DATA, ROOT / 'en/projects.qmd', ROOT / 'de/projects.qmd'):
            self.assertIsNone(forbidden.search(path.read_text(encoding='utf-8')), path.name)

    def test_navigation_menus_link_to_projects_page(self):
        for lang, label in (('en', 'Our projects'), ('de', 'Unsere Projekte')):
            cfg = (ROOT / lang / '_quarto.yml').read_text(encoding='utf-8')
            self.assertIn(f'text: "{label}"', cfg)
            self.assertIn('href: projects.qmd', cfg)


if __name__ == '__main__':
    unittest.main()
