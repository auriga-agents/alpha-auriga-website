"""The privacy notice is the original one, the same in the source, on the page, in its source dialog and in the search index."""

from html import unescape
import json
import re
import unittest

from tools import deploy as d

RELEASE = d.ROOT / 'releases/2026-12-25-results'
SETTINGS = d.ROOT / 'releases/2026-12-24-settings'  # the last release before with the original notice
# SHA-256 of the section in the Quarto source, from its heading to the end of the file
NOTICE = {'en': ('', 'Privacy notice', '5ef0be3b067f581db590ba04167ff91ac03c1cacd7cb45bd7717d354d7b4ec4b'), 'de': ('de/', 'Datenschutzhinweis', '0f1956ef8379b9d16ab116f59a4b63cb4ed1acb194c2f0db8de8b07e4f8f303d')}


def source(lang):
    heading = f'# {NOTICE[lang][1]}\n'
    text = (d.ROOT / lang / 'about.qmd').read_text()
    return text[text.index(heading):]


def section(page, heading):
    return re.search(f'<h1>{heading}</h1>\n.*?</section>', page, re.S)[0]


class PrivacyTest(unittest.TestCase):
    def test_original_text_everywhere(self):
        for lang, (prefix, heading, digest) in NOTICE.items():
            raw = source(lang)
            self.assertEqual(d.sha256(raw.encode()), digest)
            page, old = ((root / f'{prefix}about.html').read_text() for root in (RELEASE, SETTINGS))
            self.assertEqual(section(page, heading), section(old, heading))
            code, before = (re.findall('<code class="sourceCode markdown">(.*?)</code>', html, re.S) for html in (page, old))
            self.assertEqual((len(code), code), (1, before))
            self.assertTrue(unescape(re.sub('<[^>]+>', '', code[0])).endswith(raw.rstrip('\n')))
            shown = [unescape(re.sub('<[^>]+>', '', text)) for text in re.findall('<p>.*</p>', section(page, heading))]
            straight = re.sub(r'\[([^]]+)\]\([^)]+\)', r'\1', raw).replace('**', '').replace('“', '"').replace('”', '"')
            self.assertEqual([text.replace('“', '"').replace('”', '"') for text in shown], straight.strip().split('\n\n')[1:])
            entry, = [row for row in json.loads((RELEASE / f'{prefix}search.json').read_bytes()) if row['href'] == 'about.html']
            self.assertIn(f'\n{heading}\n' + '\n'.join(shown) + '\n\n\n', entry['text'])
            copy = (RELEASE / f'{prefix}about.md').read_text().split(f'# {heading}\n\n')[1]
            self.assertEqual(copy.split('\n\n')[:len(shown)], [text.replace('"', '“', 1).replace('"', '”', 1) for text in raw.strip().split('\n\n')[1:]])

    def test_nothing_else_on_the_page_changes(self):
        for lang, (prefix, heading, _) in NOTICE.items():
            pages = [(root / f'{prefix}about.html').read_text() for root in (RELEASE, d.ROOT / 'releases/2026-12-24-navigation')]
            rest = []
            for page in pages:
                page = page.replace(section(page, heading), '')
                start = page.index(re.search(rf'<span class="fu"># {heading}</span>', page)[0])
                rest.append((page[:start], page[page.index('</code>', start):]))
            self.assertEqual(*rest)


if __name__ == '__main__':
    unittest.main()
