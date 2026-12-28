"""Complete a Quarto render of both languages to the website as it is published.

python3 -m tools.site configuration/site.json prepare    # before the render
python3 -m tools.site configuration/site.json complete   # after the render, in the output directory

Quarto renders the shell and the ordinary pages. This step adds what the releases had only as finished files: the
articles of the history page, the bibliography and the reading pages, the text copies with their links and list, the
search entries, the marks in the menu, the notices of the closed parts and the scripts without function. Every
address, text, name and list of pages is in the configuration. A missing or repeated place stops the build.
"""

import argparse
from datetime import datetime
from html import escape, unescape
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from tools import collection, deploy, history_page, navigation, projects_page, reading, results, settings

ROOT = deploy.ROOT
MAIN = r'(?P<start><main [^>]*>)(?P<article>.*?)(?P<end></main>)'


def once(pattern, value, html):
    """Replace the only match. `value` is a function, so no character of a text has a second meaning."""
    return navigation.replace(pattern, value, html)


class Site:
    def __init__(self, configuration):
        self.config = c = settings.load(configuration)
        self.root = ROOT / c['output']
        self.publisher = json.loads((ROOT / c['publisher']).read_bytes())
        self.closed = self.publisher['chat']['state'] == 'closed'
        self.survey = results.Survey(ROOT / c['surveySettings'])
        self.projects = projects_page.Catalog(ROOT / c['projectsSettings'])
        self.languages = [(x['code'], x['directory'], x['prefix']) for x in self.publisher['languages']]
        self.start, self.home = Path(c['homeSource']).stem, {}

    def has(self, name, kind):
        return name in self.config['pages'][kind]

    def prepare(self):
        """Quarto shows the time of the file as the date of the last change."""
        at = datetime.fromisoformat(self.config['homeModified']).timestamp()
        for _, directory, _ in self.languages:
            os.utime(ROOT / directory / self.config['homeSource'], (at, at))

    # The parts that ordinary pages share.

    def without_chat(self, html):
        chat = self.config['chat']
        return once(rf'<div id="{chat["container"]}">.*?<script [^>]*src="[./]*{re.escape(chat["script"])}"></script>\s*', lambda m: '', html)

    def language_link(self, html, name, prefix):
        """The language menu leads to the same page, also without scripts."""
        menu = self.publisher['languageMenu']
        page = '' if name == self.start or menu['homeMark'] in html else name + '.html'
        for code, _, target in self.languages:
            if target != prefix:
                link = rf'<a class="dropdown-item" href="[./]*/(?:{code}/)?(?:\?aaLang={code})?">'
                value = menu['replacement'].format(code=code, address=target + page)
                html = once(link, lambda m: value, html)
        return html

    def mark_menu(self, html, name):
        for menu in self.config['menus']:
            active = ' active' if name in menu['marks'] else ''
            entry = rf'<a class="dropdown-item" href="(?P<base>\.?/){menu["opens"]}\.html"'
            base = re.search(entry, html)['base']
            group = rf'(?P<toggle><a class="nav-link dropdown-toggle)" href="#(?P<rest>"(?:(?!<a class="nav-link).)*?{entry})'
            html = once(group, lambda m: f'{m["toggle"]}{active}" href="{base}{menu["opens"]}.html' + re.sub(r'\s*</i>\s*<span', '</i> <span', m['rest'], count=1), html)
            if active:
                html = once(rf'(<a class="dropdown-item" href="\.?/{name}\.html")(>)', r'\1 aria-current="page"\2', html)
        # The keyboard reaches the search in front of the menu, as on the released pages.
        search = re.search(r'\s*<div id="quarto-search"[^>]*></div>', html)[0]
        return once(r'(?=<button class="navbar-toggler")', lambda m: search.strip() + '\n', html.replace(search, '', 1))

    def without_idle_switch(self, html):
        """After a page with two colour schemes Quarto gives its switch to every page of the same run, also without a second one."""
        if 'window.quartoToggleColorScheme = ' in html:
            return html
        return re.sub(r'\s*<(a|button) [^>]*class="quarto-color-scheme-toggle.*?</\1>', '', html, flags=re.S)

    def copy_button(self, html):
        """The button that copies code sits in the corner of the code. Quarto can put it into the corner of a whole dialog."""
        frame = '<div class="code-copy-outer-scaffold">'
        wrapped = rf'{frame}(?P<before>(?:(?!<pre ).)*)(?P<code><pre .*?</pre>)(?P<rest>.*?)(?P<button><button [^>]*class="code-copy-button".*?</button>)</div>'
        return re.sub(wrapped, lambda m: f'{m["before"]}{frame}{m["code"]}{m["button"]}</div>{m["rest"]}', html, flags=re.S)

    def notices(self, html, name, lang):
        """The text of the source stays as it is; its first and last sentence get the form of a notice."""
        chat, text = self.config['chat'], escape(self.config['languages'][lang]['chatNotice'], quote=False)

        def article(m):
            body = m['article']
            if self.has(name, 'closed'):
                body = once(r'(</header>\s*)<p>', lambda p: p[1] + chat['closedNotice'], body)
            last = body.count(f'<p>{text}</p>')
            if last > 1:
                raise ValueError('Repeated notice on the chat: ' + name)
            body = body.replace(f'<p>{text}</p>', '')
            body, appendix, rest = body.partition('<div id="quarto-appendix"')
            return m['start'] + body.rstrip().removesuffix('<!-- -->').rstrip() + '\n' + chat['notice'].format(text=text) + '\n' + appendix + rest + m['end']
        return once(MAIN, article, html)

    # The pages that Quarto renders without their article.

    def shell(self, document, lang):
        """The head, header, citation dialog and footer of the new home page around a reading page."""
        document = document.replace(collection.STYLE + '\n', '')
        html = navigation.shared(document, self.home[lang], lang != self.languages[0][0], self.config['headEnd'])
        skip = re.search(r'<a id="quarto-skip-link".*?</a>', self.home[lang])[0]
        return once(r'<body [^>]*>', lambda m: f'{m[0]}\n{skip}', html)

    def article(self, name, lang, work, events):
        """A reading page: page, text copy and search entries."""
        prefix, rows = self.prefix(lang), []
        document = reading.page(work, name, lang, events)
        html = self.shell(document, lang)
        navigation.index_reading(html, name, rows)
        if f'{prefix}{name}.html' in deploy.PORTRAIT_TEXTS:
            for anchor, line in deploy.portrait_lines(f'{prefix}{name}.html'):
                html = once(re.escape(anchor.decode()), lambda m: line.decode(), html)
        return html, reading.companion(document, prefix[1:] + name), rows

    def collection(self, name, lang):
        """The history page or the bibliography, with its own style and script."""
        path = self.prefix(lang)[1:] + name
        root = deploy.COLLECTION_ROOTS[f'/{path}.html']
        title, article, info, own = {'aa-history': collection.history, 'aa-library': lambda x: collection.library(x, '')}[root](lang)
        info = collection.described(path, lang, title, info)
        document = lambda main: reading.document(name, lang, escape(title), info, main)
        html = self.shell(document(f'<main class="content {root}" id="quarto-document-content" tabindex="-1">\n{article}\n</main>'), lang)
        html = once('class="quarto-container [^"]*"', lambda m: 'class="quarto-container aa-wide page-navbar"', html)
        file = root.removeprefix('aa-')
        html = html.replace('</head>', f'<link rel="stylesheet" href="/assets/{file}.css">\n<script defer src="/assets/{file}.js"></script>\n</head>', 1)
        link = f'<a class="nav-link" href="./{name}.html"'
        html = html.replace(link, link.replace('nav-link"', 'nav-link active" aria-current="page"'))
        copy = reading.companion(document(f'<main>{collection.plain(article, lang)}</main>'), path)
        return html, copy, list(collection.entries(name, title, own))

    # The pages that Quarto renders completely.

    def ordinary(self, name, lang, html, found):
        c, path = self.config, self.prefix(lang)[1:] + name
        if self.has(name, 'fiction'):  # the label stands in front of the number
            label = c['languages'][lang]['fiction'] + ': '
            html = re.sub(rf'(<figcaption[^>]*>\s*)(\w+(?:&nbsp;|\xa0)\d+: ){label}', lambda m: m[1] + label + m[2], html)
        if self.closed and self.has(name, 'chatNotice'):
            html = self.notices(html, name, lang)
        if name == self.projects.config['pageSlug']:
            copy = self.projects.config['languages'][lang]['title'], self.projects.markdown(lang)
        elif name == self.survey.release['pages']['results']:
            copy = self.survey.languages[lang]['title'], results.Pages(self.survey).results_copy(html, lang, f'{reading.SITE}{path}.html')
        else:
            plain = html
            if self.has(name, 'closed'):  # the check of the text copy knows only the title and the notices
                title = re.search('<h1 class="title">.*?</h1>', html)[0]
                plain = once(r'(<header id="title-block-header"[^>]*>).*?(</header>)', lambda m: m[1] + title + m[2], html)
                plain = once(r'<div id="quarto-appendix".*?(</main>)', r'\1', plain)
            label, text = reading.companion(plain, path)
            copy = tuple(part.replace(c['historical']['before'], c['historical']['after'], 1) for part in (label, text))
        rows = list(self.entries(name, lang, html, found))
        if self.has(name, 'markdownLink'):
            html = navigation.markdown_link(html, path)
        if self.has(name, 'policy'):
            html = html.replace('<head>', f'<head>\n{c["policy"]}', 1)
        if self.has(name, 'emptyMargin'):
            html = once(r'(<body class="[^"]*)\bfullcontent ', r'\1', html)
        if name == self.survey.release['pages']['results']:
            html = results.Pages(self.survey).results_page(html, lang)  # the article with its published anchor
        return html, copy, rows

    def entries(self, name, lang, html, found):
        """The search entries. Quarto writes most of them; the others say what the published index says."""
        t = self.config['languages'][lang]
        if name == self.survey.release['pages']['results']:
            return results.Pages(self.survey).results_rows(lang)
        if name == self.projects.config['pageSlug']:
            return self.projects.search_rows(lang)
        rows = [row for row in found if row['href'].split('#')[0] == name + '.html']
        found_article = re.search(MAIN, html, re.S)
        article = found_article['article'] if found_article else ''
        if name == self.start:
            first = navigation.plain(re.search(r'<ol.*?<li>(.*?)</li>', article, re.S)[1])
            rows[0] |= dict(title=t['homeTitle'], text=f'{first}\n{t["homeSearch"]}')
        elif self.closed and self.has(name, 'closed'):
            rows[0]['text'] = navigation.plain(re.search(re.escape(self.config['chat']['closedNotice']) + '(.*?)</p>', article, re.S)[1])
        elif self.has(name, 'fiction'):
            label = t['fiction'] + ': '
            # Quarto leaves out the text of a first section without subsections, so read it here.
            intro, first = article.split('</header>', 1)[1].split('<section id="')[:2]
            parts = [re.sub('<[^>]*>', '', part) for part in re.split('</p>|</li>', first.split('</h1>', 1)[1])]
            rows[0]['text'] = label + '\n'.join([navigation.plain(intro), *filter(None, (' '.join(unescape(part).split()) for part in parts))])
            for row in rows[1:]:
                row['text'] = re.sub(rf'(\w+\xa0\d+: ){label}', r'\1', row['text'])
        return rows

    def prefix(self, lang):
        return next(prefix for code, _, prefix in self.languages if code == lang)

    def language(self, lang, work, events):
        """Complete the pages of one language. Return the lines for the list of the text copies."""
        c, prefix = self.config, self.prefix(lang)
        folder, rows, lines = self.root / prefix[1:], {}, []
        pages = {file.stem: file.read_text(encoding='utf-8') for file in sorted(folder.glob('*.html'), key=lambda file: file.name)}
        if self.closed:
            pages = {name: self.without_chat(html) if f'id="{c["chat"]["container"]}"' in html else html for name, html in pages.items()}
        self.home[lang] = pages[self.start]
        found = json.loads((folder / c['searchIndex']).read_bytes())
        for name, html in pages.items():
            if self.has(name, 'article'):
                html, copy, rows[name] = self.article(name, lang, work, events)
            elif self.has(name, 'collection'):
                html, copy, rows[name] = self.collection(name, lang)
            else:
                html, copy, rows[name] = self.ordinary(name, lang, html, found)
            if 'dropdown-toggle' in html:
                html = self.without_idle_switch(self.copy_button(self.mark_menu(html, name)))
            if not self.has(name, 'ownLanguageLink'):
                html = self.language_link(html, name, prefix)
            for place in c['markup']:
                if place['page'] == name:
                    html = once(re.escape(place['rendered']), lambda m: place['shown'], html)
            (folder / f'{name}.html').write_text(html, encoding='utf-8')
            (folder / f'{name}.md').write_text(copy[1], encoding='utf-8')
            lines.append(f'- [{copy[0]}]({reading.SITE}{prefix[1:]}{name}.md)')
        order = [row for name in c['searchOrder'] for row in rows.pop(name, [])]
        if any(rows.values()):
            raise ValueError('Pages without a place in the search: ' + ', '.join(name for name in rows if rows[name]))
        (folder / c['searchIndex']).write_text(json.dumps(order, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        if self.closed:
            for name in c['retiredScripts']:
                (folder / name).write_text(c['retiredText'], encoding='utf-8')
        return ['', '## ' + c['languages'][lang]['section'], '', *lines]

    def tidy(self):
        """Leave out directories that no file of the website names, and write every file name as Netlify stores it."""
        for name in self.config['unused']:
            for _, _, prefix in self.languages:
                shutil.rmtree(self.root / prefix[1:] / name)
            users = [file for file in self.root.rglob('*') if file.is_file() and f'{name}/'.encode() in file.read_bytes()]
            if users:
                raise ValueError(f'{name} is in use: ' + ', '.join(str(file.relative_to(self.root)) for file in users))
        for file in [file for file in self.root.rglob('*') if file.is_file()]:
            file.rename(file.with_name(file.name.lower()))

    def complete(self):
        c, listing = self.config, [self.config['listingHead'].rstrip('\n')]
        events = json.loads((ROOT / c['eventsData']).read_bytes())
        with tempfile.TemporaryDirectory() as work:
            reading.render(Path(work), events)
            for lang, _, _ in self.languages:
                listing += self.language(lang, Path(work), events)
        (self.root / c['listing']).write_text('\n'.join([*listing, '']), encoding='utf-8')
        self.tidy()
        style = self.root / c['historyStyle']
        style.parent.mkdir(exist_ok=True)
        style.write_text(history_page.stylesheet(), encoding='utf-8')
        for name in c['assets']:
            shutil.copyfile(ROOT / style.parent.name / name, style.parent / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('configuration', type=Path)
    parser.add_argument('command', choices=['prepare', 'complete'])
    args = parser.parse_args()
    getattr(Site(args.configuration), args.command)()


if __name__ == '__main__':
    main()
