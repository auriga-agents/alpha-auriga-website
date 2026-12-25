"""Survey results: count the answers, draw the charts and build the release.

python3 -m tools.results CONFIGURATION count ANSWERS   # private file outside the repository; writes only the table of counts
python3 -m tools.results CONFIGURATION pages           # writes the Quarto pages from the counts
python3 -m tools.results CONFIGURATION build OUT       # the overlay on the last release

Texts, colours, groups, paths and limits are in the configuration, see tools/settings.py. `check` is the rule for
every table that is published. Nothing here prints an answer, also not in an error.
"""

import argparse
from collections import Counter
from functools import lru_cache
from html import escape, unescape
from itertools import product
import json
from pathlib import Path
import re
import tempfile

from tools import deploy, navigation, reading, settings

ROOT = deploy.ROOT


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def ids(entries):
    return [entry['id'] for entry in entries]


class Survey:
    """The rules for the counts. The overall chart has every answer, the charts by group have the merged ones."""

    def __init__(self, configuration):
        self.settings = c = settings.load(configuration)
        self.smallest, self.languages, self.release = c['smallestGroup'], c['languages'], c['release']
        self.answers, self.merged = ids(c['answers']), ids(c['merged'])
        self.groups = {chart['column']: chart['values'] for chart in c['groups']}
        self.merge = {answer: entry['id'] for entry in c['merged'] for answer in entry['of']}
        self.counts = ROOT / c['counts']
        parts = [answer for entry in c['merged'] for answer in entry['of']]
        require(sorted(parts) == sorted(self.answers), 'Each answer must belong to exactly one merged answer')
        for lang, t in self.languages.items():
            same = {'answers': self.answers, 'merged': self.merged, 'charts': ['overall', *self.groups], 'groups': self.groups}
            for key, names in same.items():
                require(list(t[key]) == list(names), f'Missing, unknown or misplaced text: languages.{lang}.{key}')
            for chart, values in self.groups.items():
                require(list(t['groups'][chart]) == values, f'Missing, unknown or misplaced text: languages.{lang}.groups.{chart}')

    def check(self, table):
        """Refuse a table that says too much about one person, also when a reader combines its charts."""
        require(table.keys() == {'year', 'participants', 'overall', 'groups'} and table['groups'].keys() == self.groups.keys(), 'Unexpected chart')
        overall = table['overall']
        require(list(overall) == self.answers, 'Unexpected answer in the overall chart')
        require(min(overall.values()) >= 0 and sum(overall.values()) == table['participants'], 'Wrong total')
        total = dict.fromkeys(self.merged, 0)
        for answer, n in overall.items():
            total[self.merge[answer]] += n
        # An answer of one or two people may stand alone in the overall chart only. By group it would show who they are.
        require(min(total.values()) >= self.smallest, 'Too few people gave one of the answers in the charts by group')
        for chart, groups in table['groups'].items():
            require(list(groups) == self.groups[chart], 'Unexpected group')
            for row in groups.values():
                require(list(row) == self.merged, 'Unexpected answer in a chart by group')
                require(min(row.values()) >= 0 and sum(row.values()) >= self.smallest, 'Group too small')
                require(sum(n > 0 for n in row.values()) > 1, 'Everyone in a group gave the same answer')
            require({a: sum(row[a] for row in groups.values()) for a in self.merged} == total, 'A chart does not add up to the total')
        # The charts have only the answer in common. So an answer is possible for a combination of
        # characteristics exactly if every chart has someone in that cell.
        for profile in product(*([(chart, group) for group in values] for chart, values in self.groups.items())):
            possible = [a for a in self.merged if all(table['groups'][chart][group][a] > 0 for chart, group in profile)]
            require(len(possible) > 1, 'The charts together tell the answer of a person')

    def certain(self, people):
        """How many answers are certain for a reader who knows the characteristics of all these people and has all charts.

        The reader sees every answer in the overall chart and the merged ones by group. A person counts as soon as the
        merged answer is certain; the exact answer cannot be certain without it.
        """
        def cells(profile, answer):
            return [answer, *((chart, group, self.merge[answer]) for chart, group in enumerate(profile))]

        count = Counter(cell for person in people for cell in cells(*person))
        place = {cell: i for i, cell in enumerate(count)}

        def take(state, profile, answer):
            left = list(state)
            for cell in cells(profile, answer):
                if cell not in place or not left[place[cell]]:
                    return None
                left[place[cell]] -= 1
            return tuple(left)

        result = 0
        for i, (profile, _) in enumerate(people):
            rest = sorted(p for p, _ in people[:i] + people[i + 1:])

            @lru_cache(None)
            def fits(n, state):
                return not any(state) if n == len(rest) else any(
                    (s := take(state, rest[n], a)) is not None and fits(n + 1, s) for a in self.answers)

            start = tuple(count.values())
            result += len({self.merge[a] for a in self.answers if (s := take(start, profile, a)) is not None and fits(0, s)}) == 1
        return result

    def tabulate(self, rows):
        """The published table. Only the counts leave this function."""
        answer, date = self.settings['columns']['answer'], self.settings['columns']['date']
        require(all(row[answer] in self.answers and all(row[c] in values for c, values in self.groups.items()) for row in rows), 'Unexpected value')
        people = [(tuple(row[chart] for chart in self.groups), row[answer]) for row in rows]
        years = {row[date].split('-')[0] for row in rows}
        require(len(years) == 1, 'More than one year')
        # Also a participant, who knows one answer more than other readers, must not learn the answer of anybody else.
        require(not self.certain(people) and not any(self.certain(people[:i] + people[i + 1:]) for i in range(len(people))),
                'A reader who knows the participants learns an answer')
        table = {'year': int(years.pop()), 'participants': len(people), 'overall': {a: sum(a == b for _, b in people) for a in self.answers},
                 'groups': {chart: {group: {a: sum(p[i] == group and self.merge[b] == a for p, b in people) for a in self.merged}
                                    for group in values} for i, (chart, values) in enumerate(self.groups.items())}}
        self.check(table)
        return table


class Pages:
    """The charts and texts of one checked table."""

    def __init__(self, survey):
        self.survey, self.languages, self.release = survey, survey.languages, survey.release
        self.table = json.loads(survey.counts.read_bytes())
        survey.check(self.table)

    def bars(self, chart, lang):
        """Label and counts of each bar: one bar for each answer, or one for each group."""
        t = self.languages[lang]
        if chart == 'overall':
            return [(t['answers'][a], {a: n}) for a, n in self.table['overall'].items()]
        return [(t['groups'][chart][g], {a: n for a, n in reversed(row.items()) if n}) for g, row in self.table['groups'][chart].items()]

    def lines(self, chart, lang):
        """The chart in words: its text alternative and its place in the text copy."""
        names = self.languages[lang]['merged']
        if chart == 'overall':
            return [f'{label}: {n}' for label, counts in self.bars(chart, lang) for n in counts.values()]
        return [f'{label} ({sum(counts.values())}): ' + '; '.join(f'{names[a]} {counts[a]}' for a in names if a in counts)
                for label, counts in self.bars(chart, lang)]

    def svg(self, chart, lang):
        """Widths in percent and heights in pixels, so the text keeps its size on a phone. Dark behind it, because of the picture."""
        t, style, y, out = self.languages[lang], self.survey.settings['drawing'], 0, []
        legend, bar, line = style['legend'], style['bar'], style['outline']
        single = chart == 'overall'
        colors = {entry['id']: entry for entry in self.survey.settings['answers' if single else 'merged']}
        percent = lambda n: f'{100 * n / self.table["participants"]:g}%'
        if not single:
            for a, name in t['merged'].items():
                out.append(f'<rect x="{legend["left"]}" y="{y + legend["top"]}" width="{legend["square"]}" height="{legend["square"]}" '
                           f'fill="{colors[a]["fill"]}" stroke="{line}"/>'
                           f'<text x="{legend["textLeft"]}" y="{y + legend["baseline"]}" fill="currentColor">{name}</text>')
                y += legend['step']
            y += legend['gap']
        for label, counts in self.bars(chart, lang):
            size = '' if single else f' ({sum(counts.values())})'
            out.append(f'<text x="0" y="{y + bar["labelBaseline"]}" fill="currentColor">{label}{size}</text>')
            start = 0
            for a, n in counts.items():
                out.append(f'<rect x="{percent(start)}" y="{y + bar["top"]}" width="{percent(n)}" height="{bar["height"]}" '
                           f'fill="{colors[a]["fill"]}" stroke="{line}"/>'
                           f'<text x="{percent(start + n / 2)}" y="{y + bar["numberBaseline"]}" text-anchor="middle" fill="{colors[a]["text"]}">{n}</text>')
                start += n
            y += bar['step']
        words = escape(t['charts'][chart].lstrip('…') + '. ' + '. '.join(self.lines(chart, lang)) + '.')
        back = style['background']
        return (f'<svg role="img" aria-label="{words}" width="100%" height="{y}" font-size="{style["fontSize"]}" style="max-width:{style["maxWidth"]};'
                f'overflow:visible;background:{back};box-shadow:0 0 0 {style["margin"]} {back}">\n' + '\n'.join(out) + '\n</svg>')

    def count_line(self, lang):
        return f'{self.table["year"]} · {self.table["participants"]} {self.languages[lang]["people"]}'

    def source(self, lang):
        """The Quarto page. It has no code to run."""
        t = self.languages[lang]
        parts = [f'---\ntitle: "{t["title"]}"\n---', self.count_line(lang), f'# {t["question"]}']
        for chart, heading in t['charts'].items():
            parts += [f'## {heading} {{#{chart}}}', '```{=html}\n' + self.svg(chart, lang) + '\n```']
        return '\n\n'.join(parts) + '\n'

    def write_sources(self):
        for lang in self.languages:
            (ROOT / lang / (self.release['pages']['results'] + '.qmd')).write_text(self.source(lang))

    def results_page(self, html, lang):
        """The published page with a new article. Header, footer and the notice on the chat stay."""
        t, anchor = self.languages[lang], self.release['anchor']
        link = re.search(r'<a href="/[^"]+\.md">Markdown</a>', html)[0]
        notice = re.search(rf'<aside id="{self.release["chatNotice"]}".*?</aside>', html, re.S)[0]
        article = [link, f'<header class="quarto-title-block default"><h1 class="title">{t["title"]}</h1></header>', f'<p>{self.count_line(lang)}</p>',
                   f'<section id="{anchor}" class="level1">\n<h1>{t["question"]}</h1>']
        for chart, heading in t['charts'].items():
            article.append(f'<section id="{chart}" class="level2">\n<h2>{heading}</h2>\n{self.svg(chart, lang)}\n</section>')
        article += ['</section>', notice]
        html = navigation.replace(r'(<main [^>]*>).*(</main>)', lambda m: m[1] + '\n' + '\n'.join(article) + '\n' + m[2], html)
        html = navigation.replace(r'<title>.*?</title>', lambda m: f'<title>{t["title"]}</title>', html)
        return navigation.replace(r'(<meta property="og:title" content=")[^"]*', lambda m: m[1] + t['title'], html)

    def results_copy(self, html, lang, url):
        t = self.languages[lang]
        notice = unescape(re.search(rf'<aside id="{self.release["chatNotice"]}"[^>]*><p>(.*?)</p>', html)[1])
        parts = [f'# [{t["title"]}]({url})', self.count_line(lang), f'# {t["question"]}']
        for chart, heading in t['charts'].items():
            parts += [f'## {heading}', '\n'.join('- ' + line for line in self.lines(chart, lang))]
        return '\n\n'.join([*parts, notice]) + '\n'

    def results_rows(self, lang):
        t, page = self.languages[lang], self.release['pages']['results'] + '.html'
        yield dict(objectID=page, href=page, title=t['title'], section='', text=f'{self.count_line(lang)}\n{t["question"]}')
        for chart, heading in t['charts'].items():
            href = f'{page}#{chart}'
            yield dict(objectID=href, href=href, title=t['title'], section=heading, text='\n'.join(self.lines(chart, lang)))


def original_notice(html, old, heading):
    """The privacy notice and its lines in the source dialog as they were in the earlier release."""
    for pattern in (rf'<h1>{re.escape(heading)}</h1>\n.*?</section>', r'<code class="sourceCode markdown">.*?</code>'):
        html = navigation.replace(pattern, lambda m: re.search(pattern, old, re.S)[0], html)
    return html


def notice_text(source, heading):
    """The notice as plain text for the search index, from the Quarto source."""
    text = source.split(f'# {heading}\n\n')[1].strip()
    text = re.sub(r'\[([^]]+)\]\([^)]+\)', r'\1', text).replace('**', '').replace('\n\n', '\n')
    return re.sub(r'"([^"]+)"', r'“\1”', text)  # as Quarto writes them


def without_link(html):
    return re.sub(r'<a href="/[^"]+\.md">Markdown</a>\n', '', html)


def put(rows, name, own):
    """New search entries take the place of the old ones of the same page."""
    page = lambda row: row['href'].split('#')[0]
    place = next(i for i, row in enumerate(rows) if page(row) == name + '.html')
    rows[:] = [row for row in rows if page(row) != name + '.html']
    rows[place:place] = own


def published(release):
    """The files of the published pages, the newest release last."""
    files = {}
    for folder in release['earlier']:
        files |= navigation.contents(ROOT / folder)
    return files


def build(survey, out):
    pages, release = Pages(survey), survey.release
    results, notice, development = (release['pages'][key] for key in ('results', 'notice', 'development'))
    prior = published(release)
    files = {}
    for change in release['replacements']:
        text = files[change['file']] if change['file'] in files else prior[change['file']].decode()
        require(text.count(change['old']) == change['times'], f'Text to replace not found as often as expected: {change["file"]}')
        files[change['file']] = text.replace(change['old'], change['new'])
    listing = files[release['listing']]
    data = json.loads((ROOT / release['events']).read_bytes())
    with tempfile.TemporaryDirectory() as work:
        reading.render(Path(work), data)
        rendered = {lang: reading.page(Path(work), development, lang, data) for lang in survey.languages}
    for lang, t in survey.languages.items():
        prefix = t['directory']
        translated = bool(prefix)  # the shared builders ask whether this is the German site
        index = prefix + release['searchIndex']
        rows = json.loads(prior[index])

        path = prefix + results
        url = reading.SITE + path
        files[path + '.html'] = pages.results_page(prior[path + '.html'].decode(), lang)
        files[path + '.md'] = pages.results_copy(files[path + '.html'], lang, url + '.html')
        put(rows, results, pages.results_rows(lang))
        listing = navigation.replace(r'- \[[^]\n]+\]\(' + re.escape(url + '.md') + r'\)', lambda m: f'- [{t["title"]}]({url}.md)', listing)

        path, heading = prefix + notice, t['noticeHeading']
        files[path + '.html'] = original_notice(prior[path + '.html'].decode(), (ROOT / release['originalNotice'] / (path + '.html')).read_text(), heading)
        files[path + '.md'] = reading.companion(without_link(files[path + '.html']), path)[1]
        row, = [row for row in rows if row['href'] == notice + '.html']
        text = notice_text((ROOT / lang / (notice + '.qmd')).read_text(), heading)
        row['text'] = navigation.replace(rf'(\n{re.escape(heading)}\n).*?(?=\n\n\n)', lambda m: m[1] + text, row['text'])

        path, html, own = prefix + development, rendered[lang], []
        files[path + '.md'] = reading.companion(html, path)[1]
        navigation.index_reading(html, development, own)
        put(rows, development, own)
        home = (ROOT / release['header'] / prefix / (release['pages']['home'] + '.html')).read_text()
        files[path + '.html'] = navigation.menu(navigation.shared(html, home, translated), development, translated)
        files[index] = json.dumps(rows, indent=2, ensure_ascii=False) + '\n'
    files[release['listing']] = listing
    files = {path: text.encode() for path, text in files.items()}
    require(files.keys() <= prior.keys(), 'Only replacements')
    changed = {path: data for path, data in files.items() if prior[path] != data}
    meta = dict(baseDeploy=release['baseDeploy'], delete={}, replace={'/' + path: deploy.file_digest(prior[path]) for path in changed})
    out.mkdir()
    for path, data in changed.items():
        (out / path).parent.mkdir(exist_ok=True)
        (out / path).write_bytes(data)
    (out / deploy.OVERLAY_METADATA).write_text(json.dumps(meta, indent=2, sort_keys=True) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('configuration', type=Path)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('count').add_argument('answers', type=Path, help='private file outside the repository')
    commands.add_parser('pages')
    commands.add_parser('build').add_argument('output', type=Path, help='new directory')
    args = parser.parse_args()
    survey = Survey(args.configuration)
    if args.command == 'count':
        require(not args.answers.resolve().is_relative_to(ROOT), 'The answers must stay outside the repository')
        survey.counts.write_text(json.dumps(survey.tabulate(json.loads(args.answers.read_bytes())), indent=2) + '\n')
    elif args.command == 'pages':
        Pages(survey).write_sources()
    else:
        build(survey, args.output)


if __name__ == '__main__':
    main()
