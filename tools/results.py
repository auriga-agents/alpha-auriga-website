"""Survey results of 2025: count the answers, draw the charts and build the release.

python3 -m tools.results count ANSWERS   # private file outside the repository; writes only data/survey-2025.json
python3 -m tools.results pages           # writes en/results.qmd and de/results.qmd from the counts
python3 -m tools.results build OUT       # the overlay on the history release

`check` is the rule for every table that is published. Nothing here prints an answer, also not in an error.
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

from tools import collection, deploy, navigation, reading

ROOT = deploy.ROOT
DATA = ROOT / 'data/survey-2025.json'
HISTORY = ROOT / 'releases/2026-12-25-history-library'
SETTINGS = navigation.SETTINGS  # the last release with the original privacy notice
BASE = '6b2e7986857b388b35c8a473'
SMALLEST = 3  # people in a group, and people who gave an answer
ANSWERS = {'yes': ('yes_already', 'yes_future'), 'only_bio': ('only_bio',), 'unsure': ('unsure',), 'no': ('no',)}
GROUPS = {'sex': ('female', 'male'), 'ai_familiarity': ('3_moderately', '4_very')}
# The colours of the original charts, and a text colour that is readable on each.
COLORS = {'yes': ('#66bb6a', '#000000'), 'only_bio': ('#777777', '#000000'), 'unsure': ('#b22222', '#ffffff'), 'no': ('#660000', '#ffffff')}
T = {
    'en': {'title': 'Survey results', 'people': 'participants', 'question': 'This is how participants answered the question ‘Can AI be conscious?’',
           'charts': {'overall': '…overall distribution of answers', 'sex': '…by sex', 'ai_familiarity': '…by AI familiarity'},
           'yes': 'Yes, already or in the future', 'only_bio': 'Only if biological', 'unsure': 'Unsure', 'no': 'No',
           'female': 'Female', 'male': 'Male', '3_moderately': '3 - Moderately familiar', '4_very': '4 - Very familiar'},
    'de': {'title': 'Ergebnisse der Umfrage', 'people': 'Teilnehmende', 'question': 'So haben die Teilnehmenden auf „Kann KI bewusst sein?“ geantwortet',
           'charts': {'overall': '…Gesamtverteilung der Antworten', 'sex': '…nach Geschlecht', 'ai_familiarity': '…nach KI-Vertrautheit'},
           'yes': 'Ja, bereits oder zukünftig', 'only_bio': 'Nur falls biologisch', 'unsure': 'Unsicher', 'no': 'Nein',
           'female': 'Weiblich', 'male': 'Männlich', '3_moderately': '3 - Mäßig vertraut', '4_very': '4 - Sehr vertraut'},
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def possible(cells, profile):
    """The answers that a person with these characteristics can have given, as far as the charts tell."""
    return [a for a in range(len(ANSWERS)) if all(cells[chart][group][a] > 0 for chart, group in profile)]


def check(table):
    """Refuse a table that says too much about one person, also when a reader combines its charts."""
    require(table.keys() == {'year', 'participants', 'overall', 'groups'} and table['groups'].keys() == GROUPS.keys(), 'Unexpected chart')
    total = table['overall']
    require(len(total) == len(ANSWERS) and sum(total) == table['participants'], 'Wrong total')
    require(min(total) >= SMALLEST, 'Too few people gave one of the answers')
    for chart, groups in table['groups'].items():
        require(groups.keys() == set(GROUPS[chart]), 'Unexpected group')
        require([sum(cell) for cell in zip(*groups.values())] == total, 'A chart does not add up to the total')
        for row in groups.values():
            require(len(row) == len(ANSWERS) and min(row) >= 0 and sum(row) >= SMALLEST, 'Group too small')
            require(sum(n > 0 for n in row) > 1, 'Everyone in a group gave the same answer')
    # The charts have only the answer in common. So an answer is possible for a combination of
    # characteristics exactly if every chart has someone in that cell.
    for profile in product(*([(chart, group) for group in GROUPS[chart]] for chart in GROUPS)):
        require(len(possible(table['groups'], profile)) > 1, 'The charts together tell the answer of a person')


def certain(people):
    """How many answers are certain for a reader who knows the characteristics of all these people and has the charts."""
    count = Counter((chart, group, answer) for profile, answer in people for chart, group in enumerate(profile))
    keys = sorted(count)

    def take(state, profile, answer):
        left = dict(zip(keys, state))
        for chart, group in enumerate(profile):
            if not left.get((chart, group, answer)):
                return None
            left[chart, group, answer] -= 1
        return tuple(left[key] for key in keys)

    result = 0
    for i, (profile, _) in enumerate(people):
        rest = sorted(p for p, _ in people[:i] + people[i + 1:])

        @lru_cache(None)
        def fits(n, state):
            return not any(state) if n == len(rest) else any(
                (s := take(state, rest[n], a)) is not None and fits(n + 1, s) for a in ANSWERS)

        start = tuple(count[key] for key in keys)
        result += sum((s := take(start, profile, a)) is not None and fits(0, s) for a in ANSWERS) == 1
    return result


def tabulate(rows):
    """The published table. Only the counts leave this function."""
    merged = {value: answer for answer, values in ANSWERS.items() for value in values}
    require(all(row['ai_can_be_conscious'] in merged and all(row[c] in GROUPS[c] for c in GROUPS) for row in rows), 'Unexpected value')
    people = [(tuple(row[chart] for chart in GROUPS), merged[row['ai_can_be_conscious']]) for row in rows]
    years = {row['server.date'][:4] for row in rows}
    require(len(years) == 1, 'More than one year')
    # Also a participant, who knows one answer more than other readers, must not learn the answer of anybody else.
    require(not certain(people) and not any(certain(people[:i] + people[i + 1:]) for i in range(len(people))),
            'A reader who knows the participants learns an answer')
    table = {'year': int(years.pop()), 'participants': len(people), 'overall': [sum(a == b for _, b in people) for a in ANSWERS],
             'groups': {chart: {group: [sum(p[i] == group and a == b for p, b in people) for a in ANSWERS] for group in GROUPS[chart]}
                        for i, chart in enumerate(GROUPS)}}
    check(table)
    return table


def load():
    table = json.loads(DATA.read_bytes())
    check(table)
    return table


def bars(table, chart, lang):
    """Label and counts of each bar: one bar for each answer, or one for each group."""
    t = T[lang]
    if chart == 'overall':
        return [(t[a], {a: n}) for a, n in zip(ANSWERS, table['overall'])]
    return [(t[g], {a: n for a, n in reversed(list(zip(ANSWERS, row))) if n}) for g, row in table['groups'][chart].items()]


def lines(table, chart, lang):
    """The chart in words: its text alternative and its place in the text copy."""
    t = T[lang]
    if chart == 'overall':
        return [f'{label}: {n}' for label, counts in bars(table, chart, lang) for n in counts.values()]
    return [f'{label} ({sum(counts.values())}): ' + '; '.join(f'{t[a]} {counts[a]}' for a in ANSWERS if a in counts)
            for label, counts in bars(table, chart, lang)]


def svg(table, chart, lang):
    """Widths in percent and heights in pixels, so the text keeps its size on a phone. Dark behind it, because of the picture."""
    t, y, out = T[lang], 0, []
    percent = lambda n: f'{100 * n / table["participants"]:g}%'
    if chart != 'overall':
        for a in ANSWERS:
            out.append(f'<rect x="1" y="{y + 3}" width="14" height="14" fill="{COLORS[a][0]}" stroke="#adafae"/>'
                       f'<text x="24" y="{y + 15}" fill="currentColor">{t[a]}</text>')
            y += 22
        y += 10
    for label, counts in bars(table, chart, lang):
        size = '' if chart == 'overall' else f' ({sum(counts.values())})'
        out.append(f'<text x="0" y="{y + 15}" fill="currentColor">{label}{size}</text>')
        start = 0
        for a, n in counts.items():
            out.append(f'<rect x="{percent(start)}" y="{y + 22}" width="{percent(n)}" height="30" fill="{COLORS[a][0]}" stroke="#adafae"/>'
                       f'<text x="{percent(start + n / 2)}" y="{y + 42}" text-anchor="middle" fill="{COLORS[a][1]}">{n}</text>')
            start += n
        y += 66
    words = escape(t['charts'][chart].lstrip('…') + '. ' + '. '.join(lines(table, chart, lang)) + '.')
    return (f'<svg role="img" aria-label="{words}" width="100%" height="{y}" font-size="15" style="max-width:40rem;overflow:visible;'
            'background:rgba(0,0,0,.65);box-shadow:0 0 0 .5rem rgba(0,0,0,.65)">\n'
            + '\n'.join(out) + '\n</svg>')


def count_line(table, lang):
    return f'{table["year"]} · {table["participants"]} {T[lang]["people"]}'


def source(table, lang):
    """The Quarto page. It has no code to run."""
    t = T[lang]
    parts = [f'---\ntitle: "{t["title"]}"\n---', count_line(table, lang), f'# {t["question"]}']
    for chart, heading in t['charts'].items():
        parts += [f'## {heading} {{#{chart}}}', '```{=html}\n' + svg(table, chart, lang) + '\n```']
    return '\n\n'.join(parts) + '\n'


def results_page(html, table, lang):
    """The published page with a new article. Header, footer and the notice on the chat stay."""
    t = T[lang]
    link, notice = re.search(r'<a href="/[^"]+\.md">Markdown</a>', html)[0], re.search(r'<aside id="chat-notice".*?</aside>', html, re.S)[0]
    article = [link, f'<header class="quarto-title-block default"><h1 class="title">{t["title"]}</h1></header>', f'<p>{count_line(table, lang)}</p>',
               f'<section id="answers" class="level1">\n<h1>{t["question"]}</h1>']
    for chart, heading in t['charts'].items():
        article.append(f'<section id="{chart}" class="level2">\n<h2>{heading}</h2>\n{svg(table, chart, lang)}\n</section>')
    article += ['</section>', notice]
    html = navigation.replace(r'(<main [^>]*>).*(</main>)', lambda m: m[1] + '\n' + '\n'.join(article) + '\n' + m[2], html)
    html = navigation.replace(r'<title>.*?</title>', f'<title>{t["title"]}</title>', html)
    return navigation.replace(r'(<meta property="og:title" content=")[^"]*', lambda m: m[1] + t['title'], html)


def results_copy(html, table, lang, url):
    t = T[lang]
    notice = unescape(re.search(r'<aside id="chat-notice"[^>]*><p>(.*?)</p>', html)[1])
    parts = [f'# [{t["title"]}]({url})', count_line(table, lang), f'# {t["question"]}']
    for chart, heading in t['charts'].items():
        parts += [f'## {heading}', '\n'.join('- ' + line for line in lines(table, chart, lang))]
    return '\n\n'.join([*parts, notice]) + '\n'


def results_rows(table, lang):
    t = T[lang]
    yield dict(objectID='results.html', href='results.html', title=t['title'], section='', text=f'{count_line(table, lang)}\n{t["question"]}')
    for chart, heading in t['charts'].items():
        href = 'results.html#' + chart
        yield dict(objectID=href, href=href, title=t['title'], section=heading, text='\n'.join(lines(table, chart, lang)))


def original_notice(html, old):
    """The privacy notice and its lines in the source dialog as they were in the settings release."""
    for pattern in (r'<h1>(?:Privacy notice|Datenschutzhinweis)</h1>\n.*?</section>', r'<code class="sourceCode markdown">.*?</code>'):
        html = navigation.replace(pattern, lambda m: re.search(pattern, old, re.S)[0], html)
    return html


def notice_text(lang):
    """The notice as plain text for the search index, from the Quarto source."""
    text = (ROOT / lang / 'about.qmd').read_text().split('# Privacy notice\n\n' if lang == 'en' else '# Datenschutzhinweis\n\n')[1].strip()
    text = re.sub(r'\[([^]]+)\]\([^)]+\)', r'\1', text).replace('**', '').replace('\n\n', '\n')
    return re.sub(r'"([^"]+)"', r'“\1”', text)  # as Quarto writes them


def home_page(html):
    """Item 2 of the home page without its sentence on a note about privacy, also in the source dialog."""
    html = navigation.replace(r' See <a href="\./results\.html">survey results</a> for a note on privacy\.|'
                              r' Bei den <a href="\./results\.html">Umfrageergebnissen</a> finden Sie einen Hinweis zum Datenschutz\.', '', html)
    return navigation.replace(r' (?:See|Bei den) <span class="co">\[</span><span class="ot">(?:survey results|Umfrageergebnissen)</span>'
                              r'<span class="co">\]\(results\.qmd\)</span> (?:for a note on privacy|finden Sie einen Hinweis zum Datenschutz)\.', '', html)


def without_link(html):
    return re.sub(r'<a href="/[^"]+\.md">Markdown</a>\n', '', html)


def build(out):
    table = load()
    prior = collection.published() | navigation.contents(HISTORY)
    files, listing = {}, prior['llms.txt'].decode()
    data = json.loads((reading.DATA / 'events.json').read_bytes())
    with tempfile.TemporaryDirectory() as work:
        reading.render(Path(work), data)
        development = {lang: reading.page(Path(work), 'development', lang, data) for lang, _ in collection.LANGUAGES}
    for lang, prefix in collection.LANGUAGES:
        rows = json.loads(prior[prefix + 'search.json'])

        def put(name, own):
            """New search entries take the place of the old ones of the same page."""
            place = next(i for i, row in enumerate(rows) if row['href'].split('#')[0] == name + '.html')
            rows[:] = [row for row in rows if row['href'].split('#')[0] != name + '.html']
            rows[place:place] = own

        path = prefix + 'results'
        files[path + '.html'] = results_page(prior[path + '.html'].decode(), table, lang)
        files[path + '.md'] = results_copy(files[path + '.html'], table, lang, f'{reading.SITE}{path}.html')
        put('results', results_rows(table, lang))
        listing = navigation.replace(r'- \[[^]\n]+\]\(' + re.escape(f'{reading.SITE}{path}.md') + r'\)',
                                     f'- [{T[lang]["title"]}]({reading.SITE}{path}.md)', listing)

        path = prefix + 'about'
        files[path + '.html'] = original_notice(prior[path + '.html'].decode(), (SETTINGS / (path + '.html')).read_text())
        files[path + '.md'] = reading.companion(without_link(files[path + '.html']), path)[1]
        row, = [row for row in rows if row['href'] == 'about.html']
        row['text'] = navigation.replace(r'(\n(?:Privacy notice|Datenschutzhinweis)\n).*?(?=\n{3})', lambda m: m[1] + notice_text(lang), row['text'])

        path = prefix + 'index'
        files[path + '.html'] = home_page(prior[path + '.html'].decode())
        files[path + '.md'] = navigation.replace(r'(?<=\.) (?:See|Bei den) \[[^]]+\]\([^)]+/results\.html\) [^\n]+', '', prior[path + '.md'].decode())

        path = prefix + 'development'
        html = development[lang]
        files[path + '.md'] = reading.companion(html, path)[1]
        own = []
        navigation.index_reading(html, 'development', own)
        put('development', own)
        home = (SETTINGS / prefix / 'index.html').read_text()
        files[path + '.html'] = navigation.menu(navigation.shared(html, home, lang == 'de'), 'development', lang == 'de')
        files[prefix + 'search.json'] = json.dumps(rows, indent=2, ensure_ascii=False) + '\n'
    for path in ('survey-concept.md', 'survey-presentation.md'):
        files[path] = navigation.replace('; results withdrawn', '', prior[path].decode())
    files['llms.txt'] = listing.replace('; results withdrawn', '')
    files = {path: text.encode() for path, text in files.items()}
    require(files.keys() <= prior.keys(), 'Only replacements')
    changed = {path: data for path, data in files.items() if prior[path] != data}
    meta = dict(baseDeploy=BASE, delete={}, replace={'/' + path: deploy.file_digest(prior[path]) for path in changed})
    out.mkdir()
    for path, data in changed.items():
        (out / path).parent.mkdir(exist_ok=True)
        (out / path).write_bytes(data)
    (out / deploy.OVERLAY_METADATA).write_text(json.dumps(meta, indent=2, sort_keys=True) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('count').add_argument('answers', type=Path, help='private file outside the repository')
    commands.add_parser('pages')
    commands.add_parser('build').add_argument('output', type=Path, help='new directory')
    args = parser.parse_args()
    if args.command == 'count':
        require(not args.answers.resolve().is_relative_to(ROOT), 'The answers must stay outside the repository')
        DATA.write_text(json.dumps(tabulate(json.loads(args.answers.read_bytes())), indent=2) + '\n')
    elif args.command == 'pages':
        for lang, _ in collection.LANGUAGES:
            (ROOT / lang / 'results.qmd').write_text(source(load(), lang))
    else:
        build(args.output)


if __name__ == '__main__':
    main()
