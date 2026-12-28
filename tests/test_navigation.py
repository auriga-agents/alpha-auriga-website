"""Offline checks against the actual, closed release snapshots, not the old site sources."""

from html import unescape
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from tests.earlier_shells import setUpModule, tearDownModule  # unittest calls them
from tests.test_foreign import scan
from tools import deploy as d, navigation as n, reading as r

RELEASE = d.ROOT / 'releases/2026-12-24-navigation'
LANGUAGES = [('', 'en', 'Fiction: '), ('de/', 'de', 'Fiktion: ')]


def current(path):
    return next((root / path).read_text() for root in (RELEASE, n.READING) if (root / path).exists())


def previous(path):
    return next((root / path).read_text() for root in (n.TEXTS, n.SETTINGS, n.READING) if (root / path).exists())


def scripts(html):
    return re.findall(r'<script\b[^>]*>.*?</script>', html, re.S)


class NavigationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta = json.loads((RELEASE / d.OVERLAY_METADATA).read_bytes())
        cls.live = {prefix + name:sha for name, sha in d.READING_SCRIPTS.items()
                    for prefix in ([''] if name.startswith('/') else ['/', '/de/'])}
        cls.live.update(cls.meta['replace'])
        cls.files, _ = d.overlay(RELEASE, n.BASE, cls.live)
        cls.pages = [p[1:] for p in cls.files if p.endswith('.html')]

    def test_exact_overlay_and_no_foreign_loads(self):
        self.assertEqual(self.meta['delete'], {})
        self.assertNotIn('add', self.meta)
        self.assertEqual(len(self.pages), 23)
        self.assertEqual(len(self.files), 38)
        for path, digest in self.meta['replace'].items():
            for root in (n.SETTINGS, n.READING):
                file = root / path[1:]
                if file.exists():
                    self.assertEqual(d.file_digest(file.read_bytes()), digest, path)
        self.assertEqual(scan(RELEASE, [f for f in RELEASE.rglob('*') if f.suffix in ('.html', '.js')]), {})
        for prefix, _, _ in LANGUAGES:
            self.assertEqual(current(prefix + 'cookie-consent.js'), previous(prefix + 'cookie-consent.js'))
            for name in ['survey', 'discussion', 'results', 'about', 'bibliography', 'index']:
                path = prefix + name + '.html'
                html = current(path)
                self.assertNotRegex(html, r'<form\b|<textarea\b|\.netlify/functions|(?:survey|discussion|chatbot)\.js"|vegaEmbed')
                if name != 'index':
                    body = r.article(html, name).replace(f'\n<a href="/{path[:-5]}.md">Markdown</a>', '')
                    self.assertEqual(body, r.article(previous(path), name))

    def test_menu_order_including_archived_pages_and_shared_scripts(self):
        for path in self.pages:
            html, old = current(path), previous(path)
            if '/' + path not in d.READING_SHELL:
                # Includes embedded scripts in standalone documents with their own </head> strings.
                self.assertTrue(scripts(html) == scripts(old), path)
            else:
                prefix = 'de/' if path.startswith('de/') else ''
                home = current(prefix + 'index.html')
                sources = re.findall('<script[^>]+src="([^"]+)"', html)
                self.assertCountEqual(sources + ['i18n.js'], d.READING_SCRIPTS.keys())
                for script in scripts(html):
                    if not script.startswith('<script type="application/ld+json">'):
                        self.assertTrue(script.replace('"/auto-lang', '"auto-lang') in home + current('index.html'), path)
                self.assertIn('open_preferences_center', html)
                self.assertIn('CC BY 4.0', html)
                self.assertIn('github.com/auriga-agents/alpha-auriga-website', html)
                if not path.endswith('events.html'):
                    self.assertEqual(r.article(html, path), r.article(old, path))
            if path == 'survey-presentation.html':
                continue
            menu = html.split('<div class="collapse navbar-collapse"', 1)[1].split('</nav>')[0]
            self.assertEqual(re.findall('href="(?:\\.)?/([a-z]+).html"', menu),
                             ['index', 'timeline', 'events', 'timeline', 'survey', 'results', 'discussion',
                              'about', 'about', 'development', 'meet', 'bibliography'], path)
            de = path.startswith('de/')
            for text in (['Zeitlinien', 'Was geschehen ist', 'Genesis – Fiktion', 'Über uns',
                          'Die bisherige Entwicklung', 'Wer wir sind'] if de else
                         ['Timelines', 'What has happened', 'Genesis – fiction', 'About us',
                          'Development so far', 'Meet us']):
                self.assertIn('>' + text + '<', menu)

    def test_all_fragment_targets_and_story_are_preserved(self):
        for prefix, lang, label in LANGUAGES:
            path = prefix + 'timeline.html'
            old, new = previous(path), current(path)
            for pattern in [r'\bid="([^"]+)"', r'\bname="([^"]+)"', r'\bhref="#([^"]+)"',
                            r'data-anchor-id="([^"]+)"', r'usemap="#([^"]+)"']:
                before = re.findall(pattern, old)
                self.assertTrue(before)
                after = re.findall(pattern, new)
                for target in set(before):
                    self.assertEqual(after.count(target), before.count(target), (lang, target))
            story = lambda text: r.article(text, path).split('<section id="sec-converging-paths"')[1]
            self.assertTrue(story(new).replace(label, '') == story(old), path)
            self.assertIn('<title>' + label, new)
            self.assertIn('<h1 class="title">' + label, new)
            self.assertIn('href="./events.html"', r.article(new, path).split('<section ')[0])
            self.assertEqual(len(re.findall(r'<h2 [^>]+>' + label + '202[5-9]', new)), 5)
            self.assertEqual(len(re.findall(r'<figcaption[^>]*>\s*' + label, new)), 6)
            self.assertEqual(len(re.findall(r'data-scroll-target="#sec-202\d-[^"]+">' + label, new)), 5)
            source = re.search('<code class="sourceCode markdown">(.*?)</code>', new, re.S)[1]
            self.assertEqual(unescape(re.sub('<[^>]+>', '', source)), (d.ROOT / lang / 'timeline.qmd').read_text().strip())

    def test_search_in_both_languages(self):
        for prefix, _, label in LANGUAGES:
            rows = json.loads(current(prefix + 'search.json'))
            self.assertEqual(len(rows), len({row['objectID'] for row in rows}))
            fiction = [row for row in rows if row['href'].split('#')[0] == 'timeline.html']
            self.assertEqual(len(fiction), 6)
            for row in fiction:
                for field in ['title', 'section', 'text']:
                    if row[field]:
                        self.assertTrue(row[field].startswith(label), field)
            for name in r.PAGES:
                html = current(prefix + name + '.html')
                actual = [row for row in rows if row['href'].startswith(name + '.html')]
                self.assertEqual([row['href'] for row in actual], [name + '.html'] +
                                 [name + '.html#' + key for key in re.findall('<section id="([^"]+)"', html)])
                for row in actual:
                    self.assertIn(row['title'], html)
                    self.assertTrue(row['text'] and row['text'] in n.plain(r.article(html, name)))
            for row in json.loads(previous(prefix + 'search.json')):
                if row['href'].split('#')[0] not in ('timeline.html', 'index.html'):
                    self.assertIn(row, rows)

    def test_markdown_and_first_home_tip(self):
        index = current('llms.txt')
        for path in self.pages:
            md = path[:-5] + '.md'
            html = current(path)
            self.assertIn(f'<link rel="alternate" type="text/markdown" href="/{md}">', html.split('</head>')[0])
            self.assertIn(f'href="/{md}">Markdown</a>', html)
            label = current(md).split('](')[0].removeprefix('# [')
            self.assertIn(f'[{label}]({r.SITE}{md})', index)
        for prefix, lang, label in LANGUAGES:
            home = prefix + 'index.html'
            article = r.article(current(home), home)
            first = re.search(r'<li><p>(.*?)</p></li>', article)[1]
            self.assertEqual(re.findall('href="([^"]+)"', first), ['./events.html', './timeline.html'])
            self.assertIn('mit Quellen' if lang == 'de' else 'with sources', first)
            self.assertIn('Genesis – eine erfundene Zukunft' if lang == 'de' else 'Genesis – an imagined future', first)
            strip = lambda body: re.sub(r'<li><p>.*?</p></li>', '', body, count=1)
            self.assertEqual(strip(article.replace(f'\n<a href="/{prefix}index.md">Markdown</a>', '')),
                             strip(r.article(previous(home), home)))
            for name in ['timeline', 'events', 'about', 'index']:
                path = prefix + name
                html = current(path + '.html').replace(f'\n<a href="/{path}.md">Markdown</a>', '')
                self.assertEqual(current(path + '.md'), r.companion(html, path)[1])
            self.assertEqual(current(prefix + 'timeline.md').count(label), 12)

    def test_reject_changes_to_the_shell_or_active_content_in_the_article(self):
        page = current('events.html')
        for old, new in [('language-switch.js', 'survey.js'), ('language-switch.js', '../language-switch.js'),
                         ('cookieconsent.run(', 'other.run('), ('<main ', '<main onload="run()" '),
                         ('</main>', '<script src="language-switch.js"></script></main>'),
                         ('</main>', '<script>run()</script></main>'), ('</main>', '<form></form></main>'),
                         ('</main>', '<img src="/images/logo.webp"></main>'),
                         ('</main>', '<a href="javascript:run()">go</a></main>'),
                         ('</main>', '<p>client&#95;id</p></main>'), ('</main>', '<p>client_id</p></main>'),
                         ('</main>', '<p>/.netlify/functions/</p></main>'),
                         ('"WebPage"', '"WebPage", "other":"x"')]:
            with self.subTest(new=new), self.assertRaises(d.Refusal):
                self.assertIn(old, page)
                d.check_reading('/events.html', page.replace(old, new).encode())
        with self.assertRaises(d.Refusal):
            d.check_reading('/meet.html', page.encode())
        d.check_reading('/events.html', page.replace('</main>', '<p>More news</p></main>').encode())

    def test_build_source_cannot_bypass_the_reading_guard(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(d, 'ROOT', Path(tmp)):
            site = Path(tmp) / '_site'
            site.mkdir()
            (site / 'meet.html').write_text('<script src="other.js"></script>')
            with self.assertRaises(d.Refusal):
                d.rendered()

    def test_refuse_missing_or_changed_dependency_including_script_only_followup(self):
        for path in ['/site_libs/quarto-search/fuse.min.js', '/de/i18n.js', '/de/citation-modal.js']:
            with self.subTest(path=path), self.assertRaisesRegex(d.Refusal, 'reading script'):
                d.overlay(RELEASE, n.BASE, self.live | {path: '0' * 40})
        missing = dict(self.live)
        del missing['/de/i18n.js']
        with self.assertRaisesRegex(d.Refusal, 'reading script'):
            d.overlay(RELEASE, n.BASE, missing)
        live = self.live | {path: d.file_digest(data) for path, data in self.files.items()}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in ['/language-switch.js', '/cookie-consent.js', '/auto-lang-redirect.js']:
                meta = {'baseDeploy': n.BASE, 'replace': {path: live[path]}, 'delete': {}}
                (root / d.OVERLAY_METADATA).write_bytes(d.encoded(meta))
                file = root / path[1:]
                file.write_bytes(self.files[path] + b'\n')
                with self.assertRaisesRegex(d.Refusal, 'reading script'):
                    d.overlay(root, n.BASE, live)
                file.unlink()
