import unittest
import time
from src.summary import cpu_summary, overlay_lines


class SummaryTests(unittest.TestCase):
    def test_single_busy_thread_is_not_full_cpu(self):
        result = cpu_summary([dict(usage=100, efficiencyClass=0), dict(usage=0, efficiencyClass=0)])
        self.assertEqual(result['usage'], 50)
        self.assertEqual(result['peak'], 100)
        self.assertFalse(result['heterogeneous'])

    def test_mixed_core_classes(self):
        self.assertTrue(cpu_summary([dict(usage=10, efficiencyClass=0), dict(usage=20, efficiencyClass=1)])['heterogeneous'])

    def test_overlay_has_ram_threads_and_gpu(self):
        data = dict(at=time.time(), cpu=cpu_summary([]), threads=[dict(core=0, thread=0, usage=100)],
                    ram=dict(used=2**30, total=2**31), cards=[dict(name='Test GPU', usage=70,
                    temperature=65, engines=[{}], memory=dict(dedicatedUsed=2**30, dedicatedTotal=2**32))])
        text = '\n'.join(overlay_lines(data))
        for expected in ['RAM', 'Ядро 1: T1 100%', 'Test GPU: 70%', '65 °C', 'VRAM', 'нет датчика']:
            self.assertIn(expected, text)

    def test_stale_hardware_is_not_presented_as_current(self):
        self.assertEqual(overlay_lines({'at': time.time()-10}), ['Нет свежих данных оборудования'])