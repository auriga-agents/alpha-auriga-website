"""Projects page (AW-PRJ-01 to 04): schema, zero literals, layout, relations, rendered HTML, completeness, accessibility and redaction."""

import copy
from html import unescape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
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


def unlinked_relation_mentions(entries, relations, lang):
    """Return (entry_id, mentioned_id) pairs where a relations text names a project not linked in relations."""
    linked = set()
    for rel in relations:
        linked.add((rel['from'], rel['to']))
        linked.add((rel['to'], rel['from']))
    missing = []
    for entry in entries:
        text = entry['texts'][lang]['relations']
        for other in entries:
            if other['id'] == entry['id']:
                continue
            forms = {
                other['texts'][lang]['name'],
                other['texts'][lang]['shortName'],
                other['texts'][lang]['name'].replace(' ', '-'),
            }
            if any(re.search(rf'(?<!\w){re.escape(form)}(?!\w)', text, flags=re.I) for form in forms):
                if (entry['id'], other['id']) not in linked:
                    missing.append((entry['id'], other['id']))
    return missing


def quarto_margin_findings(html):
    """Return findings if Quarto injected margin-layout classes or <aside> into the projects root."""
    match = re.search(r'<div class="[^"]*\baa-projects\b[^"]*"[^>]*>.*?(?=<script\b)', html, flags=re.S)
    if not match:
        return ['missing .aa-projects container']
    parsed = HtmlCheck(match[0])
    bad_classes = {'page-columns', 'page-full', 'column-margin', 'margin-sidebar'}
    findings = []
    saw_atlas = False
    saw_peek = False
    for tag, attrs in parsed.attrs:
        classes = set((attrs.get('class') or '').split())
        if tag == 'aside':
            findings.append('unexpected <aside> inside .aa-projects')
        overlap = classes & bad_classes
        if overlap:
            findings.append(f'Quarto layout classes {sorted(overlap)} on <{tag}>')
        if 'atlas' in classes:
            saw_atlas = True
        if 'peek' in classes:
            saw_peek = True
            if tag != 'div' or attrs.get('role') != 'region':
                findings.append(f'unexpected .peek element <{tag} role={attrs.get("role")!r}>')
    if not saw_atlas:
        findings.append('missing .atlas element')
    if not saw_peek:
        findings.append('missing .peek element')
    return findings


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
        cls.raw_data = settings.read(DATA)

    def test_pages_match_sources_and_are_deterministic(self):
        second = pp.Catalog(CONFIG)
        for lang, t in self.catalog.config['languages'].items():
            qmd = self.catalog.qmd(lang)
            self.assertEqual(qmd, second.qmd(lang))
            self.assertEqual((ROOT / t['source']).read_text(encoding='utf-8'), qmd)

    def test_all_projects_and_relations_present_in_html_and_markdown(self):
        self.assertEqual([g['id'] for g in self.catalog.galaxies], [g['id'] for g in self.raw_data['galaxies']])
        self.assertEqual([p['id'] for p in self.catalog.items], [p['id'] for p in self.raw_data['entries']])
        self.assertEqual(len(self.catalog.relations), len(self.raw_data['relations']))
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

    def test_every_project_named_in_relations_text_has_a_relation(self):
        for lang in self.catalog.config['languages']:
            with self.subTest(lang=lang):
                self.assertEqual(unlinked_relation_mentions(self.catalog.items, self.catalog.relations, lang), [])
        # Negative control: dropping one relation is caught in both languages.
        trimmed = [rel for rel in self.catalog.relations if not (rel['from'] == 'project-scaffolder' and rel['to'] == 'hassaleh-dars')]
        for lang in self.catalog.config['languages']:
            self.assertIn(('hassaleh-dars', 'project-scaffolder'), unlinked_relation_mentions(self.catalog.items, trimmed, lang))

    def test_relation_direction_and_subproject_labels(self):
        sub_edges = [rel for rel in self.catalog.relations if rel['kind'] == 'subproject']
        self.assertTrue(sub_edges)
        for lang, t in self.catalog.config['languages'].items():
            html = self.catalog.html_body(lang)
            for rel in sub_edges:
                child_id, parent_id = rel['to'], rel['from']
                parent_name = self.catalog.project_by_id[parent_id]['texts'][lang]['name']
                child_name = self.catalog.project_by_id[child_id]['texts'][lang]['name']
                child_card = re.search(rf'<article id="p-{re.escape(child_id)}"(?:\s|>).*?</article>', html, flags=re.S)[0]
                parent_card = re.search(rf'<article id="p-{re.escape(parent_id)}"(?:\s|>).*?</article>', html, flags=re.S)[0]
                self.assertIn(f'<strong>{t["subprojectOfLabel"]}:</strong> <a href="#p-{parent_id}">{parent_name}</a>', unescape(child_card))
                inc_match = re.search(rf'<strong>{re.escape(t["incomingLabel"])}:</strong>.*?</li>', unescape(child_card))
                if inc_match:
                    self.assertNotIn(f'href="#p-{parent_id}"', inc_match[0])
                self.assertIn(f'<strong>{t["subprojectsLabel"]}:</strong>', unescape(parent_card))
                self.assertIn(f'<a href="#p-{child_id}">{child_name}</a>', unescape(parent_card))

    def test_undrawn_relations_are_noted_and_stay_complete_in_lists(self):
        drawn = self.catalog.drawn_relations()
        omitted = [rel for rel in self.catalog.relations if rel['draw'] != 'map']
        for lang, t in self.catalog.config['languages'].items():
            html = self.catalog.html_body(lang)
            self.assertEqual(html.count('data-from="'), len(drawn) * 2)  # wide SVG and phone SVG
            if omitted:
                self.assertIn(t['omittedEdgesNote'], unescape(html))
                for rel in omitted:
                    target_card = re.search(rf'<article id="p-{re.escape(rel["to"])}"(?:\s|>).*?</article>', html, flags=re.S)[0]
                    source_card = re.search(rf'<article id="p-{re.escape(rel["from"])}"(?:\s|>).*?</article>', html, flags=re.S)[0]
                    self.assertIn(f'href="#p-{rel["from"]}"', target_card)
                    self.assertIn(f'href="#p-{rel["to"]}"', source_card)

    def test_rendered_projects_pages_have_no_quarto_margin_classes(self):
        # Negative controls prove Quarto margin classes and <aside> are caught.
        self.assertTrue(quarto_margin_findings('<div class="aa-projects"><div class="atlas page-columns page-full"><div class="peek" role="region"></div></div></div><script></script>'))
        self.assertTrue(quarto_margin_findings('<div class="aa-projects"><div class="atlas"><aside class="peek"></aside></div></div><script></script>'))
        site_pages = {
            lang: ROOT / '_site' / t['directory'] / (self.catalog.config['pageSlug'] + '.html')
            for lang, t in self.catalog.config['languages'].items()
        }
        if all(path.exists() for path in site_pages.values()):
            for lang, path in site_pages.items():
                with self.subTest(lang=lang, path=path.name):
                    self.assertEqual(quarto_margin_findings(path.read_text(encoding='utf-8')), [])
        else:
            for lang, t in self.catalog.config['languages'].items():
                with tempfile.TemporaryDirectory() as tmp:
                    out = Path(tmp) / 'projects.html'
                    subprocess.run(
                        ['quarto', 'render', str(ROOT / t['source']), '--to', 'html', '--output', out.name, '--output-dir', tmp],
                        check=True, capture_output=True, text=True,
                    )
                    self.assertEqual(quarto_margin_findings(out.read_text(encoding='utf-8')), [])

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
