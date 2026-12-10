import unittest
from src.overlay import fps_text, permission_lines


class OverlayTests(unittest.TestCase):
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