"""The German texts use the common words for people: Forscher, not Forschende. configuration/german-words.json has the words and the exceptions."""

from fnmatch import fnmatch
from pathlib import Path
import re
import unittest

from tools import navigation, results, settings

ROOT = Path(__file__).resolve().parents[1]
WORDS = settings.load(ROOT / 'configuration/german-words.json')
RELEASES = [ROOT / 'releases' / name for name in ('2026-12-26-floating', '2026-12-27-projects', '2026-12-27-literature')]
PATTERN = re.compile('|'.join([rf'(?<![a-zäöüß]){word}[nrsm]?(?![a-zäöüß])' for word in WORDS['words']] + [entry['pattern'] for entry in WORDS['patterns']]))


def found(path, text, used):
    """Every passage with one of the words, without the exceptions for this file."""
    text = text.replace('\N{SOFT HYPHEN}', '')
    for entry in WORDS['exceptions']:
        if fnmatch(path, entry['files']) and entry['text'] in text:
            used.add(entry['text'])
            text = text.replace(entry['text'], '')
    return [f'{path}: {text[max(0, m.start() - 40):m.end() + 40]!r}' for m in PATTERN.finditer(text)]


class GermanWordsTest(unittest.TestCase):
    def test_sources_and_exceptions(self):
        used, wrong = set(), []
        for pattern in WORDS['sources']:
            files = [file for file in ROOT.glob(pattern) if file.is_file()]
            self.assertTrue(files, pattern)
            for file in files:
                wrong += found(file.relative_to(ROOT).as_posix(), file.read_text(), used)
        self.assertEqual(wrong, [])
        self.assertEqual(used, {entry['text'] for entry in WORDS['exceptions']}, 'An exception that is no longer needed')

    def test_published_pages(self):
        survey = results.Survey(ROOT / 'configuration/survey-2025.json')
        site = results.published(survey.release)
        for release in RELEASES:
            site |= navigation.contents(release)
        paths = [path for path in site if any(fnmatch(path, pattern) for pattern in WORDS['published'])]
        self.assertGreater(len(paths), 15)
        self.assertEqual([passage for path in paths for passage in found(path, site[path].decode(), set())], [])

    def test_the_forms_are_found(self):
        for text in ('Forschende fanden', 'von KI-Forschenden', 'anderer Forschender', 'mit 16 Teilnehmenden', 'Tetris-Spielenden', 'Studie\N{SOFT HYPHEN}rende',
                     'Nutzer:innen', 'eine Forscher*in', 'NutzerInnen', 'Autorinnen und Autoren', 'Bewusstseinsforscherinnen und -forscher', 'Ärztinnen oder Ärzte',
                     'Autoren und Autorinnen', 'Kollegen und Kolleginnen', '{n} Personen', '12 Personen',
                     *(f'von {n} Personen' for n in 'zwei drei vier fünf sechs sieben acht neun zehn elf zwölf'.split()), 'Acht Personen'):
            self.assertTrue(found('de/x.qmd', text, set()), text)
        for text in ('Forscher fanden', 'lernende Maschinen', 'selbstfahrende Autos', 'Befragte', 'Personen-, Orts- und Organisationsnamen',
                     'personenbezogene Daten', 'als Person', 'Teilnehmer', 'Lernende Maschinen waren', 'KI-Agentinnen und wurden', 'mit eingeschränkten Sinnen und einem', 'in den Niederlanden',
                     'Das macht Personen sichtbar', 'acht Menschen'):
            self.assertEqual(found('de/x.qmd', text, set()), [], text)


if __name__ == '__main__':
    unittest.main()
