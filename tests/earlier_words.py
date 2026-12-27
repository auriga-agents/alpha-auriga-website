"""The German wording that the releases before 26 December 2026 were built from.

That release replaced nouns such as "Forschende" by the common words. The tests rebuild the older releases from
the sources with the earlier words. Each pair has the words of today first. `restore` puts the earlier ones back.
`earlier-library.json` has, in the same order, the passages of the bibliography that the release of 27 December 2026
with the corrected literature texts changed. `library` alone puts only these back, and `introduction` gives the
earlier sentences on what was read and checked.
"""

import copy
import json
from pathlib import Path
import shutil

from tools import deploy

BEFORE = {
    'data/history/figures.json': (
        ('Leerer Punkt: geplanter Teilnehmer mit ALS.', 'Leerer Punkt: geplante Person mit ALS.'),
        ('"q": "Fragesteller"', '"q": "Fragende Person"'),
        ('Ein Fragesteller tauscht nur schriftliche Nachrichten', 'Eine fragende Person tauscht nur schriftliche Nachrichten'),
        ('{months} Monate, {people} Menschen', '{months} Monate, {people} Personen'),
        ('{months} Monate Arbeit mit {people} Menschen', '{months} Monate Arbeit mit {people} Personen'),
        ('Forscher aus mehreren Fächern arbeiten daran', 'Forschende aus mehreren Fächern arbeiten daran'),
        ('Studenten ohne Programmier\xaderfahrung', 'Studierende ohne Programmier\xaderfahrung'),
        ('"b": "{f} Dozenten"', '"b": "{f} Lehrende"'),
        ('-ärztin",\n    "e": "Student"', '-ärztin",\n    "e": "Studierende Person"'),
        ('{j} Prüfer. Umrandeter Teil des Balkens: Spanne unter den Dozenten.', '{j} Prüfende. Umrandeter Teil des Balkens: Spanne unter den Lehrenden.'),
        ('bei {f} Dozenten {b|pct}', 'bei {f} Lehrenden {b|pct}'),
        ('{two} Menschen steuern, {one} Mensch trinkt', '{two} Menschen steuern, {one} Person trinkt'),
        ('Mit dem Roboterarm greifen: {two} von {m} Menschen', 'Mit dem Roboterarm greifen: {two} von {m} Personen'),
        ('Flasche anheben und Kaffee trinken: {one} von {m} Menschen', 'Flasche anheben und Kaffee trinken: {one} von {m} Personen'),
        ('Beide Teilnehmer konnten mit dem Roboterarm greifen', 'Beide Personen konnten mit dem Roboterarm greifen'),
        ('von den Prüfern bevorzugt', 'von den Prüfenden bevorzugt'),
        ('Die Prüfer bevorzugten Antworten', 'Die Prüfenden bevorzugten Antworten'),
        ('"r": "KI-Forscher ({n1})"', '"r": "KI-Forschende ({n1})"'),
        ('bei Forschern bei {a|pct}', 'bei Forschenden bei {a|pct}'),
        ('Sätze in Echtzeit entschlüsselt, bei {k} von {n} Menschen', 'Sätze in Echtzeit entschlüsselt, bei {k} von {n} Personen'),
        ('"alt": "Bei {k} von {n} Menschen ließen sich', '"alt": "Bei {k} von {n} Personen ließen sich'),
        ('plant bis zu {m} Menschen mit ALS', 'plant bis zu {m} Personen mit ALS'),
        ('nach dem Zieljahr hielten Prüfer GPT-4.5', 'nach dem Zieljahr hielten Prüfende GPT-4.5'),
        ('{j} Prüfer (Zeilen) befragen', '{j} Prüfende (Zeilen) befragen'),
        ('bei dem {j} Prüfer {c} Kandidaten', 'bei dem {j} Prüfende {c} Kandidaten'),
        ('die besten Forscher, ohne KI', 'die besten Forschenden, ohne KI'),
    ),
    'data/history/growth.json': (
        ('Forscher können Formeln schreiben', 'Forschende können Formeln schreiben'),
        ('starten zwei Menschen an benachbarten Terminals', 'starten zwei Personen an benachbarten Terminals'),
    ),
    'data/history/history.json': (
        ('Forscher verschiedener Fächer haben damit', 'Forschende verschiedener Fächer haben damit'),
        ('Forscher treffen sich am Dartmouth College', 'Forschende treffen sich am Dartmouth College'),
        ('Forscher können vertraute mathematische Ausdrücke', 'Forschende können vertraute mathematische Ausdrücke'),
        ('entwickeln BASIC für Studenten ohne', 'entwickeln BASIC für Studierende ohne'),
        ('Forscher der Waseda-Universität stellen', 'Forschende der Waseda-Universität stellen'),
        ('Fei-Fei Li und weitere Forscher stellen', 'Fei-Fei Li und weitere Forschende stellen'),
        ('Damit können Forscher wahrscheinliche Strukturen', 'Damit können Forschende wahrscheinliche Strukturen'),
        ('bevorzugen die Prüfer Antworten', 'bevorzugen die Prüfenden Antworten'),
        ('kann den Prüfern wichtiger sein', 'kann den Prüfenden wichtiger sein'),
        ('lag bei KI-Forschern bei 1 Prozent', 'lag bei KI-Forschenden bei 1 Prozent'),
        ('Hirnrinde von vier Menschen', 'Hirnrinde von vier Personen'),
        ('diskutieren Forscher, Patientenvertretungen', 'diskutieren Forschende, Patientenvertretungen'),
    ),
    'data/history/predictions.json': (
        ('hielten die Prüfer GPT-4.5', 'hielten die Prüfenden GPT-4.5'),
        ('Forscher aus Informatik und Design', 'Forschende aus Informatik und Design'),
        ('Umfrage unter KI-Forschern auswertete', 'Umfrage unter KI-Forschenden auswertete'),
        ('nicht unbedingt dieselben Menschen', 'nicht unbedingt dieselben Personen'),
    ),
    'data/history/text.json': (
        ('von {people} Menschen und Gruppen', 'von {people} Personen und Gruppen'),
    ),
    'data/library/works.json': (
        ('sieben andere Bewusstseinsforscher in Science', 'sieben andere Bewusstseinsforscherinnen und -forscher in Science'),
        ('Mathematiker können Wahrheiten', 'Mathematikerinnen und Mathematiker können Wahrheiten'),
        ('übernehmen die Autoren aus WordNet', 'übernehmen die Autorinnen und Autoren aus WordNet'),
        ('Gemeinsam mit Sprechern schufen', 'Gemeinsam mit Sprecherinnen und Sprechern schufen'),
        ('Die Autoren empfehlen deshalb zu untersuchen', 'Die Autorinnen und Autoren empfehlen deshalb zu untersuchen'),
        ('Darin sehen die Autoren einen Grund', 'Darin sehen die Autorinnen und Autoren einen Grund'),
        ('wenn der Fragesteller es so will', 'wenn der Fragende es so will'),
        ('Redner warnen vor eigenen Eindrücken', 'Vortragende warnen vor eigenen Eindrücken'),
        ('durchschnittliche Fragesteller sie nach fünf Minuten', 'durchschnittliche Fragende sie nach fünf Minuten'),
        ('zwei Monate mit zehn Menschen', 'zwei Monate mit zehn Personen'),
        ('Die Teilnehmer kamen zu verschiedenen Zeiten', 'Die Teilnehmenden kamen zu verschiedenen Zeiten'),
        ('Der Aufsatz gab Programmierern eine Sprache', 'Der Aufsatz gab Programmierenden eine Sprache'),
        ('keine kontrollierte Untersuchung der Nutzer', 'keine kontrollierte Untersuchung der Nutzenden'),
        ('Generationen von Studenten an', 'Generationen von Studierenden an'),
        ('27 Kommentaren anderer Forscher', '27 Kommentaren anderer Forschender'),
        ('Viele Studenten lernen', 'Viele Studierende lernen'),
        ('mit 256 Teilnehmern bestätigte', 'mit 256 Teilnehmenden bestätigte'),
        ('Untersuchung mit Tetris-Spielern', 'Untersuchung mit Tetris-Spielenden'),
        ('vielen bezahlten Helfern im Internet', 'vielen bezahlten Helfenden im Internet'),
        ('Mehrere Menschen prüfen jedes Bild', 'Mehrere Personen prüfen jedes Bild'),
        ('an der auch Forscher von ImageNet', 'an der auch Forschende von ImageNet'),
        ('Diese Übersicht von Forschern bei DeepMind', 'Diese Übersicht von Forschenden bei DeepMind'),
        ('sie erscheinen den Nutzern aber', 'sie erscheinen den Nutzenden aber'),
        ('das Verhalten der Nutzer jeweils', 'das Verhalten der Nutzenden jeweils'),
        ('Recht und anderen Forschern überarbeitet', 'Recht und anderen Forschenden überarbeitet'),
        ('obwohl den Teilnehmern die Hautfarbe', 'obwohl den Teilnehmenden die Hautfarbe'),
        ('Weltweit waren bei den Teilnehmern drei Vorlieben', 'Weltweit waren bei den Teilnehmenden drei Vorlieben'),
        ('Die Teilnehmer haben sich selbst gemeldet', 'Die Teilnehmenden haben sich selbst gemeldet'),
        ('verglichen wurden nur Menschen, die sich', 'verglichen wurden nur Personen, die sich'),
        ('ausführliche Korrektur durch Forscher bei Google', 'ausführliche Korrektur durch Forschende bei Google'),
        ('nach Ansicht des Teams Forscher ohne', 'nach Ansicht des Teams Forschende ohne'),
        ('Forscher bei Google errechneten 2021', 'Forschende bei Google errechneten 2021'),
        ('dass nicht alle Forscher Gelegenheit', 'dass nicht alle Forschenden Gelegenheit'),
        ('Andere Forscher meinen, dass', 'Andere Forschende meinen, dass'),
        ('Diese Studie von Forschern bei Google', 'Diese Studie von Forschenden bei Google'),
        ('Der Übersichtsartikel gibt Forschern und Neulingen', 'Der Übersichtsartikel gibt Forschenden und Neulingen'),
        ('andere Forscher weisen darauf hin', 'andere Forschende weisen darauf hin'),
        ('Fachleute für Ethik, Forscher und die Öffentlichkeit', 'Fachleute für Ethik, Forschende und die Öffentlichkeit'),
        ('was die Schüler anschließend ohne ihn', 'was die Lernenden anschließend ohne ihn'),
        ('schnitten diese Schüler aber', 'schnitten diese Lernenden aber'),
        ('dass die Schüler das Programm als Krücke', 'dass die Lernenden das Programm als Krücke'),
    ),
    'data/reading/events.json': (
        ('Die Forscher fordern frühzeitig', 'Die Forschenden fordern frühzeitig'),
        ('Die Forscher nennen technische Probleme', 'Die Forschenden nennen technische Probleme'),
        ('Hirnrinde von vier Menschen', 'Hirnrinde von vier Personen'),
        ('Die Forscher zeigen, wie sich', 'Die Forschenden zeigen, wie sich'),
        ('KI-Forscher und Bevölkerung schätzen', 'KI-Forschende und Bevölkerung schätzen'),
        ('Befragung von 582 KI-Forschern', 'Befragung von 582 KI-Forschenden'),
        ('Der Median lag bei den Forschern bei 1', 'Der Median lag bei den Forschenden bei 1'),
        ('prüft sie an 256 Menschen', 'prüft sie an 256 Personen'),
        ('Die Forscher erörtern', 'Die Forschenden erörtern'),
        ('Forscher schlagen eine Prüfliste', 'Forschende schlagen eine Prüfliste'),
        ('Die Forscher verwenden das Wort', 'Die Forschenden verwenden das Wort'),
    ),
    'de/events.qmd': (
        ('Was haben Forscher herausgefunden?', 'Was haben Forschende herausgefunden?'),
    ),
}


def introduction(texts):
    """The texts of tools/library_page.py with the sentences on reading and checking before the corrections."""
    texts = copy.deepcopy(texts)
    for lang, (short, label, check, passages, excerpt) in {
            'de': ('KI-Agenten haben diese Texte geschrieben; von {a} Werken haben sie Teile des Originals oder die Kurzfassung gelesen, '
                   '{b} kennen sie nur aus Besprechungen und Verlagsangaben.', 'Gelesen: Abschnitte im Original',
                   'KI-Agenten haben die Texte auch geprüft: Geprüft wurden einzelne Aussagen anhand der genannten Quellen, nicht ganze Werke.',
                   'die Stellen, auf denen die Aussagen beruhen', 'nur eine Einleitung, ein Vorwort oder ein Nachwort'),
            'en': ('AI agents wrote these texts; for {a} works they read parts of the original or the abstract; '
                   '{b} they know only from reviews and publisher information.', 'Read: passages in the original',
                   'AI agents also checked the texts. The check compared individual statements with the sources named, not whole works.',
                   'the passages on which the statements rest', 'only an introduction, a preface or an epilogue')}.items():
        t = texts[lang]
        t['short'], t['ai'], t['read']['full-text'], t['readx']['full-text'], t['readx']['excerpt'] = short, check, label, passages, excerpt
    return texts


def library(file):
    """Put the passages of the bibliography before the corrections back into this copy of works.json."""
    text = file.read_text()
    for now, earlier in json.loads(Path(__file__).with_name('earlier-library.json').read_text()):
        if text.count(now) != 1:
            raise ValueError(f'Expected once in {file.name}: {now}')
        text = text.replace(now, earlier)
    file.write_text(text)


def restore(target):
    """Copy the sources to `target`, with the earlier words."""
    shutil.copytree(deploy.ROOT / 'data', target / 'data')
    for lang in ('en', 'de'):
        shutil.copytree(deploy.ROOT / lang, target / lang, ignore=shutil.ignore_patterns('.quarto'))
    library(target / 'data/library/works.json')
    for name, pairs in BEFORE.items():
        text = (target / name).read_text()
        for now, earlier in pairs:
            if text.count(now) != 1:
                raise ValueError(f'Expected once in {name}: {now}')
            text = text.replace(now, earlier)
        (target / name).write_text(text)
