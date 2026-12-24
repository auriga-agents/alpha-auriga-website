"""Offline checks of the settings overlay and of the links to the source repository."""

import json
import re
import unittest
from html import unescape

from tools import deploy as d

REPOSITORY = 'https://github.com/auriga-agents/alpha-auriga-website'


class SettingsTest(unittest.TestCase):
    def test_settings_overlay(self):
        root = d.ROOT / 'releases/2026-12-24-settings'
        meta = json.loads((root / d.OVERLAY_METADATA).read_bytes())
        self.assertEqual(meta['baseDeploy'], '6b2c4654d4ab3f86df99a3bb')
        self.assertEqual(meta['delete'], {})
        assets, _ = d.overlay(root, meta['baseDeploy'], meta['replace'])
        pages = {path: data.decode() for path, data in assets.items() if path.endswith('.html')}
        self.assertEqual((len(assets), len(pages)), (23, 17))
        self.assertEqual(assets['/cookie-consent.js'], assets['/de/cookie-consent.js'])
        linked = 0
        for path, page in pages.items():
            with self.subTest(path=path):
                self.assertFalse('project-genesis-asi' in page)
                self.assertEqual(len(re.findall(r'<script type="module" src="/?cookie-consent[.]js"></script>', page)), 1)
                self.assertTrue('cookieconsent.run(' in page)
                for token in ('client.fid', 'ai_can_be_conscious', 'chatbot-container', '/.netlify/functions/'):
                    self.assertFalse(token in page, token)
                links = re.findall(r'href="(https://github[.]com/[^"]+)" class="toc-action"', page)
                source = ('' if path.startswith('/de/') else 'en') + path[:-5].removeprefix('/' if path.startswith('/de/') else '') + '.qmd'
                if path != '/survey-presentation.html':
                    self.assertTrue(links)
                    self.assertEqual(page.count('id="open_preferences_center">' + ('Cookie-Einstellungen' if path.startswith('/de/') else 'Cookie preferences')), 1)
                if links:
                    linked += 1
                    self.assertEqual(set(links), {f'{REPOSITORY}/blob/main/{source}', f'{REPOSITORY}/edit/main/{source}',
                                                  f'{REPOSITORY}/issues/new'})
                    self.assertTrue((d.ROOT / source).is_file(), source)
        self.assertEqual(linked, 16)

    def test_closed_pages_stay_closed(self):
        root = d.ROOT / 'releases/2026-12-24-settings'
        for name in ('survey', 'results', 'discussion', 'index'):
            for lang in ('', 'de/'):
                page = (root / f'{lang}{name}.html').read_text()
                for token in ('<form', '<textarea', '<table', 'src="survey.js"', 'src="discussion.js"', 'chatbot.js', 'vega'):
                    self.assertFalse(token in page, (lang + name, token))

    def test_code_dialog_shows_the_text_of_the_home_page(self):
        plain = lambda html: ' '.join(unescape(re.sub('<[^>]+>', '', html)).split())
        for path in ('index.html', 'de/index.html'):
            page = (d.ROOT / 'releases/2026-12-24-settings' / path).read_text()
            self.assertEqual(page.count('id="quarto-code-tools-source"'), 1)
            code, = re.findall('<code class="sourceCode markdown">(.*?)</code>', page, re.S)
            self.assertEqual(re.findall('<span id="cb1-([0-9]+)">', code), [str(n) for n in range(1, code.count('\n') + 2)])
            source = re.sub(r'\[([^]]+)\]\([^)]+\)', r'\1', plain(code)).replace('*', '')
            main = page.split('<main ', 1)[1].split('</header>', 1)[1].split('<div id="quarto-appendix"', 1)[0]
            texts = [plain(text) for text in re.findall('<p[^>]*>(.*?)</p>', main, re.S)]
            self.assertGreaterEqual(len(texts), 8)
            for text in texts:
                self.assertTrue(text.replace('’', "'") in source.replace('’', "'"), text)

    def test_presentation_has_every_slide_but_the_early_results(self):
        root = d.ROOT / 'releases/2026-12-24-settings'
        slides = ['title-slide', 'scan-join-the-survey', 'why-ask-about-ai-consciousness', 'the-survey-design',
                  'not-a-debate-but-data', 'live-presentation-of-the-website', 'join-the-conversation-live-demo-discussion',
                  'from-concept-to-code-building-alpha-auriga', 'the-road-ahead', 'questions', 'references']
        page = (root / 'survey-presentation.html').read_text()
        self.assertEqual(re.findall('<section id="([^"]+)"', page), slides)
        index = [row['href'] for row in json.loads((root / 'search.json').read_bytes())]
        self.assertEqual([href.split('#')[1] for href in index if href.startswith('survey-presentation.html#')], slides[1:])
        source = (d.ROOT / 'en/survey-presentation.qmd').read_text()
        self.assertEqual(len(re.findall('^## ', source, re.M)), len(slides) - 1 - ('## References' not in source))
        for text in (page, source, json.dumps(index)):
            self.assertFalse(re.search('early.survey.results', text, re.I))

    def test_source_links_and_settings_module(self):
        for lang in ('en', 'de'):
            config = (d.ROOT / lang / '_quarto.yml').read_text()
            for line in (f'repo-url: {REPOSITORY}\n', f'repo-subdir: {lang}\n', 'repo-branch: main\n',
                         'repo-actions: [ source, edit, issue ]\n', '- _stored-settings.html\n', 'cookie-consent:\n'):
                self.assertTrue(line in config, line)
            self.assertTrue('src="cookie-consent.js"' in (d.ROOT / lang / '_stored-settings.html').read_text())
