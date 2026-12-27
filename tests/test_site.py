"""The step that completes a Quarto render, and the design in its sources."""

import copy
import json
from pathlib import Path
import re
import tempfile
import unittest

from tools import deploy as d, settings, site as s

CONFIGURATION = d.ROOT / 'configuration/site.json'
RELEASES = d.ROOT / 'releases'
BUILD = d.ROOT / '_site'
HEAD = '<header id="title-block-header" class="quarto-title-block default"><h1 class="title">Title</h1></header>\n'


def released(path):
    """The newest released bytes of a file."""
    return max((r for r in RELEASES.iterdir() if (r / path).is_file()), key=lambda r: list(line_order()).index(r.name)) / path


def line_order():
    """The releases in the order in which releases/README.md records them as live."""
    text = (RELEASES / 'README.md').read_text()
    listed = re.findall(r'^\| `([\w-]+)` \|', text, re.M)
    return listed


class SiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = s.Site(CONFIGURATION)
        cls.config = cls.site.config

    def test_the_schema_has_no_optional_key(self):
        def walk(schema):
            if schema['type'] == 'object':
                self.assertEqual(sorted(schema['required']), sorted(schema['properties']))
                for part in schema['properties'].values():
                    walk(part)
            elif schema['type'] == 'array':
                walk(schema['items'])
        walk(settings.read(CONFIGURATION.parent / self.config['$schema']))

    def test_every_name_is_a_page(self):
        pages = {file.stem for lang in ('en', 'de') for file in (d.ROOT / lang).glob('*.qmd')}
        names = {name for group in self.config['pages'].values() for name in group} | set(self.config['searchOrder'])
        names |= {x['page'] for key in ('markup', 'sourceDialog', 'plainSource') for x in self.config[key]}
        self.assertLessEqual(names, pages)

    def test_closed_pages_have_no_form_and_the_forms_are_kept(self):
        for lang in ('en', 'de'):
            for name in self.config['pages']['closed']:
                text = (d.ROOT / lang / f'{name}.qmd').read_text()
                self.assertTrue(text.rstrip().endswith(self.config['languages'][lang]['chatNotice']))
                self.assertNotRegex(text, '<form|<script|<input')
                self.assertIn('<form', (d.ROOT / lang / f'_{name}-open.qmd').read_text())

    def test_notices(self):
        notice = self.config['languages']['en']['chatNotice']
        page = f'<main class="content">\n{HEAD}<p>Closed.</p>\n<p>{notice}</p>\n<!-- -->\n</main>'
        html = self.site.notices(page, 'survey', 'en')
        self.assertIn(self.config['chat']['closedNotice'] + 'Closed.</p>', html)
        self.assertEqual(html.count(notice), 1)
        self.assertIn(self.config['chat']['notice'].format(text=notice) + '\n</main>', html)
        self.assertNotIn('section-notice', self.site.notices(page, 'about', 'en'))
        with self.assertRaisesRegex(ValueError, 'Repeated notice'):
            self.site.notices(page.replace('<p>Closed.</p>', f'<p>{notice}</p>'), 'about', 'en')

    def test_the_chat_window_leaves_completely_or_the_build_stops(self):
        window = '<div id="chatbot-container"><div>Chat</div></div>\n<script type="module" defer="" src="chatbot.js"></script>\n'
        self.assertEqual(self.site.without_chat(f'<p>a</p>{window}<p>b</p>'), '<p>a</p><p>b</p>')
        for bad in ('<p>a</p>', window * 2, window.replace('chatbot.js', 'other.js')):
            with self.assertRaises(ValueError):
                self.site.without_chat(bad)

    def test_the_copy_button_belongs_to_the_code(self):
        frame, button = '<div class="code-copy-outer-scaffold">', '<button title="Copy" class="code-copy-button"><i></i></button>'
        self.assertEqual(self.site.copy_button(f'{frame}<div class="modal-body"><p>a</p><pre class="x">c</pre><p>b</p></div>{button}</div>'),
                         f'<div class="modal-body"><p>a</p>{frame}<pre class="x">c</pre>{button}</div><p>b</p></div>')
        right = f'{frame}<pre class="x">c</pre>{button}</div>'
        self.assertEqual(self.site.copy_button(right), right)

    def test_the_source_dialog_refuses_a_missing_line(self):
        def dialog(*lines):
            code = '\n'.join(f'<span id="cb1-{i}"><a href="#cb1-{i}"></a><span class="co">{line}</span></span>' for i, line in enumerate(lines, 1))
            return f'<code class="sourceCode markdown">{code}</code>'
        lines = [x['source'].replace('<', '&lt;').replace('>', '&gt;') for x in self.config['sourceDialog'] if x['page'] == '404']
        shown = self.site.source_dialog(dialog('title', *lines, 'end'), '404')
        self.assertEqual(re.sub('<[^>]*>', '', shown), 'title\nend')
        with self.assertRaisesRegex(ValueError, 'Not in the source of 404'):
            self.site.source_dialog(dialog('title', *lines[1:]), '404')

    def test_a_changed_setting_is_refused(self):
        whole = settings.read(CONFIGURATION)
        for change in ({'extra': 'x'}, {'homeModified': 'yesterday'}, {'menus': []}):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / whole['$schema']).write_text((CONFIGURATION.parent / whole['$schema']).read_text())
                (Path(tmp) / 'site.json').write_text(json.dumps(copy.deepcopy(whole) | change))
                with self.assertRaises(settings.ConfigurationError):
                    settings.load(Path(tmp) / 'site.json')

    def test_design_is_in_the_brand_file_and_the_theme(self):
        brand, theme = (d.ROOT / '_brand.yml').read_text(), (d.ROOT / 'theme.scss').read_text()
        names = set(re.findall(r'^    ([a-z-]+): "#[0-9A-F]{6}"$', brand, re.M))
        self.assertEqual(set(re.findall(r'\$brand-([a-z-]+)', theme)), names)
        self.assertEqual(re.findall(r'#[0-9A-Fa-f]{3,8}\b(?=[ ;,)])|\brgba?\(\d', theme), [])
        self.assertFalse((d.ROOT / 'styles.css').exists())


@unittest.skipUnless((BUILD / 'llms.txt').is_file(), 'needs the website build: bash build-all.sh')
class BuildTest(unittest.TestCase):
    """The build says what the newest releases say."""

    def test_text_copies_and_their_list(self):
        found = 0
        for file in [*BUILD.glob('*.md'), *BUILD.glob('de/*.md'), BUILD / 'llms.txt']:
            path = file.relative_to(BUILD)
            with self.subTest(path=str(path)):
                self.assertEqual(file.read_text().rstrip(), released(path).read_text().rstrip())
                found += 1
        self.assertEqual(found, 26)

    def test_search_entries(self):
        words = lambda rows: [{key: ' '.join(value.split()) for key, value in row.items()} for row in rows]
        for path in ('search.json', 'de/search.json'):
            data = (BUILD / path).read_bytes()
            d.check_search('/' + path, data, {'/' + f.relative_to(BUILD).as_posix() for f in BUILD.rglob('*.html')})
            self.assertEqual(words(json.loads(data)), words(json.loads(released(path).read_bytes())))

    def test_nothing_of_the_closed_parts_is_built(self):
        for file in [*BUILD.glob('*.html'), *BUILD.glob('de/*.html')]:
            with self.subTest(path=file.name):
                self.assertNotRegex(file.read_text(), 'chatbot-container|ai-consciousness-survey|discussion-post-form')
        for name in ('chatbot.js', 'discussion.js', 'meta.js', 'survey.js'):
            for folder in (BUILD, BUILD / 'de'):
                self.assertEqual((folder / name).read_bytes().strip(), (d.ROOT / 'releases/2026-12-24-interim' / name).read_bytes().strip())

    def test_the_head_of_each_page_says_what_the_released_page_says(self):
        def tags(page):
            head = page[:page.index('</head>')]
            return {' '.join(tag.split()) for tag in re.findall(r'<html[^>]*>|<title>.*?</title>|<meta[^>]*>|<link[^>]*rel="(?:canonical|alternate)"[^>]*>', head)
                    if 'name="generator"' not in tag}
        for file in [*BUILD.glob('*.html'), *BUILD.glob('de/*.html')]:
            path = file.relative_to(BUILD)
            if file.stem in ('projects', 'survey-presentation'):
                continue  # published by cmd/sitepub without a copy here; the slides have the newer viewport of Quarto 1.11
            with self.subTest(path=str(path)):
                self.assertEqual(tags(file.read_text()), tags(released(path).read_text()))

    def test_there_is_one_style_and_it_is_dark(self):
        for file in [*BUILD.glob('*.html'), *BUILD.glob('de/*.html')]:
            if file.stem in ('survey-concept', 'survey-presentation'):
                continue  # documents with a theme of their own
            styles = re.findall(r'<link [^>]*href="[^"]*/bootstrap-[0-9a-f]{32}\.min\.css"[^>]*>', file.read_text())
            with self.subTest(path=str(file)):
                self.assertEqual(len(styles), 1)
                self.assertIn('data-mode="dark"', styles[0])


if __name__ == '__main__':
    unittest.main()
