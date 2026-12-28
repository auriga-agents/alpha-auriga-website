"""The page "Was geschehen ist" / "What has happened": the article as static HTML from data/history.

The research data are read and never changed. Texts and short names of the page are in text.json,
labels.json, people.json and layout.json. The same input gives the same bytes. The site shell, the
text copy and the search entries come from tools/collection.py.
"""

import json
import math
import re
from decimal import Decimal
from html import escape
from pathlib import Path

from tools import figures
from tools.history_layout import curve, when

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/history'
EVENTS = ROOT / 'data/reading/events.json'
TRACKS = ['theory', 'hardware', 'software', 'algorithms', 'systems', 'neuroscience', 'society']
KINDS = ['development', 'inspiration', 'comparison', 'discussion']
STATUS = ['came-true', 'partly', 'missed', 'open', 'not-testable']
PERIODS = [(1800, 1959), (1960, 1999), (2000, 2014), (2015, 2022), (2023, 2026)]
AS_OF = '2026-12-24'  # the day of the last check of the data
FAR = 240  # phone network: longer links would run in one bundle
# Forecast lane: year -> share of the width. Stretched where the target years crowd.
LANE = [(1843, 0), (1950, .10), (2000, .27), (2015, .36), (2023, .46), (2030, .84), (2035, .91), (2050, 1)]


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


class Page:
    """All data and helpers for one language."""

    def __init__(self, lang):
        self.lang, self.t = lang, load(DATA / 'text.json')[lang]
        self.labels = {k: v[lang] for k, v in load(DATA / 'labels.json').items()}
        self.layout = load(DATA / 'layout.json')
        self.people = load(DATA / 'people.json')
        base = {e['id']: e for e in load(EVENTS)['events']}
        self.events = []
        for row in load(DATA / 'history.json'):
            old = base[row['eventRef']] if row.get('eventRef') else {}
            e = {**old, **row, 'text': {**old.get(lang, {}), **row[lang]}}
            e['year'] = int(e['date'][:4])
            self.events.append(e)
        self.events.sort(key=lambda e: (e['date'], e['id']))
        self.byid = {e['id']: e for e in self.events}
        self.links = [(e['id'], t, e['leadsToKind'][t], e['leadsToSource'][t])
                      for e in self.events for t in e['leadsTo'] if e['leadsToSource'].get(t)]
        self.said = {p['id']: p for p in load(DATA / 'predictions.json')}
        self.growth = load(DATA / 'growth.json')
        self.series = {s['id']: s for s in self.growth['series']}
        self.drawings = {f['id']: f for f in figures.load()}

    # ---- language -------------------------------------------------------
    def h(self, s, lang=None):
        """Escape and set real quotation marks (the English data use straight ones)."""
        s = str(s)
        if (lang or self.lang) != 'de':
            s = re.sub(r'(^|[\s(\[–—])"', r'\1“', s).replace('"', '”')
            s = re.sub(r"(^|[\s(\[“])'", r'\1‘', s).replace("'", '’')
        else:
            s = s.replace("'", '’')
        return escape(s, quote=True)

    def raw_quote(self, s):
        """An original quotation: only straight marks become typographic ones."""
        s = re.sub(r'"([^"]*)"', r'‘\1’', re.sub(r"(\w)'", r'\1’', s))
        return escape(s, quote=True)

    def date(self, d):
        parts = d.split('-')
        if len(parts) == 1:
            return parts[0]
        month = self.t['months'][int(parts[1]) - 1]
        if len(parts) == 2:
            return f'{month} {parts[0]}'
        day = int(parts[2])
        return f'{day}. {month} {parts[0]}' if self.lang == 'de' else f'{month} {day}, {parts[0]}'

    def num(self, v, digits=None):
        s = f'{v:,.{digits}f}' if digits is not None else f'{Decimal(str(v)):,f}'
        if '.' in s:
            s = s.rstrip('0').rstrip('.') if digits is None else s
        return s.translate(str.maketrans(',.', '.,')) if self.lang == 'de' else s

    def value(self, v):
        """A measured value: plain, or as a power of ten."""
        if 1e-4 <= v < 1e6:
            return self.num(v)
        e = math.floor(math.log10(v))
        m = Decimal(str(v)).scaleb(-e).normalize()
        return f'{self.num(m)} {"·" if self.lang == "de" else "×"} 10<sup>{e}</sup>'

    def a(self, url, text, lang=''):
        lang = f' lang="{lang}" hreflang="{lang}"' if lang else ''
        return f'<a href="{escape(url, quote=True)}"{lang}>{text}</a>'

    def source(self, title, url, date):
        lang = 'ko' if re.search('[가-힣]', title) else 'de' if title.startswith('Intelligenz ist') else 'en'
        return self.a(url, self.h(title, lang), '' if lang == self.lang else lang) + ' · ' + (self.date(date) if date else self.t['undated'])

    def figure(self, i):
        svg = figures.svg(self.drawings[i], self.lang)
        # test measurements and the XML name space are not needed inside HTML
        svg = re.sub(r' data-box="[^"]*"', '', svg).replace(' xmlns="http://www.w3.org/2000/svg"', '', 1)
        return f'<div class="drawing">{svg}</div>'

    # ---- network --------------------------------------------------------
    def star(self, e, x, y, r, label, cls=''):
        name = f'{self.labels[e["id"]]}, {self.date(e["date"])}, {self.t["tracks"][e["track"]]}: {e["text"]["title"]}'
        big = ' big' if e['weight'] == 'large' else ''
        return (f'<a href="#e-{e["id"]}" class="star t-{e["track"]}{big}" data-star="{e["id"]}" data-year="{e["year"]}" '
                f'aria-label="{self.h(name)}"><circle class="hit" cx="{x}" cy="{y}" r="{max(13, r + 3)}"/>'
                f'<circle class="ring" cx="{x}" cy="{y}" r="{r + 4}"/>'
                f'<circle class="globe" cx="{x}" cy="{y}" r="{r}" fill="url(#g-{e["track"]})"/>{label}</a>')

    def edge(self, link, pts, r0, r1, far=False):
        """A quadratic or cubic curve, cut at the spheres, with a small head. A far one shows only its ends until chosen."""
        def at(t):
            q = pts
            while len(q) > 1:
                q = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(q, q[1:])]
            return q[0]

        def cut(center, radius, back):
            for k in range(1, 400):
                t = 1 - k / 400 if back else k / 400
                p = at(t)
                if math.hypot(p[0] - center[0], p[1] - center[1]) >= radius:
                    return t
            return .5
        t0, t1 = cut(pts[0], r0 + 2, False), cut(pts[-1], r1 + 4, True)

        def part(q, t):
            left, right = [q[0]], [q[-1]]
            while len(q) > 1:
                q = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(q, q[1:])]
                left.append(q[0]); right.append(q[-1])
            return left, right[::-1]
        q = part(pts, t1)[0]
        q = part(q, t0 / t1)[1]
        f = lambda p: f'{p[0]:.1f} {p[1]:.1f}'
        d = f'M{f(q[0])}{"C" if len(q) == 4 else "Q"}{" ".join(map(f, q[1:]))}'
        tip, tail = q[-1], q[-2]
        w = math.atan2(tip[1] - tail[1], tip[0] - tail[0])
        side = lambda s: (tip[0] - 7 * math.cos(w + s), tip[1] - 7 * math.sin(w + s))
        a, b, kind, _ = link
        ya, yb = self.byid[a]['year'], self.byid[b]['year']
        if far:  # ends of 34 units each, whatever the length
            steps = [at(t0 + (t1 - t0) * k / 60) for k in range(61)]
            length = sum(math.hypot(p[0] - o[0], p[1] - o[1]) for o, p in zip(steps, steps[1:]))
            share = round(3400 / length, 1)
            body = f'<path class="ends" pathLength="100" stroke-dasharray="{share} {round(100 - 2 * share, 1)} {share}" d="{d}"/><path class="whole" d="{d}"/>'
        else:
            body = f'<path d="{d}"/>'
        return (f'<g class="edge {kind}" data-a="{a}" data-b="{b}" data-from="{ya}" data-to="{yb}">'
                f'{body}<path class="head" d="M{f(side(.45))}L{f(tip)}L{f(side(-.45))}"/></g>')

    def network_wide(self):
        lay = self.layout
        w, ht = lay['width'], lay['height']
        def x(year):
            for (a, xa), (b, xb) in zip(lay['anchors'], lay['anchors'][1:]):
                if a <= year <= b:
                    return round(xa + (year - a) / (b - a) * (xb - xa), 1)
        out = []
        for n, k in enumerate(TRACKS):
            y0, y1 = lay['bands'][k]
            out.append(f'<rect class="lane{n % 2}" x="4" y="{y0}" width="{w - 8}" height="{y1 - y0}" rx="8"/>'
                       f'<text class="track t-{k}" x="14" y="{(y0 + y1) // 2 + 5}">{self.t["tracks"][k]}</text>')
        for year in [1936, 1950, 1960, 1970, 1980, 1990, 2000, 2010, 2015, 2020, 2023, 2025, 2026]:
            out.append(f'<path class="tickline" d="M{x(year)} 32V{ht - 6}"/><text class="tick" x="{x(year)}" y="22">{year}</text>')
        out.append(f'<text class="tick" x="{x(1843.5) - 6}" y="22">1843</text>')
        r = lambda i: lay['large'] if self.byid[i]['weight'] == 'large' else lay['small']
        p = lambda i: (lay['nodes'][i]['x'], lay['nodes'][i]['y'])
        for l in self.links:
            a, b = p(l[0]), p(l[1])
            out.append(self.edge(l, [a, curve(a, b), b], r(l[0]), r(l[1])))
        for e in self.events:
            i = e['id']; (cx, cy), rr, side = p(i), r(i), lay['nodes'][i]['side']
            tx, ty, cls = {'below': (cx, cy + rr + 17, ''), 'above': (cx, cy - rr - 8, ''),
                           'right': (cx + rr + 6, cy + 5, ' s'), 'left': (cx - rr - 6, cy + 5, ' e')}[side]
            out.append(self.star(e, cx, cy, rr, f'<text class="name{cls}" x="{tx:.1f}" y="{ty}">{self.h(self.labels[i])}</text>'))
        return (f'<svg class="map wide" viewBox="0 0 {w} {ht}" role="group" aria-label="{self.h(self.t["mapLabel"])}">'
                + ''.join(out) + '</svg>')

    def network_phone(self):
        """One row per development, seven columns, time runs downwards."""
        col = lambda k: 52 + 22 * TRACKS.index(k)
        y, pos, out, rows, heads_at, last = 0, {}, [], [], [], None
        for a, b in PERIODS:
            members = [e for e in self.events if a <= e['year'] <= b]
            top = y
            heads = ''.join(f'<text class="colhead t-{k}" transform="translate({col(k) + 4} {y + 86}) rotate(-62)">{self.t["tracks"][k]}</text>' for k in TRACKS)
            heads_at.append(f'<g class="era-head" data-year="{max(a, 1843)}">{heads}<text class="era-name" x="218" y="{y + 82}">{self.period(a, b)}</text></g>')
            y += 108
            for e in members:
                big = e['weight'] == 'large'
                y += 5 if big else 0
                pos[e['id']] = (col(e['track']), y, 12 if big else 7)
                year = f'<text class="tick" x="20" y="{y + 5}">{e["year"]}</text>' if e['year'] != last else ''
                last = e['year']
                r = 12 if big else 7
                label = f'{year}<path class="leader" d="M{col(e["track"]) + r + 5} {y}H200"/><text class="name s" x="206" y="{y + 5}">{self.h(self.labels[e["id"]])}</text>'
                hit = f'<rect class="hit" x="0" y="{y - 13}" width="354" height="26"/>'
                rows.append(self.star(e, col(e['track']), y, r, label).replace('<circle class="hit"', hit + '<circle class="hit"', 1))
                y += 32 if big else 27
            heads_at[-1] = heads_at[-1].replace('<g ', f'<g data-top="{top}" data-bottom="{y - 6}" ', 1)
        for l in self.links:
            (x0, y0, r0), (x1, y1, r1) = pos[l[0]], pos[l[1]]
            if x0 == x1:
                bend = 9 + min(12, (y1 - y0) * .04)
                bend = -bend if x0 > 150 or (x0 > 60 and l[2] != 'development') else bend
                pts = [(x0, y0), (x0 + 2 * bend * .8, (y0 + y1) / 2), (x1, y1)]
            else:
                pts = [(x0, y0), (x0, y0 + (y1 - y0) * .55), (x1, y1 - (y1 - y0) * .55), (x1, y1)]
            out.append(self.edge(l, pts, r0, r1, y1 - y0 > FAR))
        return (f'<svg class="map phone" viewBox="0 0 354 {y}" role="group" aria-label="{self.h(self.t["mapLabel"])}">'
                + ''.join(out + heads_at + rows) + '</svg>')

    def period(self, a, b):
        if a == PERIODS[0][0]:
            return self.t['until'].format(b)
        if b == PERIODS[-1][1]:
            return self.t['since'].format(a)
        return f'{a}–{b}'

    def network(self):
        t = self.t
        defs = ''.join(f'<radialGradient id="g-{k}" cx="32%" cy="26%" r="80%"><stop class="s0"/><stop class="s1 t-{k}" offset=".25"/><stop class="s2" offset="1"/></radialGradient>'
                       for k in TRACKS + ['forecast'])
        kinds = ''.join(f'<li><svg width="44" height="12" aria-hidden="true"><g class="edge {k}"><path d="M1 6H40"/><path class="head" d="M34 3L41 6L34 9"/></g></svg>{t["kinds"][k]}</li>' for k in KINDS)
        sizes = (f'<li><svg width="50" height="24" aria-hidden="true"><circle class="globe" cx="13" cy="12" r="11" fill="url(#g-hardware)"/><circle class="globe" cx="40" cy="12" r="5" fill="url(#g-hardware)"/></svg>{t["sizes"]}</li>')
        words = {k: t[k] for k in ('close', 'before', 'after', 'toEntry', 'alone')}
        data = ' '.join(f'data-{re.sub("([A-Z])", lambda m: "-" + m[1].lower(), k)}="{self.h(v)}"' for k, v in words.items())
        return f'''<section id="network" aria-labelledby="h-network"><h2 id="h-network">{t["netTitle"]}</h2><p>{t["netText"]} <span class="hint" hidden>{t["netPick"]} <span class="keys">{t["netKeys"]}</span></span></p>
<svg class="defs" width="0" height="0" aria-hidden="true"><defs>{defs}</defs></svg>
<ul class="key">{kinds}{sizes}</ul>
<a class="skip" href="#forecasts">{t["skipNet"]}</a>
<div class="atlas" {data}>{self.network_wide()}{self.network_phone()}<aside class="peek" hidden aria-live="polite" aria-label="{t["selection"]}"></aside></div></section>'''

    # ---- forecasts ------------------------------------------------------
    @staticmethod
    def lane(t):
        for (a, x), (b, y) in zip(LANE, LANE[1:]):
            if a <= t <= b:
                return round((x + (t - a) / (b - a) * (y - x)) * 100, 2)
        raise ValueError(t)

    def window(self, p):
        a, b = p['targetFrom'], p['targetTo']
        a, b = (int(v) if v else None for v in (a, b))
        if p.get('kind') == 'position':
            return self.t['position']
        if a and b and a != b:
            return f'{a}–{b}'
        if a and b:
            return str(b)
        if b:
            return self.t['by'].format(b)
        return self.t['from'].format(a) if a else self.t['noTarget']

    def mark(self, status):
        shape = {'open': '<circle r="5.5" class="hollow"/>',
                 'came-true': '<circle r="7" class="full"/><path class="cut" d="M-3.2 .2L-1 2.8L3.4 -2.6"/>',
                 'missed': '<path class="cross" d="M-5 -5L5 5M-5 5L5 -5"/>',
                 'partly': '<circle r="5.5" class="hollow"/><path class="full" d="M0 -5.5A5.5 5.5 0 0 0 0 5.5Z"/>',
                 'not-testable': '<path class="hollow" d="M0 -6.5L6.5 0L0 6.5L-6.5 0Z"/>'}[status]
        return shape

    def track(self, person):
        """One line per statement, from the day it was made to its target."""
        rel = {(r['from'], r['to']): r['kind'] for r in self.people['relations']}
        ids = self.order(person)
        y, ys, out = 17, {}, []
        for n, i in enumerate(ids):
            if n:
                y += 20 if any((j, i) in rel for j in ids[:n]) else 29
            ys[i] = y
        later = {a for a, b in rel if rel[a, b] == 'revision'}
        for (a, b), kind in rel.items():
            if a in ys:
                pa, pb = self.said[a], self.said[b]
                out.append(f'<line class="tie {kind}" data-from="{pa["saidOn"][:4]}" data-to="{pb["saidOn"][:4]}" x1="{self.lane(when(pa["saidOn"]))}%" y1="{ys[a]}" x2="{self.lane(when(pb["saidOn"]))}%" y2="{ys[b]}"/>')
        for i in ids:
            p, y = self.said[i], ys[i]
            x = self.lane(when(p['saidOn']))
            a, b = (int(v) if v else None for v in (p['targetFrom'], p['targetTo']))
            s = ''
            if a or b:
                end = self.lane((b or a) + .5)
                s += f'<line class="reach" x1="{x}%" y1="{y}" x2="{self.lane((a or b) + .5)}%" y2="{y}"/>'
                if a and b and a != b:
                    s += f'<line class="span" x1="{self.lane(a + .5)}%" y1="{y}" x2="{end}%" y2="{y}"/>'
                beside = f'<g transform="translate(17 0)">' if end - x < 2.5 else '<g>'
                s += f'<svg x="{x if end - x < 2.5 else end}%" y="{y}" overflow="visible">{beside}{self.mark(p["status"])}<text class="goal" x="12" y="4.5">{self.window(p)}</text></g></svg>'
            else:
                right = x < 45
                s += f'<svg x="{x}%" y="{y}" overflow="visible"><text class="goal{"" if right else " e"}" x="{14 if right else -14}" y="4.5">{self.window(p)}</text></svg>'
            ball = '<rect class="ball position" x="-5.5" y="-5.5" width="11" height="11" rx="2"/>' if p.get('kind') == 'position' else '<circle class="ball" r="6.5" fill="url(#g-forecast)"/>'
            s += f'<svg x="{x}%" y="{y}" overflow="visible">{ball}</svg>'
            out.append(f'<g class="{"old" if i in later else "now"}" data-year="{p["saidOn"][:4]}">{s}</g>')
        return f'<svg class="track-line" width="100%" height="{y + 17}" aria-hidden="true">{"".join(out)}</svg>'

    def order(self, person):
        """Statements by date, but revisions directly after what they revise."""
        nxt = {r['from']: r['to'] for r in self.people['relations']}
        rest, out = list(person['statements']), []
        while rest:
            i = rest.pop(0)
            out.append(i)
            while nxt.get(i) in rest:
                i = nxt[i]
                rest.remove(i); out.append(i)
        return out

    def statement(self, i, person):
        p, t = self.said[i], self.t
        d, goal = p[self.lang], self.window(p)
        when_ = self.date(p['saidOn'])
        arrow = f'{when_} · {goal}' if p.get('kind') == 'position' or not (p['targetFrom'] or p['targetTo']) else f'{when_} <span aria-hidden="true">→</span><span class="sr"> {t["target"]}</span> {goal}'
        tie = ''
        for r in self.people['relations']:
            if r['to'] == i:
                tie = f'<p class="tie-note {r["kind"]}">{t["ties"][r["kind"]].format(self.date(self.said[r["from"]]["saidOn"]))}</p>'
        with_ = person.get('jointWith', {}).get(i)
        lang = 'de' if i.startswith('lem-') else 'ko' if re.search('[가-힣]', p['quote']) else 'en'
        checks = [f'<b>{t["evidence"]}</b> ' + self.a(p['statusSource'], t['evidenceLink'])] if p['statusSource'] and p['statusSource'] != p['sourceUrl'] else []
        checks += [f'<b>{t["alsoSee"]}</b> ' + self.source(o['title'], o['url'], o.get('date')) for o in p.get('otherSources', []) if o.get('url') and o['url'] != p['statusSource']]
        return f'''<article class="saying" id="s-{i}" data-year="{p["saidOn"][:4]}"><p class="tag t-forecast">{arrow}</p><h4>{self.h(d["subject"])}</h4>{f'<p class="with">{with_[self.lang]}</p>' if with_ else ''}{tie}
<blockquote{'' if lang == self.lang else f' lang="{lang}"'}>{self.raw_quote(p["quote"])}</blockquote>{f'<p class="seen">{t["seen"][p["quoteSeen"]]}</p>' if p.get("quoteSeen") else ""}<p>{self.h(d["summary"])}</p>{self.figure(i)}
<p><b>{t["status"]}: {t["statusWords"][p["status"]]}.</b> {self.h(d["statusReason"])}</p><p><b>{t["limits"]}</b> {self.h(d["limits"])}</p>
<p class="src"><b>{t["source"]}</b> {self.source(p["sourceTitle"], p["sourceUrl"], p["sourceDate"])}{''.join('<br>' + c for c in checks)}</p></article>'''

    def person(self, q):
        t, ids = self.t, self.order(q)
        count = {}
        for i in ids:
            count[self.said[i]['status']] = count.get(self.said[i]['status'], 0) + 1
        years = sorted({self.said[i]['saidOn'][:4] for i in ids})
        span = years[0] if len(years) == 1 else f'{years[0]}–{years[-1]}'
        words = t['statusWords']
        state = words[next(iter(count))] if len(ids) == 1 else ', '.join(f'{count[s]}\u00a0{words[s]}' for s in STATUS if s in count)
        roles = list(dict.fromkeys(self.said[i][self.lang]['role'] for i in ids))
        role = roles[-1] + (f' · {q["group"][self.lang]}' if q.get('group') and q['group'][self.lang] not in roles[-1] else '')
        many = f' · {t["nStatements"].format(len(ids))}' if len(ids) > 1 else ''
        return f'''<details class="person" id="p-{q["id"]}"><summary><span class="pname" role="heading" aria-level="3">{self.h(q["short"][self.lang])}</span> <span class="state">{span}{many} · {state}</span> <span class="track-box">{self.track(q)}</span></summary>
<div class="inside" id="v-{q["id"]}"><p class="role">{f'<b>{self.h(q["name"][self.lang])}</b><br>' if q["name"] != q["short"] else ''}{self.h(role)}</p><div class="cards{" one" if len(ids) == 1 else ""}">{"".join(self.statement(i, q) for i in ids)}</div></div></details>'''

    def forecasts(self):
        t = self.t
        lead = sorted((q for q in self.people['people'] if q.get('lead')), key=lambda q: q['lead'])
        rest = [q for q in self.people['people'] if not q.get('lead')]
        tally = {s: sum(p['status'] == s for p in self.said.values()) for s in STATUS}
        score = ''.join(f'<li><svg width="18" height="18" viewBox="-9 -9 18 18" aria-hidden="true">{self.mark(s)}</svg><b>{n}</b> {t["statusWords"][s]}</li>' for s, n in tally.items())
        ticks = [1843, 1950, 2000, 2020, 2024, 2026, 2028, 2030, 2050]
        axis = ''.join(f'<line class="tickline" x1="{self.lane(min(y + .5, 2050))}%" x2="{self.lane(min(y + .5, 2050))}%" y1="24" y2="34"/><text class="tick{" roomy" if y in (1843, 2020, 2024, 2028) else ""}" x="{self.lane(min(y + .5, 2050))}%" y="17">{y}</text>' for y in ticks)
        a, b = self.lane(2020), self.lane(2030)
        axis += f'<rect class="stretch" x="{a}%" width="{b - a:.2f}%" y="38" height="20" rx="4"/><text class="stretch-name" x="{(a + b) / 2:.2f}%" y="52">{t["stretched"]}</text>'
        key = (f'<li><svg width="58" height="16" viewBox="0 -8 58 16" aria-hidden="true"><circle class="ball" cx="8" r="6.5" fill="url(#g-forecast)"/><line class="reach" x1="16" x2="44" y1="0" y2="0"/><g transform="translate(50 0)">{self.mark("open")}</g></svg>{t["keyLine"]}</li>'
               f'<li><svg width="30" height="16" viewBox="0 -8 30 16" aria-hidden="true"><line class="span" x1="3" x2="27" y1="0" y2="0"/></svg>{t["keySpan"]}</li>'
               f'<li><svg width="24" height="26" viewBox="0 -13 24 26" aria-hidden="true"><line class="tie revision" x1="7" y1="-7" x2="17" y2="7"/><circle class="ball" cx="7" cy="-7" r="5"/><circle class="ball" cx="17" cy="7" r="5"/></svg>{t["keyRevision"]}</li>'
               f'<li><svg width="24" height="26" viewBox="0 -13 24 26" aria-hidden="true"><line class="tie restatement" x1="7" y1="-7" x2="17" y2="7"/><circle class="ball" cx="7" cy="-7" r="5"/><circle class="ball" cx="17" cy="7" r="5"/></svg>{t["keyRestatement"]}</li>'
               f'<li><svg width="16" height="16" viewBox="-8 -8 16 16" aria-hidden="true"><rect class="ball position" x="-5.5" y="-5.5" width="11" height="11" rx="2"/></svg>{t["keyPosition"]}</li>')
        ruler = f'<div class="ruler" aria-hidden="true"><span class="track-box"><svg width="100%" height="60">{axis}</svg></span></div>'
        return f'''<section id="forecasts" aria-labelledby="h-forecasts"><h2 id="h-forecasts">{t["foreTitle"]}</h2><p>{t["foreText"].format(n=len(self.said), people=len(self.people["people"]))}</p>
<ul class="score">{score}</ul><ul class="key">{key}</ul><p class="warn">{t["stretchNote"]}</p>
<div class="lane">{ruler}{"".join(map(self.person, lead))}
<details class="others" open><summary><span role="heading" aria-level="3">{t["others"].format(n=len(rest))}</span></summary><div class="inside-others">{ruler}{"".join(map(self.person, rest))}</div></details></div></section>'''

    # ---- entries --------------------------------------------------------
    def entry(self, e):
        t, d, i = self.t, e['text'], e['id']
        rel = ''
        for word, rows in ((t['before'], [(a, k, u) for a, b, k, u in self.links if b == i]),
                           (t['after'], [(b, k, u) for a, b, k, u in self.links if a == i])):
            if rows:
                rel += f'<li><b>{word}:</b> ' + ', '.join(
                    f'<a href="#e-{o}">{self.h(self.labels[o])}</a> ({t["kinds"][k]}, {self.a(u, t["proof"])})' for o, k, u in rows) + '</li>'
        return f'''<details class="entry t-{e["track"]}" data-year="{e["year"]}"><summary><span class="tag"><i></i>{self.date(e["date"])} · {t["tracks"][e["track"]]}</span><span class="title" role="heading" aria-level="4">{self.h(d["title"])}</span></summary>
<div class="inside" id="e-{i}">{f'<span id="{i}"></span>' if e.get("eventRef") else ""}<p>{self.h(d["summary"])}</p>{self.figure(i)}<p><b>{t["why"]}</b> {self.h(d["why"])}</p><p><b>{t["limits"]}</b> {self.h(d["limits"])}</p>{f'<p>{t["twoDates"][i]}</p>' if i in t["twoDates"] else ""}{f'<ul class="rel">{rel}</ul>' if rel else ''}
<p class="src"><b>{t["source"]}</b> {self.source(e["sourceTitle"], e["sourceUrl"], e["sourceDate"])}</p></div></details>'''

    def entries(self):
        t, out = self.t, ''
        short = {i: q['short'][self.lang] for q in self.people['people'] for i in q['statements']}
        for a, b in PERIODS:
            rows = [e for e in self.events if a <= e['year'] <= b]
            big = ', '.join(self.h(self.labels[e['id']]) for e in rows if e['weight'] == 'large')
            said = sorted((p for p in self.said.values() if a <= int(p['saidOn'][:4]) <= b), key=lambda p: (p['saidOn'], p['id']))
            names = ', '.join(f'<a href="#s-{p["id"]}">{self.h(short[p["id"]])} {p["saidOn"][:4]}</a>' for p in said)
            out += f'''<details class="era" data-from="{a}" data-to="{b}"><summary><span class="era-title" role="heading" aria-level="3">{self.period(a, b)}</span><span class="era-count">{t["nEntries"].format(len(rows))}</span><span class="era-big">{big}</span></summary>
<div class="inside"><div class="entries">{"".join(map(self.entry, rows))}</div><p class="said"><b>{t["saidThen"]}</b> {names}</p></div></details>'''
        return f'<section id="entries" aria-labelledby="h-entries"><h2 id="h-entries">{t["entriesTitle"]}</h2><p>{t["entriesText"]}</p>{out}</section>'

    # ---- growth ---------------------------------------------------------
    @staticmethod
    def gx(year):
        return round((year - 1940) / 87 * 100, 2)

    def axis_row(self):
        ticks = ''.join(f'<text class="tick{"" if y in (1940, 1960, 1980, 2000, 2026) else " roomy"}" x="{self.gx(y)}%" y="17">{y}</text>' for y in (1940, 1950, 1960, 1970, 1980, 1990, 2000, 2010, 2020, 2026))
        return f'<div class="plot axis" aria-hidden="true"><span></span><svg width="100%" height="24">{ticks}</svg></div>'

    def plot(self, sid, step, px, color, named, linear=None):
        s, t = self.series[sid], self.t
        pts, d = s['points'], s[self.lang]
        # Without a licence the data hold only rounded positions on the scale, not the published values.
        own = s.get('valuesWithheld')
        if linear:
            lo, hi = linear
            f = lambda v: (v - lo) / (hi - lo)
            height, marks = px, [(v, f'{v} %' if self.lang == 'de' else f'{v}%') for v in range(lo, hi + 1, step)]
        else:
            logs = [p['position'] if own else math.log10(p['value']) for p in pts]
            lo, hi = math.floor(min(logs)), math.ceil(max(logs))
            f = lambda v: (v - lo) / (hi - lo)
            height = (hi - lo) * px
            marks = [(n, f'10<tspan class="exp" dy="-5">{str(n).replace("-", "−")}</tspan>' if not 0 <= n <= 3 else self.num(10 ** n)) for n in range(hi, lo - 1, -step)]
        y = lambda v: round(12 + (1 - f(v)) * height, 1)
        at = {id(p): p['value'] if linear else v for p, v in zip(pts, pts if linear else logs)}
        left = ''.join(f'<text class="scale" x="50" y="{y(v) + 5}">{w}</text>' for v, w in marks)
        body = ''.join(f'<line class="grid" x1="0" x2="100%" y1="{y(v)}" y2="{y(v)}"/>' for v, _ in marks)
        for p in pts:
            tip = f'{p["year"]} · {p["label"]}'
            body += f'<g data-year="{p["year"]}"><circle class="point" cx="{self.gx(p["year"])}%" cy="{y(at[id(p)])}" r="4.5"><title>{self.h(tip)}</title></circle>'
            if p['label'] in named and (sid != 'hardware-top500' or p['year'] in (1993, 2026)):
                dx, dy, roomy = named[p['label']]
                anchor = 'e' if dx < 0 else 's' if dx > 0 else ''
                body += f'<svg x="{self.gx(p["year"])}%" y="{y(at[id(p)])}" overflow="visible"><text class="pname-svg {anchor}{" roomy" if roomy else ""}" x="{dx}" y="{dy}">{self.h(p["label"])}</text></svg>'
            body += '</g>'
        first, end = pts[0], pts[-1]
        plain = lambda v: re.sub(r'<sup>(-?\d+)</sup>', r'^\1', self.value(v))
        unit = s['unit'] if s['unit'] != '×' else t['factor']
        if own:
            alt = t['plotAltRange'].format(title=d['title'], n=len(pts), a=first['year'], b=end['year'], lo=plain(10.0 ** lo), hi=plain(10.0 ** hi), u=unit)
        else:
            alt = t['plotAlt'].format(title=d['title'], n=len(pts), a=first['year'], b=end['year'], va=plain(first['value']), vb=plain(end['value']), u=unit)
        scale = t['linear'] if linear else t['log']
        return f'''<div class="series c-{color}"><h4>{t["short"][sid]} <small>{self.h(t["units"].get(s["unit"], s["unit"]))} · {scale}</small></h4>
<div class="plot"><svg width="56" height="{height + 24}" aria-hidden="true">{left}</svg><svg role="img" aria-label="{self.h(alt)}" width="100%" height="{height + 24}">{body}</svg></div></div>'''

    def info(self, sid):
        s, t = self.series[sid], self.t
        d = s[self.lang]
        head = f'''<details class="info"><summary>{t["short"][sid]}: {t["infoShort" if s.get("valuesWithheld") else "infoTitle"]}</summary><div class="inside"><p><b>{self.h(d["title"])}</b></p><p>{self.h(d["definition"])}</p><p><b>{t["limits"]}</b> {self.h(d["limits"])}</p>
<p class="src"><b>{t["source"]}</b> {self.source(s["sourceTitle"], s["sourceUrl"], s["sourceDate"])} · {t["rights"]}: '''
        if s.get('valuesWithheld'):
            return head + f'{t["noLicence"][sid]}</p><p>{t["withheld"]}</p></div></details>'
        rows = ''.join(f'<tr data-year="{p["year"]}"><td>{p["year"]}</td><td>{self.h(p["label"])}</td><td>{self.value(p["value"])}</td><td>{self.a(p["sourceUrl"], t["source1"])}</td></tr>' for p in s['points'])
        lic = self.a(s['licenseUrl'], s['license']) if len(s['license']) < 30 else self.a(s['licenseUrl'], t['rightsLink'])
        notice = s.get('licenseNotice')
        note = f'<p class="fine" lang="en">{escape(notice)}</p>' if notice and len(notice) < 400 else ''
        if notice and not note:
            paragraphs = ''.join(f'<p lang="en">{escape(x)}</p>' for x in notice.strip().split('\n\n'))
            note = f'<details class="fine"><summary>{t["bsd"]}</summary><div class="inside">{paragraphs}</div></details>'
        return head + f'''{lic}</p>{note}
<table><caption>{t["values"]} · {self.h(t["units"].get(s["unit"], s["unit"]))}</caption><thead><tr><th scope="col">{t["year"]}</th><th scope="col">{t["what"]}</th><th scope="col">{t["val"]}</th><th scope="col">{t["source"].rstrip(":")}</th></tr></thead><tbody>{rows}</tbody></table></div></details>'''

    def marks(self, phone):
        """Dated names under the common axis, stacked so that no two meet."""
        table = load(DATA / 'widths.json')['regular']
        wide = 268 if phone else 960
        models = ['ADALINE', 'Neocognitron', 'LSTM', 'AlexNet', 'Transformer', 'BERT-Large', 'GPT-3 175B (davinci)', 'Llama 3.1-405B']
        short = {'GPT-3 175B (davinci)': 'GPT-3', 'BERT-Large': 'BERT', 'Llama 3.1-405B': 'Llama 3.1'}
        items = [(m['year'], m['language'], 'lang') for m in self.growth['languages']]
        items += [(p['year'], short.get(p['label'], p['label']), 'model') for p in self.series['training']['points'] if p['label'] in models]
        ends, out, deepest = [], '', 0
        for year, name, kind in sorted(items):
            x = self.gx(year)
            w = sum(table.get(c, 600) for c in name) / 1000 * 14 * 1.05 + 18
            at = x / 100 * wide
            side = 'e' if at + w > wide else 's'
            lo = at - w if side == 'e' else at
            row = next((n for n, end in enumerate(ends) if end + 8 <= lo), len(ends))
            if row == len(ends):
                ends.append(0)
            ends[row] = lo + w
            y = 22 + 24 * row
            deepest = max(deepest, y)
            shape = '<circle r="5"/>' if kind == 'lang' else '<path d="M0 -6L6 0L0 6L-6 0Z"/>'
            out += f'<g class="{kind}" data-year="{year}"><line class="drop" x1="{x}%" x2="{x}%" y1="0" y2="{y}"/><svg x="{x}%" y="{y}" overflow="visible">{shape}<text class="{side}" x="{-11 if side == "e" else 11}" y="5">{self.h(name)}</text></svg></g>'
        return f'<svg class="{"phone" if phone else "wide"} marks" width="100%" height="{deepest + 16}" aria-hidden="true"><line class="base" x1="0" x2="100%" y1="0" y2="0"/>{out}</svg>'

    def computing(self):
        t = self.t
        top = self.series['hardware-top500']['points']
        ratio = self.series['hardware-top500']['ratio']
        size = [10 ** (p['position'] - top[-1]['position']) for p in top]
        bars = ''.join(f'<rect class="bar" data-year="{p["year"]}" x="{(p["year"] - 1993) / 34 * 100 + .4:.2f}%" width="2.1%" y="{12 + 200 * (1 - v):.1f}" height="{200 * v:.1f}"><title>{p["year"]} · {self.h(p["label"])}</title></rect>' for p, v in zip(top, size))
        bars += ''.join(f'<text class="tick" x="{(y - 1993) / 34 * 100 + 1.45:.2f}%" y="232">{y}</text>' for y in (1993, 2004, 2015, 2026))
        half = next(p for p, v in zip(top, size) if v >= .5)
        langs = ''.join(f'<li data-year="{m["year"]}"><b>{m["year"]} · {self.h(m["language"])}.</b> {self.h(m[self.lang]["summary"])} {self.a(m["sourceUrl"], t["source1"])}</li>' for m in self.growth['languages'])
        main = [('hardware-nordhaus', 1, 22, 'violet', {'ENIAC': (0, -10, True), 'Cray-2': (9, 0, False), 'Apple II': (9, 14, False)}),
                ('hardware-top500', 2, 22, 'mint', {'Numerical Wind Tunnel': (-11, 5, False), 'LineShine': (-9, -5, False)})]
        soft = [('training', 4, 11, 'blue', {'ADALINE': (9, 5, False), 'LSTM': (-10, -4, False), 'AlexNet': (-10, -2, False), 'GPT-3 175B (davinci)': (-12, 0, False)}),
                ('algorithms', 1, 60, 'gold', {'VGG16': (-10, 4, False), 'MobileNet V3 Large': (-11, -3, False)})]
        factor_word = self.num(ratio['millions'], 1)
        return f'''<section id="computing" aria-labelledby="h-computing"><h2 id="h-computing">{t["growTitle"]}</h2>
<div class="spot"><div class="spot-text"><p class="kicker">TOP500 · LINPACK</p><h3>{t["spotTitle"].format(f=factor_word)}</h3><p>{t["spotText"].format(days=self.num(ratio['days'], 0))}</p><p class="small">{t["spotLimits"]}</p></div>
<figure><svg role="img" aria-label="{t["spotAlt"].format(half=half["year"])}" width="100%" height="240">{bars}</svg><figcaption>{t["spotCaption"]}</figcaption></figure></div>
<h3>{t["axisTitle"]}</h3><p>{t["axisText"]}</p>
<div class="board"><p class="group">{t["groupHardware"]}</p>{self.axis_row()}{"".join(self.plot(*m) for m in main)}<p class="group">{t["groupSoftware"]}</p>{self.axis_row()}{"".join(self.plot(*m) for m in soft)}{self.plot("algorithm-share-imagenet", 25, 130, "rose", {"ResNeXt-101 (64×4d)": (9, 0, False), "ResNeXt-101": (-10, -4, False)}, (0, 100))}
<div class="series"><h4>{t["marksTitle"]} <small><span class="lang"><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><circle r="5"/></svg> {t["langKey"]}</span> <span class="model"><svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true"><path d="M0 -6L6 0L0 6L-6 0Z"/></svg> {t["modelKey"]}</span></small></h4><div class="plot"><span></span><div>{self.marks(False)}{self.marks(True)}</div></div><p class="dates">{t["dates"]}</p></div>{self.axis_row()}</div>
<div class="infos"><p>{self.h(self.growth[self.lang]["limits"])}</p>{"".join(map(self.info, ["hardware-nordhaus", "hardware-top500", "training", "algorithms", "algorithm-share-imagenet"]))}
<details class="info"><summary>{t["langTitle"]}</summary><div class="inside"><p>{self.h(self.growth[self.lang]["languages"])}</p><ul class="langs">{langs}</ul></div></details>
<details class="info"><summary>{t["moreTitle"]}</summary><div class="inside"><div class="board">{self.axis_row()}{self.plot("hardware", 1, 40, "mint", {})}{self.plot("hardware-tensor", 1, 60, "rose", {})}{self.plot("algorithm-parameter-efficiency", 1, 60, "gold", {})}</div>{"".join(map(self.info, ["hardware", "hardware-tensor", "algorithm-parameter-efficiency"]))}</div></details></div></section>'''

    # ---- page -----------------------------------------------------------
    def article(self):
        """Everything inside <main>."""
        t = self.t
        factor = self.num(self.series['hardware-top500']['ratio']['millions'], 1)
        tiles = ''.join(f'<li><a href="#{k}"><b>{a.format(f=factor, e=len(self.events), s=len(self.said), l=len(self.links))}</b><span>{b.format(l=len(self.links))}</span></a></li>' for k, a, b in t['tiles'])
        lead = sorted((q for q in self.people['people'] if q.get('lead')), key=lambda q: q['lead'])
        names = ''.join(f'<li><a href="#v-{q["id"]}">{self.h(q["name"][self.lang])}</a></li>' for q in lead)
        buttons = f'<button type="button" aria-pressed="true" value="0:9999">{t["all"]}</button>' + ''.join(f'<button type="button" aria-pressed="false" value="{a}:{b}">{self.period(a, b)}</button>' for a, b in PERIODS)
        return f'''<h1>{t["title"]}</h1>
<p class="lead">{t["lead"].format(e=len(self.events), s=len(self.said))}</p>
<div role="navigation" aria-label="{t["onPage"]}"><ul class="tiles">{tiles}</ul></div>
<div class="voices"><span id="voices">{t["voices"]}</span><ul aria-labelledby="voices">{names}</ul></div>
<p class="notice">{t["fiction"]} {t["disclosure"]}</p>
<div class="filter" hidden><span id="flabel">{t["period"]}</span><div role="group" aria-labelledby="flabel">{buttons}</div><p role="status" data-text="{t["shown"]}"></p></div>
{self.network()}
{self.forecasts()}
{self.entries()}
{self.computing()}
<p class="end">{t["asOf"].format(self.date(AS_OF))} {t["opened"].format(self.date(self.opened()))}</p>'''

    def opened(self):
        """The last day on which a source was opened."""
        return max(x['checkedOn'] for x in [*self.events, *self.said.values(), self.growth, *self.growth['series'], *self.growth['languages']])


PAGE = 'events'  # the page that these functions make


def stylesheet(file=ROOT / 'assets/history.css'):
    """Stripes of ten years behind every track make the stretched axis visible."""
    css = file.read_text(encoding='utf-8')
    stops, years = [], [1843] + list(range(1850, 2051, 10))
    for n, (a, b) in enumerate(zip(years, years[1:])):
        tone = 'var(--stripe)' if n % 2 else 'transparent'
        stops.append(f'{tone} {Page.lane(a)}% {Page.lane(b)}%')
    if css.count('/*STRIPES*/') != 1:
        raise ValueError('Expected one place for the stripes')
    return css.replace('/*STRIPES*/', f'linear-gradient(90deg,{",".join(stops)})')
