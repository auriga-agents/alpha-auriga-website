"""Build the history page and the bibliography as an overlay on the portrait release.

python3 -m tools.collection OUT

The articles come from tools/history_page.py and tools/library_page.py, the header, menu, search dialog and
footer from the closed release snapshots, as for the other reading pages. The addresses stay events.html and
bibliography.html, because the language switch expects the same file name in both languages. Unchanged data
and sources give the same bytes.
"""

import argparse
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re

from tools import deploy, history_page, library_page, navigation, projects_page, reading

ROOT = deploy.ROOT
PORTRAITS = ROOT / 'releases/2026-12-24-portraits'
STYLE = '<link rel="stylesheet" href="styles.css">'
LANGUAGES = (('en', ''), ('de', 'de/'))
PROJECTS = ROOT / 'configuration/projects.json'  # the menu leads to the projects page since its release


def published():
    """The files of the published pages, the newest release last."""
    files = {}
    for release in (navigation.SETTINGS, navigation.READING, navigation.NAVIGATION, PORTRAITS):
        files |= navigation.contents(release)
    return files


def shell(name, lang, title, info, article, root, home):
    """The shared page around an article, with the style and the script of this page."""
    main = f'<main class="content {root}" id="quarto-document-content" tabindex="-1">\n{article}\n</main>'
    html = reading.document(name, lang, escape(title), info, main)
    html = navigation.menu(navigation.shared(html, home, lang == 'de'), name, lang == 'de')
    html = navigation.replace(re.escape('class="quarto-container page-columns page-rows-contents page-layout-article page-navbar"'),
                              'class="quarto-container aa-wide page-navbar"', html)
    file = root.removeprefix('aa-')
    html = navigation.replace(re.escape(STYLE), f'{STYLE}\n<link rel="stylesheet" href="/assets/{file}.css">\n'
                              f'<script defer src="/assets/{file}.js"></script>', html)
    link = '<a class="nav-link" href="./bibliography.html"'
    if name == 'bibliography':
        html = navigation.replace(re.escape(link), '<a class="nav-link active" aria-current="page" href="./bibliography.html"', html)
    return html


class Plain(HTMLParser):
    """The article without drawings, filters and folding, for the text copy."""

    SKIP = {'filter', 'atlas', 'key', 'skip', 'track-box', 'ruler', 'hint', 'find', 'count', 'shelf', 'up', 'sr'}
    DROP = {'svg', 'button', 'thead'}
    VOID = {'br', 'input'}
    TAGS = {'details': 'div', 'summary': 'div', 'section': 'div', 'article': 'div', 'figure': 'div', 'figcaption': 'p',
            'dl': 'div', 'dt': 'p', 'dd': 'p', 'b': 'strong', 'table': 'div', 'thead': 'div', 'tbody': 'div', 'tr': 'div',
            'td': 'div', 'th': 'div', 'caption': 'p', 'small': 'span', 'i': 'span'}

    def __init__(self, picture):
        super().__init__(convert_charrefs=True)
        self.picture, self.out, self.open, self.skipping = picture, [], [], 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.skipping:
            self.skipping += tag not in self.VOID
            return
        if tag in self.DROP or self.SKIP & set((attrs.get('class') or '').split()):
            if tag == 'svg' and attrs.get('role') == 'img':
                self.out.append(f'<p>{self.picture}: {escape(attrs["aria-label"])}</p>')
            self.skipping = 1
            return
        new = f'h{attrs["aria-level"]}' if attrs.get('role') == 'heading' else self.TAGS.get(tag, tag)
        if tag == 'tr' and 'data-year' in attrs:
            new = 'p'  # one line for a row of numbers
        elif tag == 'td' and self.open and self.open[-1][:2] == ('tr', 'p'):
            new = 'span'
        elif tag in ('span', 'summary') and attrs.get('class') in ('by', 'why', 'orig', 'state', 'tag', 'th'):
            new = 'p'
        if tag not in self.VOID:
            # Neighbours that only the style keeps apart need a sign between them.
            gap = ' · ' if tag == 'td' and new == 'span' else ' ' if attrs.get('class') in ('pname', 'era-title', 'era-count') else ''
            self.open.append((tag, new, gap))
        href = f' href="{escape(attrs["href"])}"' if tag == 'a' else ''
        self.out.append(f'<{new}{href}>')

    def handle_endtag(self, tag):
        if self.skipping:
            self.skipping -= 1
            return
        old, new, gap = self.open.pop()
        if old != tag:
            raise ValueError(f'Unexpected </{tag}> in an article')
        self.out.append(f'</{new}>{gap}')

    def handle_data(self, data):
        if not self.skipping:
            self.out.append(escape(data))


def plain(article, lang):
    # In the text copy a dash separates the two lines of a tile, and year, theme and kind follow the title of a work.
    article = re.sub(r'(<li><a href="#\w+"><b>[^<]*)(</b><span>)', r'\1\2 – ', article)
    article = re.sub(r'<td role="cell" class="year">(\d+)</td>(.*?</h3>)(.*?)<td role="cell" class="kt"><span class="th">(.*?)</span><span>(.*?)</span></td>',
                     r'\2<p>\1 · \4 · \5</p>\3', article, flags=re.S)
    reader = Plain('Grafik' if lang == 'de' else 'Graphic')
    reader.feed(article)
    reader.close()
    return ''.join(reader.out).replace(' · </p>', '</p>')


def history(lang):
    """Title, article, structured data and search entries of the history page."""
    page = history_page.Page(lang)
    t, article = page.t, page.article()
    dates = [e['date'] for e in page.events]
    info = {'citation': list(dict.fromkeys(x['sourceUrl'] for x in [*page.events, *page.said.values()])),
            'temporalCoverage': f'{min(dates)}/{max(dates)}'}
    rows = [('', '', t['lead'].format(e=len(page.events), s=len(page.said)))]
    rows += [('network', t['netTitle'], t['netText']), ('forecasts', t['foreTitle'], t['foreText'].format(n=len(page.said), people=len(page.people['people']))),
             ('entries', t['entriesTitle'], t['entriesText']), ('computing', t['growTitle'], t['spotLimits'])]
    rows += [('e-' + e['id'], e['text']['title'], f'{page.date(e["date"])}. {e["text"]["summary"]} {e["text"]["why"]}') for e in page.events]
    for person in page.people['people']:
        for i in page.order(person):
            p = page.said[i]
            rows.append(('s-' + i, f'{person["short"][lang]}: {p[lang]["subject"]}', f'{page.date(p["saidOn"])}. {p[lang]["summary"]}'))
    return t['title'], article, info, rows


def library(lang, earlier):
    works, t = library_page.works(), library_page.T[lang]
    article = library_page.article(works, lang, earlier)
    info = {'citation': list(dict.fromkeys(w.get('link' + lang.capitalize()) or w['link'] for w in works if w.get('link' + lang.capitalize()) or w['link']))}
    rows = [('', '', navigation.plain(re.search('<p class="lead">(.*?)<a ', article)[1]))]
    for w in works:
        title, _, original, _ = library_page.heading(w, lang)
        rows.append(('w-' + w['id'], title, f'{library_page.names(w, t)}, {w["firstYear"]}. ' + (f'{original}. ' if original else '') +
                     f'{w["why" + lang.capitalize()]} {w[lang]["significance"]}'))
    return t['kicker'], article, info, rows


def earlier(html):
    """The source list of the page before this release."""
    return re.search(r'<div id="refs".*?</div>\s*</div>', html, re.S)[0]


def entries(name, title, rows):
    """Search entries. The dialog writes them as HTML, and the deploy check wants plain text."""
    for key, section, text in rows:
        href = name + '.html' + ('#' + key if key else '')
        yield dict(objectID=href, href=href, title=title, section=' '.join(section.split()), text=' '.join(text.split()))


def described(path, lang, title, info):
    """The structured data of a page."""
    return {'@context': 'https://schema.org', '@type': 'WebPage', 'url': f'{reading.SITE}{path}.html', 'name': title,
            'inLanguage': lang, 'genre': 'Nonfiction', **info}


def pages(lang, prefix, prior):
    """The two pages of one language: name, label, page, text copy and search entries."""
    return pages_with(lang, prefix, prior, False)


def pages_with(lang, prefix, prior, include_earlier):
    """Build both collection pages. A historical rebuild has the retired earlier source list and no menu entry of the projects page."""
    home = (navigation.SETTINGS / prefix / 'index.html').read_text()  # the header before `menu` adds its groups
    old_refs = earlier(prior[prefix + 'bibliography.html'].decode()) if include_earlier else ''
    for name, root, (title, article, info, own) in (
            ('events', 'aa-history', history(lang)),
            ('bibliography', 'aa-library', library(lang, old_refs))):
        path = prefix + name
        info = described(path, lang, title, info)
        label, text = reading.companion(reading.document(name, lang, escape(title), info, f'<main>{plain(article, lang)}</main>'), path)
        html = shell(name, lang, title, info, article, root, home)
        if not include_earlier:
            html = projects_page.Catalog(PROJECTS).with_menu_entry(html, lang)
        yield name, label, html, text, list(entries(name, title, own))


def build(out):
    build_with(out, False)


def build_with(out, include_earlier):
    prior = published()
    files = {'assets/' + f: (ROOT / 'assets' / f).read_bytes() for f in ('history.js', 'library.css', 'library.js')}
    files['assets/history.css'] = history_page.stylesheet().encode()
    listing = prior['llms.txt'].decode()
    for lang, prefix in LANGUAGES:
        rows = json.loads(prior[prefix + 'search.json'])
        for name, label, html, text, own in pages_with(lang, prefix, prior, include_earlier):
            path = prefix + name
            files[path + '.html'], files[path + '.md'] = html.encode(), text.encode()
            listing = navigation.replace(r'- \[[^]\n]+\]\(' + re.escape(f'{reading.SITE}{path}.md') + r'\)',
                                         f'- [{label}]({reading.SITE}{path}.md)', listing)
            # New entries take the place of the old ones of the same page.
            place = next(i for i, row in enumerate(rows) if row['href'].split('#')[0] == name + '.html')
            rows = [row for row in rows if row['href'].split('#')[0] != name + '.html']
            rows[place:place] = own
        files[prefix + 'search.json'] = (json.dumps(rows, indent=2, ensure_ascii=False) + '\n').encode()
    files['llms.txt'] = listing.encode()
    changed = {'/' + p: data for p, data in files.items() if prior.get(p) != data}
    meta = dict(baseDeploy=deploy.COLLECTION_BASE, delete={},
                replace={p: deploy.file_digest(prior[p[1:]]) for p in changed if p[1:] in prior},
                add={p: deploy.file_digest(data) for p, data in changed.items() if p[1:] not in prior})
    out.mkdir()
    for path, data in changed.items():
        (out / path[1:]).parent.mkdir(exist_ok=True)
        (out / path[1:]).write_bytes(data)
    (out / deploy.OVERLAY_METADATA).write_text(json.dumps(meta, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('output', type=Path, help='new directory')
    parser.add_argument('--with-earlier', action='store_true', help='include the retired earlier source list for rebuilding historical releases')
    args = parser.parse_args()
    build_with(args.output, args.with_earlier)
