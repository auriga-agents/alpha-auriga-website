"""Projects page: star map of one galaxy and complete text version from configuration and data.

python3 -m tools.projects_page CONFIGURATION pages          # write the bilingual Quarto pages
python3 -m tools.projects_page CONFIGURATION markdown OUT   # write complete standalone Markdown copies

All settings, texts, colours, coordinates and limits live in the schema-validated configuration and data files.
"""

import argparse
from html import escape
import math
from pathlib import Path
import random
import re
from string import Template

from tools import settings

ROOT = Path(__file__).resolve().parents[1]


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def fmt(value):
    return f'{value:.1f}'


def bezier_point(pts, t):
    work = pts
    while len(work) > 1:
        work = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(work, work[1:])]
    return work[0]


def bezier_split(pts, t):
    left, right, work = [pts[0]], [pts[-1]], pts
    while len(work) > 1:
        work = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(work, work[1:])]
        left.append(work[0])
        right.append(work[-1])
    return left, right[::-1]


def trim_curve(pts, r0, r1, samples):
    def find(center, radius, reverse):
        for step in range(1, samples):
            t = 1 - step / samples if reverse else step / samples
            pt = bezier_point(pts, t)
            if math.hypot(pt[0] - center[0], pt[1] - center[1]) >= radius:
                return t
        raise ValueError('Edge curve stays inside endpoint radius')

    t0 = find(pts[0], r0, False)
    t1 = find(pts[-1], r1, True)
    require(t1 > t0, 'Edge endpoints overlap')
    head = bezier_split(pts, t1)[0]
    return bezier_split(head, t0 / t1)[1]


def quadratic_mid(a, b, bow):
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    dx, dy = b[0] - a[0], b[1] - a[1]
    dist = math.hypot(dx, dy)
    require(dist > 0, 'Edge endpoints coincide')
    return (mx - dy / dist * bow, my + dx / dist * bow)


def boxes_touch(a, b):
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    return not (ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0)


class Catalog:
    """Validated configuration and project data."""

    def __init__(self, config_path):
        self.config = settings.load(config_path)
        self.data = settings.load(ROOT / self.config['data'])
        self.map = self.config['map']
        self.arms = self.data['arms']
        self.items = self.data['entries']
        self.relations = self.data['relations']
        self.arm_by_id = {g['id']: g for g in self.arms}
        self.project_by_id = {p['id']: p for p in self.items}
        self.validate()

    def validate(self):
        langs = list(self.config['languages'])
        lang_set = set(langs)
        first = self.config['languages'][langs[0]]
        body_keys = list(first['bodies'])
        status_keys = list(first['statuses'])
        vis_keys = list(first['visibilities'])
        edge_keys = list(first['edgeKinds'])
        state_keys = list(first['edgeStates'])
        for lang in langs[1:]:
            t = self.config['languages'][lang]
            require(list(t['bodies']) == body_keys, f'Body kinds mismatch: {lang}')
            require(list(t['statuses']) == status_keys, f'Statuses mismatch: {lang}')
            require(list(t['visibilities']) == vis_keys, f'Visibilities mismatch: {lang}')
            require(list(t['edgeKinds']) == edge_keys, f'Edge kinds mismatch: {lang}')
            require(list(t['edgeStates']) == state_keys, f'Edge states mismatch: {lang}')
        for name, layout in self.map['layouts'].items():
            require(set(layout['radii']) == set(body_keys), f'Radii mismatch body kinds: {name}')
        require(set(self.map['legendRadii']) == set(body_keys), 'Legend radii mismatch body kinds')
        require(set(self.map['spikeRatio']) <= set(body_keys), 'Unknown spike body kind')
        require(set(self.map['haloOffset']) <= set(body_keys), 'Unknown halo body kind')
        require(set(self.map['legendHaloOffset']) <= set(body_keys), 'Unknown legend halo body kind')
        require(set(self.map['statusRingOffset']) <= set(status_keys), 'Unknown status ring key')
        require(set(self.map['legendStatusRingOffset']) <= set(status_keys), 'Unknown legend status ring key')
        require(len(self.arm_by_id) == len(self.arms), 'Repeated group identifier')
        require(len(self.project_by_id) == len(self.items), 'Repeated entry identifier')
        require(set(self.data['overview']) == lang_set, 'Overview languages mismatch')
        for g in self.arms:
            require(set(g['texts']) == lang_set, f'Group languages mismatch: {g["id"]}')
        for p in self.items:
            require(p['arm'] in self.arm_by_id, f'Unknown group: {p["arm"]}')
            for name, layout in self.map['layouts'].items():
                place = p['places'][name]
                require(place['x'] <= layout['width'] and place['y'] <= layout['height'], f'Star outside the map ({name}): {p["id"]}')
            require(p['body'] in body_keys, f'Unknown body kind: {p["id"]}')
            require(p['status'] in status_keys, f'Unknown status: {p["id"]}')
            require(p['visibility'] in vis_keys, f'Unknown visibility: {p["id"]}')
            require(set(p['texts']) == lang_set, f'Entry languages mismatch: {p["id"]}')
            if p['parent']:
                require(p['parent'] in self.project_by_id and p['parent'] != p['id'], f'Invalid parent: {p["id"]}')
            for link in p['publicLinks']:
                require(set(link['label']) == lang_set, f'Link languages mismatch: {p["id"]}')
            if p['visibility'] == 'public':
                require(len(p['publicLinks']) > 0, f'Open entry lacks links: {p["id"]}')
        seen_edges = set()
        for rel in self.relations:
            pair = (rel['from'], rel['to'], rel['kind'])
            require(rel['from'] in self.project_by_id and rel['to'] in self.project_by_id, f'Unknown relation endpoint: {pair}')
            require(rel['from'] != rel['to'], f'Self-relation refused: {pair}')
            require(rel['kind'] in edge_keys, f'Unknown relation kind: {pair}')
            require(rel['state'] in state_keys, f'Unknown relation state: {pair}')
            require(pair not in seen_edges, f'Duplicate relation: {pair}')
            seen_edges.add(pair)
        for name in self.map['layouts']:
            self.check_distances(name)
            for lang in langs:
                self.check_labels(name, lang)

    def label_place(self, project, name):
        """Anchor point of a label and how its text runs from there."""
        m = self.map['layouts'][name]
        r = m['radii'][project['body']]
        place = project['places'][name]
        x, y, side = place['x'], place['y'], place['side']
        if side == 'above':
            return x, y - r - m['labelGapAbove'], 'middle'
        if side == 'below':
            return x, y + r + m['labelGapBelow'], 'middle'
        if side == 'right':
            return x + r + m['labelGapSide'], y + m['labelSideShiftY'], 'start'
        return x - r - m['labelGapSide'], y + m['labelSideShiftY'], 'end'

    def label_box(self, project, name, lang):
        m = self.map['layouts'][name]
        x, y, anchor = self.label_place(project, name)
        width = len(project['texts'][lang]['shortName']) * m['charWidth'] + m['labelPad'] * 2
        left = x - {'start': 0, 'middle': width / 2, 'end': width}[anchor]
        return left, y - m['labelHeight'] + m['labelSideShiftY'], left + width, y + m['labelSideShiftY']

    def check_distances(self, name):
        """The areas for finger and pointer do not overlap."""
        reach = self.map['layouts'][name]['hitMinRadius']
        for i, a in enumerate(self.items):
            for b in self.items[i + 1:]:
                pa, pb = a['places'][name], b['places'][name]
                require(math.hypot(pa['x'] - pb['x'], pa['y'] - pb['y']) >= reach + reach, f'Stars too close ({name}): {a["id"]} vs {b["id"]}')

    def check_labels(self, name, lang):
        m = self.map['layouts'][name]
        labels = [(p['id'], self.label_box(p, name, lang)) for p in self.items]
        spheres = []
        for p in self.items:
            r = m['radii'][p['body']] + self.map['focusRingOffset']
            x, y = p['places'][name]['x'], p['places'][name]['y']
            spheres.append((p['id'], (x - r, y - r, x + r, y + r)))
        for pid, (x0, y0, x1, y1) in labels:
            require(x0 >= 0 and y0 >= 0 and x1 <= m['width'] and y1 <= m['height'], f'Label outside the map ({name}, {lang}): {pid}')
        for i, (id_a, box_a) in enumerate(labels):
            for id_b, box_b in labels[i + 1:]:
                require(not boxes_touch(box_a, box_b), f'Labels overlap ({name}, {lang}): {id_a} vs {id_b}')
            for sid, sbox in spheres:
                if sid != id_a:
                    require(not boxes_touch(box_a, sbox), f'Label overlaps star ({name}, {lang}): {id_a} vs {sid}')

    def format_date(self, iso_date, lang):
        t = self.config['languages'][lang]
        year, month, day = (int(part) for part in iso_date.split('-'))
        return t['dateFormat'].format(day=day, month=t['months'][month - 1], year=year)

    def narrow_query(self):
        return f'(max-width: {self.config["wideBreak"]})'

    def style_text(self):
        root_cls = 'aa-' + self.config['pageSlug']
        panel = self.config['panel']
        arm_rules = '\n'.join(
            f'.{root_cls} .g-{g["id"]} {{ --g: {g["color"]}; }}'
            for g in self.arms
        )
        badge_rules = '\n'.join(
            f'.{root_cls} .badge-{name} {{ background: {style["background"]}; border-color: {style["border"]}; }}'
            for name, style in self.config['badgeStyles'].items()
        )
        edge_dash_rules = '\n'.join(
            f'.{root_cls} .edge.{name} {{ stroke-dasharray: {dash}; }}'
            for name, dash in self.config['edgeDashes'].items()
        )
        values = {
            **self.config['look'],
            'wideBreak': self.config['wideBreak'],
            'peekHeightVar': panel['heightVar'],
            'peekTopVar': panel['topVar'],
            'armRules': arm_rules,
            'badgeRules': badge_rules,
            'edgeDashRules': edge_dash_rules,
        }
        raw = (ROOT / self.config['files']['style']).read_text(encoding='utf-8')
        return Template(raw).substitute(values)

    def script_text(self):
        return (ROOT / self.config['files']['script']).read_text(encoding='utf-8')

    def status_counts(self, lang):
        t = self.config['languages'][lang]
        return {st: sum(1 for p in self.items if p['status'] == st) for st in t['statuses']}

    def neighbors(self, pid):
        subproject_of, incoming, subprojects, outgoing = [], [], [], []
        seen_sub_of, seen_in, seen_sub, seen_out = set(), set(), set(), set()
        for rel in self.relations:
            planned = rel['state'] == 'planned'
            if rel['to'] == pid:
                bucket, seen = (subproject_of, seen_sub_of) if rel['kind'] == 'subproject' else (incoming, seen_in)
                if rel['from'] not in seen:
                    seen.add(rel['from'])
                    bucket.append((rel['from'], planned))
            if rel['from'] == pid:
                bucket, seen = (subprojects, seen_sub) if rel['kind'] == 'subproject' else (outgoing, seen_out)
                if rel['to'] not in seen:
                    seen.add(rel['to'])
                    bucket.append((rel['to'], planned))
        return subproject_of, incoming, subprojects, outgoing

    def in_galaxy(self, name, radius, angle):
        """A point of the tilted disc, from its distance to the centre (1 is the rim) and its angle."""
        m = self.map['layouts'][name]
        x, y = m['scaleX'] * radius * math.cos(angle), m['scaleY'] * radius * math.sin(angle)
        tilt = math.radians(m['tilt'])
        return m['centerX'] + x * math.cos(tilt) - y * math.sin(tilt), m['centerY'] + x * math.sin(tilt) + y * math.cos(tilt)

    def arm_polar(self, arm, along):
        """Distance and angle of the middle of a spiral arm; along runs from 0 at the centre to 1 at the rim."""
        g = self.map['galaxy']
        return math.exp(g['growth'] * (along - 1)), math.radians(arm['angle'] + g['sweep'] * along)

    def scatter(self, dice):
        """A random number between -1 and 1 that is mostly small. Only random() gives the same numbers in every Python."""
        draws = self.map['galaxy']['scatterDraws']
        return sum(dice.random() * 2 - 1 for _ in range(draws)) / draws

    def dots(self, name, points, kind):
        """Many small stars as one path: a line of no length with round ends is a dot."""
        m = self.map['layouts'][name]
        inside = [(round(x), round(y)) for x, y in points]
        steps = ''.join(f'M{x} {y}h0' for x, y in inside if 0 <= x <= m['width'] and 0 <= y <= m['height'])
        return f'<path class="dots {kind}" d="{steps}"/>'

    def svg_space(self, name, lang):
        """The space behind the galaxy, and its bright centre, which hides the relations that pass behind it. Decoration only."""
        m, g = self.map['layouts'][name], self.map['galaxy']
        dice = random.Random(g['seed'])
        cx, cy, w, h = m['centerX'], m['centerY'], m['width'], m['height']
        field = [(dice.random() * w, dice.random() * h) for _ in range(m['fieldStars'])]
        bulge = [self.in_galaxy(name, m['bulgeRadius'] * dice.random() ** g['bulgeDensity'], dice.random() * math.tau) for _ in range(m['bulgeStars'])]
        turn = f'transform="rotate({m["tilt"]} {cx} {cy})"'
        rings = ''.join(f'<ellipse class="ring" cx="{cx}" cy="{cy}" rx="{fmt(m["scaleX"] * r)}" ry="{fmt(m["scaleY"] * r)}" {turn}/>' for r in m['rings'])
        rim = m['tickRing']
        ticks = f'<ellipse class="ticks" cx="{cx}" cy="{cy}" rx="{fmt(m["scaleX"] * rim)}" ry="{fmt(m["scaleY"] * rim)}" {turn}/>'
        a, c = m['frameInset'], m['frameCorner']
        frame = (f'<path class="frame" d="M{a} {a + c}V{a}H{a + c}M{w - a - c} {a}H{w - a}V{a + c}'
                 f'M{w - a} {h - a - c}V{h - a}H{w - a - c}M{a + c} {h - a}H{a}V{h - a - c}"/>')
        core = (f'<ellipse class="core" cx="{cx}" cy="{cy}" rx="{m["coreRadius"]}" ry="{fmt(m["coreRadius"] * m["bulgeAspect"])}" fill="url(#pg-core)" {turn}/>')
        label = f'<text class="core-label" x="{cx}" y="{cy + m["coreLabelShiftY"]}">{escape(self.config["languages"][lang]["coreLabel"])}</text>'
        return (f'<g class="space" aria-hidden="true">{self.dots(name, field, "field")}{rings}{ticks}{frame}</g>',
                f'<g class="disc" aria-hidden="true">{core}{self.dots(name, bulge, "bulge")}{label}</g>')

    def svg_arm(self, name, arm, lang):
        """One spiral arm: its light, its dust and its title."""
        m, g = self.map['layouts'][name], self.map['galaxy']
        steps = g['curvePoints']
        middle = [self.in_galaxy(name, *self.arm_polar(arm, k / steps)) for k in range(steps + 1)]
        line = 'M' + 'L'.join(f'{fmt(x)} {fmt(y)}' for x, y in middle)
        dice = random.Random(g['seed'] + arm['angle'])
        dust = []
        for kind, share in g['dustShares'].items():
            points = []
            for _ in range(round(m['dustPerArm'] * share)):
                radius, angle = self.arm_polar(arm, dice.random() ** g['dustOutward'])
                points.append(self.in_galaxy(name, radius * (1 + g['scatterRadius'] * self.scatter(dice)), angle + g['scatterAngle'] * self.scatter(dice)))
            dust.append(self.dots(name, points, kind))
        title = arm['title'][name]
        return (f'<g class="arm-layer g-{arm["id"]}" data-arm="{arm["id"]}" aria-hidden="true">'
                f'<g class="disc"><path class="glow-wide" d="{line}"/><path class="glow-narrow" d="{line}"/>{"".join(dust)}</g>'
                f'<text class="arm-title" text-anchor="{title["anchor"]}" x="{title["x"]}" y="{title["y"]}">{escape(arm["texts"][lang]["name"])}</text></g>')

    def svg_edge(self, rel, name):
        m, layout = self.map, self.map['layouts'][name]
        a, b = self.project_by_id[rel['from']], self.project_by_id[rel['to']]
        pa, pb = ((p['places'][name]['x'], p['places'][name]['y']) for p in (a, b))
        # All curves bend the same way, like the arms; so two opposite relations never lie on each other.
        mid = quadratic_mid(pa, pb, math.dist(pa, pb) * layout['swirl'])
        trimmed = trim_curve([pa, mid, pb], layout['radii'][a['body']] + m['edgeStartPad'], layout['radii'][b['body']] + m['edgeEndPad'], m['curveSamples'])
        path_d = f'M{fmt(trimmed[0][0])} {fmt(trimmed[0][1])}Q' + ' '.join(f'{fmt(x)} {fmt(y)}' for x, y in trimmed[1:])
        tip, tail = trimmed[-1], trimmed[-2]
        angle = math.atan2(tip[1] - tail[1], tip[0] - tail[0])
        alen, aang = m['arrowLength'], m['arrowAngle']
        left = (tip[0] - alen * math.cos(angle + aang), tip[1] - alen * math.sin(angle + aang))
        right = (tip[0] - alen * math.cos(angle - aang), tip[1] - alen * math.sin(angle - aang))
        head = f'<path class="head" d="M{fmt(left[0])} {fmt(left[1])}L{fmt(tip[0])} {fmt(tip[1])}L{fmt(right[0])} {fmt(right[1])}Z"/>'
        return (f'<g class="edge {rel["kind"]} {rel["state"]} g-{a["arm"]}" '
                f'data-from="{rel["from"]}" data-to="{rel["to"]}" data-state="{rel["state"]}"><path d="{path_d}"/>'
                f'<path class="pulse" pathLength="100" d="{path_d}"/>{head}</g>')

    def star_shape(self, arm_id, body, x, y, r):
        """The visible star: light around it, rays for a giant, and the bright disc."""
        m = self.map
        out = f'<circle class="glow" cx="{x}" cy="{y}" r="{fmt(r * m["glowRatio"])}" fill="url(#gl-{arm_id})"/>'
        if body in m['spikeRatio']:
            far, near = r * m['spikeRatio'][body], r * m['spikeWaist']
            corners = ((0, -far), (near, -near), (far, 0), (near, near), (0, far), (-near, near), (-far, 0), (-near, -near))
            out += '<path class="spikes" d="M' + 'L'.join(f'{fmt(x + dx)} {fmt(y + dy)}' for dx, dy in corners) + 'Z"/>'
        return out + f'<circle class="globe" cx="{x}" cy="{y}" r="{r}" fill="url(#pg-{arm_id})"/>'

    def svg_node(self, project, name, lang):
        m, layout = self.map, self.map['layouts'][name]
        t = self.config['languages'][lang]
        text = project['texts'][lang]
        x, y, r = project['places'][name]['x'], project['places'][name]['y'], layout['radii'][project['body']]
        aria = f'{text["name"]}, {self.arm_by_id[project["arm"]]["texts"][lang]["name"]}, {t["bodies"][project["body"]]}, {t["statuses"][project["status"]]}'
        prefix = self.config['panel']['entryPrefix']
        hit = f'<circle class="hit" cx="{x}" cy="{y}" r="{max(layout["hitMinRadius"], r + layout["hitExtra"])}"/>'
        ring = (f'<circle class="halo" cx="{x}" cy="{y}" r="{r + m["haloOffset"][project["body"]]}"/>'
                if project['body'] in m['haloOffset'] else '')
        status_ring = (f'<circle class="dormant-ring" cx="{x}" cy="{y}" r="{r + m["statusRingOffset"][project["status"]]}"/>'
                       if project['status'] in m['statusRingOffset'] else '')
        focus_ring = f'<circle class="focus-ring" cx="{x}" cy="{y}" r="{r + m["focusRingOffset"]}"/>'
        reticle = f'<circle class="reticle" pathLength="100" cx="{x}" cy="{y}" r="{r + m["reticleOffset"]}"/>'
        lx, ly, anchor = self.label_place(project, name)
        label = f'<text class="name" text-anchor="{anchor}" x="{lx}" y="{ly}">{escape(text["shortName"])}</text>'
        return (f'<a href="#{prefix}{project["id"]}" class="body-node g-{project["arm"]}" '
                f'data-project="{project["id"]}" data-arm="{project["arm"]}" data-status="{project["status"]}" '
                f'aria-label="{escape(aria, quote=True)}">{hit}{self.star_shape(project["arm"], project["body"], x, y, r)}'
                f'{ring}{status_ring}{focus_ring}{reticle}{label}</a>')

    def svg_map(self, name, lang):
        m = self.map['layouts'][name]
        map_label = self.config['languages'][lang]['mapLabel'].format(arms=len(self.arms))
        space, centre = self.svg_space(name, lang)
        parts = [space]
        parts += [self.svg_arm(name, arm, lang) for arm in self.arms]
        parts += [self.svg_edge(rel, name) for rel in self.relations]
        parts.append(centre)
        parts += [self.svg_node(p, name, lang) for p in self.items]
        return (f'<svg class="map {name}" viewBox="0 0 {m["width"]} {m["height"]}" role="group" '
                f'aria-label="{escape(map_label, quote=True)}">' + ''.join(parts) + '</svg>')

    def legend_html(self, lang):
        m = self.map
        t = self.config['languages'][lang]
        bw, bh = m['legendBodyWidth'], m['legendBodyHeight']
        ew, eh = m['legendEdgeWidth'], m['legendEdgeHeight']
        mid_b = bw / 2
        mid_e = eh / 2
        first_arm = self.arms[0]['id']
        items = []
        for body in t['bodies']:
            r = m['legendRadii'][body]
            halo = (f'<circle class="halo" cx="{fmt(mid_b)}" cy="{fmt(mid_b)}" r="{r + m["legendHaloOffset"][body]}"/>'
                    if body in m['legendHaloOffset'] else '')
            icon = f'<svg width="{bw}" height="{bh}" aria-hidden="true">{self.star_shape(first_arm, body, mid_b, mid_b, r)}{halo}</svg>'
            items.append(f'<li>{icon}<span>{escape(t["bodies"][body])}</span></li>')
        dr = m['legendStatusRadius']
        for st, offset in m['legendStatusRingOffset'].items():
            status_icon = (f'<svg width="{bw}" height="{bh}" class="g-{first_arm}" aria-hidden="true">'
                           f'<circle class="dormant-ring" cx="{fmt(mid_b)}" cy="{fmt(mid_b)}" r="{dr + offset}"/>'
                           f'<circle cx="{fmt(mid_b)}" cy="{fmt(mid_b)}" r="{dr}" fill="url(#pg-{first_arm})"/></svg>')
            items.append(f'<li>{status_icon}<span>{escape(t["statuses"][st])}</span></li>')
        tip_x = ew - m['edgeEndPad']
        al = m['arrowLength']
        px = m['legendEdgePadX']
        py = m['legendArrowPadY']
        for kind in t['edgeKinds']:
            icon = (f'<svg width="{ew}" height="{eh}" aria-hidden="true"><g class="edge {kind}">'
                    f'<path d="M{px} {fmt(mid_e)}H{tip_x}"/>'
                    f'<path class="head" d="M{tip_x - al} {py}L{tip_x} {fmt(mid_e)}L{tip_x - al} {eh - py}Z"/></g></svg>')
            items.append(f'<li>{icon}<span>{escape(t["edgeKinds"][kind])}</span></li>')
        for state in t['edgeStates']:
            if state not in self.config['edgeDashes']:
                continue
            icon = (f'<svg width="{ew}" height="{eh}" aria-hidden="true"><g class="edge {state}">'
                    f'<path d="M{px} {fmt(mid_e)}H{tip_x - al}"/>'
                    f'<path class="head" d="M{tip_x - al} {py}L{tip_x} {fmt(mid_e)}L{tip_x - al} {eh - py}Z"/></g></svg>')
            items.append(f'<li>{icon}<span>{escape(t["edgeStates"][state])}</span></li>')
        return '<ul class="key">' + ''.join(items) + '</ul>'

    def card_html(self, project, lang):
        t = self.config['languages'][lang]
        text = project['texts'][lang]
        prefix = self.config['panel']['entryPrefix']
        mark = escape(t['plannedMark'])
        subproject_of, incoming, subprojects, outgoing = self.neighbors(project['id'])
        badges = (f'<div class="badges">'
                  f'<span class="badge">{escape(t["bodies"][project["body"]])}</span>'
                  f'<span class="badge badge-{project["status"]}">{escape(t["statuses"][project["status"]])}</span>'
                  f'<span class="badge badge-{project["visibility"]}">{escape(t["visibilities"][project["visibility"]])}</span>'
                  f'</div>')
        rel_items = []
        for label, group in (
                (t['subprojectOfLabel'], subproject_of),
                (t['incomingLabel'], incoming),
                (t['subprojectsLabel'], subprojects),
                (t['outgoingLabel'], outgoing),
        ):
            if not group:
                continue
            links = ', '.join(
                f'<a href="#{prefix}{other}">{escape(self.project_by_id[other]["texts"][lang]["name"])}</a>'
                + (f' <span class="rel-planned">{mark}</span>' if is_planned else '')
                for other, is_planned in group
            )
            rel_items.append(f'<li><strong>{escape(label)}:</strong> {links}</li>')
        rel_list = f'<ul class="rel-links">{"".join(rel_items)}</ul>' if rel_items else ''
        pub_block = ''
        if project['publicLinks']:
            pub_links = ''.join(f'<li><a href="{escape(lk["url"], quote=True)}">{escape(lk["label"][lang])}</a></li>' for lk in project['publicLinks'])
            pub_block = f'<div><dt>{escape(t["linksLabel"])}</dt><dd><ul class="public-links">{pub_links}</ul></dd></div>'
        return (f'<article id="{prefix}{project["id"]}" class="card g-{project["arm"]}" '
                f'data-project="{project["id"]}" data-arm="{project["arm"]}" data-status="{project["status"]}" '
                f'data-arm-class="g-{project["arm"]}" '
                f'data-name="{escape(text["name"], quote=True)}" '
                f'data-purpose="{escape(text["purpose"], quote=True)}" '
                f'data-state="{escape(text["state"], quote=True)}" '
                f'data-subproject-of="{",".join(other for other, _ in subproject_of)}" '
                f'data-subproject-of-planned="{",".join(other for other, planned in subproject_of if planned)}" '
                f'data-incoming="{",".join(other for other, _ in incoming)}" '
                f'data-incoming-planned="{",".join(other for other, planned in incoming if planned)}" '
                f'data-subprojects="{",".join(other for other, _ in subprojects)}" '
                f'data-subprojects-planned="{",".join(other for other, planned in subprojects if planned)}" '
                f'data-outgoing="{",".join(other for other, _ in outgoing)}" '
                f'data-outgoing-planned="{",".join(other for other, planned in outgoing if planned)}">'
                f'<div class="card-head"><h4>{escape(text["name"])}</h4>{badges}</div>'
                f'<dl>'
                f'<div><dt>{escape(t["purposeLabel"])}</dt><dd>{escape(text["purpose"])}</dd></div>'
                f'<div><dt>{escape(t["relationsLabel"])}</dt><dd>{escape(text["relations"])}{rel_list}</dd></div>'
                f'<div><dt>{escape(t["stateLabel"])}</dt><dd>{escape(text["state"])}</dd></div>'
                f'{pub_block}'
                f'</dl>'
                f'<div class="card-foot"><a href="#map">{escape(t["backToMapLabel"])}</a></div>'
                f'</article>')

    def html_body(self, lang):
        t = self.config['languages'][lang]
        ov = self.data['overview'][lang]
        m = self.map
        summary = t['countSummary'].format(total=len(self.items), arms=len(self.arms), **self.status_counts(lang))
        defs = ''.join(
            f'<radialGradient id="pg-{g["id"]}" class="g-{g["id"]}"><stop class="s0"/><stop class="s0" offset="{m["globeWhite"]}"/><stop class="s1" offset="1"/></radialGradient>'
            f'<radialGradient id="gl-{g["id"]}" class="g-{g["id"]}"><stop class="s1"/><stop class="s1 fade" offset="{m["glowFade"]}"/><stop class="s1 out" offset="1"/></radialGradient>'
            for g in self.arms)
        defs += (f'<radialGradient id="pg-core"><stop class="c0"/><stop class="c1" offset="{m["coreWhite"]}"/>'
                 f'<stop class="c2" offset="{m["coreFade"]}"/><stop class="c2 out" offset="1"/></radialGradient>')
        tiles = ''.join(
            f'<li class="g-{g["id"]}"><a href="#g-{g["id"]}"><strong>{escape(g["texts"][lang]["name"])}</strong>'
            f'<span>{escape(g["texts"][lang]["summary"])}</span></a></li>'
            for g in self.arms)
        g_buttons = f'<button type="button" data-filter-arm="" aria-pressed="true">{escape(t["filterAll"])}</button>' + ''.join(
            f'<button type="button" data-filter-arm="{g["id"]}" aria-pressed="false">{escape(g["texts"][lang]["name"])}</button>'
            for g in self.arms)
        s_buttons = f'<button type="button" data-filter-status="" aria-pressed="true">{escape(t["filterAll"])}</button>' + ''.join(
            f'<button type="button" data-filter-status="{st}" aria-pressed="false">{escape(t["statuses"][st])}</button>'
            for st in t['statuses'])
        controls = (f'<div class="controls" hidden role="region" aria-label="{escape(t["filterRegionLabel"], quote=True)}">'
                    f'<div class="control-group" role="group" aria-label="{escape(t["filterArmLabel"], quote=True)}">'
                    f'<span class="control-label">{escape(t["filterArmLabel"])}</span>{g_buttons}</div>'
                    f'<div class="control-group" role="group" aria-label="{escape(t["filterStatusLabel"], quote=True)}">'
                    f'<span class="control-label">{escape(t["filterStatusLabel"])}</span>{s_buttons}</div>'
                    f'<button type="button" data-reset="1">{escape(t["resetLabel"])}</button>'
                    f'<p class="status-line" role="status" data-template="{escape(t["filterStatusText"], quote=True)}" '
                    f'data-empty="{escape(t["filterEmpty"], quote=True)}"></p></div>')
        panel = self.config['panel']
        atlas_attrs = ' '.join((
            f'data-entry-prefix="{escape(panel["entryPrefix"], quote=True)}"',
            f'data-header-id="{escape(panel["headerId"], quote=True)}"',
            f'data-height-var="{escape(panel["heightVar"], quote=True)}"',
            f'data-top-var="{escape(panel["topVar"], quote=True)}"',
            f'data-clearance-px="{panel["clearancePx"]}"',
            f'data-edge-px="{panel["edgePx"]}"',
            f'data-close-label="{escape(t["closeLabel"], quote=True)}"',
            f'data-to-entry-label="{escape(t["toEntryLabel"], quote=True)}"',
            f'data-subproject-of-label="{escape(t["subprojectOfLabel"], quote=True)}"',
            f'data-incoming-label="{escape(t["incomingLabel"], quote=True)}"',
            f'data-subprojects-label="{escape(t["subprojectsLabel"], quote=True)}"',
            f'data-outgoing-label="{escape(t["outgoingLabel"], quote=True)}"',
            f'data-planned-mark="{escape(t["plannedMark"], quote=True)}"',
            f'data-no-links-label="{escape(t["noLinksLabel"], quote=True)}"',
        ))
        groups = []
        for g in self.arms:
            cards = ''.join(self.card_html(p, lang) for p in self.items if p['arm'] == g['id'])
            groups.append(
                f'<section id="g-{g["id"]}" class="arm-group g-{g["id"]}" data-arm="{g["id"]}" aria-labelledby="hg-{g["id"]}">'
                f'<h3 id="hg-{g["id"]}">{escape(g["texts"][lang]["name"])}</h3>'
                f'<p class="arm-summary">{escape(g["texts"][lang]["summary"])}</p>'
                f'<div class="cards">{cards}</div></section>')
        updated = t['updatedLabel'].format(date=self.format_date(self.data['updated'], lang))
        root_cls = 'aa-' + self.config['pageSlug']
        return '\n'.join((
            f'<style>\n{self.style_text()}</style>',
            f'<div class="{root_cls}" data-narrow-query="{escape(self.narrow_query(), quote=True)}">',
            f'<a class="skip" href="#list">{escape(t["skipMap"])}</a>',
            f'<div class="intro">',
            f'<p class="kicker">{escape(t["kicker"])}</p>',
            f'<p class="lead">{escape(ov["lead"])}</p>',
            f'<p>{escape(ov["whole"])}</p>',
            f'<p>{escape(ov["howToRead"])}</p>',
            f'<p class="summary-line">{escape(summary)}</p>',
            f'<ul class="tiles">{tiles}</ul>',
            f'</div>',
            f'<section id="map" tabindex="-1" aria-labelledby="h-map">',
            f'<h2 id="h-map">{escape(t["mapHeading"])}</h2>',
            f'<p class="hint js-only" hidden>{escape(t["mapHint"])} {escape(t["mapKeys"])}</p>',
            f'<svg class="defs" width="0" height="0" aria-hidden="true"><defs>{defs}</defs></svg>',
            self.legend_html(lang),
            controls,
            f'<div class="atlas" {atlas_attrs}>{"".join(self.svg_map(name, lang) for name in self.map["layouts"])}'
            f'<div id="{escape(panel["id"], quote=True)}" class="peek" role="region" hidden aria-label="{escape(t["selectionLabel"], quote=True)}"></div></div>',
            f'</section>',
            f'<section id="list" tabindex="-1" aria-labelledby="h-list">',
            f'<h2 id="h-list">{escape(t["listHeading"])}</h2>',
            f'<p class="section-note">{escape(t["listIntro"])}</p>',
            f'<p class="empty-note" hidden>{escape(t["filterEmpty"])}</p>',
            '\n'.join(groups),
            f'</section>',
            f'<p class="end">{escape(updated)}</p>',
            f'</div>',
            f'<script>\n{self.script_text()}</script>',
        ))

    def qmd(self, lang):
        t = self.config['languages'][lang]
        return f'---\ntitle: "{t["title"]}"\ncode-tools: false\ntoc: false\n---\n\n```{{=html}}\n{self.html_body(lang)}\n```\n'

    def markdown(self, lang):
        t = self.config['languages'][lang]
        ov = self.data['overview'][lang]
        url = self.config['siteUrl'] + t['directory'] + self.config['pageSlug'] + '.html'
        summary = t['countSummary'].format(total=len(self.items), arms=len(self.arms), **self.status_counts(lang))
        lines = [f'# [{t["title"]}]({url})', '', ov['lead'], '', ov['whole'], '', ov['howToRead'], '', summary]
        for g in self.arms:
            lines += ['', f'## {g["texts"][lang]["name"]}', '', g['texts'][lang]['summary']]
            for p in self.items:
                if p['arm'] != g['id']:
                    continue
                tx = p['texts'][lang]
                meta = f'{t["bodies"][p["body"]]} · {t["statuses"][p["status"]]} · {t["visibilities"][p["visibility"]]}'
                subproject_of, incoming, subprojects, outgoing = self.neighbors(p['id'])
                lines += ['', f'### {tx["name"]}', '', f'*{meta}*', '',
                          f'- **{t["purposeLabel"]}:** {tx["purpose"]}',
                          f'- **{t["relationsLabel"]}:** {tx["relations"]}']
                for label, group in (
                        (t['subprojectOfLabel'], subproject_of),
                        (t['incomingLabel'], incoming),
                        (t['subprojectsLabel'], subprojects),
                        (t['outgoingLabel'], outgoing),
                ):
                    if group:
                        names = ', '.join(
                            f'{self.project_by_id[other]["texts"][lang]["name"]} {t["plannedMark"]}'
                            if is_planned else self.project_by_id[other]['texts'][lang]['name']
                            for other, is_planned in group
                        )
                        lines.append(f'- **{label}:** {names}')
                lines.append(f'- **{t["stateLabel"]}:** {tx["state"]}')
                if p['publicLinks']:
                    links = ', '.join(f'[{lk["label"][lang]}]({lk["url"]})' for lk in p['publicLinks'])
                    lines.append(f'- **{t["linksLabel"]}:** {links}')
        updated = t['updatedLabel'].format(date=self.format_date(self.data['updated'], lang))
        lines += ['', updated, '']
        return '\n'.join(lines)

    def search_rows(self, lang):
        """The search entries: one for the page and one for each project."""
        t, ov, page = self.config['languages'][lang], self.data['overview'][lang], self.config['pageSlug'] + Path(self.config['menuAfter']).suffix
        yield dict(objectID=page, href=page, title=t['title'], section='', text=f'{ov["lead"]} {ov["whole"]}')
        for p in self.items:
            tx, href = p['texts'][lang], f'{page}#{self.config["panel"]["entryPrefix"]}{p["id"]}'
            yield dict(objectID=href, href=href, title=t['title'], section=tx['name'], text=f'{tx["purpose"]} {tx["relations"]} {tx["state"]}')

    def with_menu_entry(self, html, lang):
        """A finished page of the site whose menu also leads to the projects page. Everything else stays byte for byte."""
        t = self.config['languages'][lang]
        item = re.compile(r'(?P<start><li><a class="dropdown-item" href=")(?P<base>[^"]*)' + re.escape(self.config['menuAfter'])
                          + r'"(?: aria-current="page")?>(?P<text><span class="dropdown-text">)[^<]*(?P<end></span></a></li>\r?\n)')
        found = item.findall(html)
        require(len(found) == 1, f'Expected one menu entry {self.config["menuAfter"]}, found {len(found)}')
        page = self.config['pageSlug'] + Path(self.config['menuAfter']).suffix
        require(page not in html, 'The menu already has the entry')
        return item.sub(lambda m: f'{m[0]}{m["start"]}{m["base"]}{page}">{m["text"]}{escape(t["title"])}{m["end"]}', html)

    def write_pages(self):
        for lang, t in self.config['languages'].items():
            (ROOT / t['source']).write_text(self.qmd(lang), encoding='utf-8')

    def write_markdown(self, out_dir):
        for lang, t in self.config['languages'].items():
            target = out_dir / t['markdown']
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(self.markdown(lang), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('configuration', type=Path)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('pages')
    commands.add_parser('markdown').add_argument('output', type=Path)
    args = parser.parse_args()
    catalog = Catalog(args.configuration)
    if args.command == 'pages':
        catalog.write_pages()
    else:
        catalog.write_markdown(args.output)


if __name__ == '__main__':
    main()
