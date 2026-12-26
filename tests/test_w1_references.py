"""AW-REF-01 and AW-REF-02: removed old references, Caviola et al. (2025) in the new bibliography, press articles only in the presentation."""

from pathlib import Path
import re
import tempfile
import unittest

from tools import collection, library_page, results

ROOT = Path(__file__).resolve().parents[1]
REMOVED_KEYS = (
    'smirnova_organoid_2023',
    'noauthor_exponential_nodate',
    'noauthor_brain_nodate',
    'noauthor_multi-agent_nodate',
    'noauthor_blockchain_2024',
)
REMOVED_URLS = (
    'ml-science.com/exponential-growth',
    'arxiv.org/html/2503.19770',
    'arxiv.org/html/2505.05108',
    'proveai.com/news/blockchain-and-generative-ai',
)
KEPT_KEYS = ('caviola_what_2025', 'bechard_elon_nodate', 'eliot_why_nodate')
PRESS_KEYS = ('bechard_elon_nodate', 'eliot_why_nodate')


class ReferencesTest(unittest.TestCase):
    def test_bibliography_bib_keeps_only_the_three_presentation_entries(self):
        bib = (ROOT / 'bibliography.bib').read_text(encoding='utf-8')
        keys = re.findall(r'^@\w+\{([^,]+),', bib, flags=re.M)
        self.assertEqual(keys, list(KEPT_KEYS))
        for key in REMOVED_KEYS:
            self.assertNotIn(key, bib)
        for url in REMOVED_URLS:
            self.assertNotIn(url, bib)
        self.assertIn('volume = {29}', bib)
        self.assertIn('number = {8}', bib)
        self.assertIn('pages = {681--683}', bib)
        self.assertIn('doi = {10.1016/j.tics.2025.06.002}', bib)

    def test_removed_keys_are_cited_nowhere_on_the_site(self):
        sources = [*ROOT.glob('en/*.qmd'), *ROOT.glob('de/*.qmd'), *ROOT.glob('data/**/*.json'), *ROOT.glob('data/reading/*')]
        for path in sources:
            if not path.is_file():
                continue
            text = path.read_text(encoding='utf-8')
            for key in REMOVED_KEYS:
                self.assertNotIn(key, text, f'{key} in {path}')

    def test_survey_concept_has_no_uncited_bibliography(self):
        text = (ROOT / 'en/survey-concept.qmd').read_text(encoding='utf-8')
        self.assertNotIn('bibliography:', text)
        self.assertNotIn('nocite:', text)
        self.assertNotIn('::: {#refs}', text)
        for key in REMOVED_KEYS + KEPT_KEYS:
            self.assertNotIn(key, text)

    def test_survey_presentation_cites_only_the_three_kept_entries(self):
        text = (ROOT / 'en/survey-presentation.qmd').read_text(encoding='utf-8')
        self.assertNotIn('nocite:', text)
        cited = re.findall(r'\[@([^\]]+)\]', text)
        self.assertEqual(set(cited), set(KEPT_KEYS))
        for key in REMOVED_KEYS:
            self.assertNotIn(key, text)

    def test_caviola_is_in_the_new_bibliography_without_press_articles_or_earlier_fold(self):
        works = library_page.works()
        caviola = [w for w in works if w.get('doi') == '10.1016/j.tics.2025.06.002']
        self.assertEqual(len(caviola), 1)
        entry = caviola[0]
        self.assertEqual(entry['authors'], ['Lucius Caviola', 'Jeff Sebo', 'Jonathan Birch'])
        self.assertEqual(entry['year'], 2025)
        self.assertEqual(entry['publisherOrJournal'], 'Trends in Cognitive Sciences')
        self.assertEqual(entry['title'], 'What will society think about AI consciousness? Lessons from the animal case')
        self.assertTrue(entry['en']['significance'] and entry['de']['significance'])
        for lang in ('en', 'de'):
            html = library_page.article(works, lang, '')
            self.assertIn(f'id="w-{entry["id"]}"', html)
            self.assertIn('10.1016/j.tics.2025.06.002', html)
            self.assertNotIn('panel earlier', html)
            self.assertNotIn('csl-entry', html)
            for key in REMOVED_KEYS + PRESS_KEYS:
                self.assertNotIn(key, html)
            for url in REMOVED_URLS:
                self.assertNotIn(url, html)
        # Default collection.pages omits the earlier source list without any flag
        prior = collection.published()
        for lang, prefix in collection.LANGUAGES:
            built = dict((name, html) for name, _, html, _, _ in collection.pages(lang, prefix, prior))
            main = re.search(r'<main\b.*?</main>', built['bibliography'], flags=re.S)[0]
            self.assertNotIn('panel earlier', main)
            self.assertNotIn('class="csl-entry"', main)
            self.assertNotIn('id="refs"', main)
            self.assertIn('10.1016/j.tics.2025.06.002', main)
            for key in REMOVED_KEYS + PRESS_KEYS:
                self.assertNotIn(key, main)
            for url in REMOVED_URLS:
                self.assertNotIn(url, main)

    def test_results_build_omits_earlier_source_list_and_removed_references(self):
        survey = results.Survey(ROOT / 'configuration/survey-2025.json')
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'out'
            results.build(survey, out)
            for prefix in ('', 'de/'):
                html_path = out / f'{prefix}bibliography.html'
                md_path = out / f'{prefix}bibliography.md'
                self.assertTrue(html_path.exists(), f'Missing {html_path.name}')
                self.assertTrue(md_path.exists(), f'Missing {md_path.name}')
                html = html_path.read_text(encoding='utf-8')
                md = md_path.read_text(encoding='utf-8')
                main = re.search(r'<main\b.*?</main>', html, flags=re.S)[0]
                self.assertNotIn('panel earlier', main)
                self.assertNotIn('class="csl-entry"', main)
                self.assertNotIn('id="refs"', main)
                self.assertIn('10.1016/j.tics.2025.06.002', main)
                self.assertIn('10.1016/j.tics.2025.06.002', md)
                for key in REMOVED_KEYS + PRESS_KEYS:
                    self.assertNotIn(key, main)
                    self.assertNotIn(key, md)
                for url in REMOVED_URLS:
                    self.assertNotIn(url, main)
                    self.assertNotIn(url, md)


if __name__ == '__main__':
    unittest.main()
