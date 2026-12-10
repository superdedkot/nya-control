import tempfile
import time
import unittest
from pathlib import Path

from src.overlay_settings import DEFAULTS, OverlaySettings, validate_options
from src.summary import overlay_lines


class OverlaySettingsTests(unittest.TestCase):
    def test_default_is_only_fps(self):
        self.assertTrue(DEFAULTS['fps'])
        self.assertFalse(any(value for key, value in DEFAULTS.items() if key not in ('fps', 'opacity')))
        self.assertEqual(overlay_lines({}, DEFAULTS), [])

    def test_selected_metrics_only(self):
        data = dict(at=time.time(), ram=dict(used=2**30, total=2**31))
        lines = overlay_lines(data, dict(DEFAULTS, fps=False, ram=True))
        self.assertEqual(lines, ['RAM 1.0 ГиБ / 2.0 ГиБ'])

    def test_validation(self):
        for options in [None, {'unknown': True}, {'fps': False}, {'fps': 1},
                        {'opacity': 39}, {'opacity': 101}, {'opacity': True}, {'locked': 1}]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                validate_options(options)

    def test_persistence_and_corruption(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = OverlaySettings(Path(folder) / 'overlay.json')
            self.assertEqual(settings.load(), DEFAULTS)
            expected = dict(DEFAULTS, ram=True, opacity=75, locked=True)
            settings.save(expected)
            self.assertEqual(OverlaySettings(settings.path).load(), expected)
            settings.path.write_text('{invalid', encoding='utf-8')
            self.assertEqual(settings.load(), DEFAULTS)