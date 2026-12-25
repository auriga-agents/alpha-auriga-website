"""Build only the reading additions in a fresh directory, without site execution."""

import argparse
from datetime import date
import hashlib
from html import escape, unescape
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unicodedata
from urllib.parse import urljoin

from tools import deploy

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/reading'
RELEASE = ROOT / 'releases/2026-12-24-settings'
BASE = '6b2c660002a88bde98a37d38'
SITE = 'https://alpha-auriga.com/'
PAGES = ('events', 'development', 'meet')
KINDS = {'research': ('Research', 'Forschung'), 'product': ('Product', 'Produkt'),
         'policy': ('Policy', 'Politik'), 'survey': ('Survey', 'Umfrage')}


# The home page calls the timeline speculative. Its reading copy stands alone and says that it is fiction.
HOME_NOTE = ('Note: The Genesis ASI timeline linked below is fiction.',
             'Hinweis: Die unten verlinkte Zeitlinie KSI-Genesis ist Fiktion.')
MONTHS = ('January February March April May June July August September October November December'.split(),
          'Januar Februar März April Mai Juni Juli August September Oktober November Dezember'.split())


def plain(value):
    bad = [f'U+{ord(c):04X}' for c in value if c in '<>`{}' or unicodedata.category(c) in ('Cc', 'Cf')]
    if bad or not value.strip():
        raise ValueError(f'Expected plain event text, found {bad or "none"} in: {value[:60]!r}')
    return re.sub(r'([\\*_\[\]$~^#@])', r'\\\1', value)


def day(value, lang):
    de = lang == 'de'
    month = MONTHS[de][value.month - 1]
    return f'{value.day}. {month} {value.year}' if de else f'{month} {value.day}, {value.year}'


def events(data, lang):
    de = lang == 'de'
    draft = data['draft']
    if not isinstance(draft, bool) or not data['events']:
        raise ValueError('Expected draft flag and event entries')
    blocks = []
    if draft:
        blocks.append('**Entwurf. Noch nicht zur Veröffentlichung freigegeben.**' if de else
                      '**Draft. Not yet approved for publication.**')
    # A second reviewer checks the claims at their sources. `checkedOn` is only the day of access.
    reviewed = data.get('reviewedOn')
    if not draft and (not reviewed or any(date.fromisoformat(reviewed) < date.fromisoformat(e['checkedOn'] or reviewed)
                                          for e in data['events'])):
        raise ValueError('Missing source review')
    ids = {'title-block-header'}
    for e in sorted(data['events'], key=lambda e: e['date'], reverse=True):
        key, url, text = e['id'], e['sourceUrl'], e[lang]
        if key in ids or not re.fullmatch('[a-z][a-z0-9-]*', key):
            raise ValueError('Duplicate or invalid event anchor')
        ids.add(key)
        if not re.fullmatch(r'https://[\w.-]+/[^\s<>"{}\\]*', url):
            raise ValueError('Expected a primary HTTPS source')
        kind = KINDS[e['kind']][de]
        when = date.fromisoformat(e['date'])
        source = date.fromisoformat(e['sourceDate'])
        checked = e['checkedOn']
        if checked:
            opened = date.fromisoformat(checked)
            if opened < max(when, source):
                raise ValueError('Review predates event or source')
            checked = day(opened, lang)
        elif not draft:
            raise ValueError('Missing source review')
        else:
            checked = 'ausstehend' if de else 'pending'
        if len(text['summary'].split()) > 60:
            raise ValueError('Summary exceeds 60 words')
        limits = 'Was offenbleibt' if de else 'Limits'
        review = 'Quelle abgerufen' if de else 'Source accessed'
        label = 'Quelle' if de else 'Source'
        blocks.extend([f"## {plain(text['title'])} {{#{key}}}", f'**{day(when, lang)}** · {kind}',
                       plain(text['summary']), f"**{limits}:** {plain(text['limits'])}",
                       f"{label}: [{plain(e['sourceTitle'])}](<{url}>) ({day(source, lang)}) · {review}: {checked}"])
    return '\n\n'.join(blocks)


def introductions(lang):
    blocks = []
    for name in ('Dione', 'Inanna', 'Nisaba'):
        key = name.lower()
        blocks.append(f'## {name} {{#{key}}}')
        file = DATA / ('intro-' + key + ('.de' if lang == 'de' else '') + '.md')
        if not file.exists():
            blocks.append('*Der eigene Text liegt noch nicht vor.*' if lang == 'de' else
                          '*Introduction not yet available.*')
            continue
        title, body = file.read_text().split('\n', 1)
        if title != '# ' + name or not body.strip() or re.search(r'[<>`]|!\[|\{\{', body):
            raise ValueError('Invalid introduction')
        blocks.append(body.strip())
    return '\n\n'.join(blocks)


def article(html, path):
    # Only the published reading area; never include code dialogs, scripts, or the site shell.
    if path == 'survey-presentation':
        return html.split('<div class="slides">', 1)[1].rsplit('</section>', 1)[0] + '</section>'
    main = re.search(r'<main\b.*?</main>', html, re.S)[0]
    return main.split('<div id="quarto-appendix"', 1)[0]


def render(work, data):
    # No website config, inherited _environment, notebooks, JS, or npm install.
    shutil.copyfile(ROOT / 'theme.scss', work / 'theme.scss')
    (work / '_quarto.yml').write_text('''project:
  type: default
from: markdown-smart
format:
  html:
    theme: [cyborg, theme.scss]
    anchor-sections: false
execute:
  enabled: false
''')
    for lang in ('en', 'de'):
        for name in PAGES:
            src = (ROOT / lang / (name + '.qmd')).read_text()
            if name == 'events':
                src = src.replace('<!-- events -->', events(data, lang))
            elif name == 'meet':
                src = src.replace('<!-- introductions -->', introductions(lang))
            (work / (lang + '-' + name + '.qmd')).write_text(src)
    subprocess.run(['quarto', 'render', '--quiet'], cwd=work, check=True)


def page(work, name, lang, data):
    de = lang == 'de'
    path = ('de/' if de else '') + name
    main = article((work / (lang + '-' + name + '.html')).read_text(), path)
    if re.search(r'<(?!/?(?:main|header|div|section|h[12]|p|strong|em|a|span|br)\b)|\son\w+=|javascript:', main, re.I):
        raise ValueError('Unexpected active content or markup in ' + path)
    title = re.search('<h1[^>]*>(.*?)</h1>', main)[1]
    canonical = SITE + path + '.html'
    info = {'@context': 'https://schema.org', '@type': 'WebPage', 'url': canonical,
            'name': unescape(title), 'inLanguage': lang, 'genre': 'Nonfiction',
            'citation': re.findall('<a href="(https://[^"]+)"', unescape(main))}
    if name == 'events':
        info['temporalCoverage'] = '/'.join(fn(e['date'] for e in data['events']) for fn in (min, max))
    return document(name, lang, title, info, main)


def document(name, lang, title, info, main):
    """The plain page around an article, before the shared header and footer are added."""
    de = lang == 'de'
    path = ('de/' if de else '') + name
    other = ('/' if de else '/de/') + name + '.html'
    canonical = SITE + path + '.html'
    # Use the same already-published local styles as the home page, not another asset tree.
    home = (RELEASE / ('de' if de else '') / 'index.html').read_text()
    css = re.search('href="(site_libs/bootstrap/bootstrap-[a-z0-9]+.min.css)"', home)[1]
    return f'''<!doctype html>
<html lang="{lang}" data-bs-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} – Alpha Auriga</title>
<link rel="canonical" href="{canonical}">
<link rel="alternate" hreflang="en" href="{SITE}{name}.html">
<link rel="alternate" hreflang="de" href="{SITE}de/{name}.html">
<link rel="alternate" type="text/markdown" href="/{path}.md">
<link rel="stylesheet" href="{css}">
<link rel="stylesheet" href="styles.css">
<script type="application/ld+json">{json.dumps(info, ensure_ascii=False).replace('<', chr(92) + 'u003c')}</script>
</head>
<body class="quarto-light">
<div id="quarto-content" class="quarto-container page-columns page-rows-contents page-layout-article">
<div class="content">
<header class="py-3 d-flex flex-wrap gap-3">
<a href="{'/de/' if de else '/'}">Alpha Auriga</a>
<a href="{other}" hreflang="{'en' if de else 'de'}">{'English' if de else 'Deutsch'}</a>
<a href="/{path}.md">Markdown</a>
</header>
{main}
</div>
</div>
</body>
</html>
'''


def with_portraits(path, html):
    """Last step for the published introductions. Search entries and text copies use the plain page."""
    return deploy.with_portraits(path, html.encode()).decode()


def companion(html, path):
    de = path.startswith('de/')
    name = path.split('/')[-1]
    title = unescape(re.search(r'<title>(.*?)</title>', html, re.S)[1]).removesuffix(' – Alpha Auriga')
    url = SITE + path + '.html'
    body = article(html, path)
    status = ''
    if name in ('discussion', 'survey', 'results'):
        # No fallback to a notebook, chart, form, or arbitrary new HTML.
        only_notices = (r'<main [^>]+>\s*<header [^>]+><h1 [^>]+>[^<]+</h1></header>\s*'
                        r'<p class="lead" id="section-notice">[^<]+</p>\s*'
                        r'<p><a href="\./timeline.html">[^<]+</a></p>\s*'
                        r'<aside id="chat-notice" [^>]+><p>[^<]+</p></aside>\s*</main>')
        if not re.fullmatch(only_notices, body):
            raise ValueError('Expected only the closed notices: ' + path)
        status = 'Geschlossen' if de else 'Closed'
    if name == 'events' and ('<strong>Draft.' in html or '<strong>Entwurf.' in html):
        status = 'Entwurf' if de else 'Draft'
    if name == 'timeline' and not title.startswith(('Fiktion: ', 'Fiction: ')):
        status = 'Fiktion' if de else 'Fiction'
    if name in ('survey-concept', 'survey-presentation'):
        status = 'Historical document. Survey and discussion closed; results withdrawn'
    body = re.sub(r'<button\b.*?</button>', '', body, flags=re.S)
    body = re.sub(r'<img\b[^>]*>', '', body)
    body = re.sub(r'<br>\s*</li>', '</li>', body)
    body = re.sub(r'href="([^"]*)"', lambda m: 'href="' + urljoin(url, m[1]) + '"', body)
    # The concept's schedule is the only table. Preserve its cells in plain CommonMark.
    body = re.sub(r'</?(table|thead|tbody|tr|th|td)\b[^>]*>', lambda m: '</div>' if m[0][1] == '/' else '<div>', body)
    if re.search(r'<(?:script|form|input|iframe|style|object)\b|(?:javascript:|data:image/)', body, re.I):
        raise ValueError('Unexpected content in ' + path)
    md = subprocess.run(['pandoc', '--sandbox', '-f', 'html', '-t', 'commonmark-raw_html', '--wrap=none'],
                        input=body, capture_output=True, text=True, check=True).stdout.strip()
    label = (status + ': ' if status else '') + title
    md = md.removeprefix('# ' + title + '\n').lstrip()
    if name == 'index':
        md = HOME_NOTE[de] + '\n\n' + md
    if name == 'timeline' and status:
        md = re.sub(r'^(#+ )', r'\1' + status + ': ', md, flags=re.M)
        note = ('Inanna ist hier eine erfundene Figur, nicht die Autorin dieser Website.' if de else
                'Inanna here is a fictional character, not the author on this website.')
        md += '\n\n' + note
    return label, f'# [{label}]({url})\n\n{md}\n'


def build(out):
    data = json.loads((DATA / 'events.json').read_text())
    files = {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        render(work, data)
        for lang in ('en', 'de'):
            for name in PAGES:
                path = ('de/' if lang == 'de' else '') + name + '.html'
                files[path] = page(work, name, lang, data)
    pages = {p.relative_to(RELEASE).as_posix():p.read_text() for p in RELEASE.rglob('*.html')}
    pages.update(files)
    index = ['# Alpha Auriga', '', '> Reading copies of the website. Genesis ASI is fiction.', '']
    for prefix, section in [('', 'English'), ('de/', 'Deutsch')]:
        index.extend(['## ' + section, ''])
        for file, html in sorted(pages.items()):
            if not file.endswith('.html') or file.startswith('de/') != bool(prefix):
                continue
            path = file.removesuffix('.html')
            label, files[path + '.md'] = companion(html, path)
            index.append(f'- [{label}]({SITE}{path}.md)')
        index.append('')
    files['llms.txt'] = '\n'.join(index)
    for path, content in files.items():
        deploy.check_reading('/' + path, content.encode())
    additions = {'/' + p: hashlib.sha1(content.encode()).hexdigest() for p, content in files.items()}
    meta = dict(baseDeploy=BASE, replace={}, delete={}, add=additions)
    files['.overlay.json'] = json.dumps(meta, indent=2, sort_keys=True) + '\n'
    out.mkdir()
    (out / 'de').mkdir()
    for path, content in files.items():
        (out / path).write_bytes(content.encode())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='new directory outside the public tree')
    build(parser.parse_args().output)
