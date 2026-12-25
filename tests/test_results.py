"""Survey results: what the charts may say, the pages and the release. All people in these tests are invented."""

import copy
from html import unescape
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tests.test_collection import inventory as before, tree
from tests.test_foreign import scan
from tools import deploy as d, navigation, results as r

RELEASE = d.ROOT / 'releases/2026-12-25-results'
HISTORY = d.ROOT / 'releases/2026-12-25-history-library'
CONFIGURATION = d.ROOT / 'configuration/survey-2025.json'
SURVEY = r.Survey(CONFIGURATION)
BASE = SURVEY.release['baseDeploy']
LANGUAGES = {'en': '', 'de': 'de/'}


def spec(root):
    return json.loads((root / d.OVERLAY_METADATA).read_bytes())


def live():
    """The published paths after the history release, as far as this release needs them."""
    new = {path: d.file_digest((HISTORY / path[1:]).read_bytes()) for path in d.COLLECTION_CHANGES | d.COLLECTION_FILES.keys()}
    return before() | new | spec(RELEASE)['replace']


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
        cls.pages = {lang: (RELEASE / f'{prefix}results.html').read_text() for lang, prefix in LANGUAGES.items()}
        cls.main = {lang: re.search('<main .*</main>', page, re.S)[0] for lang, page in cls.pages.items()}

    def test_same_sources_same_bytes_as_the_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            r.build(SURVEY, Path(tmp) / 'out')
            self.assertTrue(tree(Path(tmp) / 'out') == tree(RELEASE))

    def test_page_has_the_headings_one_line_and_the_charts(self):
        for lang, main in self.main.items():
            t = SURVEY.languages[lang]
            charts = re.findall('<svg .*?</svg>', main, re.S)
            self.assertEqual(len(charts), 3)
            rest = re.sub('<svg .*?</svg>|<aside id="chat-notice".*?</aside>', '', main, flags=re.S)
            self.assertEqual([unescape(s) for s in re.findall('>([^<>]+)<', rest) if s.strip()],
                             ['Markdown', t['title'], f'2025 · 16 {t["people"]}', t['question'], *t['charts'].values()])
            five = {'en': ['Yes, already: 1', 'Yes, in the future: 4', 'Only if biological: 3', 'Unsure: 5', 'No: 3'],
                    'de': ['Ja, bereits: 1', 'Ja, zukünftig: 4', 'Nur falls biologisch: 3', 'Unsicher: 5', 'Nein: 3']}
            self.assertEqual(self.shown.lines('overall', lang), five[lang])
            for name, svg in zip(t['charts'], charts):
                self.assertEqual(svg, self.shown.svg(name, lang))
                self.assertLessEqual(set(re.findall(r'<(\w+)', svg)), {'svg', 'rect', 'text'})
                self.assertNotRegex(svg, r'href|url\(|\son\w+=|<!--')
                label = unescape(re.search('role="img" aria-label="([^"]+)"', svg)[1])
                for line in self.shown.lines(name, lang):
                    self.assertIn(line, label)
                # the drawn bars, read back: width in percent of all participants, number and colour
                found = re.findall(r'width="([\d.]+)%" height="30" fill="(#\w+)" stroke="#adafae"/><text [^>]+>(\d+)<', svg)
                rows = [self.table['overall']] if name == 'overall' else self.table['groups'][name].values()
                colors = {'yes_already': '#a5d6a7', 'yes_future': '#66bb6a', 'yes': '#66bb6a', 'only_bio': '#777777', 'unsure': '#b22222', 'no': '#660000'}
                self.assertEqual(sorted((c, int(n)) for _, c, n in found),
                                 sorted((colors[a], n) for row in rows for a, n in row.items() if n))
                for width, _, n in found:
                    self.assertAlmostEqual(float(width), 100 * int(n) / 16)

    def test_every_form_has_the_same_counts_and_nothing_more(self):
        for lang, prefix in LANGUAGES.items():
            text = (RELEASE / f'{prefix}results.md').read_text()
            rows = [row for row in json.loads((RELEASE / f'{prefix}search.json').read_text()) if row['href'].startswith('results.html')]
            self.assertEqual([row['href'] for row in rows], ['results.html', *(f'results.html#{chart}' for chart in SURVEY.languages[lang]['charts'])])
            for chart, row in zip(SURVEY.languages[lang]['charts'], rows[1:]):
                self.assertIn(f'<section id="{chart}"', self.main[lang])
                self.assertEqual(row['text'].split('\n'), self.shown.lines(chart, lang))
                self.assertIn('\n'.join('- ' + line for line in self.shown.lines(chart, lang)), text)
            self.assertEqual((d.ROOT / lang / 'results.qmd').read_text(), self.shown.source(lang))
            words = '\n'.join([self.main[lang], text, json.dumps(rows, ensure_ascii=False), (d.ROOT / lang / 'results.qmd').read_text()])
            self.assertNotRegex(words, r'(?i)anonym|privacy|datenschutz|privatsph|withdr|zurückge|merged|zusammengefasst|omitted|left out|fehl|'
                                       r'national|staatsang|profession|beruf|\bage\b|alter\b|education|bildung')

    def test_no_single_answer_or_id_in_public_files(self):
        files = [*d.ROOT.glob('*/results.qmd'), *(p for p in RELEASE.rglob('*') if p.is_file())]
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
                self.assertEqual(re.findall('<svg role.*?</svg>', (Path(tmp) / f'{lang}.html').read_text().replace('></rect>', '/>'), re.S),
                                 re.findall('<svg role.*?</svg>', self.main[lang], re.S))


class ReleaseTest(unittest.TestCase):
    def folder(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        shutil.copytree(RELEASE, tmp.name, dirs_exist_ok=True)
        return Path(tmp.name)

    def test_only_replacements_on_the_history_release(self):
        files, info = d.overlay(RELEASE, BASE, live())
        self.assertEqual((len(files), info['delete'], 'add' in info), (21, {}, False))
        prior = r.published(SURVEY.release)
        self.assertEqual(info['replace'], {path: d.file_digest(prior[path[1:]]) for path in files})
        with self.assertRaisesRegex(d.Refusal, 'wrong base'):
            d.overlay(RELEASE, d.COLLECTION_BASE, live())
        self.assertEqual(scan(RELEASE, [f for f in RELEASE.rglob('*') if f.suffix == '.html']), {})

    def test_without_the_approval_or_with_one_changed_byte_it_is_refused(self):
        with patch.dict(d.REVIEWED_FILES):
            del d.REVIEWED_FILES[BASE]
            with self.assertRaisesRegex(d.Refusal, 'Unreviewed HTML'):
                d.overlay(RELEASE, BASE, live())
        root = self.folder()
        for path in ('results.html', 'about.html', 'index.html'):
            for prefix in LANGUAGES.values():
                file = root / prefix / path
                data = file.read_bytes()
                file.write_bytes(data + b'\n')
                with self.subTest(path=prefix + path), self.assertRaisesRegex(d.Refusal, 'Unreviewed HTML'):
                    d.overlay(root, BASE, live())
                file.write_bytes(data)
        d.overlay(root, BASE, live())

    def test_no_live_text_speaks_of_withdrawn_results(self):
        site = r.published(SURVEY.release) | navigation.contents(RELEASE)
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
