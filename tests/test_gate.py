"""Every file of an overlay passes a content check or is approved by path and digest for its base."""

import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from tests.earlier_shells import setUpModule, tearDownModule  # unittest calls them
from tools import deploy as d

RELEASES = d.ROOT / 'releases'
NAVIGATION = RELEASES / '2026-12-24-navigation'
PORTRAITS = RELEASES / '2026-12-24-portraits'
HISTORY = RELEASES / '2026-12-25-history-library'  # needs the portraits in its inventory; see test_collection.py
RESULTS = RELEASES / '2026-12-25-results'  # needs the history release in its inventory; see test_results.py
FLOATING = RELEASES / '2026-12-26-floating'  # see test_results.py
RINGS = RELEASES / '2026-12-26-rings'  # needs the results release in its inventory; see test_results.py
LANGUAGES = ('/', '/de/')
# Pages that the search indexes of the older releases name, but that not every release replaces.
PAGES = {prefix + name + '.html' for prefix in LANGUAGES for name in (
    'index', 'about', 'bibliography', 'discussion', 'results', 'survey', 'timeline')} | {
    '/survey-concept.html', '/survey-presentation.html'}
CLIENTS = [prefix + name + '.js' for prefix in LANGUAGES
           for name in ('meta', 'helpers', 'chatbot', 'discussion', 'survey', 'choices-utils')]


def spec(release):
    return json.loads((release / d.OVERLAY_METADATA).read_bytes())


def inventory(release):
    """The published paths that a release needs: its own, all older pages and the scripts of the reading pages."""
    info = spec(release)
    live = dict.fromkeys(PAGES, 'e' * 40)
    if release in (NAVIGATION, PORTRAITS):
        live |= {prefix + name: digest for name, digest in d.READING_SCRIPTS.items()
                 for prefix in ([''] if name.startswith('/') else LANGUAGES)}
    if release == PORTRAITS:
        live |= {path: d.file_digest((NAVIGATION / path[1:]).read_bytes()) for path in spec(NAVIGATION)['replace']}
    return live | info['replace'] | info['delete']


class GateTest(unittest.TestCase):
    def folder(self, source=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        if source:
            shutil.copytree(source, root, dirs_exist_ok=True)
        return root

    def replacement(self, files, base, live):
        root = self.folder()
        for path, data in files.items():
            (root / path[1:]).parent.mkdir(parents=True, exist_ok=True)
            (root / path[1:]).write_bytes(data)
        (root / d.OVERLAY_METADATA).write_bytes(d.encoded(
            dict(baseDeploy=base, replace={path: live[path] for path in files}, delete={})))
        return d.overlay(root, base, live)

    def test_every_release_is_valid_for_its_own_base_only(self):
        releases = sorted(p.parent for p in RELEASES.glob('*/' + d.OVERLAY_METADATA))
        self.assertEqual(len(releases), 13)
        self.assertLessEqual({HISTORY, RESULTS, RINGS, FLOATING}, set(releases))
        for release in releases:
            if release in (HISTORY, RESULTS, RINGS, FLOATING):
                continue
            info = spec(release)
            with self.subTest(release=release.name):
                files, _ = d.overlay(release, info['baseDeploy'], inventory(release))
                self.assertEqual(files.keys(), info['replace'].keys() | info.get('add', {}).keys())
                if all(d.READING_PATH.fullmatch(path) for path in files):
                    continue  # content checks do not depend on the base
                moved = self.folder(release)
                (moved / d.OVERLAY_METADATA).write_bytes(d.encoded(dict(info, baseDeploy='c' * 24)))
                with self.assertRaises(d.Refusal):
                    d.overlay(moved, 'c' * 24, inventory(release))

    def test_one_changed_byte_in_any_other_file_is_refused(self):
        for release in sorted(p.parent for p in RELEASES.glob('*/' + d.OVERLAY_METADATA)):
            if release in (HISTORY, RESULTS, RINGS, FLOATING):
                continue
            base, live = spec(release)['baseDeploy'], inventory(release)
            root = self.folder(release)
            for file in sorted(root.rglob('*')):
                path = '/' + file.relative_to(root).as_posix()
                if file.is_dir() or file.name in (d.OVERLAY_METADATA, 'search.json') or d.READING_PATH.fullmatch(path):
                    continue
                data = file.read_bytes()
                file.write_bytes(data + b'\n')
                with self.subTest(release=release.name, path=path), self.assertRaises(d.Refusal):
                    d.overlay(root, base, live)
                file.write_bytes(data)
            d.overlay(root, base, live)  # the unchanged copy passes

    def test_no_file_outside_the_checks(self):
        paths = CLIENTS + [prefix + name for prefix in LANGUAGES for name in (
            'styles.css', 'sitemap.xml', 'robots.txt', 'data/i18n.json', 'images/logo.webp', 'images/plan.svg',
            'site_libs/bootstrap/bootstrap.min.css', 'site_libs/quarto-html/quarto.js')]
        for release in (NAVIGATION, PORTRAITS):
            base = spec(release)['baseDeploy']
            for path in paths:
                with self.subTest(base=base, path=path), self.assertRaises(d.Refusal):
                    self.replacement({path: b'@import "https://example.org/a.css";'}, base,
                                     inventory(release) | {path: 'f' * 40})

    def test_an_extra_unapproved_file_invalidates_a_release(self):
        for path in ('/styles.css', '/meta.js', '/de/helpers.js'):
            root = self.folder(NAVIGATION)
            info = spec(NAVIGATION)
            info['replace'][path] = 'f' * 40
            (root / path[1:]).write_bytes(b'/* new */')
            (root / d.OVERLAY_METADATA).write_bytes(d.encoded(info))
            with self.subTest(path=path), self.assertRaises(d.Refusal):
                d.overlay(root, info['baseDeploy'], inventory(NAVIGATION) | {path: 'f' * 40})

    def test_fragments_in_the_pages_of_an_approved_release(self):
        # The whole release passes. So only the fragment can be the reason for the refusal.
        base, live = spec(NAVIGATION)['baseDeploy'], inventory(NAVIGATION)
        root = self.folder(NAVIGATION)
        d.overlay(root, base, live)
        pages = [p for p in spec(NAVIGATION)['replace'] if p.endswith('.html') and not d.READING_PATH.fullmatch(p)]
        self.assertEqual(len(pages), 17)
        for path in pages:
            page = root / path[1:]
            data = page.read_bytes()
            for fragment in (b'<script src="https://example.org/a.js"></script>', b'<form></form>',
                             b'<p>Single answer</p>', b'<p>visitor-id</p>'):
                page.write_bytes(data + fragment)
                with self.subTest(path=path, fragment=fragment), self.assertRaisesRegex(d.Refusal, 'Unreviewed HTML'):
                    d.overlay(root, base, live)
            page.write_bytes(data)
        d.overlay(root, base, live)

    def test_search_index_follows_the_content_rule(self):
        live = inventory(PORTRAITS)
        for path, page in (('/search.json', '/about.html'), ('/de/search.json', '/de/about.html')):
            rows = json.loads((NAVIGATION / path[1:]).read_bytes())

            def send(rows, live=live):
                data = rows if isinstance(rows, bytes) else json.dumps(rows, ensure_ascii=False).encode()
                return self.replacement({path: data}, 'c' * 24, live)

            good = copy.deepcopy(rows)
            good[0]['text'] += '\nMore at https://example.org/a.'
            self.assertEqual(json.loads(send(good)[0][path]), good)
            for field, value in [
                    ('href', 'https://example.org/'), ('href', '//example.org/about.html'), ('href', 'javascript:run()'),
                    ('href', 'missing.html'), ('href', '../about.html'), ('href', '/about.html'), ('href', 'about.html?x=1'),
                    ('href', 'about.md'), ('href', ''), ('href', '#x'), ('href', 'about.html#a"b'), ('href', 'about%2Ehtml'),
                    ('objectID', 'other.html'), ('objectID', rows[1]['objectID']),
                    ('title', 'See https://example.org'), ('title', 'See //example.org/a'), ('title', 'See www.example.org'),
                    ('section', 'example.org/a'), ('section', 'https&#58;//example.org'), ('section', 'mailto:a@example.org'),
                    ('title', 'See example.org today'), ('section', 'example.com?x=1'), ('title', 'Write to person@mail.example'),
                    ('title', 'a\u2028b'), ('text', 'a\u2029b'),
                    ('title', ''), ('title', None), ('text', ['x']), ('text', 1), ('text', ' '),
                    ('text', '<img src=x onerror=run()>'), ('text', '&lt;b>'), ('title', '<b>x</b>'), ('section', 'a\nb'),
                    ('text', 'a\u200bb'), ('text', 'a&#8203;b'), ('text', 'a\u0000b'),
                    ('text', 'client_id'), ('text', 'fid'), ('text', '/.netlify/functions/chat'), ('text', '%2aaFid'),
                    ('text', '1b4e28ba-2fa1-41d2-883f-0016d3cca427'), ('crumbs', ['x']), ('url', 'about.html')]:
                bad = copy.deepcopy(rows)
                bad[0][field] = value
                if field == 'href':  # keep both addresses equal: the address itself must be the reason
                    bad[0]['objectID'] = value
                with self.subTest(path=path, field=field, value=value), self.assertRaises(d.Refusal):
                    send(bad)
            escaped = json.dumps(rows).replace('"text": "', r'"text": "\u0066id ', 1).encode()
            double = json.dumps(rows).replace('"title":', '"title": "client_id", "title":', 1).encode()
            missing = copy.deepcopy(rows)
            del missing[0]['section']
            for bad in ([], {}, [1], missing, b'', b'{', b'\xff', escaped, double, rows + [rows[0]]):
                with self.subTest(path=path, bad=str(bad)[:40]), self.assertRaises(d.Refusal):
                    send(bad)
            with self.assertRaises(d.Refusal):  # an entry of a page that is not published
                send(good, {p: v for p, v in live.items() if p != page})

    def test_search_entry_of_a_page_deleted_in_the_same_release(self):
        release = RELEASES / '2026-12-24-interim'
        root = self.folder(release)
        index = root / 'search.json'
        rows = json.loads(index.read_bytes())
        index.write_text(json.dumps(rows + [dict(rows[0], objectID='results_fixed.html', href='results_fixed.html')]))
        with self.assertRaisesRegex(d.Refusal, 'search'):
            d.overlay(root, spec(release)['baseDeploy'], inventory(release))

    def test_introductions_keep_their_portraits(self):
        base = 'c' * 24
        live = inventory(PORTRAITS)
        after = live | {path: d.file_digest((PORTRAITS / path[1:]).read_bytes())
                        for path in spec(PORTRAITS)['replace'].keys() | spec(PORTRAITS)['add'].keys()}
        for path in ('/meet.html', '/de/meet.html'):
            old, new = ((root / path[1:]).read_bytes() for root in (NAVIGATION, PORTRAITS))
            with self.subTest(path=path):
                # Published pictures must not disappear with an older or rebuilt page.
                with self.assertRaisesRegex(d.Refusal, 'portrait'):
                    self.replacement({path: old}, base, after)
                # No pictures before their files are published, and no unapproved page with pictures after that.
                changed = new.replace(b'</main>', b'<p>News</p></main>')
                for data, inventory_ in ((changed, live), (changed, after),
                                         (new.replace(b'alt="', b'onerror="run()" alt="', 1), after),
                                         (new.replace(b'</main>', b'<img src="/images/dione.webp"></main>'), after)):
                    with self.assertRaises(d.Refusal):
                        self.replacement({path: data}, base, inventory_)

    def test_no_single_line_of_the_portraits_may_go_missing(self):
        for path in d.PORTRAIT_TEXTS:
            page = (PORTRAITS / path[1:]).read_bytes()
            d.check_introduction(path, page, True)
            self.assertEqual(len(list(d.portrait_lines(path))), 4)
            for anchor, line in d.portrait_lines(path):
                with self.subTest(path=path, line=line[:60]), self.assertRaisesRegex(d.Refusal, 'portrait markup'):
                    d.check_introduction(path, page.replace(line, anchor), True)


if __name__ == '__main__':
    unittest.main()
