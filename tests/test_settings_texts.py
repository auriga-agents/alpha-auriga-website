"""Offline checks of the overlay with the texts of the cookie dialog, the error page and the source dialogs."""

import json
import re
import unittest
from html import unescape

from tests.test_foreign import scan
from tools import deploy as d

RELEASE = d.ROOT / 'releases/2026-12-24-settings-texts'
MARK = '<meta name="aa-error-page" content="true">'
# The privacy notice has its own commit and its own test
PRIVACY = {'/about.html', '/search.json', '/de/about.html', '/de/search.json'}


def plain(html):
    return ' '.join(unescape(re.sub('<[^>]+>', ' ', html)).split())


class SettingsTextsTest(unittest.TestCase):
    def test_overlay(self):
        meta = json.loads((RELEASE / d.OVERLAY_METADATA).read_bytes())
        self.assertTrue(re.fullmatch('[0-9a-f]{24}', meta['baseDeploy']))
        self.assertEqual(meta['delete'], {})
        # The search indexes also name published pages that this release does not replace.
        live = {'/' + p.relative_to(root).as_posix(): d.file_digest(p.read_bytes())
                for root in [d.ROOT / 'releases/2026-12-24-settings'] for p in root.rglob('*.html')} | meta['replace']
        assets, _ = d.overlay(RELEASE, meta['baseDeploy'], live)
        expected = {'/404.html'} | {f'/{lang}{name}' for lang in ('', 'de/') for name in (
            'cookie-consent.js', 'language-switch.js', 'survey.html', 'discussion.html')}
        self.assertEqual(assets.keys() - PRIVACY, expected)
        # The base is the settings release, where it has the same file
        before = d.ROOT / 'releases/2026-12-24-settings'
        for path, digest in meta['replace'].items():
            if (before / path[1:]).is_file():
                self.assertEqual(digest, d.file_digest((before / path[1:]).read_bytes()), path)
        for name in ('cookie-consent.js', 'language-switch.js'):
            self.assertEqual(assets[f'/{name}'], assets[f'/de/{name}'])
        self.assertEqual(scan(RELEASE, [f for f in RELEASE.rglob('*') if f.suffix in ('.html', '.js')]), {})

    def test_only_the_error_page_has_the_mark(self):
        for page in RELEASE.rglob('*.html'):
            self.assertEqual(page.read_text().count(MARK), int(page.name == '404.html'), page.name)
        for page in [*d.ROOT.glob('en/*.qmd'), *d.ROOT.glob('de/*.qmd')]:
            self.assertEqual(page.read_text().count(MARK), int(page.name == '404.qmd'), page.name)
        self.assertTrue('aa-error-page' in (RELEASE / 'language-switch.js').read_text())

    def test_source_dialogs_show_the_present_text(self):
        for path in ('survey.html', 'discussion.html', 'de/survey.html', 'de/discussion.html'):
            page = (RELEASE / path).read_text()
            with self.subTest(path=path):
                self.assertEqual(page.count('id="quarto-code-tools-source"'), 1)
                code, = re.findall('<code class="sourceCode markdown">(.*?)</code>', page, re.S)
                self.assertEqual(re.findall('<span id="cb1-([0-9]+)">', code), [str(n) for n in range(1, code.count('\n') + 2)])
                main = page.split('<main ', 1)[1].split('</main>', 1)[0]
                title, = re.findall('<h1 class="title">(.*?)</h1>', main)
                texts = [plain(text) for text in re.findall('<p[^>]*>(.*?)</p>', main, re.S)]
                self.assertEqual(len(texts), 3)
                source = unescape(re.sub('<[^>]+>', '', code))
                self.assertEqual(re.sub(r'\[([^]]+)\]\([^)]+\)', r'\1', source),
                                 f'---\ntitle: "{title}"\n---\n\n' + '\n\n'.join(texts))
                for token in ('<form', '<textarea', '<table', '<input type', 'src="survey.js"', 'src="discussion.js"', 'chatbot', 'vega'):
                    self.assertFalse(token in page, token)
