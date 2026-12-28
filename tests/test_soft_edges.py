"""No area on the picture of the page has a hard edge: one rule in the theme, and no page style that goes around it."""

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
THEME = (ROOT / 'theme.scss').read_text()
STYLES = {file.name: file.read_text() for file in sorted((ROOT / 'assets').glob('*.css'))}
LISTS = {name: [one.strip() for one in text.split(',')] for name, text in re.findall(r'^\$soft-(\w+): "([^"]+)";$', THEME, re.M)}
HARD = re.compile(r'(?<![\w-])(?:border(?:-(?!radius|collapse|spacing)[\w-]+)?|background(?:-color)?|box-shadow|backdrop-filter)\s*:(?!\s*(?:0|none)\s*(?:[;}!]|$))')


def rules(css):
    """Each selector with its declarations. An @media around a rule does not matter."""
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    for selector, text in re.findall(r'([^{};]+)\{((?:[^{}]|\$\{\w+\})*)\}', re.sub(r'@media[^{]*\{', '', css)):
        for one in re.split(r',(?![^(]*\))', selector):
            yield re.sub(r'\s*>\s*', ' > ', one.strip()), text


class SoftEdgeTest(unittest.TestCase):
    def test_the_lists_are_there(self):
        self.assertEqual(set(LISTS), {'areas', 'boxes', 'labels', 'pictures'})
        every = [one for names in LISTS.values() for one in names]
        self.assertEqual(len(every), len(set(every)))
        self.assertGreater(len(every), 30)

    def test_no_style_gives_an_area_a_hard_edge(self):
        every = {one for names in LISTS.values() for one in names}
        for name, css in {**STYLES, 'theme.scss': re.sub(r'#\{[^}]*\}', 'x', THEME)}.items():
            for selector, text in rules(css):
                if selector in every:
                    with self.subTest(style=name, selector=selector):
                        self.assertNotRegex(text, HARD)

    def test_every_area_of_a_page_style_is_in_a_list(self):
        """Who names a colour for a soft area must be in a list, otherwise nothing is drawn."""
        every = {one for names in LISTS.values() for one in names}
        for name, css in STYLES.items():
            for selector, text in rules(css):
                if '--soft-color' in text or '--soft-picture' in text:
                    base = re.sub(r':(?:hover|has\([^)]*\)+)', '', selector)
                    inside = re.match(r'(.*):is\(([^)]*)\)(.*)', base)
                    for one in [f'{inside[1]}{part}{inside[3]}'.strip() for part in inside[2].split(',')] if inside else [base]:
                        if re.search(r'\[open\]', one) and one not in every:
                            one = one.replace('[open]', '')
                        with self.subTest(style=name, selector=one):
                            self.assertIn(one, every)

    def test_a_question_has_no_frame_and_no_area(self):
        for selector, text in rules(STYLES['survey-2027.css']):
            if re.search(r'fieldset$|\.question$', selector):
                self.assertNotRegex(text, HARD)
        self.assertNotRegex(re.search(r'^fieldset \{([^}]*)\}', THEME, re.M)[1], HARD)

    def test_a_hard_edge_is_found(self):
        for text in ('border: 1px solid red', 'background:#fff', 'box-shadow: 0 0 1px red', 'border-left: 3px solid', 'backdrop-filter: blur(1px)'):
            self.assertRegex(text, HARD)
        for text in ('border: 0', 'background: none', 'border-radius: 1px', '--soft-color: red'):
            self.assertNotRegex(text, HARD)


if __name__ == '__main__':
    unittest.main()
