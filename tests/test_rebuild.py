"""A rebuild from the sources keeps the portraits, their note, the German link and the slide rule."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tests import earlier_words
from tests.earlier_shells import setUpModule, tearDownModule  # unittest calls them
from tests.test_foreign import scan
from tools import deploy as d, navigation as n, reading as r

NAVIGATION = d.ROOT / 'releases/2026-12-24-navigation'
PORTRAITS = d.ROOT / 'releases/2026-12-24-portraits'
NAMES = ('dione', 'inanna', 'nisaba')
IMAGES = d.ROOT / 'images'
LINK = b'<a class="dropdown-item" href="./de/?aaLang=de">'


# The correction of 25 December 2026 to the published events. The releases before it have the old sentences.
CORRECTED = {
    'In three of them, sentences that they only imagined could be decoded in real time.':
        'Sentences that the participants only imagined could be decoded in real time.',
    'Bei dreien ließen sich Sätze, die sie sich nur vorstellten, in Echtzeit entschlüsseln.':
        'Sätze, die sich die Teilnehmenden nur vorstellten, ließen sich in Echtzeit entschlüsseln.'}

# The release of the survey results changed one section of the development page. The releases before it have this one.
NOTES = 'https://github.com/auriga-agents/alpha-auriga-website/blob/main/releases/README.md'
EARLIER = {
    'en': '## December 23, 2026 · Results withdrawn {#withdrawal}\n\nWe withdrew the earlier results to protect participants’ privacy. '
          'The [results page](results.html) now explains why no findings are shown. The [survey](survey.html) and [discussion](discussion.html) '
          f'are closed. The project chat is paused. The [release notes]({NOTES}) record the date.',
    'de': '## 23. Dezember 2026 · Ergebnisse zurückgezogen {#withdrawal}\n\nZum Schutz der Privatsphäre der Teilnehmenden haben wir die früheren '
          'Ergebnisse zurückgezogen. Die [Ergebnisseite](results.html) erklärt, warum wir keine Auswertung zeigen. [Umfrage](survey.html) und '
          f'[Diskussion](discussion.html) sind geschlossen. Der Projektchat pausiert. Das Datum steht in der [Übersicht der Änderungen]({NOTES}).'}


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}


class RebuildTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def build(self, name, **options):
        # `npm test` covers the compiled modules. Here the published ones stand in, so no npm is needed.
        with patch.object(n, 'SCRIPTS', NAVIGATION):
            n.build(self.tmp / name, **options)
        return tree(self.tmp / name)

    def published_events(self):
        """The reading sources with the events and the history of the website as they were published."""
        root = self.tmp / 'sources'
        earlier_words.restore(root)
        for lang in ('en', 'de'):
            file = root / lang / 'development.qmd'
            text, count = re.subn(r'(?m)^## [^\n]+ \{#closed\}\n\n[^\n]+$', lambda m: EARLIER[lang], file.read_text())
            self.assertEqual(count, 1)
            file.write_text(text)
        sources = patch.object(r, 'ROOT', root)
        sources.start()
        self.addCleanup(sources.stop)
        source = root / 'data/reading'
        text = (source / 'events.json').read_text()
        for new, old in CORRECTED.items():
            self.assertEqual(text.count(new), 1)
            text = text.replace(new, old)
        (source / 'events.json').write_text(text)
        return patch.object(r, 'DATA', source)

    def test_rebuild_is_the_portrait_release_byte_for_byte(self):
        with self.published_events():
            self.assertEqual(self.build('now').keys(), tree(PORTRAITS).keys())
        for path, data in tree(PORTRAITS).items():
            self.assertTrue((self.tmp / 'now' / path).read_bytes() == data, path)

    def test_older_release_stays_reproducible(self):
        with self.published_events():
            self.assertTrue(self.build('before', portraits=False) == tree(NAVIGATION))

    def test_news_in_the_events_do_not_touch_the_portraits(self):
        data = json.loads((r.DATA / 'events.json').read_bytes())
        data['events'][0]['en']['title'] = 'Corrected title'
        source = self.tmp / 'data'
        shutil.copytree(r.DATA, source)
        (source / 'events.json').write_text(json.dumps(data))
        with patch.object(r, 'DATA', source):
            files = self.build('news')
        self.assertIn('events.html', files)
        for path, data in tree(PORTRAITS).items():
            if path != d.OVERLAY_METADATA:
                self.assertTrue(files[path] == data, path)

    def test_changed_introduction_keeps_note_and_pictures(self):
        source = self.tmp / 'data'
        shutil.copytree(r.DATA, source)
        for name in ('intro-dione.md', 'intro-dione.de.md'):
            (source / name).write_text((source / name).read_text() + '\nOne more sentence.\n')
        with patch.object(r, 'DATA', source):
            files = self.build('intro')
        for path in ('meet.html', 'de/meet.html'):
            old, new = (PORTRAITS / path).read_text(), files[path].decode()
            self.assertIn('One more sentence.', new)
            for pattern in (r'<img [^>]+>', r'<p><em>[^<]*(?:AI-generated|mit KI erzeugt)[^<]*</em></p>'):
                self.assertTrue(re.findall(pattern, old))
                self.assertEqual(re.findall(pattern, new), re.findall(pattern, old))
        self.assertNotIn(b'AI-generated portraits', files['meet.md'])

    def test_step_accepts_only_a_checked_plain_introduction(self):
        for path in ('/meet.html', '/de/meet.html'):
            plain = (NAVIGATION / path[1:]).read_text()
            self.assertEqual(r.with_portraits(path, plain).encode(), (PORTRAITS / path[1:]).read_bytes())
            heading = '<h2 data-anchor-id="dione">Dione</h2>'
            for bad in (plain.replace('</main>', '<form></form></main>'), plain.replace(heading, ''),
                        plain.replace(heading, heading * 2), r.with_portraits(path, plain)):
                with self.subTest(path=path), self.assertRaises((d.Refusal, ValueError)):
                    r.with_portraits(path, bad)

    def test_sources_have_the_approved_pictures(self):
        self.assertEqual({f'/images/{name}.webp' for name in NAMES}, d.CURRENT_PORTRAITS.keys())
        for path in d.CURRENT_PORTRAITS:
            d.check_portrait(path, (d.ROOT / path[1:]).read_bytes())

    def test_a_changed_picture_stops_the_build(self):
        images = self.tmp / 'images'
        images.mkdir()
        for name in NAMES:
            (images / f'{name}.webp').write_bytes(b'other')
        with patch.object(n, 'IMAGES', images), self.assertRaises((d.Refusal, ValueError)):
            self.build('pictures')
        self.assertFalse((self.tmp / 'pictures').exists())

    def test_website_build_refuses_other_pictures(self):
        site = self.tmp / '_site/images'
        site.mkdir(parents=True)
        with patch.object(d, 'ROOT', self.tmp):
            (site / 'dione.webp').write_bytes((PORTRAITS / 'images/dione.webp').read_bytes())
            d.rendered()
            (site / 'inanna.webp').write_bytes((PORTRAITS / 'images/inanna.webp').read_bytes())
            with self.assertRaisesRegex(d.Refusal, 'portrait'):
                d.rendered()  # the picture before the change
            shutil.copyfile(IMAGES / 'inanna.webp', site / 'inanna.webp')
            d.rendered()
            (site / 'dione.webp').write_bytes(b'other')
            with self.assertRaisesRegex(d.Refusal, 'portrait'):
                d.rendered()

    def test_quarto_sources_have_the_link_and_the_slide_rule(self):
        # The two single documents in a copy of the site project, without notebooks and scripts.
        site = self.tmp / 'site'
        site.mkdir()
        shutil.copytree(d.ROOT / 'en', site / 'en', ignore=shutil.ignore_patterns('.quarto'))
        for name in ('_extensions', 'data', 'images'):
            shutil.copytree(d.ROOT / name, site / 'en' / name, dirs_exist_ok=True)
        for name in ('apa.csl', 'bibliography.bib', '_brand.yml', 'theme.scss', 'quarto-look.scss'):
            shutil.copyfile(d.ROOT / name, site / 'en' / name)
        shutil.copyfile(d.ROOT / 'quarto-look.scss', site / 'en/quarto-look.css')
        for file in NAVIGATION.glob('*.js'):
            shutil.copyfile(file, site / 'en' / file.name)
        for name in ('survey-concept', 'survey-presentation'):
            subprocess.run(['quarto', 'render', name + '.qmd', '--quiet'],
                           cwd=site / 'en', check=True, capture_output=True)
        self.assertEqual((site / '_site/survey-concept.html').read_bytes().count(LINK), 1)
        rule = re.search(rb'<style>@media \(max-width: 600px\).*?</style>', (PORTRAITS / 'survey-presentation.html').read_bytes())[0]
        self.assertEqual((site / '_site/survey-presentation.html').read_bytes().count(rule), 1)

    def test_rebuild_loads_nothing_foreign(self):
        self.build('foreign')
        root = self.tmp / 'foreign'
        self.assertEqual(scan(root, [f for f in root.rglob('*') if f.suffix in ('.html', '.js', '.css')]), {})


if __name__ == '__main__':
    unittest.main()
