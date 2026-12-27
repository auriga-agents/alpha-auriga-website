"""Projects page (AW-PRJ-01 to 04): schema, zero literals, layout, relations, rendered HTML, completeness, accessibility and redaction."""

import copy
from html import unescape
from html.parser import HTMLParser
import json
import math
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
EXPECTED_PLANNED = {
    ('project-scaffolder', 'alpha-auriga-website'),
    ('project-scaffolder', 'market-intelligence-pulse'),
    ('e-dub-ba-a', 'project-scaffolder'),
    ('hassaleh-episteme', 'hassaleh-nig-kas'),
    ('hassaleh-habitat', 'hassaleh-nig-kas'),
    ('vigil', 'hassaleh-nig-kas'),
    ('vigil', 'idao'),
    ('market-intelligence-pulse', 'alpha-auriga-website'),
    ('mul-al-lul', 'hassaleh-habitat'),
    ('hassaleh-canon', 'hassaleh-nexus'),
    ('project-scaffolder', 'hassaleh-nexus'),
    ('hassaleh-nig-kas', 'hassaleh-nexus'),
    ('kisib', 'hassaleh-nexus'),
    ('project-scaffolder', 'hassaleh-rabt'),
    ('hassaleh-canon', 'hassaleh-rabt'),
    ('vigil', 'hassaleh-rabt'),
}


class HtmlCheck(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.ids, self.attrs, self.heads, self.texts = [], [], [], []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id'):
            self.ids.append(attrs['id'])
        self.attrs.append((tag, attrs))
        if re.fullmatch(r'h[1-6]', tag):
            self.heads.append(int(tag[1]))

    def handle_data(self, data):
        stripped = ' '.join(data.split())
        if stripped:
            self.texts.append(stripped)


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


def css_blocks(css):
    """Yield (outer rule, selector, declarations) for every innermost block of a style."""
    outer, start = [], 0
    for m in re.finditer(r'[{}]', css):
        text = css[start:m.start()].strip()
        if m[0] == '{':
            outer.append(text)
        else:
            if text:
                yield outer[:-1], outer[-1], text
            outer.pop()
        start = m.end()


def motion_findings(css):
    """Movements that ignore the wish for less motion, or that last longer than five seconds (WCAG 2.2.2)."""
    findings = []
    for outer, selector, text in css_blocks(re.sub(r'/\*.*?\*/', '', css, flags=re.S)):
        for name, value in re.findall(r'(?:^|;)\s*(animation[\w-]*|transition[\w-]*)\s*:\s*([^;]+)', text):
            if not any('prefers-reduced-motion: no-preference' in rule for rule in outer):
                findings.append(f'{selector}: {name} for everybody')
            total = 0
            for part in value.split(','):
                times = [float(n) for n in re.findall(r'(?<![\w.])(\d*\.?\d+)s\b', part)]
                counts = [float(n) for n in re.findall(r'(?<![\w.-])(\d+)(?=\s|$)', part)]
                total += sum(times) * (counts[0] if counts else 1)
            if total > 5 or 'infinite' in value:
                findings.append(f'{selector}: {name} lasts {total} s')
    return findings


def extract_projects_root(html):
    match = re.search(r'<div class="[^"]*\baa-projects\b[^"]*"[^>]*>.*?(?=\n?<script\b)', html, flags=re.S)
    return match[0] if match else ''


def normalize_attrs(tag, attrs, strip_heading_anchored):
    out = {}
    for key, value in attrs.items():
        if key == 'hidden' and value in (None, ''):
            out[key] = ''
        elif key == 'class':
            classes = set((value or '').split())
            if strip_heading_anchored and re.fullmatch(r'h[1-6]', tag):
                classes.discard('anchored')
            if classes:
                out[key] = tuple(sorted(classes))
        else:
            out[key] = value
    return out


def rendered_page_findings(rendered_html, generated_html_body):
    """Compare rendered page root against generated html_body; catch stale _site, <aside>, extra classes and source modals."""
    findings = []
    page_ids = set(HtmlCheck(rendered_html).ids)
    if 'quarto-embedded-source-code-modal' in page_ids or 'quarto-code-tools-source' in page_ids:
        findings.append('rendered page contains Quarto source-code modal or button')
    rendered_root = extract_projects_root(rendered_html)
    generated_root = extract_projects_root(generated_html_body)
    if not rendered_root:
        return findings + ['missing .aa-projects container in rendered HTML']
    if not generated_root:
        return findings + ['missing .aa-projects container in generated HTML']
    rendered = HtmlCheck(rendered_root)
    generated = HtmlCheck(generated_root)

    for label, parsed in (('generated', generated), ('rendered', rendered)):
        saw_atlas, saw_peek = False, False
        for tag, attrs in parsed.attrs:
            classes = set((attrs.get('class') or '').split())
            if tag == 'aside':
                findings.append(f'unexpected <aside> inside {label} .aa-projects')
            if 'atlas' in classes:
                saw_atlas = True
            if 'peek' in classes:
                saw_peek = True
                if tag != 'div' or attrs.get('role') != 'region' or not attrs.get('id') or 'aria-live' in attrs:
                    findings.append(f'unexpected {label} .peek element <{tag} attrs={attrs!r}>')
        if not saw_atlas:
            findings.append(f'missing .atlas element in {label} HTML')
        if not saw_peek:
            findings.append(f'missing .peek element in {label} HTML')

    if len(rendered.attrs) != len(generated.attrs):
        findings.append(f'rendered root tag count ({len(rendered.attrs)}) differs from generated html_body ({len(generated.attrs)})')
        return findings

    for idx, ((r_tag, r_attrs), (g_tag, g_attrs)) in enumerate(zip(rendered.attrs, generated.attrs)):
        if r_tag != g_tag:
            findings.append(f'element {idx} tag mismatch: rendered <{r_tag}> vs generated <{g_tag}>')
            continue
        r_classes = set((r_attrs.get('class') or '').split())
        g_classes = set((g_attrs.get('class') or '').split())
        if re.fullmatch(r'h[1-6]', r_tag):
            r_classes.discard('anchored')
        if r_classes != g_classes:
            findings.append(f'element {idx} <{r_tag}> classes {sorted(r_classes)} differ from generated {sorted(g_classes)}')
        r_norm = normalize_attrs(r_tag, r_attrs, strip_heading_anchored=True)
        g_norm = normalize_attrs(g_tag, g_attrs, strip_heading_anchored=False)
        if r_norm != g_norm:
            findings.append(f'element {idx} <{r_tag}> attributes differ from generated html_body')

    if rendered.texts != generated.texts:
        findings.append('rendered root text differs from generated html_body (outdated _site)')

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

    def test_geometry_helpers_fail_loudly_without_hidden_fallbacks(self):
        with self.assertRaises(ValueError):
            pp.trim_curve([(0, 0), (1, 0), (2, 0)], 50, 50, 20)
        with self.assertRaises(ValueError):
            pp.trim_curve([(0, 0), (5, 0), (10, 0)], 8, 8, 20)
        with self.assertRaises(ValueError):
            pp.quadratic_mid((10, 10), (10, 10), 20)

    def test_single_wide_break_configured_kinds_and_data_colors(self):
        catalog = pp.Catalog(CONFIG)
        wide_break = catalog.config['wideBreak']
        css = catalog.style_text()
        self.assertIn(f'@media (max-width: {wide_break})', css)
        for g in catalog.arms:
            self.assertIn(f'.aa-projects .g-{g["id"]} {{ --g: {g["color"]}; }}', css)
        for lang, t in catalog.config['languages'].items():
            self.assertIn('{arms}', t['mapLabel'])
            body = catalog.html_body(lang)
            self.assertIn(f'data-narrow-query="(max-width: {wide_break})"', body)
            self.assertIn(t['mapLabel'].format(arms=len(catalog.arms)), unescape(body))
            self.assertNotIn('{arms}', body)
        # Shared names stand in configuration, not duplicated as literals in code.
        for name in CODE:
            text = (ROOT / name).read_text(encoding='utf-8')
            self.assertNotIn('--peek', text, name)
        self.assertNotRegex((ROOT / 'tools/projects_page.py').read_text(encoding='utf-8'), r'''['"#=]p-''')
        self.assertNotRegex((ROOT / 'assets/projects.js').read_text(encoding='utf-8'), r'''['"#=]p-''')


class ProjectsPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = pp.Catalog(CONFIG)

    def test_pages_match_sources_and_are_deterministic(self):
        second = pp.Catalog(CONFIG)
        for lang, t in self.catalog.config['languages'].items():
            qmd = self.catalog.qmd(lang)
            self.assertEqual(qmd, second.qmd(lang))
            self.assertIn('\ncode-tools: false\ntoc: false\n', qmd)
            self.assertEqual((ROOT / t['source']).read_text(encoding='utf-8'), qmd)

    def test_all_projects_and_relations_present_in_html_and_markdown(self):
        prefix = self.catalog.config['panel']['entryPrefix']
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
                # Markdown sections match project and spiral arm entries independently
                md_arms = re.findall(r'^## (.+)$', md, flags=re.M)
                md_projects = re.findall(r'^### (.+)$', md, flags=re.M)
                self.assertEqual(md_arms, [g['texts'][lang]['name'] for g in self.catalog.arms])
                self.assertEqual(md_projects, [p['texts'][lang]['name'] for p in self.catalog.items])
                # Complete content in both HTML text section and standalone Markdown
                plain_html = unescape(html)
                for p in self.catalog.items:
                    tx = p['texts'][lang]
                    self.assertEqual(html.count(f'id="{prefix}{p["id"]}"'), 1)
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

    def test_relation_direction_subproject_labels_and_specific_edges(self):
        prefix = self.catalog.config['panel']['entryPrefix']
        # Point 4: hassaleh-episteme -> mac-ai-codex is builds-on (existing).
        ep_mac = [r for r in self.catalog.relations if r['from'] == 'hassaleh-episteme' and r['to'] == 'mac-ai-codex']
        self.assertEqual(len(ep_mac), 1)
        self.assertEqual((ep_mac[0]['kind'], ep_mac[0]['state']), ('builds-on', 'existing'))
        # Point 5: house-operations has no relations to a single other project.
        self.assertEqual([r for r in self.catalog.relations if 'house-operations' in (r['from'], r['to'])], [])

        sub_edges = [rel for rel in self.catalog.relations if rel['kind'] == 'subproject']
        self.assertTrue(sub_edges)
        for lang, t in self.catalog.config['languages'].items():
            html = self.catalog.html_body(lang)
            for rel in sub_edges:
                child_id, parent_id = rel['to'], rel['from']
                parent_name = self.catalog.project_by_id[parent_id]['texts'][lang]['name']
                child_name = self.catalog.project_by_id[child_id]['texts'][lang]['name']
                child_card = re.search(rf'<article id="{re.escape(prefix)}{re.escape(child_id)}"(?:\s|>).*?</article>', html, flags=re.S)[0]
                parent_card = re.search(rf'<article id="{re.escape(prefix)}{re.escape(parent_id)}"(?:\s|>).*?</article>', html, flags=re.S)[0]
                self.assertIn(f'<strong>{t["subprojectOfLabel"]}:</strong> <a href="#{prefix}{parent_id}">{parent_name}</a>', unescape(child_card))
                inc_match = re.search(rf'<strong>{re.escape(t["incomingLabel"])}:</strong>.*?</li>', unescape(child_card))
                if inc_match:
                    self.assertNotIn(f'href="#{prefix}{parent_id}"', inc_match[0])
                self.assertIn(f'<strong>{t["subprojectsLabel"]}:</strong>', unescape(parent_card))
                self.assertIn(f'<a href="#{prefix}{child_id}">{child_name}</a>', unescape(parent_card))

    def test_planned_relations_marked_in_panel_lists_and_markdown_only(self):
        prefix = self.catalog.config['panel']['entryPrefix']
        actual_planned = {(r['from'], r['to']) for r in self.catalog.relations if r['state'] == 'planned'}
        self.assertEqual(actual_planned, EXPECTED_PLANNED)
        drawn_planned = {(r['from'], r['to']) for r in self.catalog.relations if r['state'] == 'planned'}
        drawn_existing = {(r['from'], r['to']) for r in self.catalog.relations if r['state'] == 'existing'}

        for lang, t in self.catalog.config['languages'].items():
            mark = t['plannedMark']
            html = self.catalog.html_body(lang)
            md = self.catalog.markdown(lang)

            # Map SVG edges and legend carry planned class only for planned edges
            parsed = HtmlCheck(html)
            svg_planned, svg_existing = set(), set()
            for tag, attrs in parsed.attrs:
                if tag == 'g' and 'data-from' in attrs and 'data-to' in attrs:
                    pair = (attrs['data-from'], attrs['data-to'])
                    classes = set((attrs.get('class') or '').split())
                    if 'planned' in classes:
                        self.assertEqual(attrs.get('data-state'), 'planned')
                        svg_planned.add(pair)
                    else:
                        self.assertEqual(attrs.get('data-state'), 'existing')
                        svg_existing.add(pair)
            self.assertEqual(svg_planned, drawn_planned)
            self.assertEqual(svg_existing, drawn_existing)
            self.assertIn(f'<g class="edge planned">', html)
            self.assertIn(f'<span>{t["edgeStates"]["planned"]}</span>', unescape(html))
            self.assertIn(f'data-planned-mark="{mark}"', html)

            # Split Markdown by project section (### Name)
            md_sections = {}
            parts = re.split(r'^### (.+)$', md, flags=re.M)
            for name, body in zip(parts[1::2], parts[2::2]):
                md_sections[name] = body

            for p in self.catalog.items:
                pid = p['id']
                pname = p['texts'][lang]['name']
                card_html = re.search(rf'<article id="{re.escape(prefix)}{re.escape(pid)}"(?:\s|>).*?</article>', html, flags=re.S)[0]
                card_tag = HtmlCheck(card_html).attrs[0][1]
                # Taken from the relations themselves, not from the function that writes the page.
                def ends(here, there, sub):
                    return [(rel[there], (rel['from'], rel['to']) in EXPECTED_PLANNED) for rel in self.catalog.relations
                            if rel[here] == pid and (rel['kind'] == 'subproject') == sub]
                sub_of, inc = ends('to', 'from', True), ends('to', 'from', False)
                sub_p, out = ends('from', 'to', True), ends('from', 'to', False)
                groups = (
                    (t['subprojectOfLabel'], 'data-subproject-of-planned', sub_of),
                    (t['incomingLabel'], 'data-incoming-planned', inc),
                    (t['subprojectsLabel'], 'data-subprojects-planned', sub_p),
                    (t['outgoingLabel'], 'data-outgoing-planned', out),
                )
                for label, attr_name, group in groups:
                    # 1. Selection panel data attributes
                    expected_planned_ids = [other for other, is_planned in group if is_planned]
                    actual_panel_ids = [x for x in card_tag[attr_name].split(',') if x]
                    self.assertEqual(actual_panel_ids, expected_planned_ids, (lang, pid, attr_name))

                    if not group:
                        continue

                    # 2. HTML text list card
                    li_match = re.search(rf'<li><strong>{re.escape(label)}:</strong>\s*(.*?)</li>', unescape(card_html), flags=re.S)
                    self.assertIsNotNone(li_match, (lang, pid, label))
                    li_items = [item.strip() for item in li_match[1].split(',')]
                    self.assertEqual(len(li_items), len(group), (lang, pid, label))
                    for item_html, (other, is_planned) in zip(li_items, group):
                        other_name = self.catalog.project_by_id[other]['texts'][lang]['name']
                        expected_fragment = (
                            f'<a href="#{prefix}{other}">{other_name}</a> <span class="rel-planned">{mark}</span>'
                            if is_planned else f'<a href="#{prefix}{other}">{other_name}</a>'
                        )
                        self.assertEqual(item_html, expected_fragment, (lang, pid, label, other))

                    # 3. Standalone Markdown
                    md_match = re.search(rf'^- \*\*{re.escape(label)}:\*\* (.+)$', md_sections[pname], flags=re.M)
                    self.assertIsNotNone(md_match, (lang, pid, label))
                    md_items = [item.strip() for item in md_match[1].split(',')]
                    expected_md_items = [
                        f'{self.catalog.project_by_id[other]["texts"][lang]["name"]} {mark}'
                        if is_planned else self.catalog.project_by_id[other]['texts'][lang]['name']
                        for other, is_planned in group
                    ]
                    self.assertEqual(md_items, expected_md_items, (lang, pid, label))

    def test_both_maps_draw_every_relation(self):
        for lang in self.catalog.config['languages']:
            html = self.catalog.html_body(lang)
            for name in self.catalog.map['layouts']:
                with self.subTest(lang=lang, map=name):
                    drawn = [(attrs['data-from'], attrs['data-to']) for tag, attrs in HtmlCheck(self.catalog.svg_map(name, lang)).attrs if 'data-from' in attrs]
                    self.assertEqual(drawn, [(rel['from'], rel['to']) for rel in self.catalog.relations])
                    self.assertIn(self.catalog.svg_map(name, lang), html)

    def test_every_star_lies_on_its_own_spiral_arm(self):
        steps = self.catalog.map['galaxy']['curvePoints']
        for name in self.catalog.map['layouts']:
            lines = {arm['id']: [self.catalog.in_galaxy(name, *self.catalog.arm_polar(arm, k / steps)) for k in range(steps + 1)] for arm in self.catalog.arms}
            for p in self.catalog.items:
                with self.subTest(map=name, project=p['id']):
                    here = p['places'][name]['x'], p['places'][name]['y']
                    self.assertEqual(min(lines, key=lambda arm: min(math.dist(here, at) for at in lines[arm])), p['arm'])

    def test_a_layout_with_a_fault_is_refused(self):
        items = copy.deepcopy(self.catalog.items)
        try:
            for name in self.catalog.map['layouts']:
                first, second = self.catalog.items[0]['places'][name], self.catalog.items[1]['places'][name]
                kept = dict(first)
                x, y, _ = self.catalog.label_place(self.catalog.items[1], name)
                for place, reason in ((second, 'Stars too close'), (dict(kept, x=1, side='left'), 'Label outside the map'),
                                      (dict(second, y=second['y'] + 1), 'Labels overlap'), (dict(kept, x=x, y=y, side='below'), 'Label overlaps star')):
                    first.update(place)
                    with self.subTest(map=name, reason=reason), self.assertRaisesRegex(ValueError, reason):
                        if reason == 'Stars too close':
                            self.catalog.check_distances(name)
                        self.catalog.check_labels(name, 'en')
                    first.update(kept)
            self.assertEqual(items, self.catalog.items)
        finally:
            self.catalog.items[:] = items
            self.catalog.project_by_id.update({p['id']: p for p in items})

    def test_the_dormant_newcomers_wait_for_their_foundations(self):
        about = lambda pid: {(rel['from'], rel['kind'], rel['state']) for rel in self.catalog.relations if rel['to'] == pid}
        self.assertEqual(about('hassaleh-nexus'), {('project-scaffolder', 'builds-on', 'planned'), ('hassaleh-canon', 'builds-on', 'planned'),
                                                  ('hassaleh-nig-kas', 'feeds', 'planned'), ('kisib', 'feeds', 'planned')})
        self.assertEqual(about('hassaleh-rabt'), {(pid, 'builds-on', 'planned') for pid in ('project-scaffolder', 'hassaleh-canon', 'vigil')})
        self.assertFalse([rel for rel in self.catalog.relations if rel['from'] in ('hassaleh-nexus', 'hassaleh-rabt')])

    def test_the_drawing_stays_still_on_request_and_never_moves_for_long(self):
        self.assertEqual(motion_findings(self.catalog.style_text()), [])
        # Negative controls: a movement for everybody, one that is too long, and one that adds up.
        frames = '@keyframes a { from { opacity: 0; } }'
        calm = '@media (prefers-reduced-motion: no-preference) { .x { animation: %s; } }'
        self.assertEqual(motion_findings(calm % 'a 2s ease-out' + frames), [])
        for bad in (calm % 'a 1s' + ' .y { animation: a 1s; }' + frames, '.y { transition: opacity 1s; }', calm % 'a 8s linear 1', calm % 'a 1.5s linear 4', calm % 'a 2s, a 2s, a 2s', calm % 'a 1s infinite'):
            with self.subTest(bad=bad):
                self.assertTrue(motion_findings(bad))

    def test_every_setting_is_used(self):
        code = ''.join((ROOT / name).read_text(encoding='utf-8') for name in CODE)
        config = self.catalog.config
        shared = ["menuAfter", *config["look"], *config['panel'], *config['map'], *config['map']['galaxy']]
        shared += [key for part in (*config['map']['layouts'].values(), *config['languages'].values()) for key in part]
        unused = {key for key in shared if not re.search(rf'(?<!\w){re.escape(key)}(?!\w)', code)}
        self.assertEqual(unused, set())

    def test_the_light_pulse_repeats_after_the_whole_way(self):
        # pathLength is 100 in the drawing, and the movement of the pulse starts there.
        self.assertEqual(sum(int(part) for part in self.catalog.config['look']['pulseDash'].split()), 100)

    def test_the_bright_centre_lies_over_the_relations_and_below_the_stars(self):
        for name in self.catalog.map['layouts']:
            drawing = self.catalog.svg_map(name, 'en')
            self.assertLess(drawing.rindex('class="edge '), drawing.index('class="core"'))
            self.assertLess(drawing.index('class="core"'), drawing.index('class="body-node '))

    def test_panel_accessibility_focus_ring_and_skip_targets(self):
        panel_id = self.catalog.config['panel']['id']
        css = self.catalog.style_text()
        self.assertIn('.aa-projects .body-node:focus-visible .focus-ring', css)
        self.assertIn('.aa-projects .body-node:focus-visible { outline: none; }', css)
        for lang, t in self.catalog.config['languages'].items():
            html = self.catalog.html_body(lang)
            parsed = HtmlCheck(html)
            # Filter region has its own label distinct from the spiral arm group label (NIT 4)
            self.assertNotEqual(t['filterRegionLabel'], t['filterArmLabel'])
            controls_tags = [attrs for tag, attrs in parsed.attrs if tag == 'div' and 'controls' in (attrs.get('class') or '').split()]
            self.assertEqual(len(controls_tags), 1)
            self.assertEqual(controls_tags[0].get('role'), 'region')
            self.assertEqual(controls_tags[0].get('aria-label'), t['filterRegionLabel'])
            # Panel has configured id, role=region, hidden, and no aria-live (Point 6)
            peek_tags = [attrs for tag, attrs in parsed.attrs if tag == 'div' and 'peek' in (attrs.get('class') or '').split()]
            self.assertEqual(len(peek_tags), 1)
            self.assertEqual(peek_tags[0].get('id'), panel_id)
            self.assertEqual(peek_tags[0].get('role'), 'region')
            self.assertNotIn('aria-live', peek_tags[0])
            # Every star in both wide and phone maps gets an SVG .focus-ring (Point 7)
            body_nodes = [attrs for tag, attrs in parsed.attrs if tag == 'a' and 'body-node' in (attrs.get('class') or '').split()]
            focus_rings = [attrs for tag, attrs in parsed.attrs if tag == 'circle' and 'focus-ring' in (attrs.get('class') or '').split()]
            self.assertEqual(len(body_nodes), len(self.catalog.items) * 2)
            self.assertEqual(len(focus_rings), len(self.catalog.items) * 2)
            # Skip targets #map and #list are focusable with tabindex="-1" (NIT 11)
            for target_id in ('map', 'list'):
                sec = [attrs for tag, attrs in parsed.attrs if tag == 'section' and attrs.get('id') == target_id]
                self.assertEqual(len(sec), 1)
                self.assertEqual(sec[0].get('tabindex'), '-1')
            # Both maps tag every spiral arm with data-arm (NIT 12)
            layers = [attrs.get('data-arm') for tag, attrs in parsed.attrs if tag == 'g' and 'arm-layer' in (attrs.get('class') or '').split()]
            self.assertEqual(layers, [g['id'] for g in self.catalog.arms] * 2)

    def test_rendered_projects_pages_match_generated_root_and_omit_source_modal(self):
        clean_gen = '<div class="aa-projects"><div class="atlas"><div id="project-panel" class="peek" role="region" hidden></div></div></div><script></script>'
        self.assertEqual(rendered_page_findings(clean_gen, clean_gen), [])
        # Negative controls: unexpected Quarto layout classes (including column-main/content-column/column-page),
        # <aside>, stale rendered HTML when generated body switches to <aside>, and Quarto source modal.
        for bad_cls in ('page-columns page-full', 'column-main', 'content-column', 'column-page'):
            bad = f'<div class="aa-projects"><div class="atlas {bad_cls}"><div id="project-panel" class="peek" role="region" hidden></div></div></div><script></script>'
            self.assertTrue(rendered_page_findings(bad, clean_gen), bad_cls)
        aside_rendered = '<div class="aa-projects"><div class="atlas"><aside id="project-panel" class="peek" role="region" hidden></aside></div></div><script></script>'
        self.assertTrue(rendered_page_findings(aside_rendered, clean_gen))
        # Returning <aside> in generated html_body while an old clean _site lies on disk must fail!
        self.assertTrue(rendered_page_findings(clean_gen, aside_rendered))
        with_modal = clean_gen + '<div id="quarto-embedded-source-code-modal"></div>'
        self.assertTrue(rendered_page_findings(with_modal, clean_gen))

        site_pages = {
            lang: ROOT / '_site' / t['directory'] / (self.catalog.config['pageSlug'] + '.html')
            for lang, t in self.catalog.config['languages'].items()
        }
        if not all(path.exists() for path in site_pages.values()):
            # A single page cannot be rendered alone: build-all.sh first copies the theme and the images.
            self.skipTest('No built site: run build-all.sh first')
        for lang, path in site_pages.items():
            with self.subTest(lang=lang, path=path.name):
                self.assertEqual(rendered_page_findings(path.read_text(encoding='utf-8'), self.catalog.html_body(lang)), [])

    def test_ring_styles_reach_the_legend_and_the_panel_is_opaque(self):
        # A ring without a style of its own would be a filled black disc in the legend.
        rules = [part.strip() for selector in re.findall(r'([^{}]+)\{ fill: none; stroke: (?!none|transparent)[^{}]*\}', self.catalog.style_text())
                 for part in selector.split(',')]
        for lang in self.catalog.config['languages']:
            legend = self.catalog.legend_html(lang)
            for name in ('halo', 'dormant-ring'):
                with self.subTest(lang=lang, ring=name):
                    self.assertIn(f'class="{name}"', legend)
                    self.assertIn(f'.aa-projects .{name}', rules)
        self.assertRegex(self.catalog.config['look']['surfaceStrong'], r'^#[0-9a-f]{6}$')

    def test_planned_arrows_have_a_hollow_head_in_every_state(self):
        css = self.catalog.style_text()
        hole = self.catalog.config['look']['edgeHeadHole']
        for rule in (
            f'.aa-projects .edge.planned .head {{ fill: {hole};',
            '.aa-projects .key .edge.planned .head { fill: none; }',
            f'.aa-projects .atlas.active .edge.on.planned .head {{ fill: {hole};',
            '.aa-projects .edge.planned .head { fill: Canvas; stroke: CanvasText; }',
            '.aa-projects .edge, .aa-projects .atlas.active .edge.on { stroke: CanvasText; }',
        ):
            with self.subTest(rule=rule):
                self.assertIn(rule, css)

    def test_script_moves_focus_guards_escape_and_names_its_buttons(self):
        # Only the lines; the behaviour itself needs a browser.
        script = self.catalog.script_text()
        for line in (
            "if (moveFocus) title.focus({preventScroll: true})",
            "if (restoreFocus && previous) previous.focus({preventScroll: true})",
            "node.setAttribute('aria-expanded', 'true')",
            "btn.setAttribute('aria-label', label + ': ' + text)",
            "if (target !== document.body && !root.contains(target)) return",
            "if (target.closest('input, textarea, select, [contenteditable]')) return",
            "selectNode(next, false, false)",
            # The light around a star is larger than the star and must not push it out of view.
            "const nodeR = starBox(node)",
            "const afterNode = starBox(node)",
            "applyFilters(false)",
            # Quarto writes complete addresses into links within the page.
            "if (link.origin + link.pathname !== location.origin + location.pathname) return",
        ):
            with self.subTest(line=line):
                self.assertIn(line, script)

    def test_no_foreign_loads_storage_network_or_leaked_internals(self):
        files = [ROOT / 'en/projects.qmd', ROOT / 'de/projects.qmd', ROOT / 'assets/projects.css', ROOT / 'assets/projects.js']
        self.assertEqual(foreign.scan(ROOT, files), {})
        js = (ROOT / 'assets/projects.js').read_text(encoding='utf-8')
        self.assertNotRegex(js, r'fetch\(|XMLHttp|Storage|cookie|sendBeacon|innerHTML|outerHTML|insertAdjacent|eval\(|import\(')
        # CSS stays strictly scoped to .aa-projects
        css = re.sub(r'/\*.*?\*/', '', self.catalog.style_text(), flags=re.S)
        names = re.findall(r'@keyframes ([\w-]+)', css)
        self.assertTrue(names)
        for name in names:
            self.assertRegex(name, r'^aa-projects-')
        css = re.sub(r'@keyframes [\w-]+ \{(?:[^{}]*\{[^{}]*\})*[^{}]*\}', '', css)
        rules = [s.strip() for s in re.findall(r'([^{}]+)\{', css) if not s.strip().startswith('@')]
        self.assertGreater(len(rules), 30)
        for rule in rules:
            for part in re.split(r',(?![^(]*\))', rule):
                self.assertRegex(part.strip(), r'^\.aa-projects\b')
        # Privacy / redaction checks: no local paths, hostnames, accounts, financial figures or Telegram IDs
        forbidden = re.compile(r'/Users/|~/Workspaces|127\.0\.0\.1|uranus-2|\bu2(?:ai|bamaup|knowledge|db)\b|\bingoadm\b|\$\d|\bEUR\b|€|Telegram\s+\d', re.I)
        for path in (DATA, CONFIG, ROOT / 'en/projects.qmd', ROOT / 'de/projects.qmd'):
            self.assertIsNone(forbidden.search(path.read_text(encoding='utf-8')), path.name)

    def test_the_menu_of_a_finished_page_gets_one_entry_and_nothing_else_changes(self):
        for lang, t in self.catalog.config['languages'].items():
            item = '<li><a class="dropdown-item" href="{}about.html"{}><span class="dropdown-text">About</span></a></li>\n'
            for base, mark in (('./', ''), ('./', ' aria-current="page"'), ('/', '')):
                page = '<ul>\n' + item.format(base, mark) + '</ul>\n<a href="./about.html">x</a>'
                entry = f'<li><a class="dropdown-item" href="{base}projects.html"><span class="dropdown-text">{t["title"]}</span></a></li>\n'
                found = self.catalog.with_menu_entry(page, lang)
                self.assertEqual(found.replace(entry, ''), page)
                self.assertIn(item.format(base, mark) + entry, found)
                for wrong in (found, page + item.format(base, mark), '<ul></ul>'):
                    with self.assertRaises(ValueError):
                        self.catalog.with_menu_entry(wrong, lang)

    def test_navigation_menus_link_to_projects_page(self):
        for lang, label in (('en', 'Our projects'), ('de', 'Unsere Projekte')):
            cfg = (ROOT / lang / '_quarto.yml').read_text(encoding='utf-8')
            self.assertIn(f'text: "{label}"', cfg)
            self.assertIn('href: projects.qmd', cfg)


if __name__ == '__main__':
    unittest.main()
