"""Find collision-free positions for the desktop network.

Editorial helper: run `python3 -m tools.history_layout 160000 2 3 5` by hand when events, links or
short names change. It writes data/history/layout.json; the page builder only reads that file. Horizontal positions
follow the date and are never moved. Only height and label side are searched.
"""
import json, math, random, sys
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / 'data/history'
W, LEFT, RIGHT = 1360, 122, 1318
# year -> horizontal position; the axis is stretched where events are dense
ANCHORS = [(1843, 140), (1936, 196), (1943, 232), (1950, 306), (1955, 352), (1960, 424), (1970, 512),
           (1980, 584), (1990, 678), (2000, 734), (2010, 806), (2015, 916), (2020, 1010),
           (2023, 1080), (2025, 1144), (2026, 1234), (2027, 1330)]
BANDS = [('theory', 100), ('hardware', 92), ('software', 84), ('algorithms', 214), ('systems', 190),
         ('neuroscience', 142), ('society', 190)]
TOP = 46
GAP = 8
SMALL, LARGE = 8, 19
FONT = 14


def when(date):
    parts = [int(p) for p in date.split('-')]
    if len(parts) == 1:
        return parts[0] + .5
    return parts[0] + (parts[1] - 1) / 12 + ((parts[2] - 1) / 372 if len(parts) > 2 else .04)


def xpos(date):
    t = when(date)
    for (a, xa), (b, xb) in zip(ANCHORS, ANCHORS[1:]):
        if a <= t <= b:
            return round(xa + (t - a) / (b - a) * (xb - xa), 1)
    raise ValueError(date)


def width(text, table, bold):
    font = table['bold' if bold and 'bold' in table else 'regular']
    return sum(font.get(c, 600) for c in text) / 1000 * FONT * 1.02


def boxes(x, y, r, w, side):
    """Rectangle of the label: x0, y0, x1, y1."""
    h = FONT + 3
    if side == 'below':
        return (x - w / 2, y + r + 4, x + w / 2, y + r + 4 + h)
    if side == 'above':
        return (x - w / 2, y - r - 4 - h, x + w / 2, y - r - 4)
    if side == 'right':
        return (x + r + 6, y - h / 2, x + r + 6 + w, y + h / 2)
    return (x - r - 6 - w, y - h / 2, x - r - 6, y + h / 2)


def overlap(a, b, pad):
    dx = min(a[2], b[2]) - max(a[0], b[0]) + pad
    dy = min(a[3], b[3]) - max(a[1], b[1]) + pad
    return dx * dy if dx > 0 and dy > 0 else 0


def curve(a, b):
    """Control point of the link, shared with build.py."""
    (x, y), (u, v) = a, b
    dx, dy = u - x, v - y
    if abs(dy) < 40:
        return ((x + u) / 2, (y + v) / 2 - 16 - min(44, dx * .12))
    return (x + dx * .5, y + dy * .28)


def solve(seed, rounds):
    rng = random.Random(seed)
    history = json.loads((DATA / 'history.json').read_text())
    labels = json.loads((DATA / 'labels.json').read_text())
    table = json.loads((DATA / 'widths.json').read_text())
    bands, y = {}, TOP
    for name, height in BANDS:
        bands[name] = (y, y + height)
        y += height + GAP
    ids = [h['id'] for h in history]
    index = {i: n for n, i in enumerate(ids)}
    node = []
    for h in history:
        big = h['weight'] == 'large'
        r = LARGE if big else SMALL
        w = max(width(labels[h['id']][k], table, big) for k in ('de', 'en'))
        node.append((xpos(h['date']), r, w, bands[h['track']]))
    edges = [(index[h['id']], index[t]) for h in history for t in h['leadsTo'] if h['leadsToSource'].get(t)]
    touching = [[e for e in edges if n in e] for n in range(len(node))]
    pos = [[rng.uniform(b[0] + r + 4, b[1] - r - 4), rng.choice(['below', 'above', 'right', 'left'])]
           for _, r, _, b in node]

    def geometry(n):
        x, r, w, band = node[n]
        yy, side = pos[n]
        return (x - r, yy - r, x + r, yy + r), boxes(x, yy, r, w, side)

    geo = [geometry(n) for n in range(len(node))]

    def cost(n):
        ball, label = geo[n]
        x, r, w, band = node[n]
        c = 0.0
        for b in (ball, label):
            c += 60 * max(0, band[0] - b[1]) + 60 * max(0, b[3] - band[1])
        c += 60 * max(0, 112 - label[0]) + 60 * max(0, label[2] - (W - 6))
        for m in range(len(node)):
            if m == n or abs(node[m][0] - x) > 330:
                continue
            ball2, label2 = geo[m]
            c += 4 * overlap(label, label2, 7) + 5 * overlap(label, ball2, 6) + 5 * overlap(ball, label2, 6)
            # touch targets of 24 px must not meet
            d = math.hypot(node[m][0] - x, pos[m][0] - pos[n][0])
            need = max(26, r + node[m][1] + 9)
            if d < need:
                c += 90 * (need - d)
        c += {'below': 0, 'right': 3, 'above': 4, 'left': 9}[pos[n][1]]
        for a, b in touching[n]:
            pa, pb = (node[a][0], pos[a][0]), (node[b][0], pos[b][0])
            c += abs(pa[1] - pb[1]) * .03
            q = curve(pa, pb)
            for k in range(1, 12):
                t = k / 12
                px = (1 - t) ** 2 * pa[0] + 2 * t * (1 - t) * q[0] + t * t * pb[0]
                py = (1 - t) ** 2 * pa[1] + 2 * t * (1 - t) * q[1] + t * t * pb[1]
                for m in range(len(node)):
                    if m in (a, b):
                        continue
                    bb, ll = geo[m]
                    if ll[0] - 2 < px < ll[2] + 2 and ll[1] < py < ll[3]:
                        c += 9
                    if bb[0] - 4 < px < bb[2] + 4 and bb[1] - 4 < py < bb[3] + 4:
                        c += 14
        return c

    for step in range(rounds):
        temp = 60 * (1 - step / rounds) ** 2 + .05
        n = rng.randrange(len(node))
        x, r, w, band = node[n]
        old, old_geo = pos[n][:], geo[n]
        before = cost(n)
        if rng.random() < .3:
            pos[n][1] = rng.choice(['below', 'above', 'right', 'left'])
        if rng.random() < .8:
            spread = 60 if rng.random() < .3 else 14
            pos[n][0] = min(band[1] - r - 2, max(band[0] + r + 2, pos[n][0] + rng.gauss(0, spread)))
        geo[n] = geometry(n)
        after = cost(n)
        if after > before and rng.random() >= math.exp((before - after) / temp):
            pos[n], geo[n] = old, old_geo
    hits = []
    for n in range(len(node)):
        pos[n][0] = round(pos[n][0])
        geo[n] = geometry(n)
    for n in range(len(node)):
        for m in range(n + 1, len(node)):
            if overlap(geo[n][1], geo[m][1], 2) or overlap(geo[n][1], geo[m][0], 1) or overlap(geo[n][0], geo[m][1], 1):
                hits.append((ids[n], ids[m]))
    total = sum(cost(n) for n in range(len(node)))
    out = {'width': W, 'height': y + 4, 'anchors': ANCHORS, 'small': SMALL, 'large': LARGE,
           'bands': {k: list(v) for k, v in bands.items()},
           'nodes': {ids[n]: {'x': node[n][0], 'y': pos[n][0], 'side': pos[n][1]} for n in range(len(node))}}
    return total, hits, out


if __name__ == '__main__':
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 60000
    best = None
    for seed in ([int(s) for s in sys.argv[2:]] or [1, 2, 3]):
        total, hits, out = solve(seed, rounds)
        print(seed, round(total), hits, flush=True)
        if best is None or (len(hits), total) < best[0]:
            best = ((len(hits), total), out | {'seed': seed, 'rounds': rounds})
    (DATA / 'layout.json').write_text(json.dumps(best[1], ensure_ascii=False, indent=1) + '\n')
