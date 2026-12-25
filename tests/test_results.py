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
from tools import collection, deploy as d, navigation, results as r

RELEASE = d.ROOT / 'releases/2026-12-25-results'
HISTORY = d.ROOT / 'releases/2026-12-25-history-library'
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
    return [person(a, s, f) for a in answers for s in r.GROUPS['sex'] for f in r.GROUPS['ai_familiarity'] for _ in range(2)]


class RuleTest(unittest.TestCase):
    def test_published_table_follows_the_rule(self):
        table = json.loads(r.DATA.read_bytes())
        r.check(table)
        rows = [row for groups in table['groups'].values() for row in groups.values()]
        self.assertGreaterEqual(min(map(sum, rows)), 3)
        self.assertGreaterEqual(min(table['overall']), 3)
        self.assertGreaterEqual(min(sum(n > 0 for n in row) for row in rows), 2)

    def test_tables_that_say_too_much_are_refused(self):
        good = {'year': 2025, 'participants': 16, 'overall': [4, 4, 4, 4],
                'groups': {'sex': {'female': [2, 2, 2, 2], 'male': [2, 2, 2, 2]}, 'ai_familiarity': {'3_moderately': [2, 2, 2, 2], '4_very': [2, 2, 2, 2]}}}
        r.check(good)
        for reason, change in {
                'Group too small': {'groups': good['groups'] | {'sex': {'female': [3, 3, 4, 4], 'male': [1, 1, 0, 0]}}},
                'same answer': {'groups': good['groups'] | {'sex': {'female': [0, 4, 4, 4], 'male': [4, 0, 0, 0]}}},
                'Too few people gave': {'overall': [2, 6, 4, 4]},
                'does not add up': {'groups': good['groups'] | {'sex': {'female': [2, 2, 2, 2], 'male': [2, 2, 2, 1]}}},
                'Wrong total': {'participants': 17},
                'charts together': {'groups': {'sex': {'female': [4, 4, 0, 1], 'male': [0, 0, 4, 3]},
                                               'ai_familiarity': {'3_moderately': [1, 0, 4, 0], '4_very': [3, 4, 0, 4]}}},
                'Unexpected group': {'groups': good['groups'] | {'sex': {'female': [2, 2, 2, 2], 'diverse': [2, 2, 2, 2]}}},
                'Unexpected chart': {'groups': good['groups'] | {'profession': good['groups']['sex']}}}.items():
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                r.check(copy.deepcopy(good) | change)
        with self.assertRaisesRegex(ValueError, 'Unexpected chart'):
            r.check(good | {'rows': []})

    def test_count_gives_only_the_table(self):
        table = r.tabulate([p | {'reasoning': 'Invented text', 'client.fid': 'x'} for p in crowd()])
        self.assertEqual(table, {'year': 2025, 'participants': 40, 'overall': [16, 8, 8, 8], 'groups': {
            chart: {group: [8, 4, 4, 4] for group in groups} for chart, groups in r.GROUPS.items()}})

    def test_count_refuses_an_answer_that_a_reader_can_work_out(self):
        self.assertEqual(r.certain([(('a', 'x'), 'yes'), (('a', 'x'), 'no'), (('b', 'x'), 'yes'), (('b', 'x'), 'no')]), 0)
        self.assertEqual(r.certain([(('a', 'x'), 'yes'), (('a', 'x'), 'yes'), (('b', 'x'), 'yes'), (('b', 'x'), 'no')]), 2)
        # Everybody in one group gave the same answer.
        with self.assertRaisesRegex(ValueError, 'learns an answer'):
            r.tabulate([person('unsure', 'male')] * 4 + [p for p in crowd() if p['sex'] == 'female'])
        # Two kinds of answer among the men, but one of them is alone with his: he knows what the others said.
        with self.assertRaisesRegex(ValueError, 'learns an answer'):
            r.tabulate([person('no', 'male')] + [person('unsure', 'male')] * 3 + [p for p in crowd() if p['sex'] == 'female'])

    def test_errors_do_not_show_an_answer(self):
        for bad in (person('secret value'), person('no', sex='secret value')):
            with self.assertRaises(ValueError) as caught:
                r.tabulate(crowd() + [bad])
            self.assertEqual(str(caught.exception), 'Unexpected value')
        run = subprocess.run(['python3', '-m', 'tools.results', 'count', 'data/survey-2025.json'], cwd=d.ROOT, capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('must stay outside the repository', run.stderr)


class PageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = r.load()
        cls.pages = {lang: (RELEASE / f'{prefix}results.html').read_text() for lang, prefix in LANGUAGES.items()}
        cls.main = {lang: re.search('<main .*</main>', page, re.S)[0] for lang, page in cls.pages.items()}

    def test_same_sources_same_bytes_as_the_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            r.build(Path(tmp) / 'out')
            self.assertTrue(tree(Path(tmp) / 'out') == tree(RELEASE))

    def test_page_has_the_headings_one_line_and_the_charts(self):
        for lang, main in self.main.items():
            t = r.T[lang]
            charts = re.findall('<svg .*?</svg>', main, re.S)
            self.assertEqual(len(charts), 3)
            rest = re.sub('<svg .*?</svg>|<aside id="chat-notice".*?</aside>', '', main, flags=re.S)
            self.assertEqual([unescape(s) for s in re.findall('>([^<>]+)<', rest) if s.strip()],
                             ['Markdown', t['title'], f'2025 · 16 {t["people"]}', t['question'], *t['charts'].values()])
            for name, svg in zip(t['charts'], charts):
                self.assertEqual(svg, r.svg(self.table, name, lang))
                self.assertLessEqual(set(re.findall(r'<(\w+)', svg)), {'svg', 'rect', 'text'})
                self.assertNotRegex(svg, r'href|url\(|\son\w+=|<!--')
                label = unescape(re.search('role="img" aria-label="([^"]+)"', svg)[1])
                for line in r.lines(self.table, name, lang):
                    self.assertIn(line, label)
                # the drawn bars, read back: width in percent of all participants, number and colour
                found = re.findall(r'width="([\d.]+)%" height="30" fill="(#\w+)" stroke="#adafae"/><text [^>]+>(\d+)<', svg)
                rows = [self.table['overall']] if name == 'overall' else self.table['groups'][name].values()
                self.assertEqual(sorted((c, int(n)) for _, c, n in found),
                                 sorted((r.COLORS[a][0], n) for row in rows for a, n in zip(r.ANSWERS, row) if n))
                for width, _, n in found:
                    self.assertAlmostEqual(float(width), 100 * int(n) / 16)

    def test_every_form_has_the_same_counts_and_nothing_more(self):
        for lang, prefix in LANGUAGES.items():
            text = (RELEASE / f'{prefix}results.md').read_text()
            rows = [row for row in json.loads((RELEASE / f'{prefix}search.json').read_text()) if row['href'].startswith('results.html')]
            self.assertEqual([row['href'] for row in rows], ['results.html', *(f'results.html#{chart}' for chart in r.T[lang]['charts'])])
            for chart, row in zip(r.T[lang]['charts'], rows[1:]):
                self.assertIn(f'<section id="{chart}"', self.main[lang])
                self.assertEqual(row['text'].split('\n'), r.lines(self.table, chart, lang))
                self.assertIn('\n'.join('- ' + line for line in r.lines(self.table, chart, lang)), text)
            self.assertEqual((d.ROOT / lang / 'results.qmd').read_text(), r.source(self.table, lang))
            words = '\n'.join([self.main[lang], text, json.dumps(rows, ensure_ascii=False), (d.ROOT / lang / 'results.qmd').read_text()])
            self.assertNotRegex(words, r'(?i)anonym|privacy|datenschutz|privatsph|withdr|zurückge|merged|zusammengefasst|omitted|left out|fehl|'
                                       r'national|staatsang|profession|beruf|\bage\b|alter\b|education|bildung')

    def test_no_single_answer_or_id_in_public_files(self):
        files = [r.DATA, *d.ROOT.glob('*/results.qmd'), *(p for p in RELEASE.rglob('*') if p.is_file())]
        for file in files:
            text = file.read_text()
            for token in ('yes_already', 'yes_future', 'ai_can_be_conscious', 'measure_consciousness', 'ai_declare_rights', 'surveySubmissions',
                          'client.fid', 'client_id', 'aaFid', 'server.date', 'age_band'):
                self.assertNotIn(token, text, file.name)
            self.assertNotRegex(text, r'(?i)[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', file.name)
        self.assertEqual(json.loads(r.DATA.read_bytes()).keys(), {'year', 'participants', 'overall', 'groups'})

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
        files, info = d.overlay(RELEASE, r.BASE, live())
        self.assertEqual((len(files), info['delete'], 'add' in info), (21, {}, False))
        prior = collection.published() | navigation.contents(HISTORY)
        self.assertEqual(info['replace'], {path: d.file_digest(prior[path[1:]]) for path in files})
        with self.assertRaisesRegex(d.Refusal, 'wrong base'):
            d.overlay(RELEASE, d.COLLECTION_BASE, live())
        self.assertEqual(scan(RELEASE, [f for f in RELEASE.rglob('*') if f.suffix == '.html']), {})

    def test_without_the_approval_or_with_one_changed_byte_it_is_refused(self):
        with patch.dict(d.REVIEWED_FILES):
            del d.REVIEWED_FILES[r.BASE]
            with self.assertRaisesRegex(d.Refusal, 'Unreviewed HTML'):
                d.overlay(RELEASE, r.BASE, live())
        root = self.folder()
        for path in ('results.html', 'about.html', 'index.html'):
            for prefix in LANGUAGES.values():
                file = root / prefix / path
                data = file.read_bytes()
                file.write_bytes(data + b'\n')
                with self.subTest(path=prefix + path), self.assertRaisesRegex(d.Refusal, 'Unreviewed HTML'):
                    d.overlay(root, r.BASE, live())
                file.write_bytes(data)
        d.overlay(root, r.BASE, live())

    def test_no_live_text_speaks_of_withdrawn_results(self):
        site = collection.published() | navigation.contents(HISTORY) | navigation.contents(RELEASE)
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
