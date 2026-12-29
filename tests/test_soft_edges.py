"""No area on the picture of the page has a hard edge: one rule in the theme, and no page style that goes around it."""

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
THEME = (ROOT / 'theme.scss').read_text()
STYLES = {file.name: file.read_text() for file in sorted((ROOT / 'assets').glob('*.css'))}
LISTS = {name: [one.strip() for one in text.split(',')] for name, text in re.findall(r'^\$soft-(\w+): "([^"]+)";$', THEME, re.M)}
HARD = re.compile(r'(?<![\w-])(?:border(?:-(?!radius|collapse|spacing)[\w-]+)?|background(?:-color)?|box-shadow|backdrop-filter)\s*:(?!\s*(?:0|none)\s*(?:[;}!]|$))')

ROUND = re.compile(r'(?<![\w-])border\s*:(?!\s*(?:0|none)\s*(?:[;}!]|$))')
CONTROL = re.compile(r'(?:^|[\s.#])(?:button|input|select|textarea|a)(?=$|[\s.:\[])|button\[|input\[')
# What else has a line all around it, and why. A label with a text of its own has no place here: it belongs to the soft labels.
FRAMES = {
    'history.css': {'.aa-history .peek': 'closed window'},
    'library.css': {'.aa-library .m': 'sign of a work, a link', '.aa-library a.m:after': 'closed hint', '.aa-library .up': 'link in the form of a button'},
    'projects.css': {'.aa-projects .peek': 'closed window'},
    'rings.css': {'.aa-legend [data-answers]': 'button, invisible without the script', '.aa-legend svg': 'colour of a part'},
    'survey-2027.css': {'.aa-survey .choice': 'choice', '.aa-survey .send': 'button'},
    'theme.scss': {'.choices__inner': 'selection', '.choices__list--dropdown': 'open selection', '.choices__list[aria-expanded]': 'open selection', '.editor-toolbar': 'editor', '.CodeMirror': 'editor',
                   '.editor-preview': 'editor', '#citationModal pre': 'closed window', '#delete-chat-btn': 'button', '#chat-input': 'text field', '#chat-submit-btn': 'button'}}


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

    def frames(self, name, css):
        """What has a line all around it and is neither a control nor in FRAMES. The rule of the soft edges itself has one for the colours of a reader."""
        css = re.sub(r'@media \(forced-colors: active\) \{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}', '', re.sub(r'#\{([^}]*)\}|\$\{(\w+)\}', 'x', css))
        return sorted({selector for selector, text in rules(css) if ROUND.search(text) and not CONTROL.search(selector) and selector not in FRAMES[name]})

    def test_nothing_else_has_a_frame(self):
        self.assertEqual(set(FRAMES), set(STYLES) | {'theme.scss'})
        for name, css in {**STYLES, 'theme.scss': THEME}.items():
            with self.subTest(style=name):
                self.assertEqual(self.frames(name, css), [])
                for selector in FRAMES[name]:
                    self.assertIn(selector, {one for one, _ in rules(css)}, 'an exception that nothing needs')

    def test_a_frame_around_a_new_label_is_found(self):
        for label in ('.aa-library .start', '.aa-library .new-label'):
            self.assertEqual(self.frames('library.css', f'{label}{{color:red;border:1px solid red}}'), [label])
        self.assertEqual(self.frames('library.css', '.aa-library button{border:1px solid red}.aa-library td{border:0}'), [])

    def test_a_window_above_the_page_is_closed(self):
        self.assertRegex(STYLES['history.css'], r'\.peek\{[^}]*background:#[0-9a-f]{6};')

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
