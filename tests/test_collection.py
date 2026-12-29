"""History page and bibliography: content, reproducibility and the deploy rule with negative tests."""

import hashlib
from html import unescape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tests import earlier_words
from tests.earlier_shells import setUpModule, tearDownModule  # unittest calls them
from tests.test_foreign import scan
from tests.test_gate import inventory as before
from tools import collection as c, deploy as d, history_page as h, library_page as l, reading

RELEASE = d.ROOT / 'releases/2026-12-25-history-library'
LATEST = d.ROOT / 'releases/2026-12-26-floating'
NEWER = d.ROOT / 'releases/2026-12-26-rings'  # the German pages with other words
PROJECTS = d.ROOT / 'releases/2026-12-27-projects'
LITERATURE = d.ROOT / 'releases/2026-12-27-literature'  # the bibliography with the corrected texts
PORTRAITS = d.ROOT / 'releases/2026-12-24-portraits'
NAVIGATION = d.ROOT / 'releases/2026-12-24-navigation'
PAGES = {'events': 'aa-history', 'bibliography': 'aa-library'}
LANGUAGES = {'en': '', 'de': 'de/'}


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}


def newest(path):
    """A file of these pages as it was published last."""
    return next(root / path for root in (LITERATURE, PROJECTS, LATEST, NEWER, RELEASE) if (root / path).exists())


def spec(root):
    return json.loads((root / d.OVERLAY_METADATA).read_bytes())


def inventory():
    """The published paths after the portrait release, as far as this release needs them."""
    portraits = {path: d.file_digest((PORTRAITS / path[1:]).read_bytes()) for path in spec(PORTRAITS)['replace'].keys() | spec(PORTRAITS)['add'].keys()}
    return before(PORTRAITS) | portraits | spec(RELEASE)['replace']


class Reader(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags, self.text, self.attrs, self.heads = [], [], [], []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append(tag)
        self.attrs.append((tag, attrs))
        if re.fullmatch('h[1-6]', tag):
            self.heads.append(int(tag[1]))
        elif attrs.get('role') == 'heading':
            self.heads.append(int(attrs['aria-level']))
        self.text += [attrs[k] for k in ('aria-label', 'data-text', 'data-none', 'data-shown', 'data-hit') if attrs.get(k)]

    def handle_data(self, data):
        if data.strip():
            self.text.append(data)


class ContentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = {(name, lang): newest(f'{prefix}{name}.html').read_text() for name in PAGES for lang, prefix in LANGUAGES.items()}
        cls.main = {key: re.search('<main .*</main>', html, re.S)[0] for key, html in cls.html.items()}
        cls.read = {key: Reader(html) for key, html in cls.main.items()}
        cls.pages = {lang: h.Page(lang) for lang in LANGUAGES}
        cls.works = l.works()

    def test_same_sources_same_bytes_as_the_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            earlier_words.restore(Path(tmp) / 'sources')
            data = Path(tmp) / 'sources/data'
            for module, name, path in ((h, 'DATA', 'history'), (h, 'EVENTS', 'reading/events.json'), (h.figures, 'DATA', 'history'), (l, 'DATA', 'library')):
                patched = patch.object(module, name, data / path)
                patched.start()
                self.addCleanup(patched.stop)
            introduction = patch.object(l, 'T', earlier_words.introduction(l.T))
            introduction.start()
            self.addCleanup(introduction.stop)
            # The styles have changed since this release: it is built with its own.
            shutil.copytree(d.ROOT / 'assets', Path(tmp) / 'assets')
            shutil.copy(RELEASE / 'assets/library.css', Path(tmp) / 'assets')
            for module, name, value in ((c, 'ROOT', Path(tmp)), (h, 'stylesheet', (RELEASE / 'assets/history.css').read_text)):
                patched = patch.object(module, name, value)
                patched.start()
                self.addCleanup(patched.stop)
            for name in ('one', 'two'):
                c.build_with(Path(tmp) / name, include_earlier=True)
                built = tree(Path(tmp) / name)
                self.assertEqual(built.keys(), tree(RELEASE).keys())
                for path, data in tree(RELEASE).items():
                    self.assertTrue(built[path] == data, path)

    def test_every_development_and_statement_is_there(self):
        for lang, page in self.pages.items():
            html = self.main['events', lang]
            self.assertEqual((len(page.events), len(page.said), len(page.links)), (90, 58, 60))
            for e in page.events:
                self.assertEqual(html.count(f'id="e-{e["id"]}"'), 1)
                self.assertEqual(html.count(f'data-star="{e["id"]}"'), 2)
                for value in [e['text'][k] for k in ('title', 'summary', 'why', 'limits')]:
                    self.assertIn(page.h(value), html)
                self.assertIn(h.escape(e['sourceUrl'], quote=True), html)
            for key, s in page.said.items():
                self.assertEqual(html.count(f'id="s-{key}"'), 1)
                for k in ('subject', 'summary', 'limits', 'statusReason'):
                    self.assertIn(page.h(s[lang][k]), html)
                self.assertIn(page.raw_quote(s['quote']), html)
            self.assertEqual(html.count('class="drawing"'), 148)
            self.assertEqual(html.count('data-a="'), 120)
            owner = {i: q['id'] for q in page.people['people'] for i in q['statements']}
            self.assertEqual(sorted(owner), sorted(page.said))
            for r in page.people['relations']:
                self.assertEqual(owner[r['from']], owner[r['to']])
                self.assertLess(page.said[r['from']]['saidOn'], page.said[r['to']]['saidOn'])

    def test_graphics_agree_with_the_statements(self):
        said = self.pages['en'].said
        records = h.figures.load()
        self.assertEqual({r['id'] for r in records}, set(said) | set(self.pages['en'].byid))
        for r in records:
            if r['kind'] != 'development':
                for key in ('saidOn', 'targetFrom', 'targetTo', 'status'):
                    self.assertEqual(r['values'][key], said[r['id']][key], (r['id'], key))
            for lang in LANGUAGES:
                svg = h.figures.svg(r, lang)
                self.assertLessEqual(set(re.findall(r'<(\w+)', svg)), {'svg', 'rect', 'circle', 'path', 'text'})
                self.assertGreater(len(re.search('aria-label="([^"]+)"', svg)[1]), 40)

    def test_every_work_is_there(self):
        self.assertEqual(len(self.works), 148)
        for lang in LANGUAGES:
            text = ' '.join(self.read['bibliography', lang].text)
            for w in self.works:
                for value in [w[lang]['significance'], w[lang]['limits'], *w[lang]['core'], w['why' + lang.capitalize()], w['title'], *w['authors']]:
                    self.assertIn(value, text, w['id'])
            self.assertEqual(self.main['bibliography', lang].count('<td role="cell" class="year">'), 148)
            # the source list that was on this page before, with its anchors, until the release of the projects page
            old = c.earlier((NAVIGATION / LANGUAGES[lang] / 'bibliography.html').read_text())
            self.assertEqual(old.count('class="csl-entry"'), 8)
            self.assertIn(old, (RELEASE / LANGUAGES[lang] / 'bibliography.html').read_text())
            self.assertNotIn('class="csl-entry"', self.main['bibliography', lang])

    def test_the_introduction_counts_what_was_read(self):
        read = {basis: sum(w['readBasis'] == basis for w in self.works) for basis in ('full-text', 'excerpt', 'abstract', 'secondary')}
        self.assertEqual(read, {'full-text': 130, 'excerpt': 1, 'abstract': 0, 'secondary': 17})
        for lang in LANGUAGES:
            main, t = self.main['bibliography', lang], l.T[lang]
            self.assertIn(t['short'].format(a=131, b=17), main)
            self.assertIn(t['ai'], main)
            one, many = {'en': ('1 work', 'works'), 'de': ('1 Werk', 'Werke')}[lang]
            for basis, n in read.items():
                line = f'<dt>{t["read"][basis]}</dt><dd>{one if n == 1 else f"{n} {many}"}, {t["readx"][basis]}</dd>'
                self.assertEqual(main.count(line), int(n > 0))
                self.assertEqual(main.count(f'<dt>{t["read"][basis]}</dt>'), int(n > 0))  # a kind without a work is left out
                self.assertEqual(main.count(f'<p class="basis">{t["read"][basis]}</p>'), n)

    def test_old_addresses_of_the_events_still_lead_to_their_entry(self):
        old = [e['id'] for e in json.loads((reading.DATA / 'events.json').read_text())['events']]
        self.assertEqual(len(old), 25)
        for lang in LANGUAGES:
            for key in old:
                self.assertRegex(self.main['events', lang], f'<div class="inside" id="e-{key}"><span id="{key}"></span>')

    def test_three_of_four_people_in_every_copy(self):
        wrong = r'(?:Sentences that the participants only imagined could|Sätze, die sich die Teilnehme(?:nden|r) nur vorstellten, ließen)'
        for lang, prefix in LANGUAGES.items():
            right = 'Bei dreien lassen sich vorgestellte Sätze in Echtzeit' if lang == 'de' else 'In three of them, imagined sentences are decoded in real time'
            for name in ('events.html', 'events.md', 'search.json'):
                text = newest(prefix + name).read_text()
                self.assertIn(right, text, name)
                self.assertNotRegex(text, wrong)
        self.assertNotRegex((reading.DATA / 'events.json').read_text(), wrong)

    def test_values_without_a_licence_stay_out(self):
        growth = json.loads((h.DATA / 'growth.json').read_text())
        withheld = [s for s in growth['series'] if s.get('valuesWithheld')]
        self.assertEqual([s['id'] for s in withheld], ['hardware-nordhaus', 'hardware-top500'])
        for s in withheld:
            self.assertIsNone(s['license'])
            for p in s['points']:
                self.assertEqual(p.keys(), {'year', 'label', 'position'})
                self.assertEqual(p['position'], round(p['position'], 2))
        for lang, page in self.pages.items():
            for s in withheld:
                box = page.info(s['id'])
                self.assertNotIn('<table>', box)
                self.assertIn(page.t['withheld'], box)
                self.assertIn(page.t['noLicence'][s['id']], box)
                self.assertIn(h.escape(s['sourceUrl']), box)
            for s in growth['series']:
                if s not in withheld:
                    self.assertTrue(s['license'] and s['licenseUrl'])
                    for p in s['points']:
                        self.assertIn(page.value(p['value']), page.info(s['id']))

    def test_quotes_seen_only_as_excerpt_say_so(self):
        for lang, page in self.pages.items():
            marked = {i: s['quoteSeen'] for i, s in page.said.items() if s.get('quoteSeen')}
            self.assertEqual(marked, {'simon-newell-chess-1958': 'excerpt', 'simon-any-work-1965': 'quoted',
                                      'minsky-generation-1967': 'excerpt', 'hinton-radiology-2016': 'transcript'})
            for i, kind in marked.items():
                article = self.main['events', lang].split(f'id="s-{i}"')[1].split('</article>')[0]
                self.assertIn(f'<p class="seen">{page.t["seen"][kind]}</p>', article)

    def test_two_dates_of_lisp_and_python_are_explained(self):
        for lang, page in self.pages.items():
            years = {m['language'].lower(): m['year'] for m in page.growth['languages']}
            same = [e for e in page.events if e['id'] in years and e['year'] != years[e['id']]]
            self.assertEqual({e['id'] for e in same}, set(page.t['twoDates']))
            for e in same:
                for year in (e['year'], years[e['id']]):
                    self.assertIn(str(year), page.t['twoDates'][e['id']])
                    self.assertIn(str(year), page.t['dates'])

    def test_no_picture_paper_among_the_sources_of_the_web(self):
        web = next(e for e in json.loads((h.DATA / 'history.json').read_text()) if e['id'] == 'web-proposal')
        self.assertEqual((web['leadsTo'], len(web['additionalSources'])), ([], 1))
        self.assertNotIn('ImageNet', json.dumps(web))

    def test_one_form_of_address_and_one_spelling(self):
        for name in PAGES:
            text = ' '.join(self.read[name, 'de'].text)
            # Not addressed to readers: the question that researchers put to a language model, and two surnames.
            for known in ('Bemerkst du etwas?', 'Nan Du', 'Qiushi Du'):
                text = text.replace(known, '')
            self.assertNotRegex(text, r'\b(?:[Dd]u|[Dd]ich|[Dd]ir|[Dd]eine?[mnrs]?|[Ee]uch|[Ee]ure?[mnrs]?)\b')
            self.assertNotIn('Bibliografie', text)
        for path in ('de/bibliography.html', 'de/bibliography.md', 'de/search.json', 'llms.txt'):
            self.assertIn('Bibliographie', (RELEASE / path).read_text())
            self.assertNotIn('Bibliografie', (RELEASE / path).read_text())
        self.assertNotIn('Bibliografie', (d.ROOT / 'de/bibliography.qmd').read_text())

    def test_same_structure_in_both_languages(self):
        for name in PAGES:
            # Drawings break their lines differently; a language edition has its own title, sources and links.
            skip = ('text', 'tspan', 'path', 'circle', 'rect', 'line', 'g') if name == 'events' else ('span', 'li', 'a', 'br')
            plain = [[t for t in self.read[name, lang].tags if t not in skip] for lang in LANGUAGES]
            self.assertEqual(*plain)

    def test_no_internal_names_or_notes(self):
        page = self.pages['de']
        ids = [i for i in [*page.byid, *page.said, *page.series, *(q['id'] for q in page.people['people']), *(w['id'] for w in self.works)] if '-' in i]
        fields = ['eventRef', 'leadsTo', 'statusReason', 'saidOn', 'targetTo', 'checkedOn', 'sourceUrl', 'readBasis', 'full-text', 'came-true',
                  'not-testable', 'quoteSeen', 'valuesWithheld', '.json', 'undefined', '{', '}']
        for key, read in self.read.items():
            text = '\n'.join(read.text)
            self.assertFalse({'None', 'null'} & {t.strip() for t in read.text})
            self.assertEqual([i for i in ids if re.search(rf'(?<![\w/#-]){re.escape(i)}(?![\w-])', text)], [], key)
            self.assertEqual([f for f in fields if f in re.sub(r'\{[abcdnm]\}', '', text)], [], key)
        for folder in ('data/history', 'data/library'):
            for file in (d.ROOT / folder).iterdir():
                self.assertNotRegex(file.read_text(), r'"(?:doubt|passage|openedUrls|claims|readAt|verifiedVia|firstNote|inWiki)":', file.name)

    def test_marks_numbers_and_dates(self):
        for (name, lang), read in self.read.items():
            text = '\n'.join(t for t in read.text if 'REDISTRIBUT' not in t.upper() and 'COPYRIGHT' not in t.upper())
            if name == 'events':
                self.assertEqual(re.findall(r'.{0,25}["\'].{0,25}', text), [], lang)
            wrong = r'\b\d{1,2} (?:January|February|March|June|July|October|December) \d{4}' if lang == 'de' else r'\d\. (?:Januar|März|Dezember)'
            self.assertNotRegex(text, wrong)
        self.assertEqual((self.pages['de'].num(1024.5), self.pages['en'].num(1024.5)), ('1.024,5', '1,024.5'))
        self.assertEqual((self.pages['de'].date('2026-12-24'), self.pages['en'].date('2026-12-24')), ('24. Dezember 2026', 'December 24, 2026'))

    def test_headings_ids_and_references(self):
        for key, read in self.read.items():
            ids = [a['id'] for _, a in read.attrs if a.get('id')]
            self.assertEqual(len(ids), len(set(ids)), key)
            for _, attrs in read.attrs:
                for name in ('aria-labelledby', 'aria-describedby'):
                    self.assertLessEqual(set((attrs.get(name) or '').split()), set(ids))
                for ref in re.findall(r'url\(#([^)]+)\)', attrs.get('fill') or ''):
                    self.assertIn(ref, ids)
            self.assertEqual((read.heads[0], read.heads.count(1)), (1, 1))
            for a, b in zip(read.heads, read.heads[1:]):
                self.assertLessEqual(b - a, 1, key)

    def test_nothing_foreign_and_nothing_stored(self):
        self.assertEqual(scan(RELEASE, [f for f in RELEASE.rglob('*') if f.suffix in ('.html', '.js', '.css')]), {})
        for file in (RELEASE / 'assets').iterdir():
            code = file.read_text()
            self.assertNotRegex(code, r'@import|fetch\(|XMLHttp|Storage|cookie\b(?! notice)|sendBeacon|innerHTML|outerHTML|insertAdjacent|eval\(|import\(|location\s*=')
            self.assertLessEqual(set(re.findall(r'url\(([^)]*)\)', code)), {'/images/inanna-background.webp'})
            self.assertLessEqual(set(re.findall(r'https?://[^\s"\')]+', code)), {'http://www.w3.org/2000/svg'})

    def test_styles_stay_on_the_new_pages(self):
        for name in ('history', 'library'):
            css = re.sub(r'/\*.*?\*/', '', (RELEASE / f'assets/{name}.css').read_text(), flags=re.S)
            rules = [s.strip() for s in re.findall(r'([^{}]+)\{', css) if not s.strip().startswith('@')]
            self.assertGreater(len(rules), 80)
            for rule in rules:
                for one in re.split(r',(?![^(]*\))', rule):
                    self.assertRegex(one.strip(), rf'^\.aa-(?:wide|{name})\b')
                    if name == 'history':  # the graphics keep their own text sizes
                        self.assertNotRegex(one.replace('.marks text', ''), r'(?:^|[\s>])(?:text|tspan|path|circle|rect|line|g)(?=$|[\s:.>])')

    def test_text_copies_and_search_entries(self):
        for lang, prefix in LANGUAGES.items():
            rows = json.loads(newest(prefix + 'search.json').read_text())
            before = json.loads((RELEASE / prefix / 'search.json').read_text())
            older = json.loads((NAVIGATION / prefix / 'search.json').read_text())
            for name in PAGES:
                own = [r for r in rows if r['href'].split('#')[0] == name + '.html']
                self.assertEqual(len(own), 153 if name == 'events' else 149)
                ids = {a['id'] for _, a in self.read[name, lang].attrs if a.get('id')}
                self.assertLessEqual({r['href'].split('#')[1] for r in own if '#' in r['href']}, ids)
                html = self.html[name, lang]
                self.assertIn(f'<link rel="alternate" type="text/markdown" href="/{prefix}{name}.md">', html)
                self.assertIn(f'<a href="/{prefix}{name}.md">Markdown</a>', html)
            rest = lambda rows: [r for r in rows if r['href'].split('#')[0] not in ('events.html', 'bibliography.html')]
            self.assertEqual(rest(before), rest(older))
            squeeze = lambda text: re.sub(r'[\s\\*_]', '', text)
            text = squeeze(newest(prefix + 'events.md').read_text())
            for e in self.pages[lang].events:
                for k in ('title', 'summary', 'why', 'limits'):
                    self.assertIn(squeeze(unescape(self.pages[lang].h(e['text'][k]))), text)
            text = squeeze(newest(prefix + 'bibliography.md').read_text())
            for w in self.works:
                for value in (w[lang]['significance'], w[lang]['limits'], *w[lang]['core']):
                    self.assertIn(squeeze(value), text, w['id'])
        old, new = ((root / 'llms.txt').read_text() for root in (d.ROOT / 'releases/2026-12-24-reading', RELEASE))
        self.assertEqual(new, old.replace('[Bibliografie]', '[Bibliographie]'))

    def test_unknown_source_host_stops_the_build(self):
        with self.assertRaisesRegex(ValueError, 'Unknown source host'):
            l.label('https://copy.example.org/book.pdf', 'en')


class DeployTest(unittest.TestCase):
    def folder(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        shutil.copytree(RELEASE, root, dirs_exist_ok=True)
        return root

    def test_release_passes_only_as_a_whole_and_on_its_base(self):
        live = inventory()
        files, info = d.overlay(RELEASE, d.COLLECTION_BASE, live)
        self.assertEqual((len(files), info['delete']), (15, {}))
        self.assertEqual(set(info['add']), {f'/assets/{n}.{k}' for n in ('history', 'library') for k in ('css', 'js')})
        self.assertEqual(set(info['replace']), set(d.COLLECTION_CHANGES))
        for path in info['add'].keys() | info['replace'].keys():
            root = self.folder()
            (root / path[1:]).unlink()
            info = spec(root)
            (info['add'] if path in info['add'] else info['replace']).pop(path)
            (root / d.OVERLAY_METADATA).write_bytes(d.encoded(info))
            with self.subTest(missing=path), self.assertRaises(d.Refusal):
                d.overlay(root, d.COLLECTION_BASE, live)
        with self.assertRaises(d.Refusal):
            d.overlay(RELEASE, d.PORTRAIT_BASE, live)
        moved = self.folder()  # an approval for another base does not help
        (moved / d.OVERLAY_METADATA).write_bytes(d.encoded(dict(spec(RELEASE), baseDeploy='c' * 24)))
        with patch.dict(d.REVIEWED_FILES, {'c' * 24: d.REVIEWED_FILES[d.COLLECTION_BASE]}), self.assertRaisesRegex(d.Refusal, 'Unexpected overlay'):
            d.overlay(moved, 'c' * 24, live)
        with self.assertRaises(d.Refusal):  # the files are published already
            d.overlay(RELEASE, d.COLLECTION_BASE, live | spec(RELEASE)['add'])
        root = self.folder()
        info = spec(root)
        info['replace']['/about.html'] = live['/about.html']
        (root / 'about.html').write_text('<p>Single answer</p>')
        (root / d.OVERLAY_METADATA).write_bytes(d.encoded(info))
        with self.assertRaises(d.Refusal):
            d.overlay(root, d.COLLECTION_BASE, live)

    def test_one_changed_byte_is_refused(self):
        root = self.folder()
        for path in [*d.COLLECTION_ROOTS, *d.COLLECTION_FILES]:
            file, info = root / path[1:], spec(root)
            data = file.read_bytes()
            file.write_bytes(data.replace(b'</main>', b'<p>Single answer</p></main>') if path.endswith('.html') else data + b'\n')
            changed = dict(info, add={p: d.file_digest((root / p[1:]).read_bytes()) for p in info['add']})
            (root / d.OVERLAY_METADATA).write_bytes(d.encoded(changed))
            with self.subTest(path=path), self.assertRaises(d.Refusal):
                d.overlay(root, d.COLLECTION_BASE, inventory())
            file.write_bytes(data)
            (root / d.OVERLAY_METADATA).write_bytes(d.encoded(info))
        d.overlay(root, d.COLLECTION_BASE, inventory())

    def test_active_or_hidden_content_is_refused_by_the_content_rule_alone(self):
        for path in d.COLLECTION_ROOTS:
            page = (RELEASE / path[1:]).read_text()
            d.check_collection(path, page.encode())
            page = re.sub(r'(<main [^>]*>).*(</main>)', r'\1<p>Text</p>\2', page, flags=re.S)  # the same page with a short article
            d.check_collection(path, page.replace('</main>', '<p>More</p></main>').encode())  # text is left to the approval
            for extra in ('<script>run()</script>', '<script src="/assets/history.js"></script>', '<style>p{}</style>', '<form></form>',
                          '<iframe></iframe>', '<img src="/images/logo.webp">', '<object></object>', '<embed>', '<link rel="stylesheet">',
                          '<p onclick="run()">x</p>', '<p style="color:red">x</p>', '<svg><use href="#x"/></svg>', '<svg><image href="/a.png"/></svg>',
                          '<svg><foreignobject></foreignobject></svg>', '<svg><a href="#nowhere"></a></svg>', '<svg><script>run()</script></svg>',
                          '<svg><animate attributename="href"/></svg>', '<a href="javascript:run()">x</a>', '<a href="http://example.org/">x</a>',
                          '<a href="//example.org/">x</a>', '<a href="mailto:a@example.org">x</a>', '<a href="survey.html">x</a>',
                          '<a href="#nowhere">x</a>', '<a>x</a>', '<a href="https://example.org/" target="_blank">x</a>',
                          '<a href="https://example.org/" ping="https://example.org/">x</a>', '<button>x</button>', '<button type="submit">x</button>',
                          '<input type="text">', '<input name="email">', '<textarea></textarea>', '<p class="A B">x</p>', '<p class="x" class="y">x</p>',
                          '<p id="quarto-document-content">x</p>', '<p>x</div>', '<div>', '<!-- note -->', '<?php ?>', '<p>client_id</p>',
                          '<p>client&#95;id</p>', '<p>/.netlify/functions/chat</p>', '<p>1b4e28ba-2fa1-41d2-883f-0016d3cca427</p>', '<p>a\u200bb</p>',
                          '<p data-answer="x">x</p>', '<p name="q">x</p>', '<p open>x</p>', '<p href="https://example.org/">x</p>', '<p>a &lt; b</p>',
                          '<svg><title><script>run()</script></title></svg>', '<svg><title><img src="/a.png"></title></svg>', '<svg><title>x', '<p aria-label="&lt;b>">x</p>', '<rect fill="url(https://example.org/#a)"></rect>'):
                with self.subTest(path=path, extra=extra), self.assertRaises(d.Refusal):
                    d.check_collection(path, page.replace('</main>', extra + '</main>').encode())

    def test_no_markup_that_only_a_browser_sees(self):
        run = '<script>run()</script>'
        both = ['<p/>x', '<a href="https://example.org/"/>x', '<p>x</p class="<b>">', 'x</>',
                *(f'<a href="https://example.org/{c}b">x</a>' for c in (' ', '<', '&lt;', '>', "'", '&quot;', '`'))]
        drawing = [f'<title /><a href="https://example.org/</title>{run}">x</a>',  # a browser ignores the slash and reads a title
                   f'<svg><p>x</p><title /><a href="https://example.org/</title>{run}">x</a></svg>',  # <p> ends the drawing
                   '<svg><title/></svg>', '<svg/>x', '<svg><p>x</p></svg>', '<svg><br></svg>', '<svg><g><div></div></g></svg>',
                   '<title>x</title>', '<text>x</text>', '<path d="M0 0"/>', '<p><g></g></p>', '<svg></svg><rect></rect>']
        for path, root in d.COLLECTION_ROOTS.items():
            page = re.sub(r'(<main [^>]*>).*(</main>)', r'\1<p>Text</p>\2', (RELEASE / path[1:]).read_text(), flags=re.S)
            good = '<p>a<br/>b</p><a href="https://example.org/%22%3Cb%3E%20c">x</a>'
            if root == 'aa-history':
                good += '<svg><title>x</title><g><path d="M0 0"/><svg><a href="https://example.org/"><circle r="1"/></a></svg></g></svg><p>x</p>'
            d.check_collection(path, page.replace('</main>', good + '</main>').encode())
            for extra in both + drawing * (root == 'aa-history'):
                with self.subTest(path=path, extra=extra), self.assertRaises(d.Refusal):
                    d.check_collection(path, page.replace('</main>', extra + '</main>').encode())

    def test_the_shell_is_pinned(self):
        for path, root in d.COLLECTION_ROOTS.items():
            page = (RELEASE / path[1:]).read_text()
            file = root.removeprefix('aa-')
            for old, new in ((f'src="/assets/{file}.js"', 'src="/assets/other.js"'), (f'src="/assets/{file}.js"', f'src="assets/{file}.js"'),
                             ('language-switch.js', 'survey.js'), ('cookieconsent.run(', 'other.run('), (root, 'aa-other'),
                             ('<main class', '<main onload="run()" class'), ('</head>', '<script>run()</script></head>'),
                             ('"WebPage"', '"WebPage", "other":"x"'), ('</body>', '<form></form></body>')):
                with self.subTest(path=path, new=new), self.assertRaises(d.Refusal):
                    self.assertIn(old, page)
                    d.check_collection(path, page.replace(old, new).encode())
        for one, other in (('/events.html', '/de/events.html'), ('/events.html', '/bibliography.html')):
            with self.assertRaises(d.Refusal):
                d.check_collection(one, (RELEASE / other[1:]).read_bytes())

    def test_the_shell_is_the_reviewed_one_with_three_named_differences(self):
        # So the pins do not rest on the candidate: without these lines it is the shell that the reviewed pages have.
        for path in ('/events.html', '/de/events.html'):
            page = (RELEASE / path[1:]).read_text()
            for old, new in (('class="quarto-container aa-wide page-navbar"', 'class="quarto-container page-columns page-rows-contents page-layout-article page-navbar"'),
                             ('<link rel="stylesheet" href="/assets/history.css">\n', ''), ('<script defer src="/assets/history.js"></script>\n', '')):
                self.assertEqual(page.count(old), 1)
                page = page.replace(old, new)
            head, rest = page.split('<script type="application/ld+json">')
            middle, rest = rest.split('</script>', 1)[1].split('<main ')
            self.assertEqual(d.sha256(d.encoded([head, middle, rest.split('</main>')[1]])), d.READING_SHELL[path])

    def test_other_pages_get_no_new_freedom(self):
        """The plain reading pages stay under the old rule, also at the two addresses that change."""
        for path in d.READING_SHELL:
            page = (NAVIGATION / path[1:]).read_text()
            d.check_reading(path, page.encode())
            for extra in ('<svg></svg>', '<details></details>', '<button type="button">x</button>', '<table></table>', '<h3>x</h3>', '<ul></ul>',
                          '<p role="status">x</p>', '<input type="search" name="q">'):
                with self.subTest(path=path, extra=extra), self.assertRaises(d.Refusal):
                    d.check_reading(path, page.replace('</main>', extra + '</main>').encode())
        for path in ('/events.html', '/de/events.html'):
            with self.assertRaises(d.Refusal):
                d.check_reading(path, (RELEASE / path[1:]).read_bytes())
        self.assertFalse(d.COLLECTION_SHELL.keys() & {'/meet.html', '/development.html', '/de/meet.html', '/de/development.html'})

    def later(self, files, delete=(), live=None):
        """An overlay on top of the published history release."""
        live = live or inventory() | {path: d.file_digest((RELEASE / path[1:]).read_bytes()) for path in d.COLLECTION_CHANGES | d.COLLECTION_FILES.keys()}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for path, data in files.items():
            (root / path[1:]).parent.mkdir(parents=True, exist_ok=True)
            (root / path[1:]).write_bytes(data)
        (root / d.OVERLAY_METADATA).write_bytes(d.encoded(dict(
            baseDeploy='c' * 24, replace={path: live[path] for path in files}, delete={path: live[path] for path in delete})))
        return d.overlay(root, 'c' * 24, live)

    def test_after_publication(self):
        page = (RELEASE / 'events.html').read_bytes()
        news = page.replace(b'</main>', b'<p>News</p></main>')
        old = (NAVIGATION / 'events.html').read_bytes()
        with self.assertRaisesRegex(d.Refusal, 'Unreviewed HTML'):  # passes the content rule, needs an approval for its base
            self.later({'/events.html': news})
        approved = {'c' * 24: d.sha256(d.encoded({'/events.html': d.sha256(news)}))}
        with patch.dict(d.REVIEWED_FILES, approved):
            self.later({'/events.html': news})
        with self.assertRaisesRegex(d.Refusal, 'shell'):  # no way back to the plain page by accident
            self.later({'/events.html': old})
        for path in d.COLLECTION_FILES:
            code = (RELEASE / path[1:]).read_bytes() + b'\n'
            with patch.dict(d.REVIEWED_FILES, {'c' * 24: d.sha256(d.encoded({path: d.sha256(code)}))}):
                with self.subTest(path=path), self.assertRaisesRegex(d.Refusal, 'Missing or unreviewed file'):
                    self.later({path: code})
        with self.assertRaisesRegex(d.Refusal, 'Missing history page'):
            d.check_collection_files(d.COLLECTION_FILES)
        self.later({'/events.md': b'# Text\n'})  # text copies stay under the reading rule

    def test_pages_styles_and_scripts_cannot_be_deleted(self):
        files, pages = list(d.COLLECTION_FILES), list(d.COLLECTION_ROOTS)
        # Without all four files nothing would ask for them any more, so the whole set is the important case.
        for delete in (files, files + pages, files + pages[2:], pages, *([path] for path in files + pages)):
            with self.subTest(delete=delete), self.assertRaisesRegex(d.Refusal, 'Protected path of the history page'):
                self.later({}, delete=delete)
        self.later({}, delete=['/about.html'])  # any other page can go

    def test_a_website_build_cannot_bring_other_pages(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(d, 'ROOT', Path(tmp)):
            site = Path(tmp) / '_site'
            (site / 'de').mkdir(parents=True)
            for path in d.COLLECTION_ROOTS:
                (site / path[1:]).write_bytes((RELEASE / path[1:]).read_bytes())
            d.rendered()
            (site / 'events.html').write_bytes((RELEASE / 'events.html').read_bytes().replace(b'</main>', b'<script>run()</script></main>'))
            with self.assertRaises(d.Refusal):
                d.rendered()
            (site / 'events.html').unlink()
            for data in (b'<h1>Bibliography</h1>', (NAVIGATION / 'bibliography.html').read_bytes()):  # a plain render, the older page
                (site / 'bibliography.html').write_bytes(data)
                with self.assertRaises(d.Refusal):
                    d.rendered()

    def test_the_release_names_its_base(self):
        self.assertEqual(spec(RELEASE)['baseDeploy'], d.COLLECTION_BASE)
        self.assertRegex(d.COLLECTION_BASE, '^[a-f0-9]{24}$')
        with self.assertRaisesRegex(d.Refusal, 'wrong base deploy'):
            d.overlay(RELEASE, 'a' * 24, inventory())


if __name__ == '__main__':
    unittest.main()
