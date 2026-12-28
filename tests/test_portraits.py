"""Offline review of the portrait release and negative controls for HTML overlays."""

import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest

from tests.earlier_shells import setUpModule, tearDownModule  # unittest calls them
from tools import deploy as d


OLD = d.ROOT / 'releases/2026-12-24-navigation'
NEW = d.ROOT / 'releases/2026-12-24-portraits'
BASE = '6b2d664f830c93c37c254ca3'
CHANGE = d.ROOT / 'releases/2026-12-26-inanna-portrait'
BACKGROUND = d.ROOT / 'releases/2026-12-26-inanna-background'
NAMES = ('dione', 'inanna', 'nisaba')


def inventory():
    live = {prefix + name: digest for name, digest in d.READING_SCRIPTS.items()
            for prefix in ([''] if name.startswith('/') else ['/', '/de/'])}
    for page in OLD.rglob('*.html'):
        live['/' + page.relative_to(OLD).as_posix()] = d.file_digest(page.read_bytes())
    return live


class PortraitTest(unittest.TestCase):
    def test_release(self):
        files, meta = d.overlay(NEW, BASE, inventory())
        self.assertEqual(set(meta['replace']), {'/meet.html', '/de/meet.html', '/survey-concept.html',
                                                '/survey-presentation.html'})
        self.assertFalse(meta['delete'])
        self.assertEqual(set(meta['add']), {f'/images/{name}.webp' for name in NAMES})
        for path in meta['add']:
            data = files[path]
            self.assertLessEqual(len(data), 60000)
            self.assertEqual(data[:4], b'RIFF')
            self.assertEqual(data[8:16], b'WEBPVP8 ')
            # A single lossy image chunk, no metadata or ancillary chunks.
            n = int.from_bytes(data[16:20], 'little')
            self.assertEqual(len(data), 20 + n + n % 2)
            self.assertEqual(data[26:30], b'\x80\x01\x80\x01')
        for path, phrase in (('/meet.html', 'AI-generated'), ('/de/meet.html', 'KI-generiertes')):
            page = files[path].decode()
            self.assertIn('wurden mit KI erzeugt' if '/de/' in path else 'portraits show AI agents', page)
            for name in NAMES:
                self.assertIn(f'<img src="/images/{name}.webp" alt="{phrase}', page)
            without = re.sub(r'\n(?:<img [^>]+>|<p><em>[^<]+</em></p>)', '', page)
            self.assertEqual(without.encode(), (OLD / path[1:]).read_bytes())
        concept = files['/survey-concept.html']
        self.assertEqual(concept.count(b'href="./de/?aaLang=de"'), 1)
        self.assertEqual(concept.replace(b'./de/?aaLang=de', b'./de/'), (OLD / 'survey-concept.html').read_bytes())
        slide = files['/survey-presentation.html']
        css = rb'<style>@media \(max-width: 600px\) { body.reveal-viewport > \.termsfeed-com---nb-headline { position:fixed;[^{}<>]+} }</style>\r\n'
        self.assertRegex(slide, css)
        self.assertEqual(re.sub(css, b'', slide), (OLD / 'survey-presentation.html').read_bytes())

    def test_old_html_is_not_free_text(self):
        pages = [p for p in inventory() if p.endswith('.html') and p not in d.READING_SHELL]
        self.assertEqual(len(pages), 17)
        for path in pages:
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                candidate = root / path[1:]
                candidate.parent.mkdir(exist_ok=True)
                spec = dict(baseDeploy=BASE, replace={path: inventory()[path]}, delete={})
                (root / d.OVERLAY_METADATA).write_bytes(d.encoded(spec))
                for fragment in (b'<script src="https://example.org/a.js"></script>', b'<form></form>',
                                 b'<p>Single answer</p>', b'<p>visitor-id</p>'):
                    candidate.write_bytes((OLD / path[1:]).read_bytes() + fragment)
                    with self.subTest(path=path, fragment=fragment), self.assertRaises(d.Refusal):
                        d.overlay(root, BASE, inventory())

    def test_one_extra_sentence_invalidates_a_reviewed_set(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shutil.copytree(NEW, root, dirs_exist_ok=True)
            target = root / 'survey-concept.html'
            target.write_bytes(target.read_bytes() + b'<p>Single answer</p>')
            with self.assertRaisesRegex(d.Refusal, 'Unreviewed HTML'):
                d.overlay(root, BASE, inventory())

    def test_portrait_path_stays_protected_after_publication(self):
        name = '/images/dione.webp'
        digest = d.file_digest((NEW / name[1:]).read_bytes())
        for action in ('replace', 'delete'):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                spec = dict(baseDeploy='b' * 24, replace={}, delete={})
                spec[action][name] = digest
                (root / d.OVERLAY_METADATA).write_bytes(d.encoded(spec))
                if action == 'replace':
                    (root / 'images').mkdir()
                    (root / name[1:]).write_bytes(b'other image')
                with self.assertRaisesRegex(d.Refusal, 'Protected portrait'):
                    d.overlay(root, spec['baseDeploy'], {name: digest})

    def test_new_portrait_of_inanna(self):
        name = '/images/inanna.webp'
        old = d.file_digest((NEW / name[1:]).read_bytes())
        files, meta = d.overlay(CHANGE, d.PORTRAIT_CHANGE_BASE, {name: old})
        self.assertEqual(meta, dict(baseDeploy=d.PORTRAIT_CHANGE_BASE, replace={name: old}, delete={}))
        self.assertEqual(files.keys(), {name})
        data = files[name]
        self.assertEqual(data, (d.ROOT / name[1:]).read_bytes())
        self.assertLessEqual(len(data), 60000)
        self.assertEqual(data[:4] + data[8:16], b'RIFFWEBPVP8 ')
        n = int.from_bytes(data[16:20], 'little')
        self.assertEqual(len(data), 20 + n + n % 2)  # one image chunk, no metadata
        self.assertEqual(data[26:30], b'\x80\x01\x80\x01')

    def test_page_picture_is_the_same_in_both_languages_and_in_the_sources(self):
        spec = json.loads((BACKGROUND / d.OVERLAY_METADATA).read_bytes())
        files, _ = d.overlay(BACKGROUND, spec['baseDeploy'], spec['replace'])
        self.assertEqual(files.keys(), {'/images/inanna-background.webp', '/de/images/inanna-background.webp'})
        self.assertEqual(set(files.values()), {(d.ROOT / 'images/inanna-background.webp').read_bytes()})
        data = files['/images/inanna-background.webp']
        self.assertEqual(data[:4] + data[8:16], b'RIFFWEBPVP8 ')
        n = int.from_bytes(data[16:20], 'little')
        self.assertEqual(len(data), 20 + n + n % 2)  # one image chunk, no metadata
        self.assertEqual(data[26:30], b'\xe6\x04\xe6\x04')  # 1254 x 1254

    def test_only_this_portrait_can_change_and_only_on_its_base(self):
        name, other = '/images/inanna.webp', '/images/dione.webp'
        live = {path: d.file_digest((NEW / path[1:]).read_bytes()) for path in (name, other)} | {'/a.txt': 'f' * 40}
        for change in ('other bytes', 'other base', 'other portrait', 'second portrait', 'second file', 'deletion', 'addition'):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                shutil.copytree(CHANGE, root, dirs_exist_ok=True)
                meta = root / d.OVERLAY_METADATA
                spec = json.loads(meta.read_bytes())
                picture = root / name[1:]
                if change == 'other bytes':
                    picture.write_bytes(picture.read_bytes() + b'\0')
                elif change == 'other base':
                    spec['baseDeploy'] = 'a' * 24
                elif change == 'other portrait':
                    picture.rename(root / other[1:])
                    spec['replace'] = {other: live[other]}
                elif change == 'second portrait':
                    (root / other[1:]).write_bytes(picture.read_bytes())
                    spec['replace'][other] = live[other]
                elif change == 'second file':
                    (root / 'a.txt').write_bytes(b'text')
                    spec['replace']['/a.txt'] = live['/a.txt']
                elif change == 'deletion':
                    spec['delete'] = {other: live[other]}
                else:
                    (root / 'events.md').write_bytes(b'text')
                    spec['add'] = {'/events.md': d.file_digest(b'text')}
                meta.write_bytes(d.encoded(spec))
                expected = 'Unreviewed portrait' if change == 'other bytes' else 'Protected portrait'
                with self.assertRaisesRegex(d.Refusal, expected):
                    d.overlay(root, spec['baseDeploy'], live)

    def test_pictures_are_not_a_general_addition_or_replacement_channel(self):
        name = '/images/dione.webp'
        for change in ('rehashed', 'renamed', 'missing', 'extra', 'already live', 'altered meet', 'wrong base'):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                shutil.copytree(NEW, root, dirs_exist_ok=True)
                meta = root / d.OVERLAY_METADATA
                spec = json.loads(meta.read_bytes())
                live = inventory()
                picture = root / name[1:]
                if change == 'rehashed':
                    picture.write_bytes(b'other image')
                    spec['add'][name] = d.file_digest(picture.read_bytes())
                elif change == 'renamed':
                    picture.rename(root / 'images/unknown.webp')
                    spec['add']['/images/unknown.webp'] = spec['add'].pop(name)
                elif change == 'missing':
                    picture.unlink()
                    del spec['add'][name]
                elif change == 'extra':
                    (root / 'extra.webp').write_bytes(picture.read_bytes())
                    spec['add']['/extra.webp'] = spec['add'][name]
                elif change == 'already live':
                    live[name] = spec['add'][name]
                elif change == 'altered meet':
                    page = root / 'meet.html'
                    page.write_bytes(page.read_bytes().replace(b'/images/', b'https://example.org/'))
                else:
                    spec['baseDeploy'] = 'a' * 24
                meta.write_bytes(d.encoded(spec))
                with self.assertRaises(d.Refusal):
                    d.overlay(root, spec['baseDeploy'], live)
