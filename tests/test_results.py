"""Survey results: what the charts may say, the pages and the release. All people in these tests are invented."""

import copy
from html import escape, unescape
from html.parser import HTMLParser
import itertools
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tests import earlier_words
from tests.earlier_shells import setUpModule, tearDownModule  # unittest calls them
from tests.test_collection import inventory as before, tree
from tests.test_foreign import scan
from tools import deploy as d, library_page, navigation, results as r

RELEASE = d.ROOT / 'releases/2026-12-26-floating'
LITERATURE = d.ROOT / 'releases/2026-12-27-literature'  # the pages of today, with the sentence on small groups
PROJECTS = d.ROOT / 'releases/2026-12-27-projects'
RINGS = d.ROOT / 'releases/2026-12-26-rings'
BARS = d.ROOT / 'releases/2026-12-25-results'  # the release before, with bars instead of rings
HISTORY = d.ROOT / 'releases/2026-12-25-history-library'
CONFIGURATION = d.ROOT / 'configuration/survey-2025.json'
SURVEY = r.Survey(CONFIGURATION)
BASE = SURVEY.release['baseDeploy']
LANGUAGES = {'en': '', 'de': 'de/'}
SMALL = {'en': 'Groups by sex or AI familiarity with fewer than 3 people are not shown.',
         'de': 'Gruppen nach Geschlecht oder KI-Vertrautheit mit weniger als 3 Menschen werden nicht gezeigt.'}


def spec(root):
    return json.loads((root / d.OVERLAY_METADATA).read_bytes())


def live(release=RELEASE):
    """The published paths before a release, as far as it needs them."""
    new = {path: d.file_digest((HISTORY / path[1:]).read_bytes()) for path in d.COLLECTION_CHANGES | d.COLLECTION_FILES.keys()}
    files = before() | new | spec(BARS)['replace']
    for older in (BARS, RINGS, RELEASE):
        if older == release:
            break
        files |= {path: d.file_digest((older / path[1:]).read_bytes()) for path in spec(older)['replace']}
    return files | spec(release)['replace']


def person(answer, sex='female', familiarity='3_moderately', **more):
    return {'ai_can_be_conscious': answer, 'sex': sex, 'ai_familiarity': familiarity, 'server.date': '2025-01-01'} | more


def crowd(answers=('yes_already', 'yes_future', 'only_bio', 'unsure', 'no')):
    return [person(a, s, f) for a in answers for s in SURVEY.groups['sex'] for f in SURVEY.groups['ai_familiarity'] for _ in range(2)]


def row(*counts):
    return dict(zip(SURVEY.merged, counts, strict=True))


def table(sex=((2, 2, 2, 2), (2, 2, 2, 2)), familiarity=((2, 2, 2, 2), (2, 2, 2, 2)), overall=(1, 3, 4, 4, 4), participants=16):
    return {'year': 2025, 'participants': participants, 'overall': dict(zip(SURVEY.answers, overall, strict=True)),
            'groups': {'sex': dict(zip(('female', 'male'), (row(*n) for n in sex))),
                       'ai_familiarity': dict(zip(('3_moderately', '4_very'), (row(*n) for n in familiarity)))}}


class RuleTest(unittest.TestCase):
    def test_published_table_follows_the_rule(self):
        published = json.loads(SURVEY.counts.read_bytes())
        SURVEY.check(published)
        rows = [row for groups in published['groups'].values() for row in groups.values()]
        self.assertEqual(list(published['groups']), ['sex', 'ai_familiarity'])
        self.assertEqual(list(published['overall']), ['yes_already', 'yes_future', 'only_bio', 'unsure', 'no'])
        for row in rows:
            self.assertEqual(list(row), ['yes', 'only_bio', 'unsure', 'no'])
            self.assertGreaterEqual(sum(row.values()), 3)
            self.assertGreaterEqual(sum(n > 0 for n in row.values()), 2)
        for answer in rows[0]:
            self.assertGreaterEqual(rows[0][answer] + rows[1][answer], 3)

    def test_tables_that_say_too_much_are_refused(self):
        SURVEY.check(table())  # one person alone with an answer in the overall chart is fine
        separate = table()
        for groups in separate['groups'].values():
            for name, yes in zip(groups, ((1, 1), (0, 2))):
                groups[name] = dict(zip(SURVEY.answers, (*yes, 2, 2, 2)))
        half = table()
        half['groups']['sex'] = separate['groups']['sex']
        other = table()
        other['groups']['sex']['diverse'] = other['groups']['sex'].pop('male')
        more = table()
        more['groups']['profession'] = more['groups']['sex']
        merged = table()
        merged['overall'] = row(4, 4, 4, 4)
        for reason, bad in (('Unexpected answer in a chart by group', separate), ('Unexpected answer in a chart by group', half),
                            ('Unexpected answer in the overall chart', merged), ('Unexpected group', other), ('Unexpected chart', more),
                            ('Unexpected chart', table() | {'rows': []}),
                            ('Group too small', table(sex=((3, 3, 4, 4), (1, 1, 0, 0)))),
                            ('same answer', table(sex=((0, 4, 4, 4), (4, 0, 0, 0)))),
                            ('Too few people gave', table(overall=(1, 1, 6, 4, 4))),
                            ('does not add up', table(sex=((2, 2, 2, 2), (2, 2, 2, 1)))),
                            ('Wrong total', table(participants=17)),
                            *(('year must be a whole number', table() | {'year': year}) for year in ('2025', 2025.0, True, None, '<b>')),
                            ('charts together', table(sex=((4, 4, 0, 1), (0, 0, 4, 3)), familiarity=((1, 0, 4, 0), (3, 4, 0, 4))))):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                SURVEY.check(bad)

    def test_separate_answers_by_group_cannot_be_configured(self):
        """With the real shape of the counts, one person alone with an answer, the rule stops charts with all five answers."""
        with tempfile.TemporaryDirectory() as tmp:
            data = json.loads(CONFIGURATION.read_text())
            data['merged'] = [entry | {'of': [entry['id']]} for entry in data['answers']]
            for texts in data['languages'].values():
                texts['merged'] = texts['answers']
            shutil.copy(CONFIGURATION.parent / data['$schema'], tmp)
            file = Path(tmp) / 'other.json'
            file.write_text(json.dumps(data))
            five = r.Survey(file)
            people = [person('yes_already')] + [p for p in crowd() if p['ai_can_be_conscious'] != 'yes_already']
            SURVEY.tabulate(people)
            with self.assertRaisesRegex(ValueError, 'Too few people gave'):
                five.tabulate(people)

    def test_count_gives_only_the_table(self):
        counted = SURVEY.tabulate([p | {'reasoning': 'Invented text', 'client.fid': 'x'} for p in crowd()])
        self.assertEqual(counted, {'year': 2025, 'participants': 40, 'overall': dict.fromkeys(SURVEY.answers, 8), 'groups': {
            chart: {group: row(8, 4, 4, 4) for group in groups} for chart, groups in SURVEY.groups.items()}})

    def test_count_refuses_an_answer_that_a_reader_can_work_out(self):
        a, b = ('a', 'x'), ('b', 'x')
        self.assertEqual(SURVEY.certain([(a, 'yes_future'), (a, 'no'), (b, 'yes_future'), (b, 'no')]), 0)
        self.assertEqual(SURVEY.certain([(a, 'yes_future'), (a, 'yes_future'), (b, 'yes_future'), (b, 'no')]), 2)
        # The two forms of yes are one answer by group: who said which stays open, that all of group a said yes does not.
        self.assertEqual(SURVEY.certain([(a, 'yes_already'), (a, 'yes_future'), (b, 'yes_future'), (b, 'no')]), 2)
        self.assertEqual(SURVEY.certain([(a, 'yes_already'), (a, 'no'), (b, 'yes_future'), (b, 'no')]), 0)
        # Everybody in one group gave the same answer.
        with self.assertRaisesRegex(ValueError, 'learns an answer'):
            SURVEY.tabulate([person('unsure', 'male')] * 4 + [p for p in crowd() if p['sex'] == 'female'])
        # Two kinds of answer among the men, but one of them is alone with his: he knows what the others said.
        with self.assertRaisesRegex(ValueError, 'learns an answer'):
            SURVEY.tabulate([person('no', 'male')] + [person('unsure', 'male')] * 3 + [p for p in crowd() if p['sex'] == 'female'])

    def test_errors_do_not_show_an_answer(self):
        for bad in (person('secret value'), person('no', sex='secret value')):
            with self.assertRaises(ValueError) as caught:
                SURVEY.tabulate(crowd() + [bad])
            self.assertEqual(str(caught.exception), 'Unexpected value')
        run = subprocess.run(['python3', '-m', 'tools.results', CONFIGURATION, 'count', SURVEY.counts], cwd=d.ROOT, capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('must stay outside the repository', run.stderr)

    def test_missing_text_is_refused_by_name(self):
        for chart in ('answers', 'merged', 'charts', 'groups'):
            with tempfile.TemporaryDirectory() as tmp:
                data = json.loads(CONFIGURATION.read_text())
                data['languages']['de'][chart].popitem()
                shutil.copy(CONFIGURATION.parent / data['$schema'], tmp)
                (Path(tmp) / 'other.json').write_text(json.dumps(data))
                with self.subTest(chart=chart), self.assertRaisesRegex(ValueError, rf'languages\.de\.{chart}'):
                    r.Survey(Path(tmp) / 'other.json')


class PageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shown = r.Pages(SURVEY)
        cls.table = cls.shown.table
        cls.pages = {lang: (LITERATURE / f'{prefix}results.html').read_text() for lang, prefix in LANGUAGES.items()}
        cls.main = {lang: re.search('<main .*</main>', page, re.S)[0] for lang, page in cls.pages.items()}

    def test_same_sources_same_bytes_as_the_release(self):
        """The release before the sentence on small groups, the corrected literature and the projects page."""
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                r.collection, 'pages', lambda lang, prefix, prior: r.collection.pages_with(lang, prefix, prior, include_earlier=True)), patch.object(
                r.Pages, 'facts', lambda shown, lang: [shown.count_line(lang)]), patch.object(library_page, 'DATA', Path(tmp) / 'library'), patch.object(
                library_page, 'T', earlier_words.introduction(library_page.T)):
            shutil.copytree(d.ROOT / 'data/library', library_page.DATA)
            earlier_words.library(library_page.DATA / 'works.json')
            r.build(SURVEY, Path(tmp) / 'out')
            self.assertTrue(tree(Path(tmp) / 'out') == tree(RELEASE))

    def test_page_has_the_headings_one_line_and_the_rings(self):
        for lang, main in self.main.items():
            t = SURVEY.languages[lang]
            self.assertIn(self.shown.rings(lang), main)
            rest = re.sub('<svg .*?</svg>|<aside id="chat-notice".*?</aside>|<style>.*?</style>|<script>.*?</script>', '', main, flags=re.S)
            overall, *groups = t['charts'].items()
            words = ['Markdown', t['title'], f'2025 · 16 {t["role"]}', SMALL[lang], t['question'], overall[1], *t['answers'].values()]
            for chart, heading in groups:
                words += [heading, *t['groups'][chart].values()]
            self.assertEqual([unescape(s) for s in re.findall('>([^<>]+)<', rest) if s.strip()], words)
            # The anchors from before.
            self.assertEqual(re.findall('<section id="([a-z_]+)" class="level2">', main), ['overall', 'sex', 'ai_familiarity'])

    def test_every_ring_shows_the_published_counts(self):
        colors = {'yes_already': '#a5d6a7', 'yes_future': '#66bb6a', 'yes': '#66bb6a', 'only_bio': '#777777', 'unsure': '#b22222', 'no': '#660000'}
        texts = {'yes_already': '#000000', 'yes_future': '#000000', 'yes': '#000000', 'only_bio': '#000000', 'unsure': '#ffffff', 'no': '#ffffff'}
        places = {'yes_already': '1', 'yes_future': '2', 'yes': '1 2', 'only_bio': '3', 'unsure': '4', 'no': '5'}
        rows = [self.table['overall'], *(row for groups in self.table['groups'].values() for row in groups.values())]
        for lang, main in self.main.items():
            t = SURVEY.languages[lang]
            rings = re.findall('<svg class="aa-ring".*?</svg>', main, re.S)
            lines = [line for chart in t['charts'] for line in ([' '.join(self.shown.lines(chart, lang))] if chart == 'overall' else self.shown.lines(chart, lang))]
            self.assertEqual((len(rings), len(lines)), (5, 5))
            for svg, row, line in zip(rings, rows, lines):
                self.assertLessEqual(set(re.findall(r'<(\w+)', svg)), {'svg', 'g', 'title', 'path', 'text'})
                self.assertNotRegex(svg, r'href|url\(|\son\w+=|<!--|style=')
                label = unescape(re.search('role="img" aria-label="([^"]+)"', svg)[1])
                self.assertEqual(re.findall(r'\w+', label.removeprefix(t['charts']['overall'].lstrip('…'))), re.findall(r'\w+', line))
                self.assertEqual(re.findall(r'fill="currentColor">([^<]+)<', svg), [str(sum(row.values())), t['kind']])
                # the drawn parts, read back: answer, name, angle, colour and number
                found = re.findall(r'<g data-answers="([\d ]+)"><title>([^<]+)</title><path d="M([\d.]+) ([\d.]+)A(\d+) \d+ 0 ([01]) 1 ([\d.]+) ([\d.]+)L[^"]+" fill="(#\w+)"/>'
                                   r'<text [^>]*fill="(#\w+)">(\d+)</text></g>', svg)
                names = t['answers'] | t['merged']
                answers = [a for a, n in row.items() if n]
                self.assertEqual([(f[0], unescape(f[1]), f[8], f[9], f[10]) for f in found],
                                 [(places[a], f'{names[a]}: {row[a]}', colors[a], texts[a], str(row[a])) for a in answers])
                middle = int(re.search(r'viewBox="0 0 (\d+) ', svg)[1]) / 2
                turn = lambda x, y: math.atan2(float(x) - middle, middle - float(y)) / math.tau % 1
                start = 0
                for f, a in zip(found, answers):
                    share = row[a] / sum(row.values())
                    self.assertAlmostEqual((turn(*f[2:4]) - start + .5) % 1, .5, 3)
                    self.assertAlmostEqual((turn(*f[6:8]) - start - share + .5) % 1, .5, 3)
                    self.assertEqual(f[5], str(int(share > .5)))
                    start += share
                self.assertAlmostEqual(start, 1)

    def test_every_text_of_the_configuration_is_escaped(self):
        """The page with markup in each text is the page with plain texts, and the same characters escaped."""
        special = '<b>&"\''

        def written(end):
            shown, number = r.Pages(r.Survey(CONFIGURATION)), itertools.count()
            word = lambda: f'QX{next(number)}Z{end}'
            fill = lambda value: {key: fill(v) for key, v in value.items()} if isinstance(value, dict) else word()
            for t in shown.languages.values():
                for key in ('title', 'role', 'kind', 'question', 'charts', 'answers', 'merged', 'groups'):
                    t[key] = fill(t[key])
                t['share'] = word() + '{n}/{all}'
                t['smallGroups'] = word() + '{smallest}'
            return next(number), {lang: (shown.source(lang), shown.results_page(self.pages[lang], lang)) for lang in LANGUAGES}

        count, plain = written('')
        _, marked = written(special)
        for lang in LANGUAGES:
            for before, after in zip(plain[lang], marked[lang]):
                self.assertNotIn('<b>', after)
                self.assertEqual(after, re.sub(r'QX\d+Z', lambda m: m[0] + escape(special), before))
        for page in range(2):  # each text is on the page and in the Quarto source
            self.assertEqual({int(n) for lang in LANGUAGES for n in re.findall(r'QX(\d+)Z', plain[lang][page])}, set(range(count)))
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'marked.qmd').write_text(marked['de'][0])
            subprocess.run(['quarto', 'render', 'marked.qmd', '--to', 'html', '--quiet'], cwd=tmp, check=True, capture_output=True)
            html = (Path(tmp) / 'marked.html').read_text()
            tags = []
            parser = HTMLParser()  # Quarto writes "<" inside an attribute as it is, so look for elements
            parser.handle_starttag = lambda tag, attrs: tags.append(tag)
            parser.feed(html)
            self.assertIn('figcaption', tags)
            self.assertNotIn('b', tags)
            for tag in ('h1 class="title"', 'h1', 'p', 'h2[^>]*', 'figcaption'):
                self.assertRegex(html, rf'<{tag}>[^<]*QX\d+Z&lt;b&gt;&amp;')

    def test_role_and_kind_are_two_settings(self):
        """The role is in the line with the year, the kind in the rings. Each can change alone, without the code."""
        for lang in LANGUAGES:
            shown = r.Pages(r.Survey(CONFIGURATION))
            line, rings, texts = shown.count_line(lang), shown.rings(lang), shown.languages[lang]
            kind = f'>{texts["kind"]}</text>'
            self.assertEqual(rings.count(kind), 5)
            texts['kind'] = 'Other kind'
            self.assertEqual((shown.count_line(lang), shown.rings(lang)), (line, rings.replace(kind, '>Other kind</text>')))
            before = shown.rings(lang)
            texts['role'] = 'Other role'
            self.assertEqual((shown.count_line(lang), shown.rings(lang)), ('2025 · 16 Other role', before))

    def test_the_sentence_on_small_groups_has_the_number_of_the_rule(self):
        for lang in LANGUAGES:
            shown = r.Pages(r.Survey(CONFIGURATION))
            self.assertEqual(shown.facts(lang), [shown.count_line(lang), SMALL[lang]])
            shown.survey.smallest = 4
            self.assertEqual(shown.facts(lang)[1], SMALL[lang].replace('3', '4'))

    def test_highlight_shows_only_the_published_counts_by_group(self):
        """The highlight joins the two forms of yes, as the rings by group do, and never crosses two characteristics."""
        for lang, main in self.main.items():
            t = SURVEY.languages[lang]
            shown = [unescape(text).replace('\N{NO-BREAK SPACE}', ' ') for text in re.findall('data-counts="([^"]+)"', main)]
            words = {'en': 'of', 'de': 'von'}[lang]
            for text, answer in zip(shown, SURVEY.answers, strict=True):
                merged = SURVEY.merge[answer]
                self.assertEqual(text.split('\n'), [t['merged'][merged] + ':'] + [
                    ' · '.join(f'{t["groups"][chart][g]} {row[merged]} {words} {sum(row.values())}' for g, row in groups.items())
                    for chart, groups in self.table['groups'].items()])
            self.assertEqual(shown[0], shown[1])

    def test_script_and_style_are_part_of_the_page_and_load_nothing(self):
        for main in self.main.values():
            script, = re.findall('<script>\n(.*?)</script>', main, re.S)
            style, = re.findall('<style>\n(.*?)</style>', main, re.S)
            self.assertEqual(script, (d.ROOT / 'assets/rings.js').read_text())
            self.assertNotRegex(script, r'fetch|import|http|innerHTML|eval|storage|cookie|XMLHttp|src|href')
            self.assertNotRegex(style, r'\$|@import|url\(')
            self.assertNotIn('<button', main)  # only the script makes buttons

    def test_every_form_has_the_same_counts_and_nothing_more(self):
        for lang, prefix in LANGUAGES.items():
            site = navigation.contents(LITERATURE)
            text = site[f'{prefix}results.md'].decode()
            rows = [row for row in json.loads(site[f'{prefix}search.json']) if row['href'].startswith('results.html')]
            self.assertEqual([row['href'] for row in rows], ['results.html', *(f'results.html#{chart}' for chart in SURVEY.languages[lang]['charts'])])
            self.assertEqual(rows[0]['text'].split('\n'), [*self.shown.facts(lang), SURVEY.languages[lang]['question']])
            self.assertIn('\n\n'.join(self.shown.facts(lang)), text)
            for chart, row in zip(SURVEY.languages[lang]['charts'], rows[1:]):
                self.assertIn(f'<section id="{chart}"', self.main[lang])
                self.assertEqual(row['text'].split('\n'), self.shown.lines(chart, lang))
                self.assertIn('\n'.join('- ' + line for line in self.shown.lines(chart, lang)), text)
            self.assertEqual((d.ROOT / lang / 'results.qmd').read_text(), self.shown.source(lang))
            words = '\n'.join([self.main[lang], text, json.dumps(rows, ensure_ascii=False), (d.ROOT / lang / 'results.qmd').read_text()])
            self.assertNotRegex(words, r'(?i)anonym|privacy|datenschutz|privatsph|withdr|zurückge|merged|zusammengefasst|omitted|left out|fehl|'
                                       r'national|staatsang|profession|beruf|\bage\b|alter\b|education|bildung')

    def test_no_single_answer_or_id_in_public_files(self):
        files = [*d.ROOT.glob('*/results.qmd'), *(p for root in (RELEASE, LITERATURE) for p in root.rglob('*') if p.is_file())]
        for file in files:
            text = file.read_text()
            for token in ('yes_already', 'yes_future', 'ai_can_be_conscious', 'measure_consciousness', 'ai_declare_rights', 'surveySubmissions',
                          'client.fid', 'client_id', 'aaFid', 'server.date', 'age_band'):
                self.assertNotIn(token, text, file.name)
            self.assertNotRegex(text, r'(?i)[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', file.name)
        self.assertEqual(json.loads(SURVEY.counts.read_bytes()).keys(), {'year', 'participants', 'overall', 'groups'})

    def test_quarto_needs_no_code_for_the_results(self):
        self.assertEqual([p.name for p in d.ROOT.glob('[ed][ne]/*.qmd') if re.search(r'^```\{(?!=html)|^jupyter:', p.read_text(), re.M)], [])
        with tempfile.TemporaryDirectory() as tmp:
            for lang in LANGUAGES:
                shutil.copyfile(d.ROOT / lang / 'results.qmd', Path(tmp) / f'{lang}.qmd')
                subprocess.run(['quarto', 'render', f'{lang}.qmd', '--to', 'html', '--quiet'], cwd=tmp, check=True, capture_output=True)
                page = re.sub('></(?:path|rect)>', '/>', (Path(tmp) / f'{lang}.html').read_text())
                # Quarto writes these two in another way. A browser reads both the same.
                page = page.replace(' viewbox=', ' viewBox=').replace('&nbsp;', '\N{NO-BREAK SPACE}')
                for part in ('<style>\n/\\* The survey rings.*?</style>', '<svg class="aa-ring".*?</svg>', '<ul class="aa-legend">.*?</output>', '<script>\n// Highlights.*?</script>'):
                    found = re.findall(part, self.main[lang], re.S)
                    self.assertTrue(found)
                    self.assertEqual(re.findall(part, page, re.S), found)


class ReleaseTest(unittest.TestCase):
    def folder(self, release):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        shutil.copytree(release, tmp.name, dirs_exist_ok=True)
        return Path(tmp.name)

    def test_only_replacements_on_the_release_before(self):
        for release, count, earlier in ((BARS, 21, SURVEY.release['earlier'][:-2]), (RINGS, 10, SURVEY.release['earlier'][:-1]),
                                        (RELEASE, 5, SURVEY.release['earlier'])):
            with self.subTest(release=release.name):
                files, info = d.overlay(release, spec(release)['baseDeploy'], live(release))
                self.assertEqual((len(files), info['delete'], 'add' in info), (count, {}, False))
                prior = r.published({'earlier': earlier})
                self.assertEqual(info['replace'], {path: d.file_digest(prior[path[1:]]) for path in files})
                with self.assertRaisesRegex(d.Refusal, 'wrong base'):
                    d.overlay(release, d.COLLECTION_BASE, live(release))
                self.assertEqual(scan(release, [f for f in release.rglob('*') if f.suffix == '.html']), {})
        self.assertRegex((d.ROOT / 'releases/README.md').read_text(), f'is live since .* as deploy `{BASE}`')  # a recorded release

    def test_nothing_changes_but_the_charts_and_the_german_words(self):
        """tests/test_collection.py shows that the German pages were the same with the earlier words."""
        prior, new = r.published({'earlier': SURVEY.release['earlier'][:-1]}), navigation.contents(RINGS)
        self.assertEqual(new.keys(), {prefix + name for prefix in LANGUAGES.values() for name in ('results.html', 'results.md', 'search.json')}
                         | {'de/events.html', 'de/events.md', 'de/bibliography.html', 'de/bibliography.md'})
        for prefix in LANGUAGES.values():
            old, now = (re.split('<main .*</main>', files[prefix + 'results.html'].decode(), flags=re.S) for files in (prior, new))
            self.assertEqual(old, now)
            changed = ('results.html', 'events.html', 'bibliography.html') if prefix else ('results.html',)
            old, now = (json.loads(files[prefix + 'search.json']) for files in (prior, new))
            self.assertEqual([row['href'] for row in old], [row['href'] for row in now])
            for before, after in zip(old, now):
                if not before['href'].startswith(changed):
                    self.assertEqual(before, after)

    def test_only_the_ring_styles_and_six_phrases_change(self):
        prior, new = r.published(SURVEY.release), navigation.contents(RELEASE)
        self.assertEqual(new.keys(), {'results.html', 'de/results.html', 'de/bibliography.html', 'de/bibliography.md', 'de/search.json'})
        for path, data in new.items():
            old, now = prior[path].decode(), data.decode()
            if path.endswith('results.html'):
                pattern = r'<style>\s*/\* The survey rings.*?</style>'
                self.assertEqual(re.subn(pattern, '', old, flags=re.S), (re.sub(pattern, '', now, flags=re.S), 1))
            else:
                for pair, word in (('Autorinnen und Autoren', 'Autoren'), ('Sprecherinnen und Sprechern', 'Sprechern'),
                                   ('Mathematikerinnen und Mathematiker', 'Mathematiker'), ('Bewusstseinsforscherinnen und -forscher', 'Bewusstseinsforscher')):
                    old = old.replace(pair, word)
                self.assertTrue(old == now, path)

    def test_the_literature_release_has_only_the_two_pages_and_their_copies(self):
        """Built from the published bytes. The results page gets one sentence, and no count changes."""
        new, prior = tree(LITERATURE), tree(RINGS) | tree(RELEASE) | tree(PROJECTS)
        self.assertEqual(new.keys(), {prefix + name for prefix in LANGUAGES.values() for name in (
            'results.html', 'results.md', 'bibliography.html', 'bibliography.md', 'search.json')})
        shown = r.Pages(SURVEY)
        for lang, prefix in LANGUAGES.items():
            page, copy, index = (prefix + name for name in ('results.html', 'results.md', 'search.json'))
            sentence = SMALL[lang].encode()
            self.assertEqual(new[page].replace(b'<p>' + sentence + b'</p>\n', b''), prior[page])
            self.assertEqual(new[copy].replace(sentence + b'\n\n', b''), prior[copy])
            self.assertEqual(shown.results_page(prior[page].decode(), lang).encode(), new[page])
            rows, name = json.loads(prior[index]), 'bibliography'
            (label, html, text, own), = [rest for found, *rest in r.collection.pages(lang, prefix, prior) if found == name]
            self.assertTrue((html.encode(), text.encode()) == (new[f'{prefix}{name}.html'], new[f'{prefix}{name}.md']))
            r.put(rows, name, own)
            r.put(rows, 'results', shown.results_rows(lang))
            self.assertTrue(json.loads(new[index]) == rows)
            self.assertEqual([row['href'] for row in json.loads(prior[index])], [row['href'] for row in rows])

    def test_without_the_approval_or_with_one_changed_byte_it_is_refused(self):
        for release, names in ((BARS, ('results.html', 'about.html', 'index.html')), (RINGS, ('results.html', 'events.html', 'bibliography.html')),
                               (RELEASE, ('results.html', 'bibliography.html'))):
            base = spec(release)['baseDeploy']
            with patch.dict(d.REVIEWED_FILES):
                del d.REVIEWED_FILES[base]
                with self.assertRaisesRegex(d.Refusal, 'Unreviewed HTML'):
                    d.overlay(release, base, live(release))
            root = self.folder(release)
            for path in names:
                for prefix in LANGUAGES.values():
                    file = root / prefix / path
                    if not file.exists():  # only the German page is part of the release
                        continue
                    data = file.read_bytes()
                    file.write_bytes(data.replace(b'</main>', b'<p>Single answer</p></main>'))
                    with self.subTest(path=prefix + path), self.assertRaisesRegex(d.Refusal, 'Unreviewed HTML'):
                        d.overlay(root, base, live(release))
                    file.write_bytes(data)
            d.overlay(root, base, live(release))

    def test_no_live_text_speaks_of_withdrawn_results(self):
        site = r.published(SURVEY.release) | navigation.contents(RELEASE) | tree(PROJECTS) | tree(LITERATURE)
        gone = re.compile(r'(?i)results? withdrawn|withdrew the|Ergebnisse zurückgezogen|note on privacy|Hinweis zum Datenschutz|'
                          r'won’t publish results|veröffentlichen wir keine Ergebnisse|Closed: Survey results|Geschlossen: Umfrageergebnisse|#withdrawal')
        for path, data in site.items():
            if path.endswith(('.html', '.md', '.txt', '.json')):
                self.assertIsNone(gone.search(data.decode()), path)
        for prefix in LANGUAGES.values():  # what stays true, stays
            text = site[prefix + 'development.html'].decode()
            self.assertRegex(text, 'The project chat is paused|Der Projektchat pausiert')
            self.assertIn('href="survey.html"', text)


if __name__ == '__main__':
    unittest.main()
