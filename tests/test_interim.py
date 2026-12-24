"""Offline checks of the reviewed overlay. Never log potentially sensitive page contents."""

import json
import re
import unittest

from tools import deploy as d


class InterimTest(unittest.TestCase):
    def test_interim_overlay(self):
        root = d.ROOT / 'releases/2026-12-24-interim'
        meta = json.loads((root / d.OVERLAY_METADATA).read_bytes())
        self.assertEqual(meta['baseDeploy'], '6b2c3663dc57e89e77762e3d')
        self.assertEqual(meta['delete'], {'/results_fixed.html': '76ffae0c1ccab867d9b667534fc141abd8c0ba35'})
        live = meta['replace'] | meta['delete']
        self.assertTrue(all(re.fullmatch('[a-f0-9]{40}', sha) for sha in live.values()))
        # Two published pages stay as they are, and the search index names them.
        live |= {'/survey-concept.html': 'e' * 40, '/survey-presentation.html': 'e' * 40}
        assets, _ = d.overlay(root, meta['baseDeploy'], live)
        self.assertEqual(sum(p.endswith('.html') for p in assets), 15)
        for path, data in assets.items():
            with self.subTest(path=path):
                for token in (b'client.fid', b'aaFid', b'ai_can_be_conscious', b'results_fixed',
                              b'/.netlify/functions/', b'chatbot-container', b'<form', b'<textarea'):
                    self.assertFalse(token in data, token)
                if path.endswith('.html'):
                    self.assertTrue(b'id="chat-notice"' in data and b"form-action 'none'" in data)
                    self.assertTrue(b'<nav class="navbar' in data)
        for prefix in ('/', '/de/'):
            index = json.loads(assets[prefix + 'search.json'])
            for stem in ('survey', 'discussion', 'results'):
                href = stem + '.html'
                page = assets[prefix + href].decode()
                entries = [item for item in index if item['href'].split('#')[0] == href]
                self.assertEqual(len(entries), 1)
                self.assertTrue(entries[0]['href'] == href and entries[0]['text'] in page)
                main = page.split('<main ', 1)[1].split('</main>', 1)[0]
                self.assertTrue('id="section-notice"' in main)
                self.assertFalse(re.search(r'<(table|script|input|img|figure|svg|canvas|blockquote)\b', main))
                self.assertFalse(re.search(r'\d', re.sub('<[^>]+>', '', main)))
            for name in ('survey', 'discussion', 'chatbot', 'meta'):
                self.assertTrue(all(line.startswith(b'//') for line in assets[prefix + name + '.js'].splitlines()))
