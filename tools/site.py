"""Complete a Quarto render of both languages to the website as it is published.

python3 -m tools.site configuration/site.json prepare    # before the render
python3 -m tools.site configuration/site.json complete   # after the render, in the output directory

Quarto renders the shell and the ordinary pages. This step adds what the releases had only as finished files: the
articles of the history page, the bibliography and the reading pages, the text copies with their links and list, the
search entries, the marks in the menu, the notices of the closed parts and the scripts without function. Every
address, text, name and list of pages is in the configuration. A missing or repeated place stops the build, and so does a
page or a search entry that is missing or unexpected. All pages are complete before the first one is written, the list of
the text copies is written last, and then the finished files are read once more.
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

from tools import collection, deploy, history_page, navigation, projects_page, reading, results, settings, survey_page

ROOT = deploy.ROOT
MAIN = r'(?P<start><main [^>]*>)(?P<article>.*?)(?P<end></main>)'


def once(pattern, value, html):
    """Replace the only match. `value` is a function, so no character of a text has a second meaning."""
    return navigation.replace(pattern, value, html)


def only(pattern, html):
    """The only match."""
    found = re.findall(pattern, html, re.S)
    if len(found) != 1:
        raise ValueError(f'Expected one {pattern}, found {len(found)}')
    return found[0]


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


class Site:
    def __init__(self, configuration):
        self.config = c = settings.load(configuration)
        self.root = ROOT / c['output']
        self.publisher = json.loads((ROOT / c['publisher']).read_bytes())
        self.closed = self.publisher['chat']['state'] == 'closed'
        self.survey = results.Survey(ROOT / c['surveySettings'])
        self.projects = projects_page.Catalog(ROOT / c['projectsSettings'])
        self.new_survey = survey_page.Survey(ROOT / c['surveyPageSettings'])
        self.languages = [(x['code'], x['directory'], x['prefix']) for x in self.publisher['languages']]
        self.start, self.home = Path(c['homeSource']).stem, {}
        self.source = lambda lang: (c['repositoryAddress'], c['languages'][lang]['sourceLink'])

    def has(self, name, kind):
        return name in self.config['pages'][kind]

    def folder(self, lang):
        return self.root / self.prefix(lang)[1:]

    def expected(self, lang):
        t = self.config['languages'][lang]
        return {*t['searchOrder'], *t['withoutSearch']}

    def prepare(self):
        """Quarto shows the time of the file as the date of the last change."""
        at = datetime.fromisoformat(self.config['homeModified']).timestamp()
        for _, directory, _ in self.languages:
            os.utime(ROOT / directory / self.config['homeSource'], (at, at))

    def rendered(self, lang):
        """The pages and the search index as Quarto wrote them, without the closed chat. Exactly the expected pages, and one chat window on each."""
        chat, folder, expected = self.config['chat'], self.folder(lang), self.expected(lang)
        pages = {file.stem: file.read_text(encoding='utf-8') for file in sorted(folder.glob('*.html'), key=lambda file: file.name)}
        self.same_pages(lang, pages, expected)
        found = json.loads((folder / self.config['searchIndex']).read_bytes())
        unknown = {row['href'].split('#')[0] for row in found} - {f'{name}.html' for name in self.config['languages'][lang]['searchOrder']}
        require(not unknown, f'Search entries of unexpected pages ({lang}): ' + ', '.join(sorted(unknown)))
        if self.closed:
            for name, html in pages.items():
                windows, wanted = html.count(f'id="{chat["container"]}"'), int(not self.has(name, 'documents'))
                require(windows == wanted, f'Expected {wanted} chat window on the page {name} ({lang}), found {windows}')
                pages[name] = self.without_chat(html) if wanted else html
        return pages, found

    @staticmethod
    def same_pages(lang, pages, expected):
        require(set(pages) == expected, f'Pages of the language {lang}: missing {sorted(expected - set(pages))}, unexpected {sorted(set(pages) - expected)}')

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
        search = only(r'\s*<div id="quarto-search"[^>]*></div>', html)
        return once(r'(?=<button class="navbar-toggler")', lambda m: search.strip() + '\n', html.replace(search, ''))

    def without_idle_switch(self, html):
        """After a page with two colour schemes Quarto gives its switch to every page of the same run, also without a second one."""
        if 'window.quartoToggleColorScheme = ' in html:
            return html
        return re.sub(r'\s*<(a|button) [^>]*class="quarto-color-scheme-toggle.*?</\1>', '', html, flags=re.S)

    def policy(self, html):
        """At the start of the head, so it counts for everything in it. The code of a page can speak of a second head."""
        return once(r'\A.*?<head(?:\s[^>]*)?>', lambda m: f'{m[0]}\n{self.config["policy"]}', html)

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
        html = navigation.shared(document, self.home[lang], lang != self.languages[0][0], self.config['headEnd'], self.source(lang))
        skip = only(r'<a id="quarto-skip-link".*?</a>', self.home[lang])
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
        files = self.config['collections'][name]
        html = once('</head>', lambda m: f'<link rel="stylesheet" href="/{files["style"]}">\n<script defer src="/{files["script"]}"></script>\n</head>', html)
        if not any(name in menu['marks'] for menu in self.config['menus']):  # an entry of its own in the menu
            html = once(rf'<a class="nav-link"(?= href="\./{name}\.html")', lambda m: '<a class="nav-link active" aria-current="page"', html)
        copy = reading.companion(document(f'<main>{collection.plain(article, lang)}</main>'), path)
        return html, copy, list(collection.entries(name, title, own))

    # The pages that Quarto renders completely.

    def ordinary(self, name, lang, html, found):
        c, path = self.config, self.prefix(lang)[1:] + name
        if self.has(name, 'fiction'):  # the label stands in front of the number
            label = c['languages'][lang]['fiction'] + ': '
            html, figures = re.subn(rf'(<figcaption[^>]*>\s*)(\w+(?:&nbsp;|\xa0)\d+: ){label}', lambda m: m[1] + label + m[2], html)
            labelled = len(re.findall(rf'<figcaption[^>]*>\s*{label}', html))
            require(figures and labelled == html.count('<figcaption'), f'Figure without its label: {name} ({lang})')
        if self.closed and self.has(name, 'chatNotice'):
            html = self.notices(html, name, lang)
        if name == self.projects.config['pageSlug']:
            copy = self.projects.config['languages'][lang]['title'], self.projects.markdown(lang)
        elif self.has(name, 'newSurvey'):
            title = navigation.plain(only('<h1 class="title">(.*?)</h1>', html))
            copy = title, f'# [{title}]({reading.SITE}{path}.html)\n\n{self.new_survey.markdown(lang)}'
        elif name == self.survey.release['pages']['results']:
            copy = self.survey.languages[lang]['title'], results.Pages(self.survey).results_copy(html, lang, f'{reading.SITE}{path}.html')
        else:
            plain = html
            if self.has(name, 'closed'):  # the check of the text copy knows only the title and the notices
                title = re.search('<h1 class="title">.*?</h1>', html)[0]
                plain = once(r'(<header id="title-block-header"[^>]*>).*?(</header>)', lambda m: m[1] + title + m[2], html)
                plain = once(r'<div id="quarto-appendix".*?(</main>)', r'\1', plain)
            copy = reading.companion(plain, path)
            if name in c['historical']['pages']:
                copy = tuple(once(re.escape(c['historical']['before']), lambda m: c['historical']['after'], part) for part in copy)
        rows = list(self.entries(name, lang, html, found))
        if self.has(name, 'markdownLink'):
            html = navigation.markdown_link(html, path)
        if self.has(name, 'policy'):
            html = self.policy(html)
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
        if not rows:
            return rows
        found_article = re.search(MAIN, html, re.S)
        article = found_article['article'] if found_article else ''
        if name == self.start:
            first = navigation.plain(re.search(r'<ol.*?<li>(.*?)</li>', article, re.S)[1])
            rows[0] |= dict(title=t['homeTitle'], text=f'{first}\n{t["homeSearch"]}')
        elif self.has(name, 'newSurvey'):  # Quarto also puts the hidden second part into the search
            rows[0]['text'] = self.new_survey.search_text(lang)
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
        """The complete files of one language by their path, and the lines for the list of the text copies. This writes nothing."""
        c, t, prefix = self.config, self.config['languages'][lang], self.prefix(lang)
        pages, found = self.rendered(lang)
        self.home[lang] = pages[self.start]
        files, rows, lines = {}, {}, []
        for name, html in pages.items():
            if self.has(name, 'article'):
                html, copy, rows[name] = self.article(name, lang, work, events)
            elif name in c['collections']:
                html, copy, rows[name] = self.collection(name, lang)
            else:
                html, copy, rows[name] = self.ordinary(name, lang, html, found)
            if not self.has(name, 'withoutMenu'):
                html = self.without_idle_switch(self.copy_button(self.mark_menu(html, name)))
            if not self.has(name, 'documents'):
                html = self.language_link(html, name, prefix)
            for place in c['markup']:
                if place['page'] == name:
                    html = once(re.escape(place['rendered']), lambda m: place['shown'], html)
            files[f'{prefix[1:]}{name}.html'], files[f'{prefix[1:]}{name}.md'] = html, copy[1]
            lines.append(f'- [{copy[0]}]({reading.SITE}{prefix[1:]}{name}.md)')
        empty = [name for name in t['searchOrder'] if not rows[name]]
        require(not empty, f'Pages without a search entry ({lang}): ' + ', '.join(empty))
        listed = [name for name in t['withoutSearch'] if rows[name]]
        require(not listed, f'Pages with a search entry that should have none ({lang}): ' + ', '.join(listed))
        order = [row for name in t['searchOrder'] for row in rows[name]]
        files[prefix[1:] + c['searchIndex']] = json.dumps(order, indent=2, ensure_ascii=False) + '\n'
        return files, ['', '## ' + t['section'], '', *lines]

    def tidy(self):
        """Leave out directories that no file of the website names, and write every file name as Netlify stores it."""
        for name in self.config['unused']:
            for _, _, prefix in self.languages:
                shutil.rmtree(self.root / prefix[1:] / name)
            users = [file for file in self.root.rglob('*') if file.is_file() and f'{name}/'.encode() in file.read_bytes()]
            if users:
                raise ValueError(f'{name} is in use: ' + ', '.join(str(file.relative_to(self.root)) for file in users))
        files = [file for file in self.root.rglob('*') if file.is_file()]
        renamed = self.lower(files)
        for old, new in renamed.items():
            old.rename(new)
        for file in files:
            now = renamed[file] if file in renamed else file
            if now.suffix in ('.html', '.css', '.js', '.mjs'):
                self.no_old_name(now.read_text(encoding='utf-8'), {old.name for old in renamed}, file.relative_to(self.root))

    @staticmethod
    def lower(files):
        """The files whose names have capitals, with their new names. Two names that differ only in capitals stop the build."""
        names = [file.with_name(file.name.lower()) for file in files]
        double = sorted({str(name) for name in names if names.count(name) > 1})
        require(not double, 'Names that differ only in capitals: ' + ', '.join(double))
        return {old: new for old, new in zip(files, names) if old != new}

    def no_old_name(self, text, names, file):
        """An address in quotes, in brackets or after "=" must not end in the old form of a name. Addresses of other sites do not count."""
        for name in sorted(names):
            own = rf'(?:{re.escape(reading.SITE)})?'
            require(not re.search(rf'["\'(=`]\s*{own}(?!//)[^"\'()\s:<>`]*(?<![\w.-]){re.escape(name)}(?=["\')?#\s>`])', text), f'{file} names {name}, which is now in lower case')

    def finished(self):
        """Read the finished pages and scripts once more: what a later change of Quarto, a source or the configuration could let slip."""
        c, closed = self.config, self.config['closed']
        policy = {*c['pages']['policy'], *c['pages']['article'], *c['collections']}
        for lang, _, _ in self.languages:
            folder = self.folder(lang)
            for ending in ('.html', '.md'):
                self.same_pages(lang, {file.stem: file for file in folder.glob('*' + ending)}, self.expected(lang))
            for name in self.expected(lang):
                html = (folder / f'{name}.html').read_text(encoding='utf-8')
                where = f'the page {name} ({lang})'
                require(name not in policy or html.count(c['policy']) == html.count('http-equiv="Content-Security-Policy"') == 1, f'Not one policy on {where}')
                require(self.has(name, 'withoutMenu') or html.count('id="quarto-search"') == 1, f'Not one search field on {where}')
                for control in closed['controls'] if self.closed else ():
                    require(not re.search(rf'\bid=["\']?{re.escape(control)}(?![\w-])', html), f'Closed control on {where}: {control}')
                for script in closed['scripts'] if self.closed else ():
                    require(not re.search(rf'\bsrc=["\']?[^"\'\s>]*(?<![\w-]){re.escape(script)}', html), f'Closed script on {where}: {script}')
            for script in closed['scripts'] if self.closed else ():
                require((folder / script).read_text(encoding='utf-8') == closed['stub'], f'Closed script with contents: {script} ({lang})')
        for file in self.root.rglob('*') if self.closed else ():
            if file.suffix in ('.html', '.js') and closed['address'].encode() in file.read_bytes():
                raise ValueError(f'Address of a closed function in {file.relative_to(self.root)}')

    def complete(self):
        c, files, listing = self.config, {}, [self.config['listingHead'].rstrip('\n')]
        events = json.loads((ROOT / c['eventsData']).read_bytes())
        with tempfile.TemporaryDirectory() as work:
            reading.render(Path(work), events)
            for lang, _, _ in self.languages:
                own, lines = self.language(lang, Path(work), events)
                files |= own
                listing += lines
        for name, paths in c['collections'].items():
            for path in paths.values():
                files[path] = (ROOT / path).read_text(encoding='utf-8')
            if name == history_page.PAGE:
                files[paths['style']] = history_page.stylesheet(ROOT / paths['style'])
        if self.closed:
            files |= {prefix[1:] + script: c['closed']['stub'] for _, _, prefix in self.languages for script in c['closed']['scripts']}
        for path, text in files.items():
            (self.root / path).parent.mkdir(exist_ok=True)
            (self.root / path).write_text(text, encoding='utf-8')
        self.tidy()
        self.finished()
        (self.root / c['listing']).write_text('\n'.join([*listing, '']), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('configuration', type=Path)
    parser.add_argument('command', choices=['prepare', 'complete'])
    args = parser.parse_args()
    getattr(Site(args.configuration), args.command)()


if __name__ == '__main__':
    main()
