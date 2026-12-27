"""The bibliography: the article as static HTML from data/library. The same input gives the same bytes.

An address with a host that is not in hosts.json stops the build: then decide first whether the page may link it.
The site shell, the text copy and the search entries come from tools/collection.py.
"""

import datetime
import html
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/library'
E = lambda s: html.escape(str(s), quote=False).replace('"', '&quot;')
load = lambda name: json.loads((DATA / name).read_text(encoding='utf-8'))
THEMES, EN_TITLES, TITLES, HOSTS = load('themes.json'), load('titles-en.json'), load('source-titles.json'), load('hosts.json')
KINDS = ('paper', 'book', 'science-fiction')
PERIODS = [(0, 1939), *((y, y + 9) for y in range(1940, 2020, 10)), (2020, 9999)]
ORIGINAL = {'hoffmann-der-sandmann': 'de', 'villiers-eve-future': 'fr', 'lem-golem-xiv': 'pl', 'lem-summa-2000': 'pl', 'maturana-varela-conocimiento-1990': 'es',
            'shirow-ghost-in-the-shell': 'ja', 'cheon-thousand-blues': 'ko', 'hannig-optimierer': 'de', 'edelbauer-dave': 'de', 'kling-qualityland': 'de'}
MONTHS = 'January February March April May June July August September October November December'.split()
MONATE = 'Januar Februar März April Mai Juni Juli August September Oktober November Dezember'.split()
T = {
 'de': dict(
  title='{n} Werke über denkende Maschinen', kicker='Bibliographie',
  lead='{paper} Fachtexte, {book} Sachbücher und {sf} Werke der Science-Fiction, geordnet nach dem Jahr der ersten Veröffentlichung. Jeder Eintrag sagt, warum das Werk hier steht. Aufgeklappt zeigt er Bedeutung, Kernaussagen, Grenzen und Quellen. „Einstieg“ kennzeichnet {entry} Werke, mit denen wir anfangen würden.',
  earlier='Frühere Quellenliste dieser Website',
  short='KI-Agenten haben diese Texte geschrieben. {a} Werke haben sie selbst gelesen, zumindest in Teilen; {b} kennen sie nur aus Besprechungen und Verlagsangaben.',
  ai='KI-Agenten haben die Texte auch geprüft: Sie haben einzelne Aussagen mit dem Werk selbst oder mit den genannten Quellen verglichen.',
  readh='Was wir gelesen haben, im Einzelnen', readp='Jeder aufgeklappte Eintrag nennt seine Grundlage:',
  read={'full-text': 'Gelesen: Abschnitte im Werk selbst', 'excerpt': 'Gelesen: Auszug', 'abstract': 'Gelesen: Kurzfassung', 'secondary': 'Nach Besprechungen und Verlagsangaben, Werk nicht gelesen'},
  readx={'full-text': 'die Stellen, auf denen die Aussagen zum Inhalt beruhen; was andere über das Werk sagen, stammt aus den genannten Quellen', 'excerpt': 'nur das Vorwort und, aus einer früheren Auflage, einzelne Kapitel', 'abstract': 'nur die Zusammenfassung', 'secondary': 'die Aussagen stammen aus zweiter Hand'},
  works=('Werk', 'Werke'), nolink='„Ohne Link“ steht bei Quellen, die wir benutzt haben, aber nicht verlinken, etwa Kopien auf privaten Seiten und Kursseiten.',
  shelf='Überblick nach Thema und Zeit', shelfp='Jedes Kästchen ist ein Werk und führt zu seinem Eintrag. Die Zahl nennt das Erscheinungsjahr.', shelfs=' Ein Thema oder ein Zeitraum lässt sich anklicken und filtert die Liste.', skip='Überblick überspringen',
  before='vor 1940', dec='{}er', since='seit 2020', list='Alle Werke', theme='Thema', period='Zeitraum', kind='Art', all='Alle', allt='Alle Themen', allp='Alle Zeiträume',
  kinds=('Fachtexte', 'Sachbücher', 'Science-Fiction'), kind1=('Fachtext', 'Sachbuch', 'Science-Fiction'), entry='Einstieg', search='Suche in Titel, Namen und Text', reset='Zurücksetzen',
  count='{n} von {m} Werken', none='Kein Werk passt zu dieser Auswahl. Mit „Zurücksetzen“ sehen Sie wieder alle.', shown='Filter zurückgesetzt, damit das Werk sichtbar ist.', hit='Treffer im aufgeklappten Text',
  year='Jahr', work='Werk', kt='Thema und Art', orig='Original', etal=' u. a.', und=' und ',
  sig='Bedeutung', core='Kernaussagen', limits='Grenzen und Kritik', rel='Verwandte Werke in dieser Liste', src='Quellen', names='Alle {} Namen', edition='Ausgabe',
  kindsrc={'full-text': 'Volltext', 'abstract': 'Kurzfassung', 'publisher-text': 'Text des Herausgebers', 'review': 'über das Werk', 'encyclopedia': 'Nachschlagewerk'},
  omit=('1 Quelle ohne Link', '{} Quellen ohne Link'), up='Zum Listenanfang', jump='Direkt zur Liste', foot='Quellen zuletzt geöffnet am {}.', nolinkwork='Für diese Ausgabe kennen wir keine öffentliche Seite, die wir verlinken können.',
  goto='Zur Seite: {}', go={'doi.org': 'Zum Werk (DOI)', 'arxiv.org': 'Zum Werk bei arXiv', 'd-nb.info': 'Katalogeintrag der Deutschen Nationalbibliothek', 'catalogue.bnf.fr': 'Katalogeintrag der Französischen Nationalbibliothek', 'ai-2027.com': 'Zum Werk', 'www.chilton-computing.org.uk': 'Zum Werk', '': 'Zur Seite des Verlags'}),
 'en': dict(
  title='{n} works on thinking machines', kicker='Bibliography',
  lead='{paper} papers, {book} nonfiction books and {sf} works of science fiction, ordered by the year of first publication. Each entry says why the work is here. Opened, it shows significance, core statements, limits and sources. “Start here” marks {entry} works we would begin with.',
  earlier='Earlier source list of this website',
  short='AI agents wrote these texts. They read {a} of the works themselves, at least in part, and know {b} only from reviews and publisher information.',
  ai='AI agents also checked the texts: they compared individual statements with the work itself or with the sources named.',
  readh='What we have read, in detail', readp='Each opened entry names its basis:',
  read={'full-text': 'Read: passages in the work itself', 'excerpt': 'Read: excerpt', 'abstract': 'Read: abstract', 'secondary': 'Based on reviews and publisher information, work not read'},
  readx={'full-text': 'the passages on which the statements about the content rest; what others say about the work comes from the sources named', 'excerpt': 'only the preface and, from an earlier edition, single chapters', 'abstract': 'only the summary', 'secondary': 'the statements are second-hand'},
  works=('work', 'works'), nolink='“Without link” marks sources that we used but do not link, such as copies on private pages and course pages.',
  shelf='Overview by theme and time', shelfp='Each box is a work and leads to its entry. The number gives the year of publication.', shelfs=' Click a theme or a period to filter the list.', skip='Skip the overview',
  before='before 1940', dec='{}s', since='since 2020', list='All works', theme='Theme', period='Period', kind='Kind', all='All', allt='All themes', allp='All periods',
  kinds=('Papers', 'Nonfiction books', 'Science fiction'), kind1=('Paper', 'Nonfiction book', 'Science fiction'), entry='Start here', search='Search titles, names and text', reset='Reset',
  count='{n} of {m} works', none='No work matches this selection. “Reset” shows all of them again.', shown='Filters were reset so that the work is visible.', hit='Match in the folded text',
  year='Year', work='Work', kt='Theme and kind', orig='Original', etal=' et al.', und=' and ',
  sig='Significance', core='Core statements', limits='Limits and criticism', rel='Related works in this list', src='Sources', names='All {} names', edition='Edition', gered='German edition',
  kindsrc={'full-text': 'full text', 'abstract': 'abstract', 'publisher-text': 'publisher’s text', 'review': 'about the work', 'encyclopedia': 'reference work'},
  omit=('1 source without link', '{} sources without link'), up='Top of the list', jump='Go straight to the list', foot='Sources last opened on {}.', nolinkwork='We know of no public page for this edition that we can link.',
  goto='Go to: {}', go={'doi.org': 'Go to the work (DOI)', 'arxiv.org': 'Go to the work at arXiv', 'd-nb.info': 'Catalog entry, German National Library', 'catalogue.bnf.fr': 'Catalog entry, National Library of France', 'ai-2027.com': 'Go to the work', 'www.chilton-computing.org.uk': 'Go to the work', '': 'Go to the publisher’s page'})}
GERMAN = [('review of ', 'Rezension zu '), ('interview with ', 'Gespräch mit '), ('Obituary of ', 'Nachruf auf '), ('author’s website', 'eigene Website zum Buch'), ('publisher’s text at the German National Library', 'Verlagstext bei der Deutschen Nationalbibliothek'),
 ('author’s web version', 'eigene Webfassung'), ('author’s version', 'eigene Fassung'), ('excerpt from the book', 'Auszug aus dem Buch'), ('excerpt from ', 'Auszug aus '), (', excerpt,', ', Auszug,'), ('chapter record', 'Eintrag des Kapitels'),
 ('publisher’s record at Crossref', 'Eintrag des Verlags'), ('publisher’s description at Crossref', 'Beschreibung des Verlags'), ('first in ', 'zuerst in '), ('peer-reviewed article', 'begutachteter Aufsatz'), ('Nobel lecture', 'Nobelvorlesung'),
 ('Nobel Prize in Literature', 'Nobelpreis für Literatur'), ('official website', 'offizielle Website'), ('second edition', 'zweite Auflage'), ('section 24', 'Abschnitt 24'), ('online resources for chapter', 'Ergänzungen im Netz zu Kapitel'), (', fall 20', ', Herbst 20'), (', spring 20', ', Frühjahr 20'), ('pp. ', 'S. '), ('vol. ', 'Bd. '), ('no. ', 'Nr. ')]

def date(d, m, y, lang): return f'{d}. {MONATE[m]} {y}' if lang == 'de' else f'{MONTHS[m]} {d}, {y}'
def dates(s, lang):
    s = re.sub(r'\b(\d{1,2}) (%s) (\d{4})' % '|'.join(MONTHS), lambda k: date(int(k[1]), MONTHS.index(k[2]), k[3], lang), s)
    if lang == 'de':
        s = re.sub(r'\b(%s) (?=\d{4}\b)' % '|'.join(MONTHS), lambda k: MONATE[MONTHS.index(k[1])] + ' ', s)
        for a, b in GERMAN: s = s.replace(a, b)
    return s
typo = lambda s: s.replace("'", '’').replace(' -- ', ' – ')
def number(n, lang): return f'{n:,}'.replace(',', '.') if lang == 'de' else f'{n:,}'
def period(y): return next(i for i, (a, b) in enumerate(PERIODS) if a <= y <= b)
def period_name(i, t): return t['before'] if i == 0 else t['since'] if i == len(PERIODS) - 1 else t['dec'].format(PERIODS[i][0])
def names(w, t):
    a = w['authors']
    return a[0] + t['etal'] if len(a) > 3 else ', '.join(a)
def heading(w, lang):
    """main title, its language, original title or None"""
    o, ol = w['title'], ORIGINAL.get(w['id'], 'en')
    m = w['titleDe'] if lang == 'de' else EN_TITLES.get(w['id'])
    if m and m.casefold() != o.casefold(): return m, lang, o, ol
    return o, ol, None, ol
def tongue(l, lang): return '' if l == lang else f' lang="{l}"'
def slug(url):
    s = url.rstrip('/').split('/')[-1].replace('-', ' ').replace('_', ' ')
    return s[0].upper() + s[1:]

def label(url, lang):
    copy = re.fullmatch(r'https://web\.archive\.org/web/\d+/(http.+)', url)  # sources without https of their own
    host = urlsplit(copy[1] if copy else url).netloc
    if host not in HOSTS:
        raise ValueError('Unknown source host: ' + host)
    return (HOSTS[host] if isinstance(HOSTS[host], str) else HOSTS[host][lang]) + (', Internet Archive' if copy else '')

def source_list(w, lang):
    """Address, text and kind of each visible source."""
    t, out = T[lang], []
    for o in w['sources']:
        url, kind = o['url'], ''
        text = label(url, lang)
        if 'title' in o: text = typo(dates(o['title'], lang))
        else:
            kind = f" ({t['kindsrc'][o['kind']]})"
            if url in TITLES: text = typo(TITLES[url]) + (', arXiv' if 'arxiv.org' in url else '')
            elif 'plato.stanford.edu/entries' in url or 'sf-encyclopedia.com/entry' in url: text += f': {slug(url)}'
        out.append((url, text, kind))
    return out

# German editions of works whose record in the data names another edition. Read in the records of the Deutsche Nationalbibliothek.
EDITION_DE = {
 'lem-summa-2000': 'Summa technologiae, übersetzt von Friedrich Griese, Suhrkamp, 2013', 'dreyfus-computers-1992': 'Was Computer nicht können (Übersetzung der früheren Fassung), Athenäum, 1989',
 'weizenbaum-computer-power-1976': 'Die Macht der Computer und die Ohnmacht der Vernunft, übersetzt von Udo Rennert, Suhrkamp, 2003', 'maturana-varela-conocimiento-1990': 'Der Baum der Erkenntnis, übersetzt von Kurt Ludewig, Fischer Taschenbuch, 2009',
 'abelson-sicp-1996': 'Struktur und Interpretation von Computerprogrammen, übersetzt von Susanne Daniels-Herold, Springer, 2001', 'dennett-consciousness-explained-1991': 'Philosophie des menschlichen Bewusstseins, übersetzt von Franz Wuketits, Hoffmann und Campe, 1994',
}

def row(w, lang, ctx):
    t, by, back = T[lang], ctx['by'], ctx['back']
    x, i = w[lang], w['id']
    m, ml, o, ol = heading(w, lang)
    kind = t['kind1'][KINDS.index(w['type'])]
    title = f'<h3 id="t-{i}"{tongue(ml, lang)}>{E(m)}</h3>' + (f'<span class="start">{t["entry"]}</span>' if w['entry'] else '')
    orig = f'<span class="orig">{t["orig"]}: <span{tongue(ol, lang)}>{E(o)}</span></span>' if o else ''
    head = f'<summary aria-labelledby="t-{i}" aria-describedby="y-{i}">{title}{orig}<span class="by">{E(names(w, t))}</span><span class="why" id="y-{i}">{E(w["why" + lang.capitalize()])}</span></summary>'
    b = [f'<p class="basis">{t["read"][w["readBasis"]]}</p>', '<div class="txt">',
         f'<h4>{t["sig"]}</h4><p>{E(x["significance"])}</p>', f'<h4>{t["core"]}</h4><ol>' + ''.join(f'<li>{E(c)}</li>' for c in x['core']) + '</ol>', f'<h4>{t["limits"]}</h4><p>{E(x["limits"])}</p>']
    if len(w['authors']) > 3: b.append(f'<details class="names"><summary>{t["names"].format(number(len(w["authors"]), lang))}</summary><p>{E(", ".join(w["authors"]))}</p></details>')
    b.append('</div>')
    german = 'd-nb.info' in (w['link'] or '') and ORIGINAL.get(i) != 'de'
    ed = [w['titleDe'] if german else w['title']] if w['type'] != 'paper' and (o or german) else []
    ed += [dates(w['publisherOrJournal'], lang), str(w['year'])]
    idn = next((f'{n} {w[k]}' for k, n in (('isbn', 'ISBN'), ('doi', 'DOI'), ('arxiv', 'arXiv')) if w.get(k)), None)
    link = w.get('link' + lang.capitalize()) or w['link']
    if lang == 'en' and w.get('editionEn'):  # an edition for English readers
        e, german, idn = w['editionEn'], False, None
        ed = [typo(e['title']) + (f', translated by {e["translator"]}' if e['translator'] else '')] + [v for v in (e['publisher'], e['year']) if v]
    elif lang == 'en' and 'linkEn' in w: german = True  # no English edition: name the German one, link the English page about it
    elif lang == 'de' and i in EDITION_DE: ed, idn = [EDITION_DE[i]], None
    host = urlsplit(link or '').netloc
    go = f'<a class="go" href="{E(link)}">{E(t["go"].get(host) or t["goto"].format(label(link, lang)))}</a>' if link else f'<span>{t["nolinkwork"]}</span>'
    b.append(f'<p class="ed"><b>{t["gered"] if german and lang == "en" else t["edition"]}:</b> {E(", ".join(ed))}{". " + E(idn) if idn else ""}.<br>{go}</p>')
    rel = sorted(set(w['related']) | back[i], key=lambda k: ctx['order'][k])
    if rel: b.append(f'<h4>{t["rel"]}</h4><ul class="rel">' + ''.join(f'<li><a href="#w-{r}"{tongue(heading(by[r], lang)[1], lang)}>{E(heading(by[r], lang)[0])}</a> ({by[r]["firstYear"]})</li>' for r in rel) + '</ul>')
    li = ''.join(f'<li><a href="{E(u)}">{E(s)}</a>{E(k)}</li>' for u, s, k in source_list(w, lang))
    if gone := w['sourcesWithoutLink']: li += f'<li>{t["omit"][0] if gone == 1 else t["omit"][1].format(gone)}</li>'
    b.append(f'<h4>{t["src"]}</h4><ul class="src">{li}</ul>')
    return (f'<tr role="row" class="t-{w["theme"]}" data-t="{w["theme"]}" data-k="{w["type"]}" data-p="{period(w["firstYear"])}"{" data-e" if w["entry"] else ""}>'
            f'<td role="cell" class="year">{w["firstYear"]}</td><td role="cell" class="work"><details>{head}<div class="open" id="w-{i}">{"".join(b)}</div></details></td>'
            f'<td role="cell" class="kt"><span class="th">{THEMES[w["theme"]][lang]}</span><span>{kind}</span></td></tr>')

def shelf(works, lang):
    t = T[lang]
    head = ''.join(f'<th role="columnheader" scope="col" data-p="{i}">{period_name(i, t)}</th>' for i in range(len(PERIODS)))
    rows = []
    for k in sorted(THEMES, key=lambda k: (-sum(w['theme'] == k for w in works), k)):
        cells = []
        for p in range(len(PERIODS)):
            marks = ''.join(f'<a class="m k-{w["type"]}{" e" if w["entry"] else ""}" href="#w-{w["id"]}" aria-label="{E(", ".join([str(w["firstYear"]), heading(w, lang)[0], names(w, t), t["kind1"][KINDS.index(w["type"])]] + [t["entry"]] * w["entry"]))}">{w["firstYear"] if not p else f"{w["firstYear"] % 100:02d}"}</a>' for w in works if w['theme'] == k and period(w['firstYear']) == p)
            cells.append(f'<td role="cell" data-l="{period_name(p, t)}">{marks}</td>' if marks else '<td role="cell"></td>')
        n = sum(w['theme'] == k for w in works)
        rows.append(f'<tr role="row" class="t-{k}"><th role="rowheader" scope="row" data-t="{k}"><span class="th">{THEMES[k][lang]}</span> <small>{n}</small></th>{"".join(cells)}</tr>')
    legend = ''.join(f'<span><i class="m k-{k}"></i>{n}</span>' for k, n in zip(KINDS, t['kind1'])) + f'<span><i class="m e"></i>{t["entry"]}</span>'
    return (f'<section aria-labelledby="shelf"><details class="shelf" open><summary><h2 id="shelf">{t["shelf"]}</h2></summary><div><p>{t["shelfp"]}<span class="js" hidden>{t["shelfs"]}</span> <a href="#list">{t["skip"]}</a></p>'
            f'<div class="legend">{legend}</div><table role="table" aria-labelledby="shelf"><thead role="rowgroup"><tr role="row"><th role="columnheader" scope="col">{t["theme"]}</th>{head}</tr></thead><tbody role="rowgroup">{"".join(rows)}</tbody></table></div></details></section>')

def works():
    return sorted(load('works.json'), key=lambda w: w['firstYear'])  # stable: equal years keep the order of the file

def article(works, lang, earlier):
    """Everything inside <main>. `earlier` is the source list that the page had before."""
    t, n = T[lang], len(works)
    c = lambda f, v: sum(w[f] == v for w in works)
    back = {w['id']: set() for w in works}
    for w in works:
        for r in w['related']: back[r].add(w['id'])
    ctx = dict(by={w['id']: w for w in works}, order={w['id']: i for i, w in enumerate(works)}, back=back)
    num = lambda v: number(v, lang)
    read = ''.join(f'<div><dt>{t["read"][k]}</dt><dd>{num(c("readBasis", k))} {t["works"][c("readBasis", k) != 1]}, {t["readx"][k]}</dd></div>' for k in t['read'] if c('readBasis', k))
    opt = lambda pairs, first: f'<option value="">{first}</option>' + ''.join(f'<option value="{v}">{E(s)}</option>' for v, s in pairs)
    form = (f'<div id="find" class="find" hidden role="search" data-count="{t["count"]}" data-none="{E(t["none"])}" data-shown="{E(t["shown"])}" data-hit="{E(t["hit"])}">'
      f'<label class="q">{t["search"]}<input type="search" name="q" autocomplete="off" spellcheck="false"></label>'
      f'<label>{t["theme"]}<select name="t">{opt([(k, v[lang]) for k, v in THEMES.items()], t["allt"])}</select></label>'
      f'<label>{t["period"]}<select name="p">{opt([(i, period_name(i, t)) for i in range(len(PERIODS))], t["allp"])}</select></label>'
      f'<div class="chips" role="group" aria-label="{t["kind"]}"><button type="button" data-kind="" aria-pressed="true">{t["all"]}</button>' + ''.join(f'<button type="button" data-kind="{k}" aria-pressed="false">{s}</button>' for k, s in zip(KINDS, t['kinds'])) + '</div>'
      f'<button type="button" class="only" aria-pressed="false">{t["entry"]}</button><button type="button" class="reset">{t["reset"]}</button></div>'
      f'<p class="count" role="status">{t["count"].format(n=num(n), m=num(n))}</p>')
    last = datetime.date.fromisoformat(max(w['checkedOn'] for w in works))
    second = c('readBasis', 'secondary')
    old_block = f'\n<details class="panel earlier"><summary>{t["earlier"]}</summary><div>{earlier}</div></details>' if earlier else ''
    return (f'<p class="kicker">{t["kicker"]}</p>\n<h1>{t["title"].format(n=num(n))}</h1>\n'
      f'<p class="lead">{t["lead"].format(paper=num(c("type", "paper")), book=num(c("type", "book")), sf=num(c("type", "science-fiction")), entry=num(c("entry", True)))} <a href="#list">{t["jump"]}</a></p>'
      f'<div class="read"><p>{t["short"].format(a=num(n - second), b=num(second))}</p><details class="panel"><summary>{t["readh"]}</summary><div><p>{t["ai"]} {t["readp"]}</p><dl>{read}</dl><p>{t["nolink"]}</p></div></details></div>\n'
      f'{shelf(works, lang)}\n<section class="list" aria-labelledby="list"><h2 id="list" tabindex="-1">{t["list"]}</h2>{form}\n'
      f'<div class="rows"><table class="works" role="table" aria-labelledby="list"><thead role="rowgroup"><tr role="row"><th role="columnheader" scope="col">{t["year"]}</th><th role="columnheader" scope="col">{t["work"]}</th><th role="columnheader" scope="col">{t["kt"]}</th></tr></thead><tbody role="rowgroup">\n'
      + '\n'.join(row(w, lang, ctx) for w in works) + f'\n</tbody></table><a class="up" href="#list">{t["up"]}</a></div></section>{old_block}\n<p class="end">{t["foot"].format(date(last.day, last.month - 1, last.year, lang))}</p>')
