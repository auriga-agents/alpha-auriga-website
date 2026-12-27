"""The pages load nothing from foreign hosts. Ordinary links are fine.

`python3 -m tests.test_foreign DIR` lists the foreign loads in a built site.
"""

import base64
import re
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote_to_bytes

ROOT = Path(__file__).resolve().parent.parent

# Source files that do not follow the rule yet. Only remove entries from this list.
OPEN = {
    'ts/chatbot.ts': {'https://cdn.jsdelivr.net/npm/dompurify@3/+esm', 'https://cdn.jsdelivr.net/npm/marked@15/+esm'},
    'ts/discussion.ts': {'https://cdn.jsdelivr.net/npm/dompurify@3/+esm', 'https://cdn.jsdelivr.net/npm/marked@15/+esm',
                         'https://cdn.jsdelivr.net/npm/easymde@2/dist/easymde.min.js/+esm'},
    'ts/survey.ts': {'https://cdn.jsdelivr.net/npm/choices.js@11/+esm'},
    **{f'{lang}/_discussion-open.qmd': {'https://unpkg.com/easymde/dist/easymde.min.css',
                                  'https://cdn.jsdelivr.net/npm/github-markdown-css@5/github-markdown-light.min.css'}
       for lang in ('en', 'de')},
}

# In Quarto's search library. Only used with an Algolia account, which this site does not have.
UNUSED = 'https://cdn.jsdelivr.net/npm/search-insights@'

URL = r'((?:https?:)?//[\w-]+(?:\.[\w-]+)+[^\s"\'`)<>;\\]*)'
CSS = re.compile(r'(?:@import\s*(?:url\(\s*)?|url\(\s*)["\']?' + URL, re.I)
# Imports, requests, and strings that name a script, style, font or content network
JS = [re.compile(p) for p in (
    r'(?:\bfrom|\bimport|\bimport\s*\(|\bimportScripts\s*\(|\bfetch\s*\(|\bWorker\s*\(|\.src\s*=|\.open\(\s*["\']\w+["\']\s*,)\s*["\'`]' + URL,
    r'["\'`]((?:https?:)?//[\w-]+(?:\.[\w-]+)+/[^\s"\'`]*\.(?:m?js|css|woff2?|ttf|wasm)(?:[?#][^\s"\'`]*)?)["\'`]',
    r'["\'`]((?:https?:)?//(?:cdn|cdnjs|unpkg|ajax|fonts|esm)\.[^\s"\'`]+)')]
LINK_RELS = {'stylesheet', 'preload', 'modulepreload', 'prefetch', 'preconnect', 'dns-prefetch', 'icon', 'manifest'}
FOREIGN = re.compile(r'^\s*(?:https?:)?//(?!alpha-auriga\.com(?:[/:]|$))', re.I)


def in_css(text):
    return {url for url in CSS.findall(text) if FOREIGN.match(url)}


def in_js(text):
    return {url for pattern in JS for url in pattern.findall(text) if FOREIGN.match(url)} - {UNUSED}


def in_data(url):
    """Self-contained pages carry scripts and styles as data URLs."""
    head, _, body = url.partition(',')
    kind = in_css if 'css' in head else in_js if 'javascript' in head else None
    if not kind:
        return set()
    return kind((base64.b64decode(unquote_to_bytes(body)) if ';base64' in head else unquote_to_bytes(body)).decode(errors='replace'))


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.found, self.inside = set(), None
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = {name: value or '' for name, value in attrs}
        self.inside = tag if tag in ('script', 'style') else None
        urls = []
        if tag != 'a':
            urls = [attrs.get(name, '') for name in ('src', 'data-src', 'poster', 'data-background-image',
                                                     'data-background-video', 'data-background-iframe')]
            for name in ('srcset', 'data-srcset'):
                if not attrs.get(name, '').startswith('data:'):
                    urls += [part.split()[0] for part in attrs.get(name, '').split(',') if part.strip()]
        if tag == 'link' and LINK_RELS & set(attrs.get('rel', '').lower().split()):
            urls.append(attrs.get('href', ''))
        if tag == 'object':
            urls.append(attrs.get('data', ''))
        if tag in ('image', 'use'):
            urls += [attrs.get('href', ''), attrs.get('xlink:href', '')]
        for url in urls:
            if FOREIGN.match(url):
                self.found.add(url)
            elif url.startswith('data:'):
                self.found |= in_data(url)
        self.found |= in_css(attrs.get('style', ''))

    def handle_endtag(self, tag):
        self.inside = None

    def handle_data(self, data):
        if self.inside:
            self.found |= in_js(data) if self.inside == 'script' else in_css(data)


def foreign_loads(path, text):
    if path.suffix in ('.css', '.scss'):
        return in_css(text)
    if path.suffix in ('.js', '.ts'):
        return in_js(text)
    found = Page(text).found
    if path.suffix == '.qmd':
        found |= {url for url in re.findall(r'!\[[^]]*\]\(\s*' + URL, text) if FOREIGN.match(url)}
        found |= set(re.findall(r'\{\{<\s*(?:video|include|embed)\s+' + URL, text))
    return found


def scan(root, files):
    result = {str(f.relative_to(root)): foreign_loads(f, f.read_text(errors='replace')) for f in files}
    return {name: urls for name, urls in result.items() if urls}


class ForeignTest(unittest.TestCase):
    def test_release_loads_nothing_foreign(self):
        root = ROOT / 'releases/2026-12-24-settings'
        files = [f for f in root.rglob('*') if f.suffix in ('.html', '.js', '.css')]
        self.assertEqual(len(files), 22)
        self.assertEqual(scan(root, files), {})

    def test_source_has_only_the_listed_exceptions(self):
        files = [*ROOT.glob('ts/*.ts'), *ROOT.glob('*.scss')]
        for lang in ('en', 'de'):
            files += [f for f in (ROOT / lang).glob('*') if f.suffix in ('.qmd', '.html')]
        self.assertEqual(scan(ROOT, files), OPEN)
        slides = (ROOT / 'en/survey-presentation.qmd').read_text()
        self.assertTrue('html-math-method: mathml\n' in slides)

    def test_roboto_comes_from_this_site(self):
        faces = re.compile(r'@font-face \{\s*font-family: Roboto;\s*font-style: normal;\s*font-weight: (\d+);'
                           r'\s*font-display: swap;\s*src: url\("([^"]+)"\) format\("woff2"\);\s*\}')
        brand = re.compile(r'- path: (\S+)\n\s+weight: (\d+)\n')
        names = {'400': 'roboto-v29-latin-regular.woff2', '700': 'roboto-v29-latin-700.woff2'}
        license_text = (ROOT / 'licenses/roboto.txt').read_text()
        self.assertTrue('Apache License' in license_text and 'END OF TERMS AND CONDITIONS' in license_text)
        self.assertEqual({w: n for n, w in brand.findall((ROOT / '_brand.yml').read_text())}, {w: f'fonts/{n}' for w, n in names.items()})
        for name in names.values():
            self.assertEqual((ROOT / '_extensions/juba/bookup/fonts' / name).read_bytes()[:4], b'wOF2')
        self.assertTrue('$web-font-path: false;' in (ROOT / 'theme.scss').read_text())
        for lang in ('en', 'de'):
            config = (ROOT / lang / '_quarto.yml').read_text()
            self.assertTrue('    theme: [ cyborg, brand, quarto-look.scss, theme.scss ]\n' in config and 'brand:\n  light: _brand.yml\n' in config and '    - fonts/*\n' in config)
            # The release cannot add files: it uses fonts that are on the site and carries the license in the style
            style = (ROOT / 'releases/2026-12-24-settings' / ('de' if lang == 'de' else '') / 'styles.css').read_text()
            self.assertEqual(dict(faces.findall(style)), {
                w: f'/site_libs/quarto-contrib/bookup_fonts_gwf-0.0/fonts/{n}' for w, n in names.items()})
            self.assertTrue(license_text in style)

    def test_the_check_finds_loads_and_accepts_links(self):
        host = 'https://cdn.example.org/'
        script = base64.b64encode(f'import("{host}a.js")'.encode()).decode()
        for name, text in {
            'a.html': f'<script src="{host}a.js"></script>', 'b.html': '<link rel="stylesheet" href="//example.org/a.css">',
            'c.html': f'<img src="{host}a.webp">', 'd.html': f'<style>@import "{host}a";</style>',
            'e.html': f'<div style="background: url({host}a.png)"></div>', 'f.html': f'<script>x = {{mathjax: "{host}M.js"}}</script>',
            'g.html': f'<script src="data:text/javascript;base64,{script}"></script>', 'h.html': f'<iframe src="{host}"></iframe>',
            'a.css': f"@font-face {{ src: url('{host}a.woff2') }}", 'a.js': f'import x from "{host}x/+esm"',
            'b.js': 'fetch("https://example.org/data")', 'a.qmd': f'![Picture]({host}a.png)',
        }.items():
            self.assertEqual(len(foreign_loads(Path(name), text)), 1, name)
        for name, text in {
            'a.html': f'<a href="{host}a.js">Link</a><script src="own.js"></script><link rel="canonical" href="{host}">',
            'b.html': '<img src="https://alpha-auriga.com/images/logo.webp"><p>https://example.org/a.js</p>',
            'a.js': '// see https://example.org/a.js\nlocation.href = "https://example.org/"', 'a.qmd': f'[Link]({host}a.png)',
            'b.js': 'console.warn("https://example.org/highlight.js/wiki/security")',
            'a.css': '/* https://example.org */ a { background: url(own.png) }',
        }.items():
            self.assertEqual(foreign_loads(Path(name), text), set(), name)


if __name__ == '__main__':
    site = Path(sys.argv[1])
    loads = scan(site, sorted(f for f in site.rglob('*') if f.suffix in ('.html', '.js', '.css')))
    for name, urls in loads.items():
        print(name, *sorted(urls))
    sys.exit(bool(loads))
