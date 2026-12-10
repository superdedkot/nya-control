"""Static UI contract checks without a browser dependency."""
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'ui'


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.stack = []
        self.errors = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if 'id' in values:
            self.ids.append(values['id'])
        if tag not in {'meta', 'link', 'input', 'br', 'hr', 'img'}:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(tag)
        else:
            self.stack.pop()


class UiTests(unittest.TestCase):
    def test_markup_and_dom_contract(self):
        page = PageParser()
        page.feed((ROOT / 'index.html').read_text(encoding='utf-8'))
        self.assertEqual(page.errors, [])
        self.assertEqual(page.stack, [])
        self.assertEqual(len(page.ids), len(set(page.ids)))
        script = (ROOT / 'app.js').read_text(encoding='utf-8')
        for element in re.findall(r"\$\('([^']+)'\)", script):
            self.assertIn(element, page.ids)

    def test_full_host_appearance_is_requested(self):
        script = (ROOT / 'app.js').read_text(encoding='utf-8')
        self.assertIn('loadUi?.({apiVersion: 1})', script)
        css = (ROOT / 'style.css').read_text(encoding='utf-8')
        for token in ['data-material="glass"', 'data-fluent="true"',
                      'data-glass="off"', '--radius-control', '--control-height',
                      '--field-fill', '--font-sans', 'prefers-reduced-transparency']:
            self.assertIn(token, css)