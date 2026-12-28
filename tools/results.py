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
from math import cos, sin, tau
from pathlib import Path
import re
from string import Template

from tools import collection, deploy, navigation, reading, settings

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
        require(type(table['year']) is int, 'The year must be a whole number')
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

    def rows(self, chart, lang):
        """Label and counts of each ring: one ring for everybody, or one for each group."""
        t = self.languages[lang]
        if chart == 'overall':
            return [(t['charts'][chart].lstrip('…'), self.table['overall'])]
        return [(t['groups'][chart][g], row) for g, row in self.table['groups'][chart].items()]

    def lines(self, chart, lang):
        """The chart in words: its text alternative and its place in the text copy."""
        t = self.languages[lang]
        if chart == 'overall':
            return [f'{t["answers"][a]}: {n}' for a, n in self.table['overall'].items()]
        return [f'{label} ({sum(row.values())}): ' + '; '.join(f'{t["merged"][a]} {n}' for a, n in row.items() if n)
                for label, row in self.rows(chart, lang)]

    def places(self, answers):
        """The answers by their place in the legend, for the script. The public page does not have the names of the data."""
        return ' '.join(str(self.survey.answers.index(a) + 1) for a in answers)

    def ring(self, chart, lang, row, words):
        """One ring as static SVG: the counts in the parts, the number of people in the middle, everything in `words`."""
        t, single = self.languages[lang], chart == 'overall'
        kind = 'answers' if single else 'merged'
        shape = self.survey.settings['drawing']['rings']['overall' if single else 'group']
        middle, everyone = shape['size'] / 2, sum(row.values())

        def at(radius, turn):
            return f'{round(middle + radius * sin(tau * turn), 2):g} {round(middle - radius * cos(tau * turn), 2):g}'

        def text(x, y, size, fill, words):
            return f'<text x="{x}" y="{y:g}" font-size="{size}" text-anchor="middle" fill="{fill}">{words}</text>'

        outer, inner, number, start, out = shape['outer'], shape['inner'], shape['number'], 0, []
        for entry in self.survey.settings[kind]:
            n = row[entry['id']]
            if not n:
                continue
            end = start + n / everyone
            large = int(end - start > 1 / 2)
            x, y = at((outer + inner) / 2, (start + end) / 2).split()
            path = (f'M{at(outer, start)}A{outer} {outer} 0 {large} 1 {at(outer, end)}'
                    f'L{at(inner, end)}A{inner} {inner} 0 {large} 0 {at(inner, start)}Z')
            out.append(f'<g data-answers="{self.places([entry["id"]] if single else entry["of"])}"><title>{escape(t[kind][entry["id"]])}: {n}</title>'
                       f'<path d="{path}" fill="{entry["fill"]}"/>{text(x, float(y) + number["shift"], number["size"], entry["text"], n)}</g>')
            start = end
        for key, value in (('total', everyone), ('kind', escape(t['kind']))):
            out.append(text(f'{middle:g}', shape[key]['y'], shape[key]['size'], 'currentColor', value))
        return (f'<svg class="aa-ring" role="img" aria-label="{escape(words)}" viewBox="0 0 {shape["size"]} {shape["size"]}">\n'
                + '\n'.join(out) + '\n</svg>')

    def counts(self, answer, lang):
        """The counts of an answer by group, one line for each characteristic. The two forms of yes are one answer here, as in the rings."""
        t, merged = self.languages[lang], self.survey.merge[answer]
        lines = [' · '.join(f'{label} {t["share"].format(n=row[merged], all=sum(row.values()))}'.replace(' ', '\N{NO-BREAK SPACE}')
                            for label, row in self.rows(chart, lang)) for chart in self.table['groups']]
        return '\n'.join([f'{t["merged"][merged]}:', *lines])

    def legend(self, lang):
        """The answers with their colours. The script makes buttons of them."""
        items = [f'<li><span data-answers="{self.places([entry["id"]])}" data-counts="{escape(self.counts(entry["id"], lang))}">'
                 f'<svg viewBox="0 0 1 1" aria-hidden="true"><rect width="1" height="1" fill="{entry["fill"]}"/></svg>'
                 f'{escape(self.languages[lang]["answers"][entry["id"]])}</span></li>' for entry in self.survey.settings['answers']]
        return '<ul class="aa-legend">\n' + '\n'.join(items) + '\n</ul>\n<output></output>'

    def rings(self, lang):
        """All charts with their headings, style and script. The same markup is on the page and in the Quarto source."""
        out = []
        for chart, heading in self.languages[lang]['charts'].items():
            rows, lines = self.rows(chart, lang), self.lines(chart, lang)
            if chart == 'overall':
                (label, row), = rows
                body = self.ring(chart, lang, row, f'{label}. ' + '. '.join(lines) + '.') + '\n' + self.legend(lang)
            else:
                body = '<div class="aa-pair">\n' + '\n'.join(
                    f'<figure>\n{self.ring(chart, lang, row, line)}\n<figcaption>{escape(label)}</figcaption>\n</figure>'
                    for (label, row), line in zip(rows, lines, strict=True)) + '\n</div>'
            out.append(f'<section id="{chart}" class="level2">\n<h2>{escape(heading)}</h2>\n{body}\n</section>')
        style, script = ((ROOT / path).read_text() for path in (self.survey.settings['drawing'][key] for key in ('style', 'script')))
        style = Template(style).substitute(self.survey.settings['drawing']['look'])
        return (f'<style>\n{style}</style>\n<div class="aa-room">\n<div class="aa-rings">\n' + '\n'.join(out) + f'\n</div>\n</div>\n<script>\n{script}</script>')

    def count_line(self, lang):
        return f'{self.table["year"]} · {self.table["participants"]} {self.languages[lang]["role"]}'

    def facts(self, lang):
        """The lines under the title: year and number of participants, and the rule for small groups."""
        return [self.count_line(lang), self.languages[lang]['smallGroups'].format(smallest=self.survey.smallest)]

    def source(self, lang):
        """The Quarto page. It has no code to run. Markdown reads the escaped characters as HTML does."""
        t = self.languages[lang]
        parts = [f'---\ntitle: "{escape(t["title"])}"\ncode-tools: false\ntoc: false\n---', *map(escape, self.facts(lang)), f'# {escape(t["question"])}', '```{=html}\n' + self.rings(lang) + '\n```']
        return '\n\n'.join(parts) + '\n'

    def write_sources(self):
        for lang in self.languages:
            (ROOT / lang / (self.release['pages']['results'] + '.qmd')).write_text(self.source(lang))

    def results_page(self, html, lang):
        """The published page with a new article. Header, footer and the notice on the chat stay."""
        t = self.languages[lang]
        link = re.search(r'<a href="/[^"]+\.md">Markdown</a>', html)[0]
        notice = re.search(rf'<aside id="{self.release["chatNotice"]}".*?</aside>', html, re.S)[0]
        article = [link, f'<header class="quarto-title-block default"><h1 class="title">{escape(t["title"])}</h1></header>', *(f'<p>{escape(line)}</p>' for line in self.facts(lang)),
                   f'<section id="{self.release["anchor"]}" class="level1">\n<h1>{escape(t["question"])}</h1>', self.rings(lang), '</section>', notice]
        return navigation.replace(r'(<main [^>]*>).*(</main>)', lambda m: m[1] + '\n' + '\n'.join(article) + '\n' + m[2], html)

    def results_copy(self, html, lang, url):
        t = self.languages[lang]
        notice = unescape(re.search(rf'<aside id="{self.release["chatNotice"]}"[^>]*><p>(.*?)</p>', html)[1])
        parts = [f'# [{t["title"]}]({url})', *self.facts(lang), f'# {t["question"]}']
        for chart, heading in t['charts'].items():
            parts += [f'## {heading}', '\n'.join('- ' + line for line in self.lines(chart, lang))]
        return '\n\n'.join([*parts, notice]) + '\n'

    def results_rows(self, lang):
        t, page = self.languages[lang], self.release['pages']['results'] + '.html'
        yield dict(objectID=page, href=page, title=t['title'], section='', text='\n'.join([*self.facts(lang), t['question']]))
        for chart, heading in t['charts'].items():
            href = f'{page}#{chart}'
            yield dict(objectID=href, href=href, title=t['title'], section=heading, text='\n'.join(self.lines(chart, lang)))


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
    """The overlay on the last release. It only replaces files, so style and script are part of the results page."""
    pages, release = Pages(survey), survey.release
    results, prior, files = release['pages']['results'], published(release), {}
    for lang, t in survey.languages.items():
        path, index = t['directory'] + results, t['directory'] + release['searchIndex']
        rows = json.loads(prior[index])
        files[path + '.html'] = pages.results_page(prior[path + '.html'].decode(), lang)
        files[path + '.md'] = pages.results_copy(files[path + '.html'], lang, reading.SITE + path + '.html')
        put(rows, results, pages.results_rows(lang))
        # The history page and the bibliography follow their sources. A page without a change is not part of the release.
        for name, _, html, text, own in collection.pages(lang, t['directory'], prior):
            files[t['directory'] + name + '.html'], files[t['directory'] + name + '.md'] = html, text
            put(rows, name, own)
        files[index] = json.dumps(rows, indent=2, ensure_ascii=False) + '\n'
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
