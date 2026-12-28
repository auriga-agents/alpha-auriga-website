"""Survey of 2027: the parts of its page in both languages, and the description for programs, from one configuration and one file of texts.

python3 -m tools.survey_page CONFIGURATION pages             # write the page parts that the survey pages include
python3 -m tools.survey_page CONFIGURATION description FILE  # write the description for programs; needs the public key

The state of the page is a setting: in a preview nothing can be sent, because the page does not load the code that sends. All settings
and texts are in the configuration and in the file of texts that it names.
"""

import argparse
import calendar
from datetime import date, datetime
from html import escape
import json
from pathlib import Path
import re
from string import Template
from urllib.parse import urlsplit
import uuid

from tools import settings

ROOT = Path(__file__).resolve().parents[1]
CHOSEN = ('radio', 'select')
SHORT = 'short'
TIME = '{time}'
LINK = r'\[(?P<label>[^\]]+)\]\((?P<address>(?:[^\s()]|\([^\s()]*\))+)\)'
NEVER = '(?!)'
FENCE = '```'  # of the block of Quarto that holds the page part


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


class Survey:
    def __init__(self, path):
        self.config = settings.load(path)
        self.page = self.config['page']
        self.texts = settings.load(ROOT / self.page['questions'])
        self.languages = self.page['languages']
        self.own = self.texts['proposed']
        self.lists = {name: {lang: settings.read(ROOT / file) for lang, file in files.items()} for name, files in self.page['lists'].items()}
        self.groups = self.texts['details']['groups']
        self.subject = {q['id']: q for q in self.texts['questions']}
        self.details = {q['id']: q for group in self.groups for q in group['questions']}
        self.second = {q['id']: q for q in self.texts['second']}
        self.pictures = {picture['question']: picture['file'] for picture in self.page['pictures']['of']}
        self.kinds = [*(c['id'] for c in self.texts['first']['choices']), self.page['noKind']]
        self.check()

    # ── What a schema cannot say ─────────────────────────────────────────

    def check(self):
        c, page = self.config, self.page
        needs = page['needs']
        require(page['state'] in needs, f'Unknown state: {page["state"]}')
        for key in needs[page['state']]:
            require(c[key], f'The state {page["state"]} needs the setting {key}')
        opens, closes, results = (self.moment(name, kind) for name, kind in (('opens', datetime), ('closes', datetime), ('resultsDay', date)))
        require(not (opens and closes) or opens < closes, 'closes must be after opens')
        require(not (closes and results) or closes.date() < results, 'resultsDay must be after closes')
        for name, most_name in (('burstSeconds', 'burstSecondsMost'), ('ipv6Bits', 'ipv6BitsMost'), ('codeBits', 'codeBitsMost')):
            require(c[name] <= c[most_name], f'{name} is above {most_name}')
        for lang, t in self.languages.items():
            require(len(t['months']) == len(calendar.month_name[1:]), f'months does not have one name for each month: {lang}')
        require(page['noKind'] not in self.ids(self.texts['first']), 'noKind is also an answer')
        require(FENCE not in json.dumps([self.texts, self.lists, page]), f'A text has the sign for the end of the page part: {FENCE}')
        self.check_addresses(self.texts, next(iter(self.languages)))
        for source in self.texts['presentation']['sources']:
            require(self.secure(source['address']), f'This address is not allowed: {source["address"]}')
        require(c['passMinutes'] < c['collectMinutes'], 'passMinutes must be below collectMinutes')
        require(c['checkMinutes'] < c['permitMinutes'], 'permitMinutes must be above checkMinutes')
        require(c['dayAlarm'] < c['dayTotal'], 'dayAlarm must be below dayTotal')
        require(c['tablesFrom'] == sorted(set(c['tablesFrom'])), 'tablesFrom must rise')
        charts = {**self.subject, **self.second}
        for q in (self.texts['first'], *charts.values(), *self.details.values()):
            for codes in ([c['id'] for c in q['choices']], *([code for code, _ in rows] for name in q['lists'] for rows in self.lists[name].values())):
                require(all(codes) and len(codes) == len(set(codes)), f'A code of {q["id"]} is empty or stands twice')
            require(q['control'] not in CHOSEN or self.ids(q), f'The question {q["id"]} has no answers')
        most = max(len(self.ids(q)) for q in charts.values())
        require(c['chartFrom'] > (c['smallestGroup'] - 1) * most, f'chartFrom must be above {(c["smallestGroup"] - 1) * most}: a question has {most} answers')
        for name, side in c['sides'].items():
            require(name in charts, f'Unknown question in sides: {name}')
            require(set(side) < self.ids(charts[name]), f'Unknown answer in sides: {name} {side}')
        fine = [name for group in c['fineAnswers'] for name in group]
        require(sorted(fine) == sorted(self.ids(self.texts['questions'][0])), 'fineAnswers must name each answer of the main question once')
        require(list(c['groupTables']) == self.kinds, 'groupTables must cover all who can take part')
        for kind, names in c['groupTables'].items():
            asked = {q['id'] for group in self.groups if kind in group['of'] for q in group['questions']}
            require(len(names) == len(set(names)), f'groupTables names a detail twice: {kind}')
            for name in names:
                require(name in asked, f'groupTables names a detail that nobody there is asked: {kind} {name}')
        places = [code for codes in c['nationalityRegions'].values() for code in codes]
        for lists in self.lists.values():
            require(len({tuple(sorted(code for code, _ in rows)) for rows in lists.values()}) == 1, 'The codes of a list differ between the languages')
        everywhere = {code for rows in self.lists['countries'].values() for code, _ in rows}
        require(sorted(places) == sorted(everywhere), f'nationalityRegions must name each country once: {sorted(set(places) ^ everywhere)}')
        require(set(self.texts['enough']) <= set(self.subject), 'enough names a question that does not exist')
        every = [self.texts['first']['id'], *self.subject, *self.details, *self.second]
        require(len(every) == len(set(every)), 'An ID stands for two questions')
        require(sorted(picture['question'] for picture in page['pictures']['of']) == sorted(every), f'pictures must name each question once: {sorted(set(self.pictures) ^ set(every))}')
        for name, file in self.pictures.items():
            require((ROOT / page['pictures']['folder'] / file).is_file(), f'The picture of {name} does not exist: {file}')
        for name, said in page['results'].items():
            for message in (*said['first'], *said['second']):
                require(message in self.texts['messages'] or message in self.own, f'Unknown message for {name}: {message}')
        for name in (page['finishes'], page['returns'], *page['unlocks'], page['unclear']):
            require(name in page['results'], f'No messages for the result {name}')
        longest = self.longest_entry()
        require(longest <= c['paddedBytes'], f'paddedBytes is too small: an entry can have {longest} bytes')

    def moment(self, name, kind):
        """A day or a time that exists in the calendar, or nothing as long as nobody has set it."""
        if not self.config[name]:
            return None
        try:
            return kind.fromisoformat(self.config[name])
        except ValueError as error:
            raise ValueError(f'{name} is not in the calendar: {self.config[name]}') from error

    def ids(self, question):
        return {row[0] for row in self.choices(question, next(iter(self.languages)))}

    def limit(self, question):
        return self.config['shortText' if question['control'] == SHORT else 'reasonText']

    def longest_entry(self):
        """The most bytes that an entry of the page can have. A sign in a text takes at most as much as an escaped one."""
        size = lambda value: len(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode())
        longest = lambda q: max([*self.ids(q), *([] if q['control'] in CHOSEN else [chr(0) * self.limit(q)])], key=size)
        answers = lambda questions: {q['id']: longest(q) for q in questions}
        start = lambda part: {'id': str(uuid.UUID(int=0)), 'part': part}
        entries = []
        for kind in self.kinds:
            of_kind = {self.texts['first']['id']: kind}
            details = answers(q for group in self.groups if kind in group['of'] for q in group['questions'])
            entries.append({**start(1), 'language': max(self.languages, key=size), **of_kind, 'details': details, 'answers': answers(self.subject.values())})
            entries.append({**start(2), **of_kind, 'answers': answers(self.second.values())})
        return max(map(size, entries))

    # ── Texts ────────────────────────────────────────────────────────────

    def day(self, lang):
        """The day of the results in words, or a note as long as nobody has set it."""
        if not self.config['resultsDay']:
            return self.own['dayOpen'][lang]
        day, t = date.fromisoformat(self.config['resultsDay']), self.languages[lang]
        return t['dayFormat'].format(day=day.day, month=t['months'][day.month - 1], year=day.year)

    def fill(self, text, lang, *later):
        """A text with the settings in it. The names in `later` stay for the page."""
        def value(match):
            name = match[1]
            if name in later:
                return match[0]
            require(name in self.config, f'Unknown setting in a text: {name}')
            return self.day(lang) if name == 'resultsDay' else str(self.config[name])
        return re.sub(r'\{(\w+)\}', value, text)

    def say(self, text, lang):
        return escape(self.fill(text[lang], lang), quote=False)

    def own_text(self, name, lang):
        return self.say(self.own[name], lang)

    def rich(self, text, lang, marks, cite, numbered):
        """Bold text, titles, links, marks and, if `numbered`, the numbers of the sources, read once from left to right."""
        raw = self.fill(text[lang], lang)
        names = {self.texts['marks'][name][lang].casefold(): name for name in marks}
        shapes = {name: rf'\({re.escape(word)}\)|(?<=\*\*){re.escape(word)}:' for word, name in names.items()}
        for name, shape in shapes.items():
            require(len(re.findall(shape, raw, re.I)) == 1, f'The mark {name} must stand in its text once: {raw}')
        mark = '|'.join(shapes.values()) or NEVER
        token = re.compile(rf'(?P<mark>(?i:{mark}))|{LINK}|\[(?P<numbers>\d+(?:, \d+)*)\]|\*\*(?P<strong>.+?)\*\*|\*(?P<title>.+?)\*')
        source = lambda m: f'<a href="#{self.name("source", m[0])}">{m[0]}</a>'

        def html(start, end):
            out, at = [], start
            for m in token.finditer(raw, start, end):
                out.append(escape(raw[at:m.start()], quote=False))
                at = m.end()
                if m['mark']:
                    name = names[(m[0][1:-1] if m[0].endswith(')') else m[0][:-1]).casefold()]
                    out.append(f'<span class="mark mark-{name}">{escape(m[0], quote=False)}</span>')
                elif m['address']:
                    out.append(self.link(m['address'], escape(m['label'], quote=False)))
                elif m['numbers']:
                    out.append('[' + re.sub(r'\d+', source, m['numbers']) + ']' if numbered else m[0])
                elif m['strong']:
                    out.append(f'<strong>{html(*m.span("strong"))}</strong>')
                else:
                    out.append(f'<cite{cite}>{html(*m.span("title"))}</cite>')
            return ''.join([*out, escape(raw[at:end], quote=False)])
        return html(0, len(raw))

    def link(self, address, text):
        return f'<a href="{escape(address)}" target="_blank" rel="noopener noreferrer">{text}</a>'

    @staticmethod
    def secure(address):
        parts = urlsplit(address)
        return parts.scheme == 'https' and bool(parts.hostname) and not re.search(r'\s', address)

    def check_addresses(self, value, lang):
        """An address leads to a page of our own or begins with https://. Everything that looks like a link must be one."""
        if isinstance(value, dict):
            for key, item in value.items():
                self.check_addresses(item, key if key in self.languages else lang)
        elif isinstance(value, list):
            for item in value:
                self.check_addresses(item, lang)
        else:
            found = [m['address'] for m in re.finditer(LINK, value)]
            require(len(found) == value.count(']('), f'A link without a clear address: {value}')
            for address in found:
                own = re.fullmatch(r'([a-z0-9-]+)\.html(?:[?#]\S*)?', address)
                require(self.secure(address) or own and (ROOT / lang / f'{own[1]}.qmd').is_file(), f'This address is not allowed: {address}')

    def choices(self, question, lang):
        """The choices in their order. One of the question itself takes the place of the same one in a list."""
        own = {c['id']: c['text'][lang] for c in question['choices']}
        listed = {code: text for name in question['lists'] for code, text in self.lists[name][lang]}
        return [[code, text] for code, text in (listed | own).items()]

    # ── Page parts ───────────────────────────────────────────────────────

    def name(self, *parts):
        return '-'.join((self.page['idPrefix'], *parts))

    def hints(self, q):
        return [*q['help'], *([self.own['shortHelp']] if q['control'] == SHORT else [])]

    def picture_html(self, name):
        """The picture of a question. It says nothing that the question does not say, so a screen reader leaves it out.

        The browser loads a picture that comes late when it is needed. That must not happen for a question that only some people see:
        the request would tell Netlify what somebody has answered, or that they have come to the second part.
        """
        shown, first = self.page['pictures'], name == self.texts['first']['id']
        everybody = name in self.subject or any(set(self.kinds) <= set(group['of']) and name in (q['id'] for q in group['questions']) for group in self.groups)
        late = ' loading="lazy"' if everybody and not first else ''
        return f'<img src="{escape(shown["folder"] + self.pictures[name])}" width="{shown["width"]}" height="{shown["height"]}" alt=""{late}>'

    def question_html(self, q, lang, number):
        """One block: the picture, and the group with question, help, choices or text field, and a way to take an answer back."""
        name, said = q['id'], []
        legend = self.name(name, 'question')
        shown = f'<span class="number">{number}.</span> ' if number else ''
        control, writes = q['control'], q['control'] not in CHOSEN
        body = [f'<legend id="{legend}">{shown}{self.say(q["text"], lang)}</legend>']
        for i, text in enumerate(self.hints(q)):
            said.append(self.name(name, 'help', str(i)))
            body.append(f'<p class="help" id="{said[-1]}">{self.say(text, lang)}</p>')
        none = [['', self.say(text, lang)] for text in q['none']]
        rows = [*([escape(code), escape(self.fill(text, lang), quote=False)] for code, text in self.choices(q, lang)), *none]
        described = f' aria-describedby="{" ".join(said)}"' if said else ''
        if control == CHOSEN[1]:
            options = ''.join(f'<option value="{code}">{text}</option>' for code, text in [['', self.own_text('choose', lang)], *rows])
            body.append(f'<select id="{self.name(name)}" aria-labelledby="{legend}">{options}</select>')
        elif writes:
            attributes = f'id="{self.name(name)}" aria-labelledby="{legend}"{described} maxlength="{self.limit(q)}"'
            body.append(f'<input type="text" {attributes}>' if control == SHORT else f'<textarea {attributes}></textarea>')
        if control != CHOSEN[1]:
            body += [f'<label class="choice"><input type="radio" name="{self.name(name)}" value="{code}"> <span>{text}</span></label>' for code, text in rows]
        if control == CHOSEN[0] and not none:
            body.append(f'<button type="button" class="remove" data-remove disabled>{self.own_text("remove", lang)}</button>')
        return f'<div class="question">{self.picture_html(name)}\n<fieldset id="{self.name(name, "group")}" data-question="{name}"{"" if writes else described}>' + '\n'.join(body) + '</fieldset></div>'

    def notice_html(self, lang):
        return '\n'.join(f'<p>{self.say(text, lang)}</p>' for text in self.texts['notice']['paragraphs'])

    def presentation_html(self, lang):
        shown, title = self.texts['presentation'], self.name('presentation')
        out = [f'<h2 id="{title}" tabindex="-1">{self.say(shown["title"], lang)}</h2>', f'<p>{self.rich(shown["introduction"], lang, [], "", True)}</p>']
        out += [f'<p>{self.rich(part["text"], lang, part["marks"], "", True)}</p>' for part in shown['parts']]
        out.append(f'<h3>{self.own_text("sourcesTitle", lang)}</h3>\n<p class="help">{self.own_text("newTab", lang)}</p>\n<ol class="sources">')
        for number, source in enumerate(shown['sources'], 1):
            text = self.rich({lang: source['text']}, lang, [], ' lang="en"', False)
            note = ''.join(f'. {self.say(note, lang)}' for note in source['note'])
            out.append(f'<li id="{self.name("source", str(number))}" tabindex="-1">{text}, {self.link(source["address"], escape(source["address"]))}{note}\n<p class="help"><a href="#{title}" data-back>{self.own_text("backToText", lang)}</a></p></li>')
        return '\n'.join([*out, '</ol>'])

    def handed(self, lang):
        """What the script needs, so that it has no text and no setting of its own."""
        page = self.page
        text = lambda name: self.fill((self.texts['messages'] | self.own)[name][lang], lang, 'time')
        parts = ('first', 'second')
        return {
            'language': lang, 'locale': self.languages[lang]['locale'], 'timeFormat': page['timeFormat'], 'noKind': page['noKind'], 'enough': self.texts['enough'],
            'finishes': page['finishes'], 'unlocks': page['unlocks'], 'unclear': page['unclear'],
            'messages': {part: {result: [text(name) for name in said[part]] for result, said in page['results'].items()} for part in parts},
            'withoutTime': {text(name): self.without_time(text(name), lang) for name in self.texts['messages'] if TIME in text(name)}, 'empty': {'first': text('nothingChosen'), 'second': text('secondEmpty')}, 'tooLong': text('tooLong'),
            'sending': text('sending'), 'tried': {'first': text('previewFirst'), 'second': text('previewSecond')}}

    def without_time(self, text, lang):
        """A message about a limit if nobody knows how long it holds: the sentence with the time gives way to one without it."""
        return ' '.join([*(sentence for sentence in re.split(r'(?<=\.) ', text) if TIME not in sentence), self.own['later'][lang]])

    def script_html(self, lang):
        data = json.dumps(self.handed(lang), ensure_ascii=False).replace('<', '\\u003c')
        scripts, sends = self.page['scripts'], self.page['state'] == 'open'
        module = [f'import {{start}} from "{scripts["form"]}"', *([f'import {{send}} from "{scripts["send"]}"'] if sends else []), f'start({"send" if sends else ""})']
        return f'<script type="application/json" data-settings>{data}</script>\n<script type="module">\n' + '\n'.join(module) + '\n</script>'

    def style_text(self):
        return Template((ROOT / self.page['style']).read_text(encoding='utf-8')).substitute(self.page['look'])

    def part(self, lang):
        """The whole survey as one piece of HTML for the page of a language."""
        own, texts, preview = (lambda name: self.own_text(name, lang)), self.texts, self.page['state'] == 'preview'
        head = f'<div class="{self.page["idPrefix"]}" data-survey>\n<style>\n{self.style_text()}</style>'
        if self.page['state'] == 'closed':
            return f'{head}\n<p>{own("closedPage")}</p>\n<p>{self.say(self.results_text(), lang)}</p>\n</div>'
        missing = f'<p class="missing" data-missing>{own("previewMissing" if preview else "scriptMissing")}</p>'
        note = f'<p class="preview">{own("previewButton")}</p>' if preview else ''
        button = lambda name: f'<button type="button" class="send" data-send disabled>{own("previewSend" if preview else name)}</button>'
        said = lambda part: f'<p class="on-its-way" role="status" data-progress="{part}"></p>\n<div class="message" data-said="{part}" tabindex="-1" hidden></div>'
        title, notice = self.say(texts['notice']['title'], lang), self.notice_html(lang)
        out = [head]
        if preview:
            out.append(f'<p class="preview">{own("previewTop")}</p>')
        out += [missing, '<form data-form="first" autocomplete="off" novalidate>', f'<h2>{title}</h2>', notice, f'<div data-first>{self.question_html(texts["first"], lang, 0)}</div>',
                f'<h2>{own("questionsTitle")}</h2>', f'<p>{self.say(texts["introduction"], lang)}</p>', '<div data-answers>']
        out += [self.question_html(q, lang, number) for number, q in enumerate(texts['questions'], 1)]
        out += ['</div>', f'<h2>{own("detailsTitle")}</h2>', f'<p>{self.say(texts["details"]["note"], lang)}</p>']
        for group in self.groups:
            hidden = '' if self.page['noKind'] in group['of'] else ' hidden'
            out += [f'<div data-for="{" ".join(group["of"])}"{hidden}>', *(self.question_html(q, lang, 0) for q in group['questions']), '</div>']
        out += [f'<details><summary>{title}</summary>\n{notice}\n</details>', note, missing, button('send'), '</form>', said('first'),
                f'<section data-second aria-labelledby="{self.name("presentation")}" hidden>', self.presentation_html(lang),
                '<form data-form="second" autocomplete="off" novalidate>', '<div data-answers>', *(self.question_html(q, lang, 0) for q in texts['second']), '</div>',
                note, button('sendSecond'), f'<button type="button" class="skip" data-skip disabled>{own("skip")}</button>', '</form>', '</section>', said('second'),
                '<section data-links hidden>', f'<h2 tabindex="-1">{own("readMoreTitle")}</h2>', f'<p class="help">{own("newTab")}</p>',
                f'<p>{self.rich(texts["readMore"]["text"], lang, texts["readMore"]["marks"], "", True)}</p>', '</section>', self.script_html(lang), '</div>']
        return '\n'.join(line for line in out if line)

    def results_text(self):
        """The paragraph of the notice that names the day of the results."""
        return next(text for text in self.texts['notice']['paragraphs'] if all('{resultsDay}' in words for words in text.values()))

    def files(self):
        return {lang: ROOT / t['part'] for lang, t in self.languages.items()}

    def file_text(self, lang):
        return f'<!-- Made by python3 -m tools.survey_page. Do not change it here. -->\n```{{=html}}\n{self.part(lang)}\n```\n'

    # ── Text copy and search of the site: what a visitor sees at first ───

    def opening(self, lang):
        """What stands above the title of the notice, and the paragraphs of the notice, or all that a closed page says."""
        if self.page['state'] == 'closed':
            return [], [self.own['closedPage'][lang], self.fill(self.results_text()[lang], lang)]
        top = [self.own['previewTop'][lang]] if self.page['state'] == 'preview' else []
        return top, [self.fill(text[lang], lang) for text in self.texts['notice']['paragraphs']]

    def search_text(self, lang):
        top, rest = self.opening(lang)
        return '\n'.join([*top, *rest])

    def markdown(self, lang):
        opening = self.opening(lang)
        if self.page['state'] == 'closed':
            return '\n\n'.join(opening[1]) + '\n'
        top, rest = opening
        out = [*top, f'## {self.texts["notice"]["title"][lang]}', *rest]

        def ask(q, number):
            out.append(f'### {f"{number}. " if number else ""}{q["text"][lang]}')
            out.extend(self.fill(text[lang], lang) for text in self.hints(q))
            rows = [*(self.fill(text, lang) for _, text in self.choices(q, lang)), *(text[lang] for text in q['none'])]
            if rows:
                out.append(' · '.join(rows) if q['control'] == CHOSEN[1] else '\n'.join(f'- {row}' for row in rows))

        ask(self.texts['first'], 0)
        out += [f'## {self.own["questionsTitle"][lang]}', self.texts['introduction'][lang]]
        for number, q in enumerate(self.texts['questions'], 1):
            ask(q, number)
        out += [f'## {self.own["detailsTitle"][lang]}', self.texts['details']['note'][lang]]
        for group in self.groups:
            for q in group['questions']:
                ask(q, 0)
        return '\n\n'.join(out) + '\n'

    # ── Description for programs ─────────────────────────────────────────

    def answer_schema(self, q):
        """What may stand as the answer to a question. "No answer" is an answer that is left out."""
        lang = next(iter(self.languages))
        if q['control'] in CHOSEN:
            return {'type': 'string', 'title': q['text'][lang], 'enum': [code for code, _ in self.choices(q, lang)]}
        known = [c['id'] for c in q['choices']]
        written = {'minLength': 1, 'maxLength': self.limit(q)}
        return {'type': 'string', 'title': q['text'][lang], **({'anyOf': [written, {'enum': known}]} if known else written)}

    def entry_schemas(self):
        """The form of both parts, as the page makes them."""
        closed = lambda properties, needed: {'type': 'object', 'additionalProperties': False, 'required': needed, 'properties': properties}
        listed = lambda questions: {'type': 'object', 'additionalProperties': False, 'properties': {name: self.answer_schema(q) for name, q in questions.items()}}
        base = lambda part: {'id': {'type': 'string', 'format': 'uuid'}, 'part': {'const': part}}
        kind = {self.texts['first']['id']: {'type': 'string', 'title': self.texts['first']['text'][next(iter(self.languages))], 'enum': self.kinds}}
        first = {**base(1), 'language': {'enum': list(self.languages)}, **kind, 'details': listed(self.details),
                 'answers': {**listed(self.subject), 'anyOf': [{'required': [name]} for name in self.texts['enough']]}}
        second = {**base(2), **kind, 'answers': {**listed(self.second), 'minProperties': 1}}
        return {'FirstPart': closed(first, list(first)), 'SecondPart': closed(second, list(second))}

    def filled(self, value, lang):
        """The same data with the settings in every text and every name."""
        if isinstance(value, dict):
            return {self.fill(key, lang): self.filled(item, key if key in self.languages else lang) for key, item in value.items()}
        if isinstance(value, list):
            return [self.filled(item, lang) for item in value]
        return self.fill(value, lang) if isinstance(value, str) else value

    def spoken(self, q):
        choices = {lang: self.choices(q, lang) for lang in self.languages}
        words = {lang: dict(rows) for lang, rows in choices.items()}
        ids = [code for code, _ in choices[next(iter(self.languages))]]
        return {'id': q['id'], 'text': q['text'], 'help': self.hints(q), 'choices': [{'id': code, 'text': {lang: words[lang][code] for lang in self.languages}} for code in ids], 'none': q['none']}

    def description(self):
        c, texts = self.config, self.texts
        for key in self.page['needs']['open']:
            require(c[key], f'The description needs the setting {key}')
        lang = next(iter(self.languages))
        frame = settings.read(ROOT / self.page['description'])
        frame['components']['schemas'] |= self.entry_schemas()
        shown = texts['presentation']
        lines = {code: [shown['title'][code], shown['introduction'][code], *(part['text'][code] for part in shown['parts']),
                        *(f'[{i}] {s["text"]}, {s["address"]}' + ''.join(f'. {note[code]}' for note in s['note']) for i, s in enumerate(shown['sources'], 1))] for code in self.languages}
        frame['x-survey'] = {
            'survey': c['survey'], 'format': c['format'], 'key': c['keyId'], 'publicKey': c['sealingKey'], 'infoPrefix': c['infoPrefix'], 'paddedBytes': c['paddedBytes'],
            'opens': c['opens'], 'closes': c['closes'], 'resultsDay': c['resultsDay'],
            'limits': {key: c[key] for key in ('reasonText', 'shortText', 'burstLimit', 'burstSeconds', 'dayLimit', 'dayTotal')},
            'notice': texts['notice'], 'first': self.spoken(texts['first']), 'introduction': texts['introduction'], 'questions': [self.spoken(q) for q in texts['questions']],
            'enough': texts['enough'], 'details': {'note': texts['details']['note'], 'groups': [{'of': g['of'], 'questions': [self.spoken(q) for q in g['questions']]} for g in self.groups]},
            'presentation': {code: '\n\n'.join(rows) for code, rows in lines.items()}, 'marks': texts['marks'], 'second': [self.spoken(q) for q in texts['second']],
            'readMore': texts['readMore']['text']}
        return self.filled(frame, lang)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('configuration', type=Path)
    todo = parser.add_subparsers(dest='todo', required=True)
    todo.add_parser('pages')
    todo.add_parser('description').add_argument('file', type=Path)
    given = parser.parse_args()
    survey = Survey(given.configuration)
    if given.todo == 'pages':
        for lang, file in survey.files().items():
            file.write_text(survey.file_text(lang), encoding='utf-8')
    else:
        given.file.write_text(json.dumps(survey.description(), ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
