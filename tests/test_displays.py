import unittest
from src.display_config import monitor_list, Path, Mode, Source, Target
import ctypes


class DisplayTests(unittest.TestCase):
    def test_native_structure_sizes(self):
        for kind, size in [(Source, 20), (Target, 48), (Path, 72), (Mode, 64)]:
            self.assertEqual(ctypes.sizeof(kind), size)

    def test_clones_and_pixel_dimensions(self):
        targets = [dict(source=source, devicePath=name, name=name, adapter=adapter,
                        targetId=index, width=width, height=height)
                   for index, (source, name, adapter, width, height) in enumerate([
                       ('DISPLAY1', 'Mi', 'a', 2560, 1440),
                       ('DISPLAY1', 'Capture', 'a', 2560, 1440),
                       ('DISPLAY2', 'Artist', 'a', 2560, 1440),
                       ('DISPLAY6', 'Philips', 'b', 1366, 768)])]
        rows = monitor_list(targets, [dict(id='DISPLAY1', primary=True)])
        self.assertEqual([r['name'] for r in rows], ['Mi', 'Artist', 'Capture', 'Philips'])
        self.assertEqual([r['number'] for r in rows], [1, 2, 3, 4])
        self.assertEqual(rows[0]['duplicates'], [3])
        self.assertEqual(rows[2]['sourceId'], rows[0]['sourceId'])
        self.assertNotEqual(rows[2]['id'], rows[0]['id'])
        self.assertEqual((rows[0]['width'], rows[0]['height']), (2560, 1440))