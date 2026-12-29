"""The survey of 2027: its settings, its texts, the page parts and the description for programs.

SURVEY_QUESTIONS=FILE python3 -m unittest tests.test_survey_page   # also compares every text with the approved document
"""

import copy
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

from tests import test_foreign, test_literals
from tools import settings, survey_page

ROOT = Path(__file__).resolve().parents[1]
CONFIGURATION = ROOT / 'configuration/survey-2027.json'
QUESTIONS = ROOT / 'data/survey-2027/questions.json'
# The wording is approved, last with seven shorter or clearer texts on 2026-12-29 (Telegram 19795). Whoever changes a text needs a new approval, and then this value.
APPROVED = '7ff7b6d38a320af53b5ced9116627fd512a3d28498bdd22dfaf9c300dd3faef9'
# Section 7 of the design.
DESIGN = {
    'survey': '2027-1', 'format': 1, 'keyId': 'k1', 'infoPrefix': 'alpha-auriga/survey', 'apiPath': '/api/survey/v1', 'paddedBytes': 8192,
    'reasonText': 1000, 'shortText': 60, 'store': 'survey-2027-1', 'region': 'us-east-2', 'blobRandomBits': 128, 'collectMinutes': 15,
    'passMinutes': 10, 'requestSeconds': 30, 'collectBatch': 50, 'cleanBatch': 500, 'cleanSeconds': 20, 'backupHours': 24, 'drainHours': 24,
    'holdingDays': 30, 'answerDays': 90, 'smallestGroup': 3, 'chartFrom': 15, 'rowSize': 15, 'tablesFrom': [50, 120, 300], 'oddDayLeast': 100,
    'oddDayFactor': 10, 'checkMinutes': 10, 'repeatSeconds': 60, 'permitMinutes': 60, 'failedChecks': 3, 'releaseMinutes': 30,
    'signatureSeconds': 120, 'burstLimit': 20, 'burstSeconds': 60, 'dayLimit': 40, 'counterHours': 48, 'ipv6Bits': 56, 'codeBits': 16,
    'counterTries': 5, 'dayTotal': 20000, 'totalParts': 16, 'dayAlarm': 500}
UNDECIDED = {'opens': '', 'closes': '', 'resultsDay': '', 'signatureKey': '', 'sealingKey': '', 'alarmWays': [], 'resolvers': [], 'domainNames': []}
DECIDED = {'opens': '2027-02-01T00:00:00Z', 'closes': '2027-03-01T00:00:00Z', 'resultsDay': '2027-03-15', 'signatureKey': 'A' * 43, 'sealingKey': 'B' * 1622}
CODE = ('tools/survey_page.py', 'ts/survey-2027.ts', 'assets/survey-2027.css')
SENDS = re.compile(r'fetch|XMLHttpRequest|sendBeacon|WebSocket|EventSource|RTCPeer|\bimport\s*\(|\.submit\(|requestSubmit|\bnew Image|\.src\b|location')
# The only use of the history: it takes a fragment out of the address and leaves nothing behind.
CLEAN = "history.replaceState(history.state, '', document.URL.split('#')[0])"
STORES = re.compile(r'localStorage|sessionStorage|indexedDB|cookie|caches|history\.|serviceWorker')


def changed(change):
    """The survey with other settings. A name with a dot stands for a setting of the page."""
    data = settings.read(CONFIGURATION)
    for key, value in change.items():
        place = data
        *path, last = key.split('.')
        for step in path:
            place = place[step]
        place[last] = value
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / 'survey.json'
        file.write_text(json.dumps(data | {'$schema': str(CONFIGURATION.parent / 'survey-2027.schema.json')}))
        return survey_page.Survey(file)


def edited(texts=None, lists=None, change={}):
    """The survey with other texts or lists: a function gets them and changes them."""
    load, read = settings.load, settings.read

    def other_texts(path):
        data = load(path)
        if texts and Path(path) == QUESTIONS:
            texts(data)
        return data

    def other_lists(path):
        data = read(path)
        if lists and isinstance(data, list):
            lists(Path(path).name, data)
        return data

    with mock.patch.object(survey_page.settings, 'load', other_texts), mock.patch.object(survey_page.settings, 'read', other_lists):
        return changed(change)


def pairs(value, where=''):
    """Every text with its place: {"en": …, "de": …}."""
    if isinstance(value, dict):
        if set(value) == {'en', 'de'}:
            yield where, value
        else:
            for key, item in value.items():
                yield from pairs(item, f'{where}.{key}')
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from pairs(item, f'{where}[{i}]')


class Reader(HTMLParser):
    """The text of a page part, with the elements around each piece."""
    VOID = {'input', 'br', 'meta', 'link', 'img', 'hr'}

    def __init__(self, html):
        super().__init__()
        self.stack, self.pieces, self.tags = [], [], []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs, [a for _, a in self.stack]))
        if tag not in self.VOID:
            self.stack.append((tag, attrs))

    def handle_endtag(self, tag):
        assert self.stack[-1][0] == tag, f'{tag} closes {self.stack[-1]}'
        self.stack.pop()

    def handle_data(self, data):
        self.pieces.append((data, [t for t, _ in self.stack], [a for _, a in self.stack]))

    def text(self):
        return plain(''.join(data for data, tags, _ in self.pieces if not {'script', 'style'} & set(tags)))


def plain(text):
    return re.sub(r'\s+', ' ', text).strip()


def bare(text):
    """The words of a text without the signs for bold, italics and links."""
    return plain(re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', re.sub(r'\*+', '', text)))


# ── the approved document ────────────────────────────────────────────────

def tables(text):
    """The tables of a section as lists of rows without the header."""
    for block in re.findall(r'(?:^\|.*\n)+', text + '\n', re.M):
        rows = [[cell.strip() for cell in row.strip().strip('|').split('|')] if not row.startswith('| |') else ['', *[c.strip() for c in row.strip()[3:].strip('|').split('|')]]
                for row in block.splitlines()]
        yield rows[2:]


def strong(text):
    return re.sub(r'^\*\*(.*)\*\*$', r'\1', text)


def pair(en, de):
    return {'en': strong(en), 'de': strong(de)}


def question(name, rows):
    """A question of the document in the form of questions.json, only with what the document says."""
    out = {'id': name, 'help': [], 'choices': [], 'none': []}
    for key, en, de in rows:
        key = re.sub(r' \(new\)$', '', key).strip('`')
        if key == name or not key:
            out['text'] = pair(en, de)
        elif key == 'Help':
            out['help'].append(pair(en, de))
        elif key == 'none' and en in ('No answer',):
            out['none'].append(pair(en, de))
        else:
            out['choices'].append({'id': key, 'text': pair(en, de)})
    return out


def spoken(value):
    """A question of questions.json in the same form."""
    return {key: value[key] for key in ('id', 'help', 'choices', 'none', 'text')}


def approved(path):
    text = Path(path).read_text()
    parts = {m[1]: m[2] for m in re.finditer(r'^## (\d)\.[^\n]*\n(.*?)(?=^## |\Z)', text, re.M | re.S)}
    notice = [pair(*row) for row in next(tables(parts['1']))]
    blocks = re.split(r'^### ', parts['3'], flags=re.M)
    questions = []
    for block in blocks[1:]:
        name = re.search(r'\(`(\w+)`\)', block)[1]
        rows = next(tables(block))
        questions.append(question(name, rows) if len(rows[0]) == 3 else
                         {'id': name, 'text': pair(*rows[0]), 'help': [pair(*rows[1])], 'choices': [], 'none': []})
    details = [t for t in tables(parts['4'])]
    note, human, education, ai, everybody = details
    second = list(tables(parts['5']))
    shown, asked, more = second
    two = [i for i, row in enumerate(asked) if row[0].strip('`') in ('presentation_read', 'view_changed')]
    return {'notice': notice, 'first': question('kind', next(tables(parts['2']))), 'introduction': pair(*next(tables(blocks[0]))[0]), 'questions': questions,
            'note': pair(*note[0]), 'human': human, 'education': question('education', [['', 'x', 'x'], *education]), 'ai': ai, 'everybody': everybody,
            'presentation': [pair(*row) for row in shown], 'sources': re.findall(r'^- \[\d\] (.*)$', parts['5'], re.M),
            'second': [question('presentation_read', asked[:two[1]]), question('view_changed', asked[two[1]:])],
            'readMore': pair(*more[0]), 'messages': [pair(*row) for row in next(tables(parts['6']))]}


class ConfigurationTest(unittest.TestCase):
    def test_every_setting_of_the_design(self):
        c = settings.load(CONFIGURATION)
        self.assertEqual({key: c[key] for key in DESIGN}, DESIGN)
        self.assertEqual({key: c[key] for key in UNDECIDED}, UNDECIDED)
        self.assertEqual(c['page']['state'], 'preview')

    def test_every_missing_key_is_refused_by_name(self):
        whole = settings.read(CONFIGURATION)
        schema = str(CONFIGURATION.parent / whole['$schema'])

        def places(value, path):
            if isinstance(value, dict):
                for key, item in value.items():
                    yield *path, key
                    yield from places(item, (*path, key))

        fixed = [('languages',), ('nationalityRegions',), ('groupTables',), ('sides',), ('look',), ('timeFormat',), ('results',), ('lists',)]
        count = 0
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / 'survey.json'
            for path in places(whole, ()):
                if path == ('$schema',) or any(name[0] in path[:-1] for name in fixed):
                    continue
                data = copy.deepcopy(whole) | {'$schema': schema}
                place = data
                for step in path[:-1]:
                    place = place[step]
                del place[path[-1]]
                file.write_text(json.dumps(data))
                with self.subTest(path=path), self.assertRaisesRegex(settings.ConfigurationError, rf'^Missing key: .*\.{path[-1]}$'):
                    settings.load(file)
                count += 1
        self.assertGreater(count, 60)

    def test_what_the_design_refuses(self):
        changed({'chartFrom': 15})
        for change, reason in (
                ({'chartFrom': 14}, 'chartFrom'), ({'smallestGroup': 4}, 'chartFrom'), ({'smallestGroup': 2}, 'smallestGroup'), ({'burstSeconds': 181}, 'burstSeconds'),
                ({'tablesFrom': [50, 300, 120]}, 'tablesFrom'), ({'passMinutes': 15}, 'passMinutes'), ({'dayAlarm': 20000}, 'dayAlarm'),
                ({'paddedBytes': 4096}, 'paddedBytes'), ({'permitMinutes': 10}, 'permitMinutes'), ({'extra': 1}, 'Unknown key: configuration.extra'),
                ({'apiPath': 'https://example.org/api'}, 'apiPath'), ({'opens': 'soon'}, 'opens'), ({'page.state': 'half'}, 'state'),
                ({'sides.meaning2': ['self']}, 'meaning2'), ({'sides.certainty': ['5']}, 'certainty'), ({'fineAnswers': [['yes_future'], ['no']]}, 'fineAnswers'),
                ({'groupTables.human': ['sex', 'provider']}, 'provider'), ({'nationalityRegions.asia': ['JP']}, 'nationalityRegions'),
                ({'page.results.arrived.first': ['none such']}, 'none such'),
                ({'opens': '2027-02-31T00:00:00Z'}, 'opens'), ({'closes': '2027-99-99T99:99:99Z'}, 'closes'), ({'resultsDay': '2027-02-29'}, 'resultsDay'),
                ({'ipv6Bits': 129}, 'ipv6Bits'), ({'codeBits': 257}, 'codeBits'), ({'page.languages.de.months': ['Januar'] * 13}, 'months'), ({'page.noKind': 'human'}, 'noKind'),
                ({'groupTables.human': ['sex', 'sex']}, 'groupTables')):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, reason):
                changed(change)

    def test_what_does_not_fit_together_is_refused(self):
        def german_only(name, rows):
            if name == 'countries.de.json':
                rows[0][0] = 'XX'

        def enough(texts):
            texts['enough'].append('age')

        def twice(texts):
            texts['second'][0]['id'] = 'age'
        whole = settings.read(CONFIGURATION)
        tables, results = whole['groupTables'], whole['page']['results']
        for reason, case in (
                ('groupTables must cover all', {'change': {'groupTables': {kind: tables[kind] for kind in ('ai', 'human', 'none')}}}),
                ('differ between the languages', {'lists': german_only}), ('does not exist', {'texts': enough}), ('An ID stands for two', {'texts': twice}),
                *((f'No messages for the result {name}', {'change': {'page.results': {key: said for key, said in results.items() if key != name}}}) for name in ('arrived', 'tooLong', 'unknown'))):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                edited(**case)

    def test_the_page_opens_only_with_days_and_keys(self):
        for state in ('open', 'closed'):
            changed(DECIDED | {'page.state': state})
        for key in DECIDED:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                changed(DECIDED | {'page.state': 'open', key: ''})
        with self.assertRaisesRegex(ValueError, 'resultsDay'):
            changed({'page.state': 'closed'})
        for change in ({'closes': '2027-01-31T00:00:00Z'}, {'resultsDay': '2027-03-01'}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, next(iter(change))):
                changed(DECIDED | change)


class TextTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.texts = settings.load(QUESTIONS)

    def test_both_languages_are_complete(self):
        found = list(pairs(self.texts))
        self.assertGreater(len(found), 150)
        for where, text in found:
            with self.subTest(where=where):
                self.assertTrue(text['en'].strip() and text['de'].strip())
                self.assertEqual(sorted(re.findall(r'\{\w+\}|\[[\d, ]+\]|\]\(.*?\)', text['en'])), sorted(re.findall(r'\{\w+\}|\[[\d, ]+\]|\]\(.*?\)', text['de'])))
                self.assertEqual(text['en'].count('**'), text['de'].count('**'))
                for value in text.values():
                    self.assertEqual(value, value.strip())

    def test_the_approved_texts_did_not_change(self):
        data = {key: value for key, value in self.texts.items() if key not in ('$schema', 'proposed')}
        self.assertEqual(hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest(), APPROVED)

    @unittest.skipUnless(os.environ.get('SURVEY_QUESTIONS'), 'needs the approved document: SURVEY_QUESTIONS=FILE')
    def test_every_text_is_that_of_the_approved_document(self):
        self.maxDiff = None
        want, have = approved(os.environ['SURVEY_QUESTIONS']), self.texts
        self.assertEqual([have['notice']['title'], *have['notice']['paragraphs']], want['notice'])
        self.assertEqual(spoken(have['first']), want['first'])
        self.assertEqual(have['introduction'], want['introduction'])
        self.assertEqual([spoken(q) for q in have['questions']], want['questions'])
        self.assertEqual(have['details']['note'], want['note'])
        human, ai, everybody = (group['questions'] for group in have['details']['groups'])
        line = lambda q, lang: ' · '.join(text[lang] for text in [*(c['text'] for c in q['choices']), *q['none']])
        for group, rows in ((human, want['human']), (ai, want['ai']), (everybody, want['everybody'])):
            self.assertEqual([(f'`{q["id"]}`', q['text']) for q in group], [(row[0], pair(row[1], row[2])) for row in rows])
        for q, row in [*zip(human[:2], want['human']), (ai[3], want['ai'][3]), (ai[4], want['ai'][4]), (everybody[0], want['everybody'][0])]:
            self.assertEqual(f'{line(q, "en")} / {line(q, "de")}', row[3])
        self.assertIn(f'at most {{shortText}} characters · {line(ai[0], "en")} / {line(ai[0], "de")}', want['ai'][0][3])
        for q in ai[1:3]:
            self.assertEqual([q['choices'], q['none']], [ai[0]['choices'], ai[0]['none']])
        nationality, education, profession = human[2:]
        self.assertEqual({k: v for k, v in spoken(education).items() if k != 'text'}, {k: v for k, v in want['education'].items() if k != 'text'})
        for text in ('en', 'de'):
            self.assertIn(nationality['none'][0][text], want['human'][2][3])
            self.assertIn(profession['none'][0][text], want['human'][4][3])
            self.assertIn(profession['choices'][0]['text'][text], want['human'][4][3])
        self.assertEqual([c['id'] for c in profession['choices']], ['99'])
        shown = have['presentation']
        self.assertEqual([shown['title'], shown['introduction'], *(part['text'] for part in shown['parts'])], want['presentation'])
        lines = []
        for source in shown['sources']:
            notes = [f'. {note["en"]} / {note["de"]}' for note in source['note']]
            lines.append(f'{source["text"]}, {source["address"]}{"".join(notes)}')
        self.assertEqual(lines, want['sources'])
        self.assertEqual([spoken(q) for q in have['second']], want['second'])
        self.assertEqual(have['readMore']['text'], want['readMore'])
        self.assertEqual(list(have['messages'].values()), want['messages'])

    def test_the_main_question_is_that_of_2025(self):
        main = self.texts['questions'][0]
        for lang in ('en', 'de'):
            # The form of 2025 stands in the page or, as soon as the page is closed in the source, beside it.
            old = next(text for text in (file.read_text() for file in sorted((ROOT / lang).glob('*survey*.qmd')) if '2027' not in file.name) if 'ai-consciousness-survey' in text)
            group = plain(re.search(rf'<fieldset[^>]*>(?:(?!</fieldset>).)*name="{main["id"]}".*?</fieldset>', old, re.S)[0].replace('&nbsp;', ' '))
            self.assertEqual(re.search('<legend>(.*?)</legend>', group)[1], main['text'][lang])
            self.assertEqual(re.findall(r'value="(\w+)"(?: required)?> ?(.*?)</label>', group), [(c['id'], c['text'][lang]) for c in main['choices']])

    def test_one_entry_needs_question_1_or_one_of_4_to_12(self):
        ids = [q['id'] for q in self.texts['questions']]
        self.assertEqual(len(ids), 12)
        self.assertEqual(self.texts['enough'], [ids[0], *ids[3:]])


class MarkupTest(unittest.TestCase):
    """Texts with links and marks that the approved ones do not have."""

    def more(self, text):
        def change(texts):
            texts['readMore'] = {'marks': [], 'text': {'en': text, 'de': text}}
        return edited(change).part('en').split('data-links hidden>')[1]

    def test_addresses_arrive_as_they_are(self):
        for address, shown in (('events.html?a=1&b=2', 'events.html?a=1&amp;b=2'), ('events.html#top', 'events.html#top'),
                               ('https://en.wikipedia.org/wiki/Mind_(disambiguation)', 'https://en.wikipedia.org/wiki/Mind_(disambiguation)')):
            with self.subTest(address=address):
                self.assertIn(f'(<a href="{shown}" target="_blank" rel="noopener noreferrer">A &amp; B</a>)', self.more(f'([A & B]({address}))'))
        two = self.more('[A](https://example.org/a*1) · *Title* · [B](https://example.org/b*2)')
        self.assertIn('href="https://example.org/a*1"', two)
        self.assertIn('href="https://example.org/b*2"', two)
        self.assertEqual(re.findall('<cite>(.*?)</cite>', two), ['Title'])

    def test_other_addresses_are_refused(self):
        for address in ('javascript:alert(1)', 'data:text/html,x', 'http://example.org/', '//example.org/x.html', '../secret.html', 'no-such-page.html', 'mailto:a@example.org', 'JAVASCRIPT:x', 'https://', 'a b'):
            with self.subTest(address=address), self.assertRaisesRegex(ValueError, 'address'):
                self.more(f'[A]({address})')

        def source(texts):
            texts['presentation']['sources'][0]['address'] = 'javascript:alert(1)'
        with self.assertRaisesRegex(ValueError, 'address'):
            edited(source)

    def test_a_text_cannot_leave_its_place(self):
        with self.assertRaisesRegex(ValueError, '```'):
            self.more('Text ``` <b>')
        self.assertIn('&lt;b&gt;', self.more('Text <b>'))

    def test_a_mark_can_have_any_sign(self):
        def change(texts):
            texts['marks']['in_use'] = {'en': 'C++ [*]', 'de': 'C++ [*]'}
            texts['presentation']['parts'][0] = {'marks': ['in_use'], 'text': {'en': '**One (C++ [*]).** Two', 'de': '**One (C++ [*]).** Two'}}
        self.assertIn('<strong>One <span class="mark mark-in_use">(C++ [*])</span>.</strong> Two', edited(change).part('en'))

    def test_a_number_in_a_title_is_no_source(self):
        def change(texts):
            texts['presentation']['sources'][1]['text'] = 'A [1] title'
        self.assertIn('>A [1] title, <a', edited(change).part('en'))


class FieldTest(unittest.TestCase):
    """The kind of a field is what the texts say, also in forms that the survey does not have now."""

    def test_short_and_long_fields_with_and_without_choices(self):
        def change(texts):
            questions = {q['id']: q for group in texts['details']['groups'] for q in group['questions']}
            questions['provider']['choices'] = []
            questions['model']['control'] = 'long'
        survey = edited(change, change={'reasonText': 400})
        html = survey.part('en')
        field = lambda name: re.search(rf'<fieldset id="aa-survey-{name}-group".*?</fieldset>', html, re.S)[0]
        self.assertRegex(field('provider'), '<input type="text"[^>]*maxlength="60"')
        self.assertIn('At most 60 characters.', field('provider'))
        self.assertRegex(field('model'), '<textarea[^>]*maxlength="400"')
        self.assertIn('value="unknown"', field('model'))
        self.assertNotIn('At most 60', field('model'))

    def test_a_question_without_an_answer_is_refused(self):
        def change(texts):
            texts['questions'][5]['choices'] = []
        with self.assertRaisesRegex(ValueError, 'wellbeing'):
            edited(change)

    def test_an_own_choice_takes_the_place_of_the_one_in_the_list(self):
        def change(texts):
            texts['details']['groups'][0]['questions'][2]['choices'] = [{'id': 'DE', 'text': {'en': 'Own name', 'de': 'Eigener Name'}}]
        survey, before = edited(change), survey_page.Survey(CONFIGURATION)
        for lang in ('en', 'de'):
            old, new = before.choices(before.details['nationality'], lang), survey.choices(survey.details['nationality'], lang)
            self.assertEqual([code for code, _ in new], [code for code, _ in old])
            self.assertEqual(dict(new)['DE'], {'en': 'Own name', 'de': 'Eigener Name'}[lang])

    def test_codes_stand_once_and_are_not_empty(self):
        def twice(name, rows):
            if name.startswith('countries'):
                rows.append(next(row for row in rows if row[0] == 'DE'))

        def empty(name, rows):
            if name.startswith('profession'):
                rows.append(['', 'Nothing'])
        for lists in (twice, empty):
            with self.subTest(lists=lists.__name__), self.assertRaisesRegex(ValueError, 'code'):
                edited(lists=lists)

        def choice(texts):
            texts['questions'][3]['choices'].append(texts['questions'][3]['choices'][0])
        with self.assertRaisesRegex(ValueError, 'code'):
            edited(choice)

    def test_the_regions_belong_to_the_list_of_countries(self):
        def change(texts):
            texts['details']['groups'][0]['questions'][2]['control'] = 'radio'
            texts['details']['groups'][0]['questions'][4]['control'] = 'select'
        edited(change)

    def test_the_most_answers_count_those_of_a_list(self):
        def change(texts):
            texts['questions'][5] |= {'lists': ['professions'], 'choices': []}
        with self.assertRaisesRegex(ValueError, 'chartFrom must be above 24'):
            edited(change)

    def test_the_longest_entry(self):
        survey, texts = survey_page.Survey(CONFIGURATION), settings.load(QUESTIONS)
        sign, sizes = '\0', []
        for kind in ('human', 'ai', 'none'):
            worst = lambda q, n: sign * n if n else max(survey.ids(q), key=len)
            details = {q['id']: worst(q, 60 if q['control'] == 'short' else 0) for g in texts['details']['groups'] if kind in g['of'] for q in g['questions']}
            answers = {q['id']: worst(q, 1000 if q['control'] == 'long' else 0) for q in texts['questions']}
            entry = {'id': '0' * 36, 'part': 1, 'language': 'en', 'kind': kind, 'details': details, 'answers': answers}
            sizes.append(len(json.dumps(entry, ensure_ascii=False, separators=(',', ':')).encode()))
        self.assertEqual(survey.longest_entry(), max(sizes))
        changed({'paddedBytes': max(sizes)})
        with self.assertRaisesRegex(ValueError, 'paddedBytes'):
            changed({'paddedBytes': max(sizes) - 1})

        def change(data):
            for q in data['second']:
                q['control'] = 'long'
        with self.assertRaisesRegex(ValueError, 'paddedBytes'):
            edited(change)


class PageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.survey = survey_page.Survey(CONFIGURATION)
        cls.parts = {lang: cls.survey.part(lang) for lang in ('en', 'de')}
        cls.open = changed(DECIDED | {'page.state': 'open'})

    def test_the_files_are_the_generated_ones(self):
        for lang, file in self.survey.files().items():
            self.assertEqual(file.read_text(), self.survey.file_text(lang), f'Run python3 -m tools.survey_page for {file}')

    def test_every_text_is_on_the_page(self):
        texts = settings.load(QUESTIONS)
        only_messages = {f'.messages.{key}' for key in texts['messages']} | {f'.proposed.{key}' for key in texts['proposed']}
        for survey in (self.survey, self.open):
            for lang in ('en', 'de'):
                html = survey.part(lang)
                shown = Reader(html).text()
                for where, text in pairs(texts):
                    if where not in only_messages and not where.startswith('.marks'):  # the marks have a test of their own
                        with self.subTest(where=where, lang=lang):
                            self.assertIn(bare(survey.fill(text[lang], lang)), shown)
                self.assertNotRegex(shown, r'\{\w+\}|\*\*')

    def test_every_message_reaches_the_form(self):
        texts = settings.load(QUESTIONS)
        for lang in ('en', 'de'):
            html = self.open.part(lang)
            handed = json.loads(re.search(r'<script type="application/json"[^>]*>(.*?)</script>', html, re.S)[1])
            said = json.dumps(handed, ensure_ascii=False)
            for key, text in texts['messages'].items():
                self.assertIn(json.dumps(self.open.fill(text[lang], lang, 'time'), ensure_ascii=False)[1:-1], said, key)
            results = {'arrived', 'tooLong', 'outdated', 'pause', 'network', 'survey', 'closed', 'paused', 'again', 'unknown'}
            self.assertEqual({name: set(messages) for name, messages in handed['messages'].items()}, {'first': results, 'second': results})
            first = [' '.join(m) for m in handed['messages']['first'].values()]
            self.assertEqual(len(set(first)), len(results), 'one message for each result')

    def test_the_order(self):
        texts = settings.load(QUESTIONS)
        for lang in ('en', 'de'):
            shown = Reader(self.parts[lang]).text()
            order = [texts['notice']['title'], texts['first']['text'], texts['introduction'], *(q['text'] for q in texts['questions']), texts['details']['note'],
                     *(q['text'] for group in texts['details']['groups'] for q in group['questions'])]
            places = [shown.index(self.survey.fill(text[lang], lang)) for text in order]
            self.assertEqual(places, sorted(places))
            notice = [m.start() for m in re.finditer(re.escape(texts['notice']['paragraphs'][1][lang]), shown)]
            self.assertEqual(len(notice), 2, 'before the first question and before sending')
            later = [shown.index(text[lang]) for text in (texts['presentation']['title'], texts['second'][0]['text'], texts['second'][1]['text'])]
            self.assertEqual([places[-1], notice[1], *later], sorted([places[-1], notice[1], *later]))
            self.assertLess(later[-1], shown.index(bare(texts['readMore']['text'][lang])))

    def test_the_second_part_and_the_links_are_hidden_at_first(self):
        for survey in (self.survey, self.open):
            for lang in ('en', 'de'):
                reader = Reader(survey.part(lang))
                links = [(attrs, around) for tag, attrs, around in reader.tags if tag == 'a' and not attrs['href'].startswith('#')]
                self.assertEqual(sum('timeline.html' in attrs['href'] for attrs, _ in links), 1)
                for attrs, around in links:
                    self.assertTrue(any('hidden' in a for a in around), attrs)
                    self.assertEqual((attrs['target'], attrs['rel']), ('_blank', 'noopener noreferrer'))
                more = [around for attrs, around in links if 'timeline.html' in attrs['href']][0]
                self.assertEqual(sum('hidden' in a for a in more), 1, 'the links have a place of their own, not inside the second part')

    def test_nothing_is_chosen_or_required_and_nothing_can_be_sent_without_the_script(self):
        for survey in (self.survey, self.open):
            tags = Reader(survey.part('de')).tags
            for tag, attrs, _ in tags:
                self.assertFalse({'checked', 'selected', 'required', 'action', 'formaction'} & set(attrs), attrs)
                self.assertFalse([name for name in attrs if name.startswith('on')], attrs)
                if tag == 'button':
                    self.assertIn('disabled', attrs)
                if tag == 'form':
                    self.assertEqual(attrs['autocomplete'], 'off')
            self.assertEqual(sum(tag == 'form' for tag, *_ in tags), 2)
            missing = [attrs for _, attrs, _ in tags if 'data-missing' in attrs]
            self.assertEqual(len(missing), 2)
            self.assertFalse([attrs for attrs in missing if 'hidden' in attrs])

    def test_a_page_without_its_script_says_what_does_not_work(self):
        texts = settings.load(QUESTIONS)['proposed']
        for lang in ('en', 'de'):
            for survey, name, other in ((self.survey, 'previewMissing', 'scriptMissing'), (self.open, 'scriptMissing', 'previewMissing')):
                html = survey.part(lang)
                self.assertEqual(re.findall(r'<p class="missing" data-missing>(.*?)</p>', html), [texts[name][lang]] * 2)
                self.assertNotIn(texts[other][lang], html)

    def test_each_source_has_a_way_back_that_leads_to_the_title_without_the_script(self):
        texts = settings.load(QUESTIONS)
        for lang in ('en', 'de'):
            html = self.parts[lang]
            sources = re.findall(r'<li id="aa-survey-source-\d+".*?</li>', html, re.S)
            self.assertEqual(len(sources), len(texts['presentation']['sources']))
            for source in sources:
                self.assertEqual(re.findall(r'<a href="#([^"]+)" data-back>(.*?)</a>', source), [('aa-survey-presentation', texts['proposed']['backToText'][lang])])
            self.assertEqual(html.count('data-back'), len(sources))
            self.assertEqual(len(re.findall(r'<h2 id="aa-survey-presentation" tabindex="-1">', html)), 1)

    def test_groups_have_their_question_as_a_legend(self):
        for lang in ('en', 'de'):
            html = self.parts[lang]
            sets = re.findall(r'<fieldset[^>]*data-question.*?</fieldset>', html, re.S)
            self.assertEqual(len(sets), 1 + 12 + 5 + 5 + 1 + 2)
            for one in sets:
                self.assertRegex(one, r'^<fieldset[^>]*><legend')
            ids = re.findall(r'\bid="([^"]+)"', html)
            self.assertEqual(len(ids), len(set(ids)))
            for name in re.findall(r'(?:aria-describedby|aria-labelledby|(?<![\w-])for)="([^"]+)"', html):
                self.assertTrue(set(name.split()) <= set(ids), name)

    def test_a_question_without_a_note_leaves_nothing_empty(self):
        survey = self.survey
        for lang in ('en', 'de'):
            html = self.parts[lang]
            self.assertEqual(re.findall(r'<p(?![^>]*data-progress)[^>]*>\s*</p>', html), [])
            for name, q in {**survey.subject, **survey.details, **survey.second}.items():
                block = re.search(rf'<fieldset id="aa-survey-{name}-group".*?</fieldset>', html, re.S)[0]
                self.assertEqual((block.count('class="help"'), 'aria-describedby' in block), (len(survey.hints(q)), bool(survey.hints(q))), name)

    def test_the_preview_has_no_code_that_could_send(self):
        for lang in ('en', 'de'):
            html = self.parts[lang]
            self.assertNotIn('seal.js', html)
            self.assertNotRegex(html, SENDS)
            self.assertIn('seal.js', self.open.part(lang))
        code = (ROOT / 'ts/survey-2027.ts').read_text()
        self.assertNotRegex(code, SENDS)
        self.assertEqual(code.count(CLEAN), 1)
        self.assertNotRegex(code.replace(CLEAN, ''), STORES)
        self.assertNotRegex(code, r'(?m)^import|\bfrom ["\']')

    def test_the_preview_says_so_at_the_top_and_at_the_button(self):
        texts = settings.load(QUESTIONS)['proposed']
        for lang in ('en', 'de'):
            shown = Reader(self.parts[lang]).text()
            top, button = texts['previewTop'][lang], texts['previewButton'][lang]
            self.assertLess(shown.index(top), shown.index(settings.load(QUESTIONS)['notice']['title'][lang]))
            self.assertIn(button, shown)
            for text in (top, button):
                self.assertNotIn(text, Reader(self.open.part(lang)).text())

    def test_the_closed_page_has_no_form(self):
        closed = changed(DECIDED | {'page.state': 'closed'})
        for lang in ('en', 'de'):
            html = closed.part(lang)
            self.assertNotRegex(html, '<form|<script|<input|<button|timeline')
            self.assertIn({'en': 'The survey is closed.', 'de': 'Die Umfrage ist geschlossen.'}[lang], html)
            self.assertIn({'en': 'March 15, 2027', 'de': '15. März 2027'}[lang], html)

    def test_the_marks_differ_without_colour(self):
        for lang in ('en', 'de'):
            html = self.parts[lang]
            marks = re.findall(r'<span class="mark mark-(\w+)">([^<]+)</span>', html)
            self.assertEqual([name for name, _ in marks], ['in_use', 'research', 'research', 'speculation', 'research', 'speculation', 'fiction'])
        style = (ROOT / 'assets/survey-2027.css').read_text()
        lines = [re.search(rf'\.mark-{name}\s*\{{[^}}]*border-style:\s*(\w+)', style)[1] for name in ('in_use', 'research', 'speculation', 'fiction')]
        self.assertEqual(len(set(lines)), 4)

    def test_nothing_loads_from_a_foreign_host(self):
        for survey in (self.survey, self.open):
            for lang in ('en', 'de'):
                self.assertEqual(test_foreign.foreign_loads(Path('survey.html'), survey.part(lang)), set())


class PictureTest(unittest.TestCase):
    """Every question block has one picture of its subject. It stands before the question and says nothing about an answer."""

    @classmethod
    def setUpClass(cls):
        cls.survey = survey_page.Survey(CONFIGURATION)
        cls.shown = cls.survey.page['pictures']
        cls.blocks = {lang: re.findall(r'<div class="question"><img ([^>]*)>\n<fieldset [^>]*data-question="(\w+)"[^>]*><legend', cls.survey.part(lang)) for lang in ('en', 'de')}

    def test_one_picture_before_each_question(self):
        for lang, blocks in self.blocks.items():
            html = self.survey.part(lang)
            self.assertEqual(len(blocks), 1 + 12 + 5 + 5 + 1 + 2)
            self.assertEqual(html.count('<img '), len(blocks))
            self.assertEqual({name: re.search('src="([^"]*)"', attributes)[1] for attributes, name in blocks},
                             {picture['question']: self.shown['folder'] + picture['file'] for picture in self.shown['of']})
            for attributes, name in blocks:
                self.assertIn(f'width="{self.shown["width"]}" height="{self.shown["height"]}" alt=""', attributes, name)
        files = [picture['file'] for picture in self.shown['of']]
        self.assertEqual(len(files), len(set(files)))

    def test_every_file_is_there_and_as_large_as_the_page_says(self):
        for picture in self.shown['of']:
            data = (ROOT / self.shown['folder'] / picture['file']).read_bytes()
            self.assertEqual((data[:4], data[8:12]), (b'RIFF', b'WEBP'))
            kind, body = data[12:16], data[20:]
            size = {b'VP8X': lambda: [int.from_bytes(body[i:i + 3], 'little') + 1 for i in (4, 7)],
                    b'VP8L': lambda: [(bits & 0x3fff) + 1 for bits in (int.from_bytes(body[1:5], 'little') >> shift for shift in (0, 14))],
                    b'VP8 ': lambda: [int.from_bytes(body[i:i + 2], 'little') & 0x3fff for i in (6, 8)]}[kind]()
            self.assertEqual(size, [self.shown['width'], self.shown['height']], picture['file'])

    def test_no_picture_loads_late(self):
        """The time of a late request would say how far somebody has come, and from the length of the page above it also something about an answer."""
        for survey in (self.survey, changed(DECIDED | {'page.state': 'open'})):
            for lang in ('en', 'de'):
                self.assertNotRegex(survey.part(lang), r'(?i)loading\s*=')

    def test_a_missing_picture_or_a_second_one_is_refused(self):
        of = settings.read(CONFIGURATION)['page']['pictures']['of']
        for change, reason in ((of[1:], 'kind'), ([*of, of[0]], 'once'), ([of[0] | {'file': 'no-such.webp'}, *of[1:]], 'no-such.webp')):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                changed({'page.pictures.of': change})


class HintTest(unittest.TestCase):
    def test_a_short_field_says_how_long_its_text_can_be(self):
        survey, texts = survey_page.Survey(CONFIGURATION), settings.load(QUESTIONS)
        described = json.dumps(changed(DECIDED | {'page.state': 'open'}).description(), ensure_ascii=False)
        for lang in ('en', 'de'):
            hint = survey.fill(texts['proposed']['shortHelp'][lang], lang)
            self.assertIn('60', hint)
            self.assertEqual(Reader(survey.part(lang)).text().count(hint), 3)
            self.assertEqual(survey.markdown(lang).count(hint), 3)
            self.assertEqual(described.count(hint), 3)

    def test_a_limit_without_a_time_asks_for_a_later_try(self):
        survey, texts = survey_page.Survey(CONFIGURATION), settings.load(QUESTIONS)
        for lang in ('en', 'de'):
            for text, instead in survey.handed(lang)['withoutTime'].items():
                self.assertIn('{time}', text)
                self.assertTrue(instead.endswith(' ' + texts['proposed']['later'][lang]) and '{time}' not in instead)
                self.assertGreater(len(instead), 60)


class CopyTest(unittest.TestCase):
    """The text copy of the page and its entry in the search of the site show what a visitor sees at first."""

    def test_the_text_copy(self):
        texts = settings.load(QUESTIONS)
        survey = survey_page.Survey(CONFIGURATION)
        for lang in ('en', 'de'):
            copy = survey.markdown(lang)
            asked = [texts['first'], *texts['questions'], *(q for group in texts['details']['groups'] for q in group['questions'])]
            for text in (*texts['notice']['paragraphs'], texts['introduction'], texts['details']['note'], texts['proposed']['previewTop'], *(q['text'] for q in asked),
                         *(c['text'] for q in asked for c in q['choices'])):
                self.assertIn(survey.fill(text[lang], lang), copy)
            self.assertIn({'en': 'Germany', 'de': 'Deutschland'}[lang], copy)
            levels = [len(mark) for mark in re.findall(r'^(#+) ', '# Title\n\n' + copy, re.M)]
            self.assertTrue(all(b <= a + 1 for a, b in zip(levels, levels[1:])), levels[:5])
            self.assertIn(f'## {texts["notice"]["title"][lang]}\n', copy)

    def test_neither_shows_the_second_part(self):
        texts = settings.load(QUESTIONS)
        for change in ({}, DECIDED | {'page.state': 'open'}, DECIDED | {'page.state': 'closed'}):
            survey = changed(change)
            for lang in ('en', 'de'):
                for shown in (survey.markdown(lang), survey.search_text(lang)):
                    self.assertGreater(len(shown), 40)
                    for text in (texts['presentation']['title'], texts['second'][0]['text'], texts['proposed']['scriptMissing'], texts['proposed']['readMoreTitle']):
                        self.assertNotIn(text[lang], shown)
                    self.assertNotIn('.html', shown)
        self.assertNotIn(texts['introduction']['en'], changed(DECIDED | {'page.state': 'closed'}).markdown('en'))


class DescriptionTest(unittest.TestCase):
    def setUp(self):
        self.survey = changed(DECIDED | {'page.state': 'open'})
        self.description = self.survey.description()

    def test_it_says_everything_that_the_page_says(self):
        said = plain(json.dumps(self.description, ensure_ascii=False).replace('\\"', '"'))
        for where, text in pairs(settings.load(QUESTIONS)):
            if not where.startswith(('.proposed', '.messages')):
                for lang in ('en', 'de'):
                    with self.subTest(where=where, lang=lang):
                        self.assertIn(self.survey.fill(text[lang], lang), said)
        self.assertNotRegex(said, r'\{(?!")\w+\}')

    def test_what_the_example_program_reads(self):
        d = self.description['x-survey']
        self.assertEqual([d[key] for key in ('publicKey', 'infoPrefix', 'survey', 'format', 'key', 'paddedBytes')],
                         [DECIDED['sealingKey'], 'alpha-auriga/survey', '2027-1', 1, 'k1', 8192])
        self.assertEqual(set(d['presentation']), {'en', 'de'})
        self.assertEqual(set(self.description['paths']), {'/api/survey/v1/status', '/api/survey/v1/answers'})
        self.assertRegex(self.description['openapi'], r'^3\.1\.')

    def test_the_form_of_an_entry(self):
        first, second = (self.description['components']['schemas'][name] for name in ('FirstPart', 'SecondPart'))
        texts = settings.load(QUESTIONS)
        self.assertEqual(list(first['properties']), ['id', 'part', 'language', 'kind', 'details', 'answers'])
        self.assertEqual(list(second['properties']), ['id', 'part', 'kind', 'answers'])
        self.assertEqual(first['properties']['kind']['enum'], ['human', 'ai', 'none'])
        self.assertEqual(list(first['properties']['answers']['properties']), [q['id'] for q in texts['questions']])
        self.assertEqual(first['properties']['answers']['properties']['certainty']['enum'], ['4', '3', '2', '1', 'unknown'])
        self.assertEqual(first['properties']['answers']['properties']['reason']['maxLength'], 1000)
        self.assertEqual([one['required'] for one in first['properties']['answers']['anyOf']], [[name] for name in texts['enough']])
        self.assertEqual(second['properties']['answers']['minProperties'], 1)
        details = first['properties']['details']['properties']
        self.assertEqual(len(details['nationality']['enum']), 223)
        self.assertEqual(details['profession']['enum'], [*(f'{n:02}' for n in range(11)), '99'])
        self.assertEqual(details['provider']['anyOf'][0]['maxLength'], 60)
        for schema in (first, second):
            self.assertIs(schema['additionalProperties'], False)

    def test_without_days_and_keys_there_is_no_description(self):
        for key in DECIDED:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                changed(DECIDED | {key: ''}).description()

    def test_a_word_beside_a_text_field_is_no_text(self):
        short = changed(DECIDED | {'shortText': 5}).description()['components']['schemas']['FirstPart']['properties']['details']['properties']['provider']
        self.assertEqual(short['anyOf'], [{'minLength': 1, 'maxLength': 5}, {'enum': ['unknown']}])


class LiteralTest(unittest.TestCase):
    def known(self):
        config, texts = settings.read(CONFIGURATION), settings.read(QUESTIONS)
        # Not settings: the names of settings that a state needs, the kinds of a form field, and the states, each of which is a way through the code.
        names = {*(key for keys in config['page']['needs'].values() for key in keys), *config['page']['needs'], 'radio', 'select', 'short'}
        # Nor are the names of keys. The results of send() are keys too, but the code must not know them.
        def keys(data):
            for key, value in (data.items() if isinstance(data, dict) else ()):
                yield from (key, *keys(value)) if key != 'results' else ()
            for value in data if isinstance(data, list) else ():
                yield from keys(value)
        return (set(test_literals.values(config)) | set(test_literals.values(texts))) - names - set(keys(config)) - set(keys(texts))

    def test_no_settings_and_no_texts_in_the_code(self):
        for name in CODE:
            with self.subTest(name=name):
                self.assertEqual(test_literals.findings(name, (ROOT / name).read_text(), self.known()), [])

    def test_one_that_is_there_is_found(self):
        for name, line in (('x.py', "x = 'reason'"), ('x.py', "f'<p>No answer</p>'"), ('x.ts', 'const x = "arrived"'), ('x.ts', 'setTimeout(f, 3000)'),
                           ('x.css', 'a { color: #fff; }'), ('x.css', 'a { margin: 3px; }')):
            with self.subTest(line=line):
                self.assertTrue(test_literals.findings(name, line, self.known()))

    def test_the_patterns_cover_the_whole_value(self):
        for file in (CONFIGURATION, QUESTIONS):
            schema = (file.parent / settings.read(file)['$schema']).read_text()
            patterns = re.findall(r'"pattern": "(.*)"', schema)
            self.assertTrue(patterns)
            self.assertEqual([p for p in patterns if not (p.startswith('^(?:') and p.endswith(')$'))], [])


if __name__ == '__main__':
    unittest.main()
