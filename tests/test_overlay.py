import unittest
from src.overlay import fps_text, permission_lines


class OverlayTests(unittest.TestCase):
    def test_palette_accepts_host_glass_flag(self):
        from src.overlay import Overlay
        overlay = object.__new__(Overlay)
        overlay.palette = dict(surface=1, text=2, muted=3, accent=4, glass=False)
        overlay.lock = __import__('threading').Lock()
        overlay.enabled = False
        overlay.error = ''
        overlay.options = {}
        overlay.ready = __import__('threading').Event()
        result = overlay.set_palette(dict(surface=5, text=6, muted=7, accent=8, glass=True))
        self.assertTrue(overlay.palette['glass'])
        self.assertFalse(result['enabled'])

    def test_permission_hint_visible_in_fps_only_mode(self):
        lines = permission_lines({'fps': {'permissionDenied': True}}, {'fps': True})
        self.assertIn('администратора', ' '.join(lines))
        self.assertIn('трей', ' '.join(lines))
        self.assertEqual(permission_lines({'fps': {'permissionDenied': True}}, {'fps': False}), [])
        self.assertEqual(permission_lines({'fps': {'permissionDenied': False}}, {'fps': True}), [])

    def test_valid_fps(self):
        self.assertEqual(fps_text(69.85), '69.8 FPS')
        self.assertEqual(fps_text(0), '0.0 FPS')

    def test_missing_fps(self):
        for value in [None, float('nan'), float('inf'), '60']:
            self.assertEqual(fps_text(value), '— FPS')