from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


class IconTests(unittest.TestCase):
    def test_square_self_contained_icon(self):
        raw = (ROOT/'icon.svg').read_bytes()
        self.assertEqual(raw, (ROOT/'ui/icon.svg').read_bytes())
        icon = ET.fromstring(raw)
        self.assertEqual(icon.attrib['viewBox'], '0 0 64 64')
        self.assertEqual(icon.attrib['width'], '64')
        self.assertEqual(icon.attrib['height'], '64')
        self.assertLess(len(raw), 4096)
        for element in icon.iter():
            self.assertNotIn(element.tag.rsplit('}', 1)[-1], ['script', 'image', 'foreignObject', 'text'])