"""A complete website release against a fake server that has the live file list. No credential, no request to a host."""

import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tests import built
from tests.test_deploy import Computer, LIVE as FUNCTIONS, NEW, Server
from tools import deploy as d, pins

BUILD = built.BUILD
LIVE = json.loads((d.ROOT / 'releases/live-files.json').read_bytes())
MARKUP = ('.html', '.md')


class Host(Server):
    """The live site with its real file list. Like Netlify it keeps every name in lower case."""

    def __init__(self, review=None):
        super().__init__(review or {'manifest': {}}, context='production')
        self.info = dict(self.info, id=LIVE['deploy'])
        self.live = LIVE['deploy']
        if review:
            self.reply['required_functions'] = list(review['manifest']['functions'].values())
            self.reply['required'] = sorted(set(review['manifest']['files'].values()) - set(LIVE['files'].values()))

    def listed(self, deploy, files, path):
        page = int(path.split('page=')[1].split('&')[0]) - 1
        return [dict(id=p, path=p, site_id=d.SITE, deploy_id=deploy, sha=sha)
                for p, sha in sorted(files.items())[page * d.PAGE_SIZE:(page + 1) * d.PAGE_SIZE]]

    def request(self, path, method='GET', body=None):
        if method == 'GET' and path.startswith(f'/deploys/{LIVE["deploy"]}/files?'):
            return self.listed(LIVE['deploy'], LIVE['files'], path)
        if method == 'GET' and path.startswith(f'/deploys/{NEW}/files?'):
            return self.listed(NEW, {p.lower(): sha for p, sha in self.manifest['files'].items()}, path)
        if method == 'GET' and path == '/deploys/' + LIVE['deploy']:
            return dict(self.info, context='production')
        return super().request(path, method, body)


class ComputedTest(unittest.TestCase):
    """The program that computes the values, with a small site."""

    def site(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        page = ('<head><script src="/top.js"></script><script src="a.js"></script></head><script type="application/ld+json">{}</script>'
                '<body><main id="x">Text</main></body>')
        for folder in (root, root / 'de'):
            folder.mkdir(exist_ok=True)
            (folder / 'one.html').write_text(page)
            (folder / 'a.js').write_text('import {b} from "./lib/b.js"')
            (folder / 'lib').mkdir()
            (folder / 'lib/b.js').write_text('export const b = 1')
            (folder / 'own.css').write_text('a {}')
        (root / 'top.js').write_text('1')
        return root

    def values(self, root, **more):
        shells = {'commit': 'none', 'reading': {'/one.html': '', '/de/one.html': ''}, 'collection': {}, 'scripts': {}}
        live = {'files': {'/old.css': 'e' * 40, '/own.css': 'f' * 40, '/one.html': 'f' * 40, d.PREFIXES[0] + 'index.html': 'f' * 40, **more}}
        return pins.compute(root, 'c' * 64, live, d.SETTINGS, shells, {'files': {'/gone.css': 'f' * 40}, 'kept': {}})

    def test_values(self):
        root = self.site()
        shells, files = self.values(root)
        self.assertEqual(list(shells['scripts']), ['/top.js', 'a.js', 'lib/b.js'])
        self.assertEqual(shells['commit'], 'c' * 64)
        self.assertEqual(files, {'files': {'/own.css': d.file_digest(b'a {}'), '/de/own.css': d.file_digest(b'a {}')}, 'kept': {'/old.css': 'e' * 40}})
        for page in ('/two.html', '/two.md'):
            with self.assertRaisesRegex(ValueError, f'Live pages that the build does not have: {page}'):
                self.values(root, **{page: 'f' * 40})
        with patch.object(d, 'READING_SHELL', shells['reading']):  # the planner reads a page in the same way
            d.shell_and_article('/one.html', (root / 'one.html').read_text().replace('{}', '{"name": "x"}').replace('Text', 'News'), shells['reading'])
            with self.assertRaisesRegex(d.Refusal, 'Unreviewed shell'):
                d.shell_and_article('/one.html', (root / 'one.html').read_text().replace('<body>', '<body class="x">'), shells['reading'])

    def test_other_bytes_in_one_language_and_a_second_mark_stop_it(self):
        root = self.site()
        (root / 'de/a.js').write_text('other')
        with self.assertRaisesRegex(ValueError, 'Different bytes in the languages: a.js'):
            self.values(root)
        root = self.site()
        (root / 'one.html').write_text((root / 'one.html').read_text() + '</main>')
        with self.assertRaisesRegex(ValueError, 'Expected one </main>'):
            self.values(root)


@built.build()
@built.needs(d.SHELLS['commit'] != 'none', 'the values are those of the finished files that are live')
class CompleteReleaseTest(unittest.TestCase):
    def setUp(self):
        approved = patch.dict(d.SETTINGS['functions'], approved={name: [f] for name, f in FUNCTIONS.items()})
        approved.start()
        self.addCleanup(approved.stop)
        self.known = Computer(self).known(LIVE['files'], LIVE['deploy'])

    def plan(self, root=None):
        with patch.object(d, 'ROOT', root or d.ROOT):
            return d.plan(Host(), self.known, 'build', publish=True)

    def copy(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        shutil.copytree(BUILD, Path(tmp.name) / '_site')
        return Path(tmp.name)

    def test_the_values_are_those_of_this_build(self):
        shells, files = pins.compute(BUILD, d.SHELLS['commit'], LIVE, d.SETTINGS, d.SHELLS, d.SITE_FILES)
        self.assertEqual(shells, d.SHELLS)
        self.assertEqual(files, d.SITE_FILES)

    def test_no_address_disappears_and_every_page_is_new(self):
        review, assets, _ = self.plan()
        files = review['manifest']['files']
        self.assertEqual(review['previous'], LIVE['deploy'])
        self.assertEqual(LIVE['files'].keys() - files.keys(), set())
        self.assertEqual(review['deletions'], {})
        for path in LIVE['files']:
            if path.endswith(MARKUP):
                self.assertIn(path, assets, path)
            elif path not in assets:
                self.assertEqual(files[path], LIVE['files'][path])
        self.assertEqual([path for path in files if path != path.lower()], [])
        self.assertEqual(len(files), len({path.lower() for path in files}))

    def test_the_release_goes_through_and_its_file_list_is_the_planned_one(self):
        review, assets, zips = self.plan()
        host = Host(review)
        with patch.object(d.time, 'sleep'):
            result = d.send(host, self.known, review, assets, zips, review['planSha256'])
        self.assertEqual((result['deploy'], result['previous']), (NEW, LIVE['deploy']))
        self.assertEqual(host.live, NEW)

    def test_a_changed_page_script_style_or_index_stops_it(self):
        for path, change, reason in (
                ('meet.html', lambda s: s.replace('<body ', '<body data-x="1" '), 'Unreviewed shell'),
                ('de/events.html', lambda s: s.replace('</head>', '<script src="x.js"></script></head>', 1), 'Unreviewed shell'),
                ('meet.html', lambda s: s.replace('AI-generated portrait of Dione', 'Portrait of Dione'), 'Unexpected|portrait'),
                ('language-switch.js', lambda s: s + '\n', 'reading script'), ('survey.js', lambda s: s + 'run()', 'Changed site file'),
                ('search.json', lambda s: s + '\n', 'Changed site file'), ('assets/history.js', lambda s: s + '\n', 'history page')):
            root = self.copy()
            file = root / '_site' / path
            text = change(file.read_text())
            self.assertNotEqual(text, file.read_text())
            file.write_text(text)
            with self.subTest(path=path), self.assertRaisesRegex(d.Refusal, reason):
                self.plan(root)

    def test_a_missing_page_stops_it(self):
        for path, reason in (('about.html', 'Missing live paths.*about.html'), ('de/projects.html', 'Missing live paths.*de/projects.html'),
                             ('bibliography.html', 'history page or bibliography in the build: /bibliography.html'), ('meet.html', 'Missing reading page.*/meet.html'),
                             ('survey.js', 'site file in the build: /survey.js'), ('de/search.json', 'site file .*: /de/search.json'),
                             ('language-switch.js', 'reading script: /language-switch.js'), ('assets/library.css', 'in the build: /assets/library.css'),
                             ('images/dione.webp', 'Missing live paths in the build: /images/dione.webp'), ('llms.txt', 'Missing live paths in the build: /llms.txt')):
            root = self.copy()
            (root / '_site' / path).unlink()
            with self.subTest(path=path), self.assertRaisesRegex(d.Refusal, reason):
                self.plan(root)

    def test_a_name_that_the_host_would_change_stops_it(self):
        root = self.copy()
        (root / '_site/images/New.webp').write_bytes(b'x')
        with self.assertRaisesRegex(d.Refusal, 'lower case only: images/New.webp'):
            self.plan(root)


if __name__ == '__main__':
    unittest.main()
