"""The step that completes a Quarto render, and the design in its sources."""

import copy
from html import unescape
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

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
        names |= {x['page'] for key in ('markup',) for x in self.config[key]}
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

    def test_the_search_stands_in_front_of_the_menu_and_the_group_is_marked(self):
        group = lambda name, pages: (f'<a class="nav-link dropdown-toggle" href="#" id="nav-menu-{name}">\n<i></i> \n <span>{name}</span></a>' +
                                     ''.join(f'<a class="dropdown-item" href="./{page}.html"><span>{page}</span></a>' for page in pages))
        page = ('<button class="navbar-toggler"></button>' + ''.join(group(menu['opens'], menu['marks']) for menu in self.config['menus']) +
                '\n<div id="quarto-search" class="" title="Search"></div>')
        for menu in self.config['menus']:
            for name in menu['marks']:
                html = self.site.mark_menu(page, name)
                self.assertTrue(html.startswith('<div id="quarto-search"'))
                self.assertEqual(html.count(' active"'), 1)
                self.assertIn(f'dropdown-toggle active" href="./{menu["opens"]}.html"', html)
                self.assertIn(f'href="./{name}.html" aria-current="page"', html)
        self.assertNotIn(' active"', self.site.mark_menu(page, 'index'))

    def test_only_a_working_colour_switch_stays(self):
        switch = '<div class="quarto-navbar-tools">\n  <button type="button" class="quarto-color-scheme-toggle px-1" onclick="x()"><i></i></button>\n</div>'
        self.assertEqual(self.site.without_idle_switch(switch), '<div class="quarto-navbar-tools">\n</div>')
        page = switch + '<script>window.quartoToggleColorScheme = () => {}</script>'
        self.assertEqual(self.site.without_idle_switch(page), page)

    def test_unused_directories_go_and_a_used_one_stops_the_build(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.site, 'root', Path(tmp)):
            name = self.config['unused'][0]
            for text, refused in (('<p>x</p>', False), (f'<link href="{name}/a.css">', True)):
                for folder in ('', 'de'):
                    (Path(tmp) / folder / name).mkdir(parents=True)
                (Path(tmp) / 'index.html').write_text(text)
                (Path(tmp) / 'LICENSE').write_text('x')
                if refused:
                    with self.assertRaisesRegex(ValueError, f'{name} is in use: index.html'):
                        self.site.tidy()
                else:
                    self.site.tidy()
                    self.assertEqual(sorted(file.name for file in Path(tmp).iterdir()), ['de', 'index.html', 'license'])

    def test_the_former_address_is_only_in_the_text_of_the_slides(self):
        former = [address.split('//')[1] for address in self.site.publisher['site']['formerAddresses']]
        users = {file.name for lang in ('en', 'de') for file in (d.ROOT / lang).glob('*') if file.suffix in ('.qmd', '.html', '.yml')
                 if any(address in file.read_text() for address in former)}
        self.assertEqual(users, {'survey-presentation.qmd'})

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
            before = words(json.loads(released(path).read_bytes()))
            for row in before:
                if 'survey-presentation' not in row['href']:  # the slides speak about the former address
                    row['text'] = row['text'].replace('https://alpha-auriga.netlify.app', self.address())
            self.assertEqual(words(json.loads(data)), before)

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
            if file.stem == 'projects':
                continue  # published by cmd/sitepub without a copy here
            with self.subTest(path=str(path)):
                self.assertEqual(tags(file.read_text()), tags(released(path).read_text().replace('https://alpha-auriga.netlify.app', self.address())))

    def pages(self):
        """Every page with the menu. The slides have none."""
        for file in [*BUILD.glob('*.html'), *BUILD.glob('de/*.html')]:
            if file.stem != 'survey-presentation':
                yield file, file.read_text()

    def test_no_page_of_the_website_offers_a_second_colour_scheme(self):
        found = [file.stem for file, html in self.pages() if 'class="quarto-color-scheme-toggle' in html]
        self.assertEqual(found, ['survey-concept'])  # this document has two schemes, and its switch works

    def test_the_keyboard_can_skip_the_menu_on_every_page(self):
        words = {'en': 'Skip to main content', 'de': 'Zum Hauptinhalt springen'}
        for file, html in self.pages():
            with self.subTest(path=str(file)):
                body = html[html.index('<body'):]
                link = re.match(r'<body[^>]*>\s*<a id="quarto-skip-link" class="visually-hidden-focusable" href="#(.*?)">(.*?)</a>', body)
                self.assertEqual(link[2], words['de' if file.parent.name == 'de' else 'en'])
                self.assertEqual(body.count('quarto-skip-link'), 1)
                self.assertRegex(body, f'<main [^>]*id="{link[1]}"[^>]* tabindex="-1"')

    def test_the_ring_of_the_keyboard(self):
        styles = [file.read_text() for file in BUILD.glob('site_libs/bootstrap/*.css') if '--clr-bg-main' in file.read_text()]
        self.assertEqual(len(styles), 1)
        self.assertIn(':focus-visible{outline:2px solid #fff;outline-offset:2px;box-shadow:var(--quarto-focus-ring-shadow)}', styles[0])
        # Only the search field takes it back, because it has the focus after a click too.
        back = [rule for rule in re.findall(r'([^{}]*:focus-visible[^{}]*)\{([^{}]*)\}', (d.ROOT / 'quarto-look.scss').read_text()) if 'outline: none' in rule[1]]
        self.assertEqual([rule[0].split()[-1] for rule in back], ['.aa-Form:has(.aa-Input:focus-visible)'])

    def test_every_page_cites_the_address_of_the_site(self):
        address = self.address()
        for file, html in self.pages():
            with self.subTest(path=str(file)):
                self.assertNotIn('netlify.app', html)
                self.assertRegex(html, r'url\s*= \{' + re.escape(address + ('/de/' if file.parent.name == 'de' else '/')) + r'\}')
        for name in ('sitemap.xml', 'robots.txt', 'de/sitemap.xml', 'de/robots.txt'):
            text = (BUILD / name).read_text()
            self.assertIn(address, text)
            self.assertNotIn('netlify.app', text)

    @staticmethod
    def address():
        return json.loads((d.ROOT / 'configuration/publisher.json').read_text())['site']['address']

    def test_the_projects_page_is_part_of_its_menu_and_has_its_text_copy(self):
        for prefix in ('', 'de/'):
            html = (BUILD / prefix / 'projects.html').read_text()
            self.assertIn('class="nav-link dropdown-toggle active" href="./about.html"', html)
            self.assertIn('href="./projects.html" aria-current="page"', html)
            self.assertEqual(html.count(f'<a href="/{prefix}projects.md">Markdown</a>'), 1)

    def test_the_copy_button_sits_in_the_code_on_every_page(self):
        for file, html in self.pages():
            for frame in re.findall(r'<div class="code-copy-outer-scaffold">\s*<(\w+)([^>]*)>', html):
                with self.subTest(path=str(file)):
                    self.assertTrue(frame[0] == 'pre' or 'class="sourceCode"' in frame[1], frame)

    def test_the_source_dialog_shows_the_source(self):
        found = 0
        for file, html in self.pages():
            shown = re.search(r'(?s)<code class="sourceCode markdown">(.*?)</code>', html)
            if shown:
                found += 1
                source = d.ROOT / ('de' if file.parent.name == 'de' else 'en') / f'{file.stem}.qmd'
                with self.subTest(path=str(file)):
                    self.assertEqual(unescape(re.sub('<[^>]*>', '', shown[1])).strip().split('\n'), source.read_text().strip().split('\n'))
        self.assertEqual(found, 12)

    def test_every_name_is_one_that_the_host_keeps(self):
        self.assertEqual([file.name for file in BUILD.rglob('*') if file.name != file.name.lower() or file.name == '_extensions'], [])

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
