"""The step that completes a Quarto render, and the design in its sources."""

import copy
from html import unescape
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urljoin, urlsplit

from tests import built
from tests.test_survey_page import SENDS
from tools import deploy as d, projects_page, reading, settings, site as s, survey_page

CONFIGURATION = d.ROOT / 'configuration/site.json'
RELEASES = d.ROOT / 'releases'
BUILD = built.BUILD
HEAD = '<header id="title-block-header" class="quarto-title-block default"><h1 class="title">Title</h1></header>\n'


def released(path):
    """The newest released bytes of a file."""
    return max((r for r in RELEASES.iterdir() if (r / path).is_file()), key=lambda r: list(line_order()).index(r.name)) / path


def line_order():
    """The releases in the order in which releases/README.md records them as live."""
    text = (RELEASES / 'README.md').read_text()
    listed = re.findall(r'^\| `([\w-]+)` \|', text, re.M)
    return listed


SURVEY = survey_page.Survey(d.ROOT / settings.read(CONFIGURATION)['surveyPageSettings'])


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
        names = {name for group in self.config['pages'].values() for name in group} | set().union(*(self.site.expected(lang) for lang in self.config['languages']))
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
        html = self.site.notices(page, 'discussion', 'en')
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

    def test_names_that_differ_only_in_capitals_stop_the_build(self):
        # Not every file system can hold both names, so this test only needs the paths.
        folder = Path('site_libs')
        self.assertEqual(self.site.lower([folder / 'LICENSE', folder / 'a.css', folder / 'x/license']), {folder / 'LICENSE': folder / 'license'})
        with self.assertRaisesRegex(ValueError, 'Names that differ only in capitals: site_libs/license$'):
            self.site.lower([folder / 'LICENSE', folder / 'a.css', folder / 'license'])

    def test_a_renamed_file_is_not_named_in_its_old_form(self):
        outside = ('<a href="https://example.org/LICENSE">', '/* https://example.org/LICENSE) */', '<a href="//example.org/LICENSE">', '<a href="fonts/license">',
                   '<a href="LICENSE-MIT">', '<p>The LICENSE</p>', 'x = `https://example.org/LICENSE`')
        inside = ('<a href="fonts/LICENSE">', "url('../LICENSE')", 'url(LICENSE)', 'import("./LICENSE")', '<a href=/LICENSE>', '<a href="LICENSE#a">',
                  f'<a href="{self.site.publisher["site"]["address"]}/fonts/LICENSE">', 'x = `fonts/LICENSE`', 'x = `${base}/fonts/LICENSE`')
        names = {name: {text for text in (*outside, *inside)} for name in ('index.html', 'a.css', 'a.js', 'App.JS')}  # App.JS becomes app.js
        for file, texts in names.items():
            for text in sorted(texts):
                with self.subTest(file=file, text=text), tempfile.TemporaryDirectory() as tmp, patch.object(self.site, 'root', Path(tmp)):
                    for name in self.config['unused']:
                        for folder in ('', 'de'):
                            (Path(tmp) / folder / name).mkdir(parents=True)
                    (Path(tmp) / 'fonts').mkdir()
                    (Path(tmp) / 'fonts/LICENSE').write_text('x')
                    (Path(tmp) / file).write_text(text)
                    if text in inside:
                        with self.assertRaisesRegex(ValueError, f'{file} names LICENSE, which is now in lower case'):
                            self.site.tidy()
                    else:
                        self.site.tidy()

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


class ExpectedTest(unittest.TestCase):
    """What Quarto wrote is what the configuration expects, before the first file is written, and the finished files say it too."""

    def setUp(self):
        self.site = s.Site(CONFIGURATION)
        self.config = self.site.config
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.site.root = Path(tmp.name)
        chat = self.config['chat']
        self.window = f'<div id="{chat["container"]}"></div><script src="{chat["script"]}"></script>'
        for lang in self.config['languages']:
            self.site.folder(lang).mkdir(exist_ok=True)
            for name in self.site.expected(lang):
                (self.site.folder(lang) / f'{name}.html').write_text(f'<main>{"" if self.site.has(name, "documents") else self.window}</main>')
            rows = [{'href': f'{name}.html#x'} for name in self.config['languages'][lang]['searchOrder']]
            (self.site.folder(lang) / self.config['searchIndex']).write_text(json.dumps(rows))

    def test_exactly_the_expected_pages_with_one_chat_window_each(self):
        for lang in self.config['languages']:
            pages, _ = self.site.rendered(lang)
            self.assertEqual(set(pages), self.site.expected(lang))
            self.assertEqual({html for html in pages.values()}, {'<main></main>'})
        about, folder = self.site.folder('de') / 'about.html', self.site.folder('de')
        for text, reason in (('<main></main>', 'Expected 1 chat window on the page about .de., found 0'), (self.window * 2, 'found 2'),
                             (self.window.replace('chatbot-container', 'chat-box'), 'found 0'), (None, "missing .'about'.")):
            before = about.read_text()
            about.write_text(text) if text is not None else about.unlink()
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, reason):
                self.site.rendered('de')
            about.write_text(before)
        document = self.site.folder('en') / f'{self.config["pages"]["documents"][0]}.html'
        document.write_text(self.window)
        with self.assertRaisesRegex(ValueError, 'Expected 0 chat window'):
            self.site.rendered('en')
        (folder / 'other.html').write_text(self.window)
        with self.assertRaisesRegex(ValueError, "unexpected .'other'."):
            self.site.rendered('de')

    def test_search_entries_of_an_unknown_page_stop_it(self):
        file = self.site.folder('de') / self.config['searchIndex']
        file.write_text(json.dumps([*json.loads(file.read_text()), {'href': 'other.html'}]))
        with self.assertRaisesRegex(ValueError, 'Search entries of unexpected pages .de.: other.html'):
            self.site.rendered('de')

    def whole(self):
        """Complete the made-up pages. The articles and the shells are not the subject here."""
        plain = lambda name, lang, *rest: (f'<main>{name}</main>', (name, name), [{'href': f'{name}.html'}] if name in self.config['languages'][lang]['searchOrder'] else [])
        same = lambda html, *rest: html
        return (patch.multiple(self.site, article=plain, collection=plain, ordinary=plain, mark_menu=same, copy_button=same, language_link=same, tidy=lambda: None),
                patch.object(reading, 'render'), patch.dict(self.config, markup=[]))

    def test_nothing_is_written_before_everything_is_checked(self):
        files = lambda: {file: file.read_bytes() for file in self.site.root.rglob('*') if file.is_file()}
        before = files()
        parts = self.whole()
        with parts[0], parts[1], parts[2]:
            for code in self.config['languages']:
                rows = lambda name, lang, *rest: ('', (name, name), [] if name == '404' or (name, lang) == ('about', code) else [{'href': name}])
                with self.subTest(lang=code), patch.object(self.site, 'ordinary', rows), self.assertRaisesRegex(ValueError, f'without a search entry .{code}.: about'):
                    self.site.complete()
                self.assertEqual(files(), before)
            rows = lambda name, lang, *rest: ('', (name, name), [{'href': name}])
            with patch.object(self.site, 'ordinary', rows), self.assertRaisesRegex(ValueError, 'with a search entry that should have none .en.: 404'):
                self.site.complete()
            self.assertEqual(files(), before)
            (self.site.folder('de') / 'about.html').unlink()  # the second language stops the first one too
            before = files()
            with self.assertRaisesRegex(ValueError, 'Pages of the language de: missing'):
                self.site.complete()
            self.assertEqual(files(), before)

    def test_the_retired_scripts_are_those_of_the_closed_sources(self):
        """The scripts that only the chat, the survey and the discussion load, and the IDs that stand in their sources."""
        def imports(names):
            found = {match for name in names for match in re.findall(r'from "\./([\w-]+\.js)"', (d.ROOT / 'ts' / name).with_suffix('.ts').read_text())}
            return names if found <= names else imports(names | found)
        closed, used = set(), set()
        for lang in ('en', 'de'):
            for file in (d.ROOT / lang).iterdir():
                if file.suffix in ('.html', '.qmd', '.yml'):
                    scripts = {name for name in re.findall(r'src="(?:[./]*)([\w-]+\.js)"', file.read_text()) if (d.ROOT / 'ts' / name).with_suffix('.ts').is_file()}
                    if file.name.endswith('-open.qmd') or file.name == self.site.publisher['chat']['file']:
                        closed |= scripts
                    else:
                        used |= scripts
        retired = set(self.config['closed']['scripts'])
        # The release that closed the parts names the four stubs, independent of the configuration.
        stubs = json.loads((RELEASES / '2026-12-24-interim/.overlay.json').read_bytes())['replace']
        self.assertEqual(retired, {Path(name).name for name in stubs if name.endswith('.js')})
        self.assertLessEqual(closed | {self.config['chat']['script']}, retired)
        self.assertLessEqual(retired, imports(closed))
        self.assertFalse(retired & imports(used))
        for lang in ('en', 'de'):
            text = ''.join((d.ROOT / lang / name).read_text() for name in (self.site.publisher['chat']['file'], '_survey-open.qmd', '_discussion-open.qmd'))
            for control in self.config['closed']['controls']:
                self.assertIn(f'id="{control}"', text)
        self.assertTrue(any(self.config['closed']['address'] in file.read_text() for file in (d.ROOT / 'ts').glob('*.ts')))


class SourceTest(unittest.TestCase):
    """One address of the site and one of the repository. Quarto needs both in its own files."""

    def test_addresses(self):
        site = s.Site(CONFIGURATION)
        address, repository = site.publisher['site']['address'], site.config['repositoryAddress']
        self.assertEqual(reading.SITE, address + '/')
        self.assertNotIn('siteUrl', projects_page.Catalog(d.ROOT / 'configuration/projects.json').config)
        for lang, _, prefix in site.languages:
            text = (d.ROOT / lang / '_quarto.yml').read_text()
            self.assertEqual(re.findall(r'site-url: (.*)', text), [address + prefix])
            self.assertEqual(re.findall(r'repo-url: (.*)', text), [repository])
            self.assertEqual(set(re.findall(r'https://[^\s"<}]+', (d.ROOT / lang / '_citation-modal.html').read_text())), {address + prefix})

    def test_the_policy_finds_a_head_with_attributes(self):
        site = s.Site(CONFIGURATION)
        for head in ('<head>', '<head data-x="1">'):
            self.assertEqual(site.policy(f'<html>{head}<title>a</title></head>'), f'<html>{head}\n{site.config["policy"]}<title>a</title></head>')
        for text in ('<html><header></header>', ''):
            with self.subTest(text=text), self.assertRaises(ValueError):
                site.policy(text)


@built.build()
class BuildTest(unittest.TestCase):
    """The build says what the newest releases say."""

    def test_text_copies_and_their_list(self):
        found = 0
        for file in [*BUILD.glob('*.md'), *BUILD.glob('de/*.md'), BUILD / 'llms.txt']:
            path = file.relative_to(BUILD)
            with self.subTest(path=str(path)):
                self.assertEqual(file.read_text().rstrip(), self.reference(path).rstrip())
                found += 1
        self.assertEqual(found, 26)

    def reference(self, path):
        """The released text. Only the survey page is new: its copy comes from its texts, and the list no longer calls it closed."""
        pages = (('en', '', 'AI consciousness survey', 'Closed'), ('de', 'de/', 'Umfrage zum KI-Bewusstsein', 'Geschlossen'))
        for lang, prefix, title, _ in pages:
            if str(path) == f'{prefix}survey.md':
                return f'# [{title}](https://alpha-auriga.com/{prefix}survey.html)\n\n{SURVEY.markdown(lang)}'
        text = released(path).read_text()
        if path.name == 'llms.txt':
            for _, prefix, title, closed in pages:
                before, after = (f'- [{label}{title}](https://alpha-auriga.com/{prefix}survey.md)' for label in (closed + ': ', ''))
                self.assertEqual(text.count(before), 1)
                text = text.replace(before, after)
        return text

    def test_search_entries(self):
        words = lambda rows: [{key: ' '.join(value.split()) for key, value in row.items()} for row in rows]
        for path in ('search.json', 'de/search.json'):
            data = (BUILD / path).read_bytes()
            d.check_search('/' + path, data, {'/' + f.relative_to(BUILD).as_posix() for f in BUILD.rglob('*.html')})
            before = words(json.loads(released(path).read_bytes()))
            survey = [row for row in before if row['href'].startswith('survey.html')]
            self.assertEqual(len(survey), 1)  # the only new entry
            survey[0]['text'] = ' '.join(SURVEY.search_text('de' if path.startswith('de/') else 'en').split())
            for row in before:
                if 'survey-presentation' not in row['href']:  # the slides speak about the former address
                    row['text'] = row['text'].replace('https://alpha-auriga.netlify.app', self.address())
            self.assertEqual(words(json.loads(data)), before)

    def test_nothing_of_the_closed_parts_is_built(self):
        closed = settings.load(CONFIGURATION)['closed']
        for file in [*BUILD.glob('*.html'), *BUILD.glob('de/*.html')]:
            with self.subTest(path=file.name):
                self.assertNotRegex(file.read_text(), '|'.join(map(re.escape, [*closed['controls'], *closed['scripts'], closed['address']])))
        for name in closed['scripts']:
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

    def test_the_language_menu_leads_to_the_same_page_without_scripts(self):
        config, menu, found = settings.load(CONFIGURATION), d.SETTINGS['languageMenu'], 0
        for lang, other in (('en', 'de'), ('de', 'en')):
            folder, target = ('', '/de/') if lang == 'en' else ('de/', '/')
            for file in (BUILD / folder).glob('*.html'):
                if file.stem in config['pages']['documents']:
                    continue
                html, home = file.read_text(), file.stem in ('index', '404')
                link = menu['replacement'].format(code=other, address=target + ('' if home else file.name))
                with self.subTest(path=folder + file.name):
                    self.assertEqual(html.count(link), 1)
                    self.assertEqual(html.count('?aaLang='), 1)
                    self.assertTrue((BUILD / target[1:] / ('index.html' if home else file.name)).is_file())
                    found += 1
        self.assertEqual(found, 23)

    def test_every_page_is_marked_in_its_menu(self):
        config = settings.load(CONFIGURATION)
        for file, html in self.pages():
            name, header = file.stem, html[html.index('<header id="quarto-header"'):html.index('</header>')]
            with self.subTest(path=str(file)):
                groups = re.findall(r'<a class="nav-link dropdown-toggle( active)?" href="\.?/([\w-]+)\.html"', header)
                self.assertEqual(groups, [(' active' if name in menu['marks'] else '', menu['opens']) for menu in config['menus']])
                current = re.findall(r'<a class="[^"]*" href="\.?/([\w-]+)\.html" aria-current="page"|<a class="[^"]*" aria-current="page" href="\.?/([\w-]+)\.html"', header)
                expected = [name] if any(name in menu['marks'] for menu in config['menus']) or f'href="./{name}.html"' in header else []
                self.assertEqual([a or b for a, b in current], expected)

    def test_every_local_address_has_a_file(self):
        found = set()
        for file in [*BUILD.glob('*.html'), *BUILD.glob('de/*.html')]:
            page = '/' + file.relative_to(BUILD).as_posix()
            text = re.sub(r'(?s)<pre.*?</pre>|(<script[^>]*>).*?(</script>)', r'\1\2', file.read_text())
            for address in re.findall(r'<[a-z][^>]*?\s(?:href|src)="([^"]+)"', text):
                parts = urlsplit(urljoin(d.SETTINGS['site']['address'] + page, unescape(address)))
                if parts.netloc != d.SETTINGS['site']['domain'] or parts.scheme != 'https' or not parts.path:
                    continue
                path = unquote(parts.path)
                target = BUILD / path[1:] / ('index.html' if path.endswith('/') else '')
                with self.subTest(page=page, address=address):
                    self.assertTrue(target.is_file(), path)
                found.add(path)
        config = settings.load(CONFIGURATION)
        self.assertLessEqual({'/' + path for files in config['collections'].values() for path in files.values()}, found)

    def test_the_finished_files_are_read_once_more(self):
        site = s.Site(CONFIGURATION)
        with tempfile.TemporaryDirectory() as tmp:
            site.root = Path(tmp) / '_site'
            shutil.copytree(BUILD, site.root)
            site.finished()
            for path, change, reason in (
                    ('about.html', lambda t: t.replace('</main>', '<form id="ai-consciousness-survey"></form></main>'), 'Closed control on the page about .en.: ai-con'),
                    ('de/meet.html', lambda t: t.replace('</main>', '<script src="./survey.js"></script></main>'), 'Closed script on the page meet .de.: survey.js'),
                    ('de/survey.js', lambda t: t + 'run()', 'Closed script with contents: survey.js .de.'),
                    ('i18n.js', lambda t: t + '/.netlify/functions/chat', 'Address of a closed function in i18n.js'),
                    ('about.html', lambda t: t.replace('http-equiv="Content-Security-Policy"', 'name="x"'), 'Not one policy on the page about'),
                    ('de/events.html', lambda t: t.replace('</head>', '<meta http-equiv="Content-Security-Policy" content="x"></head>'), 'Not one policy on the page events .de.'),
                    ('meet.html', lambda t: t.replace('id="quarto-search"', 'id="search"'), 'Not one search field on the page meet')):
                file = site.root / path
                before = file.read_text()
                self.assertNotEqual(change(before), before, path)
                file.write_text(change(before))
                with self.subTest(path=path, reason=reason), self.assertRaisesRegex(ValueError, reason):
                    site.finished()
                file.write_text(before)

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


class PipelineTest(unittest.TestCase):
    def test_a_missing_build_is_an_error_in_the_pipeline(self):
        def run(**variables):
            with patch.dict(os.environ, variables, clear=True):
                @built.needs(False, 'no build')
                class Example(unittest.TestCase):
                    def test_nothing(self):
                        pass
                result = unittest.TestResult()
                unittest.defaultTestLoader.loadTestsFromTestCase(Example).run(result)
                return len(result.skipped), len(result.failures) + len(result.errors)
        self.assertEqual(run(), (1, 0))
        self.assertEqual(run(**{built.PIPELINE: 'true'}), (0, 1))


@built.build()
class PreviewTest(unittest.TestCase):
    """The survey is only a preview: the built website has nothing that could send an answer."""

    def pages(self):
        return {'en': (BUILD / 'survey.html').read_text(), 'de': (BUILD / 'de/survey.html').read_text()}

    def test_there_is_no_key_and_no_code_that_sends(self):
        self.assertEqual(SURVEY.page['state'], 'preview')
        self.assertEqual(SURVEY.config['sealingKey'], '')
        scripts = {name: (BUILD / name).read_text() for name in ('survey-2027.js', 'de/survey-2027.js')}
        for name, text in {**self.pages(), **scripts}.items():
            with self.subTest(name=name):
                self.assertNotRegex(text, r'sealingKey|publicKey|seal\.js|\.netlify/functions|/api/|openapi')
        for text in scripts.values():
            self.assertNotRegex(text, SENDS)
            self.assertNotRegex(text, r'(?m)^import|\bfrom ["\']')
        for text in self.pages().values():
            module = re.search(r'<script type="module">(?:(?!</script>).)*survey-2027.*?</script>', text, re.S)[0]
            self.assertEqual(re.findall(r'start\((.*?)\)', module), [''])
        self.assertEqual([file for name in ('seal*', 'openapi*') for file in BUILD.rglob(name)], [])

    def test_the_page_says_so_at_the_top_and_at_each_button(self):
        for lang, text in self.pages().items():
            article = re.search('<main .*</main>', text, re.S)[0]
            top, button = (f'<p class="preview">{SURVEY.own[name][lang]}</p>' for name in ('previewTop', 'previewButton'))
            self.assertEqual(article.count(top), 1)
            self.assertLess(article.index(top), article.index('<form'))
            sends = [m.start() for m in re.finditer('<button[^>]*data-send', article)]
            self.assertEqual([len(sends), article.count(button)], [2, 2])
            for place, notice in zip(sends, (m.start() for m in re.finditer(re.escape(button), article))):
                self.assertTrue(0 < place - notice < 700)

    def test_quarto_adds_no_links_to_the_titles(self):
        for lang, text in self.pages().items():
            with self.subTest(lang=lang):
                self.assertNotRegex(text, r'anchor\.min\.js|new window\.AnchorJS')
                other = (BUILD / ('' if lang == 'en' else lang) / 'about.html').read_text()
                self.assertRegex(other, r'anchor\.min\.js|new window\.AnchorJS', 'the other pages keep them')

    def test_the_address_stays_and_is_not_new(self):
        addresses = re.findall('<loc>(.*?)</loc>', (BUILD / 'sitemap.xml').read_text())
        self.assertEqual([a for a in addresses if 'survey' in a and 'survey-' not in a], ['https://alpha-auriga.com/survey.html'])
        self.assertFalse([file for file in BUILD.rglob('*survey*') if file.suffix in ('.html', '.md') and '2027' in file.name])


if __name__ == '__main__':
    unittest.main()
