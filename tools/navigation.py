"""Assemble the current pages only from reviewed, closed release snapshots and the reading sources."""

import argparse
from html import escape, unescape
import json
from pathlib import Path
import re
import tempfile

from tools import deploy, reading

ROOT = deploy.ROOT
SETTINGS = reading.RELEASE
TEXTS = ROOT / 'releases/2026-12-24-settings-texts'
READING = ROOT / 'releases/2026-12-24-reading'
NAVIGATION = ROOT / 'releases/2026-12-24-navigation'
SCRIPTS = ROOT / 'js'
IMAGES = ROOT / 'releases/2026-12-24-portraits/images'  # the pictures of that release; images/ has the current ones
BASE = '6b2cf7c4c985eac52788bc64'
REPOSITORY = 'https://github.com/auriga-agents/alpha-auriga-website'  # in the closed releases
SHELLS = json.loads((ROOT / 'releases/earlier-shells.json').read_bytes())['reading']  # the shells of the closed releases


def replace(pattern, value, html):
    html, count = re.subn(pattern, value, html, flags=re.S)
    if count != 1:
        raise ValueError(f'Expected one {pattern}, found {count}')
    return html


def menu(html, name, de):
    base = '/' if name == '404' else './'
    groups = [
        ('timeline', 'clock', 'Zeitlinien' if de else 'Timelines', [
            ('events', 'Was geschehen ist' if de else 'What has happened'),
            ('timeline', 'Genesis – Fiktion' if de else 'Genesis – fiction')]),
        ('about', 'info-circle', 'Über uns' if de else 'About us', [
            ('about', 'Über' if de else 'About'),
            ('development', 'Die bisherige Entwicklung' if de else 'Development so far'),
            ('meet', 'Wer wir sind' if de else 'Meet us')])]
    for key, icon, label, entries in groups:
        active = ' active' if name in dict(entries) else ''
        items = ''
        for path, text in entries:
            current = ' aria-current="page"' if name == path else ''
            items += (f'<li><a class="dropdown-item" href="{base}{path}.html"{current}>'
                      f'<span class="dropdown-text">{text}</span></a></li>\n')
        group = f'''<li class="nav-item dropdown">
    <a class="nav-link dropdown-toggle{active}" href="{base}{key}.html" id="nav-menu-{key}" role="button" data-bs-toggle="dropdown" aria-expanded="false">
      <i class="bi bi-{icon}" role="img"></i> <span class="menu-text">{label}</span>
    </a>
    <ul class="dropdown-menu" aria-labelledby="nav-menu-{key}">
{items}    </ul>
  </li>'''
        html = replace(r'<li class="nav-item">\s*<a class="nav-link(?: active)?" href="' +
                       re.escape(base + key + '.html') + r'".*?</li>', group, html)
    if name == 'survey-concept':
        return html  # Standalone English document; keep its German home link.
    lang = 'en' if de else 'de'
    page = '' if name in ('404', 'index') else name + '.html'
    target = ('/' if de else '/de/') + page
    return replace(r'<a class="dropdown-item" href="(?:\.)?/(?:en|de)/">',
                   f'<a class="dropdown-item" hreflang="{lang}" href="{target}?aaLang={lang}">', html)


def shared(html, home, de, end='<link rel="stylesheet" href="styles.css">', source=None):
    # The reviewed home header, search options, citation dialog and footer. No
    # home article, code viewer or page-specific social metadata on these pages.
    start = home.index('<script src="site_libs/')
    head = home[start:home.index(end)]
    head = head.replace('<script src="auto-lang-redirect.js"></script>', '')
    head = '<script src="/auto-lang-redirect.js"></script>\n' + head
    header = home[home.index('<div id="quarto-search-results"'):home.index('<div id="quarto-content"')]
    header = header.replace('nav-link active', 'nav-link').replace(' aria-current="page"', '')
    scripts = home[home.index('<script type="module" src="language-switch.js">'):
                   home.index('<div class="modal fade" id="quarto-embedded-source-code-modal"')]
    footer = home[home.index('<footer class="footer">'):]
    address, text = source or (REPOSITORY, 'Quellcode anzeigen' if de else 'View source')
    footer = replace(r'<div class="toc-actions .*?</div>',
                     lambda _: f'<a href="{escape(address)}" class="toc-action"><i class="bi bi-github"></i> {escape(text)}</a>', footer)
    html = replace(r'<link rel="stylesheet" href="site_libs/.*?">', lambda _: head.strip(), html)
    html = replace('<head>', '<head>\n<meta http-equiv="Content-Security-Policy" content="form-action \'none\'">', html)
    html = replace('</head>', '<noscript><style>#quarto-header{display:none}</style></noscript>\n</head>', html)
    html = replace('<body class="quarto-light">', lambda _: '<body class="nav-fixed quarto-light">\n' + header, html)
    html = replace('page-layout-article"', 'page-layout-article page-navbar"', html)
    # Without Bootstrap keep direct language and home links, and the article in normal flow.
    html = replace('<header class="py-3 d-flex flex-wrap gap-3">', '<noscript><header class="py-3 d-flex flex-wrap gap-3">', html)
    html = replace(r'(<a href="/[^\"]+\.md">Markdown</a>)\n</header>', r'</header></noscript>\n\1', html)
    return html.split('</body>')[0] + scripts + '\n' + footer


def plain(html):
    return ' '.join(unescape(re.sub('<[^>]*>', ' ', html)).split())


def prose(line):
    return re.sub(r'\[([^]]+)\]\((\w+)\.(?:qmd|html)\)', r'<a href="./\2.html">\1</a>', escape(line))


def source_line(html, number, text):
    # Preserve the old code-dialog anchors too, even after inserting the note.
    return replace(f'(<span id="cb1-{number}"><a [^>]+></a>)[^\n]*',
                   lambda m: m[1] + escape(text, quote=False) + '</span>', html)


def editorial(html, name, lang, rows):
    lines = (ROOT / lang / (name + '.qmd')).read_text().splitlines()
    if name == 'index':
        i, = [i for i, line in enumerate(lines) if line.startswith('1. ')]
        tip = prose(lines[i][3:])
        html = replace(r'<li><p>[^<]*<a href="\./timeline.html#sec-converging-paths".*?</p></li>',
                       f'<li><p>{tip}</p></li>', html)
        html = source_line(html, i + 1, lines[i])
        for row in rows:
            if row['href'] == 'index.html':
                row['text'] = plain(tip) + '\n' + row['text']
        return html

    label = 'Fiktion: ' if lang == 'de' else 'Fiction: '
    note = prose(lines[4])
    html = replace(r'(<section id="sec-converging-paths")', r'<p>' + note + r'</p>\n\1', html)
    html = re.sub(r'(<title>|<meta property="og:title" content="|<h1 class="title">|'
                  r'<figcaption[^>]*>\s*|<(?:h2|a) [^>]*>(?=202[5-9]:))', r'\1' + label, html)
    html = source_line(html, 2, lines[1])
    html = source_line(html, 4, '\n' + lines[4] + '\n')
    for i, line in enumerate(lines[6:], start=5):
        if label in line:
            html = source_line(html, i, line)
    for row in rows:
        if row['href'].split('#')[0] == 'timeline.html':
            row['title'] = label + row['title']
            if row['section']:
                row['section'] = label + row['section']
            row['text'] = label + ('' if row['section'] else plain(note) + '\n') + row['text']
    return html


def index_reading(html, name, rows):
    title = plain(re.search(r'<h1 .*?</h1>', html)[0])
    parts = reading.article(html, name).split('<section id="')
    for i, part in enumerate(parts):
        section = plain(re.search(r'<h2 .*?</h2>', part)[0]) if i else ''
        href = name + '.html' + ('#' + part.split('"')[0] if i else '')
        text = plain(part.split('</h2>' if i else '</h1>', 1)[1])
        rows.append(dict(objectID=href, href=href, title=title, section=section, text=text))


def markdown_link(html, path):
    link = f'<a href="/{path}.md">Markdown</a>'
    html = html.replace('</head>', f'<link rel="alternate" type="text/markdown" href="/{path}.md">\n</head>', 1)  # Reveal embeds a second </head> in its notes script.
    if path == 'survey-concept':
        return replace(r'(<div class="quarto-title column-body">)', r'\1\n' + link, html)
    if path == 'survey-presentation':
        return replace(r'(<body class="quarto-light">)', r'\1\n' + link.replace('<a ', '<a style="position:fixed;top:.5rem;right:1rem;z-index:10;color:inherit" '), html)
    return replace(r'(<main [^>]*>)', r'\1\n' + link, html)


def contents(folder):
    return {p.relative_to(folder).as_posix():p.read_bytes() for p in folder.rglob('*')
            if p.is_file() and p.name != deploy.OVERLAY_METADATA}


def add_portraits(files):
    """The portrait release: introductions, German link of the concept page and cookie notice on the slides."""
    for path in deploy.PORTRAITS:
        data = (IMAGES / Path(path).name).read_bytes()
        deploy.check_portrait(path, data, deploy.PORTRAITS)
        files[path[1:]] = data
    for path in deploy.PORTRAIT_TEXTS:
        files[path[1:]] = reading.with_portraits(path, files[path[1:]].decode(), SHELLS).encode()
    # The concept page has no language script, so the link itself must carry the choice.
    link = '<a class="dropdown-item" href="./de/'
    files['survey-concept.html'] = replace(re.escape(link + '">'), link + '?aaLang=de">',
                                           files['survey-concept.html'].decode()).encode()
    rule = (ROOT / 'en/_slide-notice.html').read_text().strip()
    files['survey-presentation.html'] = replace('</head>\r\n', lambda m: rule + '\r\n' + m[0],
                                                files['survey-presentation.html'].decode()).encode()


def build(out, portraits=True):
    prior = contents(SETTINGS) | contents(READING)
    files = contents(TEXTS)
    data = json.loads((reading.DATA / 'events.json').read_bytes())
    with tempfile.TemporaryDirectory() as work:
        reading.render(Path(work), data)
        for lang, prefix in [('en', ''), ('de', 'de/')]:
            for name in reading.PAGES:
                file = prefix + name + '.html'
                files[file] = reading.page(Path(work), name, lang, data).encode()
                deploy.check_reading('/' + file, files[file], SHELLS)
    spec = json.loads((TEXTS / deploy.OVERLAY_METADATA).read_bytes())
    digests = spec['replace'] | {'/' + p:deploy.file_digest(data) for p, data in prior.items()}
    files['auto-lang-redirect.js'] = (SCRIPTS / 'auto-lang-redirect.js').read_bytes()
    index = ['# Alpha Auriga', '', '> Reading copies of the website. Genesis ASI is fiction.', '']
    for prefix, section, lang in [('', 'English', 'en'), ('de/', 'Deutsch', 'de')]:
        de = lang == 'de'
        index.extend(['## ' + section, ''])
        files[prefix + 'language-switch.js'] = (SCRIPTS / 'language-switch.js').read_bytes()
        rows = json.loads(files[prefix + 'search.json'])
        home = prior[prefix + 'index.html'].decode()
        for file in sorted(prior):
            if not file.endswith('.html') or file.startswith('de/') != de:
                continue
            path = file[:-5]
            name = path.removeprefix(prefix)
            html = files.get(file, prior[file]).decode()
            if name in ('index', 'timeline'):
                html = editorial(html, name, lang, rows)
            copy = html
            if name in ('survey', 'discussion'):
                # Only the Code button and its wrappers differ in the closed article.
                old = prior[file].decode()
                if plain(reading.article(html, path)).replace(' Code ', ' ', 1) != plain(reading.article(old, path)):
                    raise ValueError('Closed page content changed: ' + path)
                copy = old
            label, md = reading.companion(copy, path)
            index.append(f'- [{label}]({reading.SITE}{path}.md)')
            files[path + '.md'] = md.encode()
            if name in reading.PAGES:
                index_reading(html, name, rows)
                html = shared(html, home, de)
            else:
                html = markdown_link(html, path)
            if name != 'survey-presentation':
                html = menu(html, name, de)
            files[file] = html.encode()
        index.append('')
        files[prefix + 'search.json'] = (json.dumps(rows, indent=2, ensure_ascii=False) + '\n').encode()
    files['llms.txt'] = '\n'.join(index).encode()
    base = BASE
    if portraits:
        base = deploy.PORTRAIT_BASE
        live = contents(NAVIGATION)
        prior |= live
        digests |= {'/' + p:deploy.file_digest(data) for p, data in live.items()}
    for path, content in files.items():
        if deploy.READING_PATH.fullmatch('/' + path):
            deploy.check_reading('/' + path, content, SHELLS)
    if portraits:
        add_portraits(files)
    changed = {p:data for p, data in files.items() if prior.get(p) != data}
    meta = dict(baseDeploy=base, replace={'/' + p:digests['/' + p] for p in changed if '/' + p in digests}, delete={})
    if added := {'/' + p:deploy.file_digest(data) for p, data in changed.items() if '/' + p not in digests}:
        meta['add'] = added
    out.mkdir()
    for path, data in changed.items():
        (out / path).parent.mkdir(exist_ok=True)
        (out / path).write_bytes(data)
    (out / deploy.OVERLAY_METADATA).write_text(json.dumps(meta, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='new directory')
    parser.add_argument('--without-portraits', action='store_true', help='rebuild the older navigation release')
    args = parser.parse_args()
    build(args.output, not args.without_portraits)
