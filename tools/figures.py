"""Small infographics of the history page: data/history/figures.json -> inline SVG.

All numbers and texts are in the data file. This module only knows how to draw thirteen kinds of
picture. The same input gives the same bytes. data-box names the room of a text; the tests measure it.
"""
import html
import json
import math
import re
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data/history"
WIDTHS = json.loads((DATA / "widths.json").read_text("utf-8"))
W, PAD = 320, 14
INNER = W - 2 * PAD
BG, BOX, TRACK = "#131e2a", "#273847", "#53657a"
INK, DIM = "#e2edfb", "#bdcbd9"
ACCENT = {"theory": "#99c7ff", "hardware": "#82e6d6", "software": "#e6b9ff", "algorithms": "#ffce86",
          "systems": "#9edffb", "neuroscience": "#ffa8c4", "society": "#bcdf91", "prediction": "#ffce86"}
MONTHS = {"de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split(),
          "en": "January February March April May June July August September October November December".split()}
WORDS = {
    "de": {"said": "Gesagt", "target": "Zieljahr", "none": "ohne Zieljahr", "by": "bis {b}", "from": "ab {a}",
           "range": "{a} bis {b}", "asof": "Stand", "status": "Status",
           "came-true": "eingetroffen", "partly": "teilweise gestützt", "missed": "nicht eingetroffen",
           "open": "offen", "not-testable": "nicht überprüfbar", "position": "Position, keine Vorhersage"},
    "en": {"said": "Said", "target": "Target year", "none": "no target year", "by": "by {b}", "from": "from {a}",
           "range": "{a} to {b}", "asof": "As of", "status": "Status",
           "came-true": "came true", "partly": "partly supported", "missed": "did not come true",
           "open": "open", "not-testable": "not testable", "position": "A position, not a forecast"}}


# ---------- numbers, dates, text ----------

def number(value, lang):
    text = f"{value:,.10g}" if isinstance(value, float) else f"{value:,}"
    if lang == "de":
        text = text.translate(str.maketrans(",.", ".,"))
    return text


def date(value, lang, form):
    parts = [int(p) for p in str(value).split("-")]
    if form == "year" or len(parts) == 1:
        return str(parts[0])
    month = MONTHS[lang][parts[1] - 1]
    if form == "month" or len(parts) == 2:
        return f"{month} {parts[0]}"
    return f"{parts[2]}. {month} {parts[0]}" if lang == "de" else f"{month} {parts[2]}, {parts[0]}"


def years(value):
    """A date as a decimal year, for positions on an axis."""
    parts = [int(p) for p in str(value).split("-")]
    return parts[0] + ((parts[1] - 1) if len(parts) > 1 else 0) / 12 + ((parts[2] - 1) if len(parts) > 2 else 0) / 365


def show(value, form, lang):
    if form in ("year", "month", "date"):
        return date(value, lang, form)
    text = number(value, lang)
    return text + ("\u00a0%" if lang == "de" else "%") if form == "pct" else text


def fill(text, values, lang):
    """Replace {name} and {name|pct|year|month|date} by values; a number stays with its noun."""
    text = re.sub(r"(\{\w+\}) (?=\S{1,11}(\s|$))", "\\1\u00a0", text)
    text = re.sub(r"\u00a0(von|of|zu|to) \{", "\u00a0\\1\u00a0{", text).replace(" = {", "\u00a0=\u00a0{")
    return re.sub(r"\{(\w+)(?:\|(\w+))?\}", lambda m: show(values[m[1]], m[2], lang), text)


def width(text, size=14, bold=False):
    table = WIDTHS["bold" if bold else "regular"]
    return sum(table.get(c, 600) for c in text if c != "\u00ad") * size / 1000


def wrap(text, room, size=14, bold=False):
    """Greedy lines; a soft hyphen marks where a long word may break."""
    lines, line = [], ""
    fits = lambda t: width(t, size, bold) <= room
    for word in text.split(" "):
        while not fits(f"{line} {word}" if line else word):
            parts = word.split("\u00ad")
            cuts = [c for c in range(len(parts) - 1, 0, -1)
                    if fits((line + " " if line else "") + "".join(parts[:c]) + "-")]
            if cuts:
                line += (" " if line else "") + "".join(parts[:cuts[0]]) + "-"
                word = "\u00ad".join(parts[cuts[0]:])
            elif not line:
                raise ValueError(f"word too long for {room:.0f}: {text!r}")
            lines.append(line)
            line = ""
        line += (" " if line else "") + word
    return [part.replace("\u00ad", "") for part in lines + [line]]


def balance(text, room, size, bold):
    """Centred text: the same number of lines, but of similar length."""
    lines = wrap(text, room, size, bold)
    low = room
    while len(lines) > 1 and low > room * .5:
        low -= 6
        try:
            trial = wrap(text, low, size, bold)
        except ValueError:
            break
        if len(trial) > len(lines) or sum(x.endswith("-") for x in trial) > sum(x.endswith("-") for x in lines):
            break
        lines = trial
    return lines


def n(value):
    return f"{value:.1f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)


# ---------- drawing ----------

class Sheet:
    def __init__(self, record, lang):
        self.r, self.lang, self.v, self.t = record, lang, record["values"], record[lang]
        self.c = ACCENT[record["track"]]
        self.out, self.y = [], 12

    def label(self, key):
        return fill(self.t["labels"][key], self.v, self.lang)

    def add(self, tag, **a):
        self.out.append(f"<{tag} " + " ".join(f'{k.replace("_", "-")}="{n(v)}"' for k, v in a.items() if v is not None) + "/>")

    def rect(self, x, y, w, h, fill=BOX, stroke=None, dash=False, rx=8):
        self.add("rect", x=x, y=y, width=w, height=h, rx=rx or None, fill=fill, stroke=stroke,
                 stroke_width=1.5 if stroke else None, stroke_dasharray="5 4" if dash else None)

    def dot(self, x, y, r, full=True, color=None):
        color = color or self.c
        self.add("circle", cx=x, cy=y, r=r, fill=color if full else BG, stroke=color, stroke_width=1.5)

    def path(self, d, color=None, w=2, dash=False):
        self.add("path", d=d, fill="none", stroke=color or self.c, stroke_width=w, stroke_dasharray="5 4" if dash else None)

    def arrow(self, x1, y1, x2, y2, dash=False, color=None):
        self.path(f"M{n(x1)} {n(y1)}L{n(x2)} {n(y2)}", color, dash=dash)
        self.head(x2, y2, math.atan2(y2 - y1, x2 - x1), color)

    def head(self, x, y, angle, color=None):
        a, b = angle + 2.55, angle - 2.55
        self.path(f"M{n(x + 8 * math.cos(a))} {n(y + 8 * math.sin(a))}L{n(x)} {n(y)}"
                  f"L{n(x + 8 * math.cos(b))} {n(y + 8 * math.sin(b))}", color)

    def text(self, text, x, y, w, anchor="start", size=14, bold=False, color=INK):
        """Lines of text in the box x, y (top), w; returns the height used."""
        if not text:
            return 0
        lines, step = (balance if anchor == "middle" else wrap)(text, w, size, bold), size + 4
        at = {"start": x, "middle": x + w / 2, "end": x + w}[anchor]
        for i, line in enumerate(lines):
            self.out.append(
                f'<text x="{n(float(at))}" y="{n(float(y + i * step + size))}" font-size="{size}"'
                + (' font-weight="700"' if bold else "")
                + (f' text-anchor="{anchor}"' if anchor != "start" else "")
                + f' fill="{color}" data-box="{n(float(x))} {n(float(y))} {n(float(w))} {len(lines) * step}">{html.escape(line)}</text>')
        return len(lines) * step

    def boxes(self, items, y, gap=10, x=PAD, w=INNER, natural=False):
        """A row of equally high boxes; items are (text, style). Returns middles and height."""
        if natural:
            ws = [max(30, width(t, 14, "bold" in s) + 18) for t, s in items]
            x += (w - sum(ws) - gap * (len(ws) - 1)) / 2
            if x < 6:
                raise ValueError("row too wide")
        else:
            ws = [(w - gap * (len(items) - 1)) / len(items)] * len(items)
        rows = max(len(wrap(t, bw - 12, 14, "bold" in s)) for (t, s), bw in zip(items, ws))
        h, mids = rows * 18 + 14, []
        for (t, s), bw in zip(items, ws):
            self.rect(x, y, bw, h, BG if "dash" in s else BOX, self.c, "dash" in s, 17 if "round" in s else 8)
            used = len(wrap(t, bw - 12, 14, "bold" in s)) * 18
            self.text(t, x + 6, y + (h - used) / 2 - 1, bw - 12, "middle", bold="bold" in s)
            mids.append(x + bw / 2)
            x += bw + gap
        return mids, h


# ---------- the thirteen templates ----------

def bars(s, o):
    """Two or more quantities from a common zero."""
    for number_, p in enumerate(o["panels"]):
        if number_:
            s.y += 10
        if p.get("head"):
            s.y += s.text(s.label(p["head"]), PAD, s.y, INNER, bold=True) + 4
        end, form = p["max"], p.get("form")
        px = lambda v: INNER * v / end
        for i in p["items"]:
            v = s.v[i["v"]]
            words = s.label(i["value"]) if "value" in i else show(v, form, s.lang)
            vw = width(words, 15, True) + 2
            s.text(words, W - PAD - vw, s.y, vw, "end", 15, True, s.c)
            s.y += s.text(s.label(i["label"]), PAD, s.y, INNER - vw - 8) + 4
            s.rect(PAD, s.y, INNER, 14, BG, TRACK, rx=0)
            s.rect(PAD, s.y, float(px(v)), 14, s.c, rx=0)
            if "to" in i:
                a, b = PAD + px(v), PAD + px(s.v[i["to"]])
                s.rect(a, s.y, b - a, 14, BG, s.c, rx=0)
            if "ref" in p:
                x = PAD + px(s.v[p["ref"]["v"]])
                s.path(f"M{n(float(x))} {n(s.y - 2)}v18", INK, 2)
            s.y += 22
        zero, last = (show(x, form, s.lang) + p.get("unit", "") for x in (0, end))
        if "ref" in p:
            x = PAD + px(s.v[p["ref"]["v"]])
            s.text(s.label(p["ref"]["label"]), x - 95, s.y, 190, "middle", color=INK)
        s.text(zero, PAD, s.y, 40, color=DIM)
        s.text(last, W - PAD - 60, s.y, 60, "end", color=DIM)
        s.y += 20


def tally(s, o):
    """Counted marks, full or empty: n of m."""
    for g in o["groups"]:
        per = s.v[g["per"]] if "per" in g else 1
        full, total = s.v[g["n"]] // per, s.v[g.get("m", g["n"])] // per
        cols = g.get("cols", min(total, 12))
        cell = min(INNER / cols, 24)
        s.y += s.text(s.label(g["label"]), PAD, s.y, INNER) + 6
        left = PAD + (INNER - cell * cols) / 2 if o.get("center") else PAD
        for i in range(total):
            s.dot(left + cell * (i % cols + .5), s.y + cell * (i // cols + .5), round(cell * .36, 1), i < full)
        s.y += cell * math.ceil(total / cols) + 10


def share(s, o):
    """One whole, divided in proportion."""
    if "groups" in o:
        for g in o["groups"]:
            s.y += s.text(s.label(g["head"]), PAD, s.y, INNER, bold=True) + 4
            share(s, g)
        return
    total, x, low = sum(s.v[p["v"]] for p in o["parts"]), float(PAD), 0
    for i, p in enumerate(o["parts"]):
        w = INNER * s.v[p["v"]] / total
        s.rect(x, s.y, w, 40, BOX if i else s.c, s.c, rx=0)
        s.text(s.label(p["value"]), x + 2, s.y + 10, w - 4, "middle", 16, True, INK if i else BG)
        low = max(low, s.text(s.label(p["label"]), x, s.y + 48, w - 6))
        x += w
    for i in range(1, o.get("cells", 0)):
        at = PAD + INNER * i / o["cells"]
        s.path(f"M{n(at)} {s.y + 32}v8", s.c if at > PAD + INNER * s.v[o["parts"][0]["v"]] / total else BG, 1.5)
    s.y += 48 + low + 6


def steps(s, o):
    """What happens one after the other, with a way back or past the middle."""
    side = o.get("back") or o.get("bypass")
    w, mids = (196 if side else 252), []
    x = PAD if side else (W - w) / 2
    for i, item in enumerate(o["items"]):
        if i:
            s.arrow(x + w / 2, s.y + 1, x + w / 2, s.y + 19, "dash" in item.get("style", ""))
            s.y += 22
        _, h = s.boxes([(s.label(item["label"]), item.get("style", ""))], s.y, x=x, w=w)
        mids.append(s.y + h / 2)
        s.y += h
    if side:
        a, b, right = mids[side["from"]], mids[side["to"]], x + w
        s.path(f"M{right + 1} {n(a)}H{right + 18}V{n(b)}H{right + 3}")
        s.head(right + 3, b, math.pi)
        words = s.label(side["label"])
        room = W - 8 - right - 24
        h = len(wrap(words, room)) * 18
        s.text(words, right + 24, (a + b) / 2 - h / 2, room, color=DIM)
    s.y += 6


def split(s, o):
    """Two sides of a distinction and what follows from it."""
    top, gap = s.y, 10
    w = (INNER - gap) / 2
    size = lambda c: (len(wrap(s.label(c["head"]), w - 14, 15, True)) * 19
                      + sum(len(wrap(s.label(k), w - 14)) * 18 + 6 for k in c["lines"]))
    h = max(size(c) for c in o["cols"]) + 14
    for i, c in enumerate(o["cols"]):
        x = PAD + i * (w + gap)
        s.rect(x, top, w, h, BG if c.get("dash") else BOX, s.c, c.get("dash"))
        y = top + 7
        y += s.text(s.label(c["head"]), x + 7, y, w - 14, "middle", 15, True, s.c)
        for k in c["lines"]:
            y += 6
            y += s.text(s.label(k), x + 7, y, w - 14, "middle")
    s.y = top + h
    if o.get("foot"):
        for i in (0, 1):
            s.path(f"M{n(PAD + w / 2 + i * (w + gap))} {n(s.y + 1)}V{n(s.y + 10)}H{W // 2}")
        s.arrow(W / 2, s.y + 10, W / 2, s.y + 22)
        s.y += 25
        s.y += s.boxes([(s.label(o["foot"]), "round")], s.y)[1]
    s.y += 6


def timeline(s, o):
    """Points and spans on one axis, to scale."""
    a, b = years(o["from"]), years(o["to"])
    left, room = PAD + 16, INNER - 32
    px = lambda d: left + room * (years(d) - a) / (b - a)
    ticks = [px(t) for t in o["ticks"]]
    for r in o["rows"]:
        s.y += s.text(s.label(r["label"]), PAD, s.y, INNER) + 9
        s.path(f"M{left} {n(s.y)}H{left + room}" + "".join(f"M{n(t)} {n(s.y - 4)}v8" for t in ticks), TRACK, 1.5)
        get = lambda k: px(s.v[r[k]])
        if "at" in r:
            s.dot(get("at"), s.y, 6)
        elif "said" in r:
            s.dot(get("said"), s.y, 5, False)
            s.arrow(get("said") + 6, s.y, get("to") - 6, s.y)
            s.dot(get("to"), s.y, 6)
        elif r.get("open"):
            s.dot(get("start"), s.y, 6)
            s.arrow(get("start") + 7, s.y, left + room + 12, s.y, True)
        else:
            x1, x2 = get("start"), get("end")
            s.rect(x1, s.y - 6, x2 - x1, 12, BG if r.get("approx") else s.c, s.c, r.get("approx"), 3)
        if "also" in r:
            s.rect(get("also") - 5, s.y - 5, 10, 10, INK, rx=0)
        s.y += 13
    for t, x in zip(o["ticks"], ticks):
        s.text(date(t, s.lang, "year"), x - 24, s.y, 48, "middle", color=DIM)
    s.y += 22


def network(s, o):
    """Who or what is connected with what, from top to bottom."""
    before = None
    for i, r in enumerate(o["rows"]):
        last = i == len(o["rows"]) - 1
        if r.get("label") and i == 0:
            s.y += s.text(s.label(r["label"]), PAD, s.y, INNER, "middle") + 6
        top = s.y + (34 if before else 0)
        if "dots" in r:
            count, cols = s.v[r["dots"]], r.get("cols", s.v[r["dots"]])
            cell = min(INNER / cols, 34)
            x0, r_ = (W - cell * cols) / 2, round(min(cell * .36, 9), 1)
            for k in range(count):
                s.dot(x0 + cell * (k % cols + .5), top + r_ + 1 + min(cell, 20) * (k // cols), r_)
            h = 2 * r_ + 2 + min(cell, 20) * (math.ceil(count / cols) - 1)
            mids = [x0 + cell * (k + .5) for k in range(cols)] if count == cols else [x0 + 6, W / 2, W - x0 - 6]
        else:
            mids, h = s.boxes([(s.label(k), style) for k, style in zip(r["items"], r.get("styles", [r.get("style", "")] * len(r["items"])))], top, natural=r.get("natural"))
        if before:
            pairs = o["edges"][i - 1] if o.get("edges") else "all"
            if pairs == "all":
                pairs = [[p, q] for p in range(len(before)) for q in range(len(mids))]
            for p, q, *how in pairs:
                x1, x2 = before[p], mids[q]
                if len(before) > 1 and len(mids) == 1:
                    x2 += max(-60, min(60, (before[p] - x2) * .3))
                if len(mids) > 1 and len(before) == 1:
                    x1 += max(-60, min(60, (mids[q] - x1) * .3))
                s.arrow(x1, s.y + 2, x2, top - 3, bool(how))
        before, s.y = mids, top + h
        if r.get("label") and i:
            if not last:
                raise ValueError("only the first and the last row may have a label")
            s.y += 6
            s.y += s.text(s.label(r["label"]), PAD, s.y, INNER, "middle")
    s.y += 8


def sequence(s, o):
    """A row of signs or words with arcs above and groups below."""
    items = [(s.label(k) if k else "", "bold" if i in o.get("hi", []) else "dash" if i in o.get("dash", []) else "")
             for i, k in enumerate(o["tokens"])]
    if o.get("arcs"):
        high = max(abs(a - b) for a, b in o["arcs"]) * 10 + 14
        if o.get("arcLabel"):
            s.y += s.text(s.label(o["arcLabel"]), PAD, s.y, INNER, "middle", color=DIM)
        s.y += high
    mids, h = s.boxes(items, s.y, 6, natural=True)
    for a, b in o.get("arcs", []):
        up = abs(a - b) * 10 + 10
        x1, x2 = mids[a], mids[b] + (7 if a > b else -7)
        s.path(f"M{n(x1)} {n(s.y - 2)}C{n(x1)} {n(s.y - up * 1.3)} {n(x2)} {n(s.y - up * 1.3)} {n(x2)} {n(s.y - 4)}")
        s.head(x2, s.y - 3, math.pi / 2)
    s.y += h
    if o.get("groups"):
        edge = lambda i: PAD if i < 0 else W - PAD if i >= len(mids) - 1 else (mids[i] + mids[i + 1]) / 2
        low = 0
        for a, b, key in o["groups"]:
            s.path(f"M{n(mids[a] - 10)} {n(s.y + 5)}v6H{n(mids[b] + 10)}v-6", DIM, 1.5)
            x1, x2 = edge(a - 1) + 3, edge(b) - 3
            low = max(low, s.text(s.label(key), x1, s.y + 16, x2 - x1, "middle"))
        s.y += 16 + low
    if o.get("reader"):
        s.arrow(W / 2, s.y + 24, W / 2, s.y + 5)
        s.y += 27
        s.y += s.boxes([(s.label(o["reader"]), "round")], s.y)[1]
    s.y += 8


def checklist(s, o):
    """Cases and the answer to each, in words and with a mark."""
    if o.get("head"):
        s.y += s.text(s.label(o["head"]), PAD, s.y, INNER, bold=True) + 4
    aw = max(width(s.label(r["word"]), 14, True) for r in o["rows"]) + 2
    for r in o["rows"]:
        s.path(f"M{PAD} {n(s.y)}H{W - PAD}", TRACK, 1)
        s.y += 6
        s.text(s.label(r["word"]), W - PAD - aw, s.y, aw, "end", bold=True, color=s.c if r["ok"] else INK)
        x, y = PAD, s.y + 9
        s.path(f"M{x + 1} {n(y)}l4 5 8 -10" if r["ok"] else f"M{x + 2} {n(y - 5)}l10 10m0 -10l-10 10", s.c if r["ok"] else INK)
        s.y += s.text(s.label(r["label"]), PAD + 21, s.y, INNER - 21 - aw - 8) + 6
    s.y += 2


def tree(s, o):
    """Repeated choice: every step multiplies the number of ways."""
    k, levels = s.v[o["branch"]], s.v[o["levels"]]
    names = [fill(s.t["labels"][o["level"]], {"i": i}, s.lang) for i in range(1, levels + 1)] if "level" in o else []
    lw = max([width(x) for x in names] or [0]) + (8 if names else 0)
    counts = [number(k ** i, s.lang) for i in range(levels + 1)]
    cw = width(counts[-1], 15, True) + 12
    x0, room, gap = PAD + lw, INNER - lw - cw, 38
    at = lambda level, i: (x0 + room * (i + .5) / k ** level, s.y + 8 + level * gap)
    for level in range(levels):
        for i in range(k ** (level + 1)):
            (x1, y1), (x2, y2) = at(level, i // k), at(level + 1, i)
            s.path(f"M{n(x1)} {n(y1)}L{n(x2)} {n(y2)}", TRACK if level else s.c, 1.2)
    for level in range(levels + 1):
        r = max(1.4, min(6, room / k ** level * .38))
        for i in range(k ** level):
            s.dot(*at(level, i), round(r, 1))
        y = s.y + level * gap
        s.text(counts[level], W - PAD - cw, y - 1, cw, "end", 15, True, s.c)
        if level and names:
            s.text(names[level - 1], PAD, y, lw)
    s.y += levels * gap + 24


def grids(s, o):
    """Small cell pictures: patterns, positions, a way round something."""
    gs = o["grids"]
    gap = 26 if o.get("arrows") else 14
    w, top, low, sizes = (INNER - gap * (len(gs) - 1)) / len(gs), s.y, 0, []
    for g in gs:
        g = dict(g)
        if "count" in g:
            total, cols = s.v[g["count"]], g["cols"]
            g["rows"] = ["#" * min(cols, total - i) for i in range(0, total, cols)]
        elif "table" in g:
            g["rows"] = [g["cell"] * s.v[g["table"][1]]] * s.v[g["table"][0]]
        sizes.append((g, min(g.get("cell_max", 26), w / max(map(len, g["rows"])))))
    tall = max(len(g["rows"]) * c for g, c in sizes)
    for i, (g, c) in enumerate(sizes):
        x0 = PAD + i * (w + gap) + (w - c * max(map(len, g["rows"]))) / 2
        y0 = top + (tall - c * len(g["rows"])) / 2
        for y, row in enumerate(g["rows"]):
            for x, ch in enumerate(row):
                cx, cy = x0 + x * c, y0 + y * c
                s.rect(cx + .8, cy + .8, c - 1.6, c - 1.6, s.c if ch == "#" else TRACK if ch == "x" else BG, TRACK if ch != "#" else s.c, rx=0)
                if ch == "x":
                    s.path(f"M{n(cx + 5)} {n(cy + 5)}L{n(cx + c - 5)} {n(cy + c - 5)}m0 {n(10 - c)}L{n(cx + 5)} {n(cy + c - 5)}", INK, 1.5)
                elif ch == "o":
                    s.dot(cx + c / 2, cy + c / 2, 4)
                elif ch not in "#.":
                    s.text(s.t["labels"].get("cell" + ch, ch), cx, cy + c / 2 - 9, c, "middle", bold=True)
        if i and o.get("arrows"):
            s.arrow(PAD + i * (w + gap) - gap + 4, top + tall / 2, PAD + i * (w + gap) - 4, top + tall / 2)
        if g.get("label"):
            low = max(low, s.text(s.label(g["label"]), PAD + i * (w + gap) - 5, top + tall + 6, w + 10, "middle"))
    s.y = top + tall + 6 + low + 6
    if o.get("foot"):
        s.arrow(W / 2, s.y - 3, W / 2, s.y + 14)
        s.y += 17
        s.y += s.boxes([(s.label(o["foot"]), "round")], s.y)[1] + 6


def curve(s, o):
    """Growth on a logarithmic axis; dashed from the point where the forecast begins."""
    marks, bottom, height = o["marks"], 24, 132
    names = [number(m, s.lang) for m in marks]
    left = PAD + max(map(width, names)) + 10
    room, top = W - PAD - 16 - left, s.y + 9
    a, b = years(o["from"]), years(o["to"])
    lo, hi = math.log10(marks[0]), math.log10(marks[-1])
    px = lambda t: left + 8 + (room - 8) * (years(t) - a) / (b - a)
    py = lambda v: top + height * (hi - math.log10(v)) / (hi - lo)
    for m, name in zip(marks, names):
        s.path(f"M{n(left)} {n(py(m))}H{W - PAD}", TRACK, 1)
        s.text(name, PAD, py(m) - 10, left - PAD - 6, "end", color=DIM)
    floor = top + height + bottom
    s.path(f"M{n(left)} {n(floor)}H{W - PAD}" + "".join(f"M{n(px(t))} {n(floor - 4)}v8" for t in o["ticks"]), TRACK, 1.5)
    pts = [(px(s.v[p["t"]]), py(s.v[p["v"]])) for p in o["points"]]
    for i in range(1, len(pts)):
        (x1, y1), (x2, y2) = pts[i - 1], pts[i]
        s.path(f"M{n(x1)} {n(y1)}L{n(x2)} {n(y2)}", dash=i > o["solid"])
    for i, ((x, y), p) in enumerate(zip(pts, o["points"])):
        s.dot(x, y, 5, i <= o["solid"])
        if "label" not in p:
            continue
        words = s.label(p["label"])
        w = width(words, 14, True) + 4
        if i == len(pts) - 1:  # left of the end, clear of the rising line
            (x0, y0), y1 = pts[i - 1], y + 3
            tx = x - 26 * (x - x0) / (y0 - y) - 10 - w
        else:
            tx, y1 = x + 12, y + 3
        s.rect(tx - 2, y1, w + 2, 18, BG, rx=0)
        s.text(words, tx, y1, w, bold=True)
    for t in o["ticks"]:
        s.text(date(t, s.lang, "year"), px(t) - 24, floor + 6, 48, "middle", color=DIM)
    s.y = floor + 30


def plane(s, o):
    """A sketch: areas, points and the arrows between them; positions are not measured."""
    top = s.y
    for x, y, w, h, key, style in o.get("areas", []):
        s.rect(x, top + y, w, h, BOX if style == "full" else BG, s.c, style == "dash")
        if key:
            s.text(s.label(key), x + 7, top + y + 6, w - 14, "middle")
    pts = o["points"]
    for i, j, *how in o.get("arrows", []):
        (x1, y1), (x2, y2) = pts[i][:2], pts[j][:2]
        d = math.hypot(x2 - x1, y2 - y1)
        ux, uy = (x2 - x1) / d * 10, (y2 - y1) / d * 10
        s.arrow(x1 + ux, top + y1 + uy, x2 - ux, top + y2 - uy, "dash" in how, INK if "ink" in how else None)
    for x, y, key, side in pts:
        s.dot(x, top + y, 6)
        if key:
            w = width(s.label(key), 14, True) + 2
            tx, ty = {"left": (x - 12 - w, y - 10), "right": (x + 12, y - 10), "below": (x - w / 2, y + 9), "above": (x - w / 2, y - 28)}[side]
            s.text(s.label(key), tx, top + ty, w, "start", bold=True)
    s.y = top + o["height"]


TEMPLATES = {f.__name__: f for f in (bars, tally, share, steps, split, timeline, network, sequence, checklist, tree, grids, curve, plane)}


# ---------- predictions: date, target year, status ----------

def target(v, lang):
    a, b, words = v["targetFrom"], v["targetTo"], WORDS[lang]
    key = "none" if a is None and b is None else "by" if a is None else "from" if b is None else "same" if a == b else "range"
    return str(a) if key == "same" else words[key].format(a=a, b=b)


def strip(s, axis):
    v, words = s.v, WORDS[s.lang]
    s.y += 4
    s.path(f"M{PAD} {n(s.y)}H{W - PAD}", TRACK, 1)
    s.y += 8
    said = f"{words['said']}: {date(v['saidOn'], s.lang, 'month')}"
    position = s.r["kind"] == "position"
    goal = words["position"] if position else target(v, s.lang)
    none = position or goal == words["none"]
    goal = goal if none else f"{words['target']}: {goal}"
    s.dot(PAD + 6, s.y + 9, 5, False)
    s.text(said, PAD + 17, s.y, INNER - 17)
    gw = width(goal) + 2
    if width(said) + gw + 44 > INNER:
        s.y += 20
        mark, tx, anchor = PAD + 6, PAD + 17, "start"
    else:
        mark, tx, anchor = W - PAD - gw - 11, W - PAD - gw, "end"
    diamond = lambda x, y: s.path(f"M{n(x)} {n(y - 5)}l5 5 -5 5 -5 -5z", INK)
    if not none:
        diamond(mark, s.y + 9)
    s.text(goal, tx, s.y, gw, anchor)
    s.y += 32
    if axis and not position:
        x0, room = PAD + 6, INNER - 12
        if none:
            s.path(f"M{x0} {n(s.y)}H{x0 + room}", dash=True)
            s.head(x0 + room, s.y, 0)
            s.y += 14
        else:
            first, last = v["targetFrom"], v["targetTo"]
            start, now = years(v["saidOn"]), years(v["asOf"])
            # one year: its middle; "by" a year: its end; "from" a year: its beginning
            ends = [first + .5] if first == last else [x for x in (first, None if last is None else last + 1) if x is not None]
            ends = [max(x, start) for x in ends]
            stop = max(ends + [now])
            px = lambda t: x0 + room * (t - start) / (stop - start)
            s.path(f"M{x0} {n(s.y)}H{n(px(stop))}")
            if v["targetFrom"] is not None and len(set(ends)) == 2:
                s.rect(px(ends[0]), s.y - 4, px(ends[1]) - px(ends[0]), 8, INK, rx=0)
            for t in sorted(set(ends)):
                s.rect(px(t) - 7, s.y - 7, 14, 14, BG, rx=0)
                diamond(px(t), s.y)
            s.path(f"M{n(px(now))} {n(s.y - 9)}v20", INK, 1.5)
            text = f"{words['asof']} {date(v['asOf'], s.lang, 'month')}"
            tw = width(text) + 2
            s.text(text, min(max(px(now) - tw / 2, PAD), W - PAD - tw), s.y + 13, tw, "middle", color=DIM)
            s.y += 38
        s.dot(x0, s.y - (14 if none else 38), 5, False)
    else:
        s.y -= 4
    text = f"{words['status']}: {words[v['status']]}"
    tw = width(text, 15, True) + 24
    s.rect((W - tw) / 2, s.y, tw, 28, BG, s.c, True, 14)
    s.text(text, (W - tw) / 2 + 10, s.y + 4, tw - 20, "middle", 15, True, s.c)
    s.y += 34


# ---------- one figure ----------

def alternative(record, lang):
    text = fill(record[lang]["alt"], record["values"], lang).replace("\u00ad", "")
    if record["kind"] != "development":
        v, w = record["values"], WORDS[lang]
        goal = w["position"].lower() if lang == "en" else w["position"]
        goal = goal if record["kind"] == "position" else target(v, lang)
        goal = goal if record["kind"] == "position" or goal == w["none"] else f"{w['target']} {goal}"
        text = (f"{text.rstrip('.')} ({w['said'].lower()} {date(v['saidOn'], lang, 'month')}, "
                f"{goal}, {w['status']}: {w[v['status']]}).")
    return text


def svg(record, lang):
    s = Sheet(record, lang)
    s.y += s.text(fill(s.t["title"], s.v, lang), PAD, s.y, INNER, "middle", 16, True, s.c) + 10
    TEMPLATES[record["template"]](s, record["layout"])
    if s.t.get("note"):
        s.y += 2
        s.y += s.text(fill(s.t["note"], s.v, lang), PAD, s.y, INNER, "middle", color=DIM) + 4
    if record["kind"] != "development":
        strip(s, record["template"] != "timeline")
    height = math.ceil(s.y + 8)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" role="img" '
            f'aria-label="{html.escape(alternative(record, lang))}" font-family="Roboto, sans-serif">'
            f'<rect width="{W}" height="{height}" rx="8" fill="{BG}"/>' + "".join(s.out) + "</svg>")


def load():
    return json.loads((DATA / "figures.json").read_text("utf-8"))
