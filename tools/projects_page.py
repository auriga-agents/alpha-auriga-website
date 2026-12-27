"""Projects page: cosmic map and complete text version from configuration and data.

python3 -m tools.projects_page CONFIGURATION pages          # write the bilingual Quarto pages
python3 -m tools.projects_page CONFIGURATION markdown OUT   # write complete standalone Markdown copies

All settings, texts, colours, coordinates and limits live in the schema-validated configuration and data files.
"""

import argparse
from html import escape
import math
from pathlib import Path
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
        self.galaxies = self.data['galaxies']
        self.items = self.data['entries']
        self.relations = self.data['relations']
        self.galaxy_by_id = {g['id']: g for g in self.galaxies}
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
        require(set(self.map['radiiWide']) == set(body_keys), 'Wide radii mismatch body kinds')
        require(set(self.map['radiiPhone']) == set(body_keys), 'Phone radii mismatch body kinds')
        require(set(self.map['haloOffset']) <= set(body_keys), 'Unknown halo body kind')
        require(set(self.map['legendHaloOffset']) <= set(body_keys), 'Unknown legend halo body kind')
        require(set(self.map['statusRingOffset']) <= set(status_keys), 'Unknown status ring key')
        require(set(self.map['legendStatusRingOffset']) <= set(status_keys), 'Unknown legend status ring key')
        require(len(self.galaxy_by_id) == len(self.galaxies), 'Repeated group identifier')
        require(len(self.project_by_id) == len(self.items), 'Repeated entry identifier')
        require(set(self.data['overview']) == lang_set, 'Overview languages mismatch')
        for g in self.galaxies:
            require(set(g['texts']) == lang_set, f'Group languages mismatch: {g["id"]}')
        for p in self.items:
            require(p['galaxy'] in self.galaxy_by_id, f'Unknown group: {p["galaxy"]}')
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
        for lang in langs:
            self.check_wide_layout(lang)

    def wide_label_box(self, project, lang):
        m = self.map
        r = m['radiiWide'][project['body']]
        cx, cy, side = project['wide']['x'], project['wide']['y'], project['wide']['side']
        width = len(project['texts'][lang]['shortName']) * m['charWidthPx'] + m['labelPadPx'] * 2
        height = m['labelHeightPx']
        if side == 'above':
            y1 = cy - r - m['labelGapAbove']
            return (cx - width / 2, y1 - height, cx + width / 2, y1)
        if side == 'below':
            y0 = cy + r + m['labelGapBelow'] - height
            return (cx - width / 2, y0, cx + width / 2, y0 + height)
        if side == 'right':
            x0 = cx + r + m['labelGapSide']
            return (x0, cy - height / 2, x0 + width, cy + height / 2)
        x1 = cx - r - m['labelGapSide']
        return (x1 - width, cy - height / 2, x1, cy + height / 2)

    def check_wide_layout(self, lang):
        m = self.map
        labels = [(p['id'], self.wide_label_box(p, lang)) for p in self.items]
        outer = max(m['focusRingOffset'], *m['haloOffset'].values())
        spheres = []
        for p in self.items:
            r = m['radiiWide'][p['body']] + outer
            cx, cy = p['wide']['x'], p['wide']['y']
            spheres.append((p['id'], (cx - r, cy - r, cx + r, cy + r)))
        for pid, box in labels:
            x0, y0, x1, y1 = box
            require(x0 >= 0 and y0 >= 0 and x1 <= m['wideWidth'] and y1 <= m['wideHeight'],
                    f'Label outside canvas ({lang}): {pid}')
        for i, (id_a, box_a) in enumerate(labels):
            for id_b, box_b in labels[i + 1:]:
                require(not boxes_touch(box_a, box_b), f'Labels overlap ({lang}): {id_a} vs {id_b}')
            for sid, sbox in spheres:
                if sid != id_a:
                    require(not boxes_touch(box_a, sbox), f'Label overlaps sphere ({lang}): {id_a} vs {sid}')

    def format_date(self, iso_date, lang):
        t = self.config['languages'][lang]
        year, month, day = (int(part) for part in iso_date.split('-'))
        return t['dateFormat'].format(day=day, month=t['months'][month - 1], year=year)

    def narrow_query(self):
        return f'(max-width: {self.config["wideBreak"]})'

    def style_text(self):
        root_cls = 'aa-' + self.config['pageSlug']
        panel = self.config['panel']
        galaxy_rules = '\n'.join(
            f'.{root_cls} .g-{g["id"]} {{ --g: {g["color"]}; }}'
            for g in self.galaxies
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
            'galaxyRules': galaxy_rules,
            'badgeRules': badge_rules,
            'edgeDashRules': edge_dash_rules,
        }
        raw = (ROOT / self.config['files']['style']).read_text(encoding='utf-8')
        return Template(raw).substitute(values)

    def script_text(self):
        return (ROOT / self.config['files']['script']).read_text(encoding='utf-8')

    def drawn_relations(self):
        return [rel for rel in self.relations if rel['draw'] == 'map']

    def omitted_note(self, lang):
        omitted = [rel for rel in self.relations if rel['draw'] != 'map']
        if not omitted:
            return ''
        t = self.config['languages'][lang]
        names = list(dict.fromkeys(
            self.project_by_id[rel['from']]['texts'][lang]['name'] for rel in omitted
        ))
        if len(names) == 1:
            joined = names[0]
        else:
            joined = ', '.join(names[:-1]) + f' {t["listConjunction"]} ' + names[-1]
        return t['omittedEdgesNote'].format(projects=joined)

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

    def svg_edge(self, rel, pts, r0, r1, far):
        m = self.map
        trimmed = trim_curve(pts, r0 + m['edgeStartPad'], r1 + m['edgeEndPad'], m['curveSamples'])
        cmd = 'C' if len(trimmed) > 2 and len(trimmed) % 2 == 0 else 'Q'
        path_d = f'M{fmt(trimmed[0][0])} {fmt(trimmed[0][1])}{cmd}' + ' '.join(f'{fmt(p[0])} {fmt(p[1])}' for p in trimmed[1:])
        tip, tail = trimmed[-1], trimmed[-2]
        angle = math.atan2(tip[1] - tail[1], tip[0] - tail[0])
        alen, aang = m['arrowLength'], m['arrowAngle']
        left = (tip[0] - alen * math.cos(angle + aang), tip[1] - alen * math.sin(angle + aang))
        right = (tip[0] - alen * math.cos(angle - aang), tip[1] - alen * math.sin(angle - aang))
        head = f'<path class="head" d="M{fmt(left[0])} {fmt(left[1])}L{fmt(tip[0])} {fmt(tip[1])}L{fmt(right[0])} {fmt(right[1])}Z"/>'
        if far:
            steps = [bezier_point(trimmed, k / m['curveSamples']) for k in range(m['curveSamples'] + 1)]
            total = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(steps, steps[1:]))
            require(total > 0, 'Zero-length edge')
            share = round(m['phoneEndDash'] * 100 / total, 1)
            gap = round(max(0, 100 - 2 * share), 1)
            body = f'<path class="ends" pathLength="100" stroke-dasharray="{share} {gap} {share}" d="{path_d}"/><path class="whole" d="{path_d}"/>'
        else:
            body = f'<path d="{path_d}"/>'
        src_galaxy = self.project_by_id[rel['from']]['galaxy']
        return (f'<g class="edge {rel["kind"]} {rel["state"]} g-{src_galaxy}" '
                f'data-from="{rel["from"]}" data-to="{rel["to"]}" data-state="{rel["state"]}">{body}{head}</g>')

    def svg_node(self, project, cx, cy, r, label_svg, hit_svg, lang):
        t = self.config['languages'][lang]
        text = project['texts'][lang]
        gname = self.galaxy_by_id[project['galaxy']]['texts'][lang]['name']
        aria = f'{text["name"]}, {gname}, {t["bodies"][project["body"]]}, {t["statuses"][project["status"]]}'
        m = self.map
        prefix = self.config['panel']['entryPrefix']
        ring = (f'<circle class="halo" cx="{cx}" cy="{cy}" r="{r + m["haloOffset"][project["body"]]}"/>'
                if project['body'] in m['haloOffset'] else '')
        status_ring = (f'<circle class="dormant-ring" cx="{cx}" cy="{cy}" r="{r + m["statusRingOffset"][project["status"]]}"/>'
                       if project['status'] in m['statusRingOffset'] else '')
        focus_ring = f'<circle class="focus-ring" cx="{cx}" cy="{cy}" r="{r + m["focusRingOffset"]}"/>'
        globe = f'<circle class="globe" cx="{cx}" cy="{cy}" r="{r}" fill="url(#pg-{project["galaxy"]})"/>'
        return (f'<a href="#{prefix}{project["id"]}" class="body-node g-{project["galaxy"]}" '
                f'data-project="{project["id"]}" data-galaxy="{project["galaxy"]}" data-status="{project["status"]}" '
                f'aria-label="{escape(aria, quote=True)}">{hit_svg}{ring}{status_ring}{focus_ring}{globe}{label_svg}</a>')

    def map_wide(self, lang):
        m = self.map
        t = self.config['languages'][lang]
        map_label = t['mapLabel'].format(galaxies=len(self.galaxies))
        out = ['<g class="starfield" aria-hidden="true">' +
               ''.join(f'<circle cx="{s["x"]}" cy="{s["y"]}" r="{s["r"]}"/>' for s in m['starfield']) + '</g>']
        for g in self.galaxies:
            gname = escape(g['texts'][lang]['name'], quote=True)
            out.append(f'<g class="galaxy-layer g-{g["id"]}" data-galaxy="{g["id"]}" aria-hidden="true">'
                       f'<ellipse class="nebula" cx="{g["cx"]}" cy="{g["cy"]}" rx="{g["rx"]}" ry="{g["ry"]}"/>'
                       f'<text class="galaxy-title" x="{g["labelX"]}" y="{g["labelY"]}">{gname}</text></g>')
        for rel in self.drawn_relations():
            a, b = self.project_by_id[rel['from']], self.project_by_id[rel['to']]
            pa, pb = (a['wide']['x'], a['wide']['y']), (b['wide']['x'], b['wide']['y'])
            mid = quadratic_mid(pa, pb, rel['bow'])
            out.append(self.svg_edge(rel, [pa, mid, pb], m['radiiWide'][a['body']], m['radiiWide'][b['body']], False))
        for p in self.items:
            r = m['radiiWide'][p['body']]
            cx, cy, side = p['wide']['x'], p['wide']['y'], p['wide']['side']
            short = escape(p['texts'][lang]['shortName'], quote=True)
            if side == 'above':
                tx, ty, cls = cx, cy - r - m['labelGapAbove'], ''
            elif side == 'below':
                tx, ty, cls = cx, cy + r + m['labelGapBelow'], ''
            elif side == 'right':
                tx, ty, cls = cx + r + m['labelGapSide'], cy + m['labelSideShiftY'], ' align-start'
            else:
                tx, ty, cls = cx - r - m['labelGapSide'], cy + m['labelSideShiftY'], ' align-end'
            hit_r = max(m['hitMinRadius'], r + m['hitExtra'])
            hit = f'<circle class="hit" cx="{cx}" cy="{cy}" r="{hit_r}"/>'
            label = f'<text class="name{cls}" x="{tx}" y="{ty}">{short}</text>'
            out.append(self.svg_node(p, cx, cy, r, label, hit, lang))
        return (f'<svg class="map wide" viewBox="0 0 {m["wideWidth"]} {m["wideHeight"]}" role="group" '
                f'aria-label="{escape(map_label, quote=True)}">' + ''.join(out) + '</svg>')

    def map_phone(self, lang):
        m = self.map
        t = self.config['languages'][lang]
        map_label = t['mapLabel'].format(galaxies=len(self.galaxies))
        col = {g['id']: m['phoneColStart'] + idx * m['phoneColStep'] for idx, g in enumerate(self.galaxies)}
        y = m['phoneGalaxyGap']
        pos = {}
        heads, nodes = [], []
        for g in self.galaxies:
            gname = escape(g['texts'][lang]['name'], quote=True)
            heads.append(
                f'<text class="phone-galaxy g-{g["id"]}" data-galaxy="{g["id"]}" '
                f'x="{m["phoneLabelX"]}" y="{y + m["phoneHeadHeight"] / 2}">{gname}</text>'
            )
            y += m['phoneHeadHeight']
            for p in self.items:
                if p['galaxy'] != g['id']:
                    continue
                cx = col[g['id']]
                r = m['radiiPhone'][p['body']]
                cy = y + m['phoneRowHeight'] / 2
                pos[p['id']] = (cx, cy, r)
                short = escape(p['texts'][lang]['shortName'], quote=True)
                hit = f'<rect class="hit" x="0" y="{fmt(cy - m["phoneHitHeight"] / 2)}" width="{m["phoneWidth"]}" height="{m["phoneHitHeight"]}"/>'
                leader = f'<path class="leader" d="M{fmt(cx + r + m["edgeStartPad"])} {fmt(cy)}H{m["phoneLeaderEnd"]}"/>'
                label = f'{leader}<text class="name" x="{m["phoneLabelX"]}" y="{fmt(cy + m["phoneLabelShiftY"])}">{short}</text>'
                nodes.append(self.svg_node(p, cx, fmt(cy), r, label, hit, lang))
                y += m['phoneRowHeight']
            y += m['phoneGalaxyGap']
        edges = []
        for rel in self.drawn_relations():
            (x0, y0, r0), (x1, y1, r1) = pos[rel['from']], pos[rel['to']]
            dy = y1 - y0
            if x0 == x1:
                bend = m['phoneSameColBend'] if x0 <= m['phoneColStart'] + m['phoneColStep'] else -m['phoneSameColBend']
                pts = [(x0, y0), (x0 + bend, (y0 + y1) / 2), (x1, y1)]
            else:
                pts = [(x0, y0), (x0, y0 + dy * m['phoneCurveFactor']), (x1, y1 - dy * m['phoneCurveFactor']), (x1, y1)]
            edges.append(self.svg_edge(rel, pts, r0, r1, abs(dy) > m['phoneFarSpan']))
        total_h = y + m['phonePadBottom']
        return (f'<svg class="map phone" viewBox="0 0 {m["phoneWidth"]} {total_h}" role="group" '
                f'aria-label="{escape(map_label, quote=True)}">' + ''.join(edges + heads + nodes) + '</svg>')

    def legend_html(self, lang):
        m = self.map
        t = self.config['languages'][lang]
        bw, bh = m['legendBodyWidth'], m['legendBodyHeight']
        ew, eh = m['legendEdgeWidth'], m['legendEdgeHeight']
        mid_b = bw / 2
        mid_e = eh / 2
        first_galaxy = self.galaxies[0]['id']
        items = []
        for body in t['bodies']:
            r = m['radiiPhone'][body]
            halo = (f'<circle class="halo" cx="{fmt(mid_b)}" cy="{fmt(mid_b)}" r="{r + m["legendHaloOffset"][body]}"/>'
                    if body in m['legendHaloOffset'] else '')
            icon = f'<svg width="{bw}" height="{bh}" aria-hidden="true">{halo}<circle cx="{fmt(mid_b)}" cy="{fmt(mid_b)}" r="{r}" fill="url(#pg-{first_galaxy})"/></svg>'
            items.append(f'<li>{icon}<span>{escape(t["bodies"][body])}</span></li>')
        dr = m['legendStatusRadius']
        for st, offset in m['legendStatusRingOffset'].items():
            status_icon = (f'<svg width="{bw}" height="{bh}" class="g-{first_galaxy}" aria-hidden="true">'
                           f'<circle class="dormant-ring" cx="{fmt(mid_b)}" cy="{fmt(mid_b)}" r="{dr + offset}"/>'
                           f'<circle cx="{fmt(mid_b)}" cy="{fmt(mid_b)}" r="{dr}" fill="url(#pg-{first_galaxy})"/></svg>')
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
        return (f'<article id="{prefix}{project["id"]}" class="card g-{project["galaxy"]}" '
                f'data-project="{project["id"]}" data-galaxy="{project["galaxy"]}" data-status="{project["status"]}" '
                f'data-galaxy-class="g-{project["galaxy"]}" '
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
        summary = t['countSummary'].format(total=len(self.items), galaxies=len(self.galaxies), **self.status_counts(lang))
        defs = ''.join(
            f'<radialGradient id="pg-{g["id"]}" cx="{m["gradientCx"]}" cy="{m["gradientCy"]}" r="{m["gradientR"]}">'
            f'<stop class="s0"/><stop class="s1 g-{g["id"]}" offset="{m["gradientMidOffset"]}"/><stop class="s2" offset="1"/></radialGradient>'
            for g in self.galaxies)
        tiles = ''.join(
            f'<li class="g-{g["id"]}"><a href="#g-{g["id"]}"><strong>{escape(g["texts"][lang]["name"])}</strong>'
            f'<span>{escape(g["texts"][lang]["summary"])}</span></a></li>'
            for g in self.galaxies)
        g_buttons = f'<button type="button" data-filter-galaxy="" aria-pressed="true">{escape(t["filterAll"])}</button>' + ''.join(
            f'<button type="button" data-filter-galaxy="{g["id"]}" aria-pressed="false">{escape(g["texts"][lang]["name"])}</button>'
            for g in self.galaxies)
        s_buttons = f'<button type="button" data-filter-status="" aria-pressed="true">{escape(t["filterAll"])}</button>' + ''.join(
            f'<button type="button" data-filter-status="{st}" aria-pressed="false">{escape(t["statuses"][st])}</button>'
            for st in t['statuses'])
        controls = (f'<div class="controls" hidden role="region" aria-label="{escape(t["filterRegionLabel"], quote=True)}">'
                    f'<div class="control-group" role="group" aria-label="{escape(t["filterGalaxyLabel"], quote=True)}">'
                    f'<span class="control-label">{escape(t["filterGalaxyLabel"])}</span>{g_buttons}</div>'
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
        for g in self.galaxies:
            cards = ''.join(self.card_html(p, lang) for p in self.items if p['galaxy'] == g['id'])
            groups.append(
                f'<section id="g-{g["id"]}" class="galaxy-group g-{g["id"]}" data-galaxy="{g["id"]}" aria-labelledby="hg-{g["id"]}">'
                f'<h3 id="hg-{g["id"]}">{escape(g["texts"][lang]["name"])}</h3>'
                f'<p class="galaxy-summary">{escape(g["texts"][lang]["summary"])}</p>'
                f'<div class="cards">{cards}</div></section>')
        updated = t['updatedLabel'].format(date=self.format_date(self.data['updated'], lang))
        root_cls = 'aa-' + self.config['pageSlug']
        note_text = self.omitted_note(lang)
        map_note = f'<p class="section-note map-note">{escape(note_text)}</p>' if note_text else ''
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
            *(part for part in (map_note,) if part),
            controls,
            f'<div class="atlas" {atlas_attrs}>{self.map_wide(lang)}{self.map_phone(lang)}'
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
        return f'---\ntitle: "{t["title"]}"\ncode-tools: false\n---\n\n```{{=html}}\n{self.html_body(lang)}\n```\n'

    def markdown(self, lang):
        t = self.config['languages'][lang]
        ov = self.data['overview'][lang]
        url = self.config['siteUrl'] + t['directory'] + self.config['pageSlug'] + '.html'
        summary = t['countSummary'].format(total=len(self.items), galaxies=len(self.galaxies), **self.status_counts(lang))
        lines = [f'# [{t["title"]}]({url})', '', ov['lead'], '', ov['whole'], '', ov['howToRead'], '', summary]
        for g in self.galaxies:
            lines += ['', f'## {g["texts"][lang]["name"]}', '', g['texts'][lang]['summary']]
            for p in self.items:
                if p['galaxy'] != g['id']:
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
