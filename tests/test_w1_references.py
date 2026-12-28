"""AW-REF-01 and AW-REF-02: removed old references, Caviola et al. (2025) in the new bibliography, press articles only in the presentation."""

import json
from pathlib import Path
import re
import subprocess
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
# Titles matched after stripping BibTeX braces {} and replacing \& with &.
# 'Exponential Growth' is matched case-sensitively so lowercase prose ('exponential growth') is not flagged.
REMOVED_TITLES_EXACT = (
    'Exponential Growth',
)
REMOVED_TITLES_CI = (
    'Organoid intelligence (OI): the new frontier in biocomputing and intelligence-in-a-dish',
    'The Science of Machine Learning & AI',
    'Brain Organoid Computing',
    'Multi-agent Embodied AI: Advances and Future Directions',
    'Blockchain & generative AI: Fueling innovation within digital economy',
)
REMOVED_URLS = (
    'frontiersin.org/journals/science/articles/10.3389/fsci.2023.1017235',
    '10.3389/fsci.2023.1017235',
    'ml-science.com/exponential-growth',
    'arxiv.org/html/2503.19770',
    'arxiv.org/html/2505.05108',
    'proveai.com/news/blockchain-and-generative-ai',
)
CITES_SMIRNOVA = ('data/survey-2027/questions.json', 'en/_survey-2027.qmd', 'de/_survey-2027.qmd')
NON_SMIRNOVA_TITLES_CI = tuple(t for t in REMOVED_TITLES_CI if 'Organoid intelligence' not in t)
NON_SMIRNOVA_URLS = tuple(u for u in REMOVED_URLS if '1017235' not in u)

KEPT_KEYS = ('caviola_what_2025', 'bechard_elon_nodate', 'eliot_why_nodate')
PRESS_TITLES_CI = (
    "Elon Musk's New Grok 4",
    'Humanity’s Last Exam',
    "Humanity's Last Exam",
    'Why Americans Believe That Generative AI Such As ChatGPT Has Consciousness',
)
PRESS_URLS_CI = (
    'scientificamerican.com/article/elon-musks-new-grok-4-takes-on-humanitys-last-exam-as-the-ai-race-heats-up',
    'forbes.com/sites/lanceeliot/2024/07/18/why-americans-believe-that-generative-ai-such-as-chatgpt-has-consciousness',
)


def normalize_bibtex(text):
    return text.replace('\\&', '&').replace('{', '').replace('}', '')


def find_removed_mentions(text, include_smirnova=True):
    plain = normalize_bibtex(text)
    low = plain.lower()
    hits = []
    for key in REMOVED_KEYS:
        if key.lower() in low:
            hits.append(key)
    for title in REMOVED_TITLES_EXACT:
        if title in plain:
            hits.append(title)
    titles_ci = REMOVED_TITLES_CI if include_smirnova else NON_SMIRNOVA_TITLES_CI
    for title in titles_ci:
        if title.lower() in low:
            hits.append(title)
    urls = REMOVED_URLS if include_smirnova else NON_SMIRNOVA_URLS
    for url in urls:
        if url.lower() in low:
            hits.append(url)
    return hits


def find_press_mentions(text):
    low = normalize_bibtex(text).lower()
    hits = []
    for needle in PRESS_TITLES_CI + PRESS_URLS_CI:
        if needle.lower() in low:
            hits.append(needle)
    return hits


class ReferencesTest(unittest.TestCase):
    def test_bibliography_bib_keeps_only_the_three_presentation_entries(self):
        bib = (ROOT / 'bibliography.bib').read_text(encoding='utf-8')
        keys = re.findall(r'^@\w+\{([^,]+),', bib, flags=re.M)
        self.assertEqual(keys, list(KEPT_KEYS))
        self.assertEqual(find_removed_mentions(bib), [])
        self.assertIn('volume = {29}', bib)
        self.assertIn('number = {8}', bib)
        self.assertIn('pages = {681--683}', bib)
        self.assertIn('doi = {10.1016/j.tics.2025.06.002}', bib)

    def test_removed_references_appear_nowhere_in_tracked_files(self):
        tracked = subprocess.check_output(['git', 'ls-files'], cwd=ROOT, text=True).splitlines()
        self.assertTrue(tracked)
        findings = []
        for rel_path in tracked:
            if rel_path.startswith('releases/') or rel_path == 'tests/test_w1_references.py':
                continue
            path = ROOT / rel_path
            if not path.is_file():
                continue
            try:
                text = path.read_text(encoding='utf-8')
            except UnicodeDecodeError:
                continue
            if rel_path == 'data/library/works.json':
                # Smirnova et al. (2023) library entry stays pending design-authority decision.
                entries = json.loads(text)
                kept = [
                    w for w in entries
                    if not (w.get('id') == 'organoid' and w.get('doi') == '10.3389/fsci.2023.1017235')
                ]
                self.assertEqual(len(entries) - len(kept), 1, 'Expected exactly one Smirnova entry in data/library/works.json')
                text = json.dumps(kept, ensure_ascii=False)
            # The second part of the survey of 2027 cites Smirnova et al. (2023) for one of its statements.
            hits = find_removed_mentions(text, include_smirnova=rel_path not in CITES_SMIRNOVA)
            if hits:
                findings.append((rel_path, hits))
        self.assertEqual(findings, [])

    def test_survey_concept_has_no_uncited_bibliography(self):
        text = (ROOT / 'en/survey-concept.qmd').read_text(encoding='utf-8')
        self.assertNotIn('bibliography:', text)
        self.assertNotIn('nocite:', text)
        self.assertNotIn('::: {#refs}', text)
        self.assertEqual(find_removed_mentions(text), [])
        for key in KEPT_KEYS:
            self.assertNotIn(key, text)
        self.assertEqual(find_press_mentions(text), [])

    def test_survey_presentation_cites_only_the_three_kept_entries(self):
        text = (ROOT / 'en/survey-presentation.qmd').read_text(encoding='utf-8')
        self.assertNotIn('nocite:', text)
        cited = re.findall(r'\[@([^\]]+)\]', text)
        self.assertEqual(set(cited), set(KEPT_KEYS))
        self.assertEqual(find_removed_mentions(text), [])

    def test_caviola_is_in_the_new_bibliography_without_press_articles_or_earlier_fold(self):
        # Press articles must not appear by title or address in library or reading data.
        for folder in ('data/library', 'data/reading'):
            for path in sorted((ROOT / folder).rglob('*')):
                if path.is_file():
                    self.assertEqual(find_press_mentions(path.read_text(encoding='utf-8')), [], path.name)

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
            self.assertEqual(find_removed_mentions(html, include_smirnova=False), [])
            self.assertEqual(find_press_mentions(html), [])
        # Default collection.pages omits the earlier source list without any flag
        prior = collection.published()
        for lang, prefix in collection.LANGUAGES:
            built = dict((name, html) for name, _, html, _, _ in collection.pages(lang, prefix, prior))
            main = re.search(r'<main\b.*?</main>', built['bibliography'], flags=re.S)[0]
            self.assertNotIn('panel earlier', main)
            self.assertNotIn('class="csl-entry"', main)
            self.assertNotIn('id="refs"', main)
            self.assertIn('10.1016/j.tics.2025.06.002', main)
            self.assertEqual(find_removed_mentions(main, include_smirnova=False), [])
            self.assertEqual(find_press_mentions(main), [])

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
                self.assertEqual(find_removed_mentions(main, include_smirnova=False), [])
                self.assertEqual(find_removed_mentions(md, include_smirnova=False), [])
                self.assertEqual(find_press_mentions(main), [])
                self.assertEqual(find_press_mentions(md), [])


if __name__ == '__main__':
    unittest.main()
