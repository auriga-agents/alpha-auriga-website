"""Offline reading overlay: compare the text and links readers actually get."""

import copy
import json
from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from datetime import date
from unittest import mock
from urllib.parse import urljoin

from tools import deploy, reading as r


class Text(HTMLParser):
    def __init__(self, html, base):
        super().__init__()
        self.parts, self.links, self.skip, self.base = [], [], False, base
        self.feed(html)
        self.text = ''.join(''.join(self.parts).split())

    def handle_starttag(self, tag, attrs):
        if tag == 'button':
            self.skip = True
        if tag == 'a' and not self.skip:
            self.links.append(urljoin(self.base, dict(attrs)['href']))

    def handle_endtag(self, tag):
        if tag == 'button':
            self.skip = False

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


class ReadingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name) / 'overlay'
        r.build(cls.root)
        cls.new = {lang + name for lang in ('', 'de/') for name in ('meet', 'events', 'development')}
        cls.old = {p.relative_to(r.RELEASE).with_suffix('').as_posix() for p in r.RELEASE.rglob('*.html')}

    def test_only_new_paths_and_exact_index(self):
        live = {'/' + p + '.html': 'a' * 40 for p in self.old}
        files, spec = deploy.overlay(self.root, r.BASE, live)
        self.assertEqual(len(self.old), 17)
        self.assertFalse(spec['replace'] or spec['delete'])
        self.assertEqual(set(files), {'/' + p + '.html' for p in self.new} | {'/llms.txt'} |
                         {'/' + p + '.md' for p in self.old | self.new})
        index = files['/llms.txt'].decode()
        self.assertCountEqual(re.findall(r'\]\(https://alpha-auriga.com/([^)]*)\.md\)', index), self.old | self.new)
        self.assertIn('Fiction', index)
        self.assertIn('Fiktion', index)

    def test_no_interactions_and_head_links(self):
        for path in self.new:
            html = (self.root / (path + '.html')).read_text()
            self.assertNotRegex(html, r'(?i)<(?:form|iframe|input|button|object|embed|img|script(?! type="application/ld\+json"))\b|\son\w+=|javascript:')
            self.assertIn(f'<link rel="alternate" type="text/markdown" href="/{path}.md">', html.split('</head>')[0])
            self.assertIn(f'<a href="/{path}.md">Markdown</a>', html)
            self.assertIn('hreflang="de"', html)
            self.assertIn('hreflang="en"', html)
            info = json.loads(html.split('application/ld+json">')[1].split('</script>')[0])
            self.assertEqual(info['url'], r.SITE + path + '.html')

    def test_all_article_text_and_links_survive_commonmark(self):
        for path in sorted(self.new | self.old):
            with self.subTest(path=path):
                url = r.SITE + path + '.html'
                src = self.root if path in self.new else r.RELEASE
                html = (src / (path + '.html')).read_text()
                article = r.article(html, path)
                original = Text(article, url)
                md = (self.root / (path + '.md')).read_text()
                self.assertNotRegex(md, r'(?i)<(?:form|script|iframe|input|style|img|div)\b|\.netlify/functions|data:image|quarto-code|client_id|browser_id')
                converted = subprocess.run(['pandoc', '--sandbox', '-f', 'commonmark', '-t', 'html'],
                                           input=md, capture_output=True, text=True, check=True).stdout
                actual = Text(converted, url)
                self.assertGreater(len(original.text), 50)
                text = actual.text
                if path.endswith('timeline'):
                    fiction = 'Fiktion' if path.startswith('de/') else 'Fiction'
                    self.assertGreaterEqual(md.count(fiction + ': '), 6)
                    text = text.replace(fiction + ':', '')
                if path.endswith('index'):
                    note = ''.join(r.HOME_NOTE[path.startswith('de/')].split())
                    self.assertEqual(text.count(note), 1)
                    text = text.replace(note, '')
                self.assertIn(original.text, text)
                self.assertTrue(set(original.links) <= set(actual.links))
                if path.endswith('timeline'):
                    self.assertIn('Fiktion' if path.startswith('de/') else 'Fiction', md.splitlines()[0])
                if path.split('/')[-1] in ('results', 'discussion', 'survey'):
                    self.assertIn('Geschlossen' if path.startswith('de/') else 'Closed', md.splitlines()[0])

    def test_changes_to_closed_pages_require_new_review(self):
        for path in ('survey', 'de/discussion', 'results'):
            html = (r.RELEASE / (path + '.html')).read_text()
            for extra in ('<form></form>', '<table></table>', '<p>extra text</p>'):
                with self.assertRaisesRegex(ValueError, 'closed notices'):
                    r.companion(html.replace('</main>', extra + '</main>'), path)

    def test_events_are_dated_sourced_and_stably_ordered(self):
        data = json.loads((r.DATA / 'events.json').read_text())
        for loc, lang in [('', 'en'), ('de/', 'de')]:
            html = (self.root / loc / 'events.html').read_text()
            ids = re.findall('<section id="([^"]+)"', html)
            self.assertEqual(ids, [e['id'] for e in sorted(data['events'], key=lambda x:x['date'], reverse=True)])
            if data['draft']:
                self.assertIn('Draft' if lang == 'en' else 'Entwurf', html)
            for e in data['events']:
                section = html.split('<section id="' + e['id'] + '"', 1)[1].split('</section>', 1)[0]
                entry = Text('<section ' + section + '</section>', r.SITE)
                self.assertEqual(entry.links, [e['sourceUrl']])
                for value in (e['sourceTitle'], *e[lang].values(), r.KINDS[e['kind']][lang == 'de'],
                              *(r.day(date.fromisoformat(e[k]), lang) for k in ('date', 'sourceDate', 'checkedOn') if e[k])):
                    if value:
                        self.assertIn(''.join(value.split()), entry.text)
        changed = copy.deepcopy(data)
        changed['events'][0]['en']['title'] = 'Corrected title'
        self.assertIn('{#' + data['events'][0]['id'] + '}', r.events(changed, 'en'))
        changed['draft'] = False
        changed['events'][0]['checkedOn'] = None
        with self.assertRaisesRegex(ValueError, 'Missing source review'):
            r.events(changed, 'en')
        approved = copy.deepcopy(data)
        approved['draft'] = False
        r.events(approved, 'en')
        for reviewed in (None, '2026-01-01'):
            approved['reviewedOn'] = reviewed
            with self.assertRaisesRegex(ValueError, 'Missing source review'):
                r.events(approved, 'en')
        for field, value in [('id', 'title-block-header'), ('kind', 'ad'), ('sourceUrl', 'javascript:void(0)'), ('date', 'not-a-date'),
                             ('id', data['events'][1]['id']), ('en', {})]:
            bad = copy.deepcopy(data)
            bad['events'][0][field] = value
            with self.subTest(field=field), self.assertRaises((ValueError, KeyError)):
                r.events(bad, 'en')

    def test_dates_and_event_text_for_readers(self):
        when = date(2025, 11, 2)
        self.assertEqual((r.day(when, 'en'), r.day(when, 'de')), ('November 2, 2025', '2. November 2025'))
        self.assertEqual(r.plain('# A @b'), r'\# A \@b')
        for char in ('\u200b', '\u202e', '\U000e0041', '\n'):
            with self.assertRaises(ValueError):
                r.plain('a' + char + 'b')

    def test_home_copies_name_the_fiction(self):
        for path, note in [('index', r.HOME_NOTE[0]), ('de/index', r.HOME_NOTE[1])]:
            self.assertEqual((self.root / (path + '.md')).read_text().split('\n\n')[1], note)
            self.assertRegex(note, 'fiction|Fiktion')

    def test_every_built_file_passes_the_deploy_check(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(r, 'introductions', return_value='[x](data:text/html;base64,AA)'):
            with self.assertRaisesRegex(deploy.Refusal, 'Unexpected link'):
                r.build(Path(tmp) / 'out')
            self.assertFalse((Path(tmp) / 'out').exists())

    def test_introductions_or_named_gaps(self):
        for lang in ('de', 'en'):
            source = r.introductions(lang)
            for name in ('Dione', 'Inanna', 'Nisaba'):
                file = r.DATA / ('intro-' + name.lower() + ('.de' if lang == 'de' else '') + '.md')
                self.assertIn('## ' + name, source)
                if file.exists():
                    self.assertIn(file.read_text().split('\n', 1)[1].strip(), source)
                else:
                    self.assertIn('noch nicht' if lang == 'de' else 'not yet', source)
