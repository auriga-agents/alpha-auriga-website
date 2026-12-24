"""The privacy notice is the same in the source, on the page, in its source dialog and in the search index."""

import json
import re
import unittest
from html import unescape

from tools import deploy as d

RELEASE = d.ROOT / 'releases/2026-12-24-settings-texts'
NOTICE = {'en': ('', 'Privacy notice'), 'de': ('de/', 'Datenschutzhinweis')}
# False today: the site does not analyze visits, and Netlify receives data
FALSE = ('operate and analyze', 'not shared', 'Betrieb und die Analyse', 'nicht an Dritte')
NAMED = {'en': ('language', 'cookie choice', 'random ID of the cookie notice', 'survey', 'chat', 'presentation', 'delete each entry', 'Netlify'),
         'de': ('Sprache', 'Cookie-Auswahl', 'Zufallskennung des Cookie-Hinweises', 'Umfrage', 'Projektchats', 'Präsentation', 'jeden Eintrag einzeln', 'Netlify')}


def source(lang):
    return (d.ROOT / lang / 'about.qmd').read_text().split(f'# {NOTICE[lang][1]}\n\n')[1].strip().split('\n\n')


class PrivacyTest(unittest.TestCase):
    def test_same_text_everywhere(self):
        for lang, (prefix, heading) in NOTICE.items():
            raw = source(lang)
            plain = [re.sub(r'\[([^]]+)\]\([^)]+\)', r'\1', text) for text in raw]
            page = (RELEASE / f'{prefix}about.html').read_text()
            shown = re.search(f'<h1>{heading}</h1>\n((?:<p>.*</p>\n)+)', page)[1]
            self.assertEqual([unescape(re.sub('<[^>]+>', '', text)) for text in shown.splitlines()], plain)
            self.assertEqual(re.findall('href="([^"]+)"', shown), re.findall(r'\]\(([^)]+)\)', '\n'.join(raw)))
            code, = re.findall('<code class="sourceCode markdown">(.*?)</code>', page, re.S)
            self.assertTrue(unescape(re.sub('<[^>]+>', '', code)).endswith(f'# {heading}\n\n' + '\n\n'.join(raw)))
            self.assertEqual(re.findall('<span id="cb1-([0-9]+)">', code), [str(n) for n in range(1, code.count('\n') + 2)])
            entry, = [row for row in json.loads((RELEASE / f'{prefix}search.json').read_bytes()) if row['href'] == 'about.html']
            self.assertTrue(f'\n{heading}\n' + '\n'.join(plain) + '\n\n\n' in entry['text'])
            for text in ('\n'.join(plain), page, entry['text']):
                self.assertFalse([words for words in FALSE if words in text])
            for words in NAMED[lang]:
                self.assertTrue(words in '\n'.join(plain), words)

    def test_both_languages_have_the_same_structure(self):
        sentences = {lang: [len(re.findall(r'[.](?= |$)', text)) for text in source(lang)] for lang in NOTICE}
        self.assertEqual(sentences['en'], sentences['de'])
