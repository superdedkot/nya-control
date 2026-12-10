import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from src.recording import Recording
from src.fps import gpu_busy
from src.process_usage import ProcessUsage
import os
import time


class RecordingTests(unittest.TestCase):
    def test_opt_in_and_private_fields(self):
        with TemporaryDirectory() as folder:
            recorder = Recording(folder)
            recorder.write({})
            self.assertFalse(list(Path(folder).glob('*')))
            recorder.set_enabled(True)
            recorder.write(dict(active=dict(pid=42, title='private'), fps=dict(value=60, outputPreview=['private'])))
            path = recorder.state()['path']
            recorder.close()
            text = Path(path).read_text(encoding='utf-8')
            self.assertNotIn('private', text)
            self.assertEqual(json.loads(text)['activePid'], 42)

    def test_rotation_bounded(self):
        with TemporaryDirectory() as folder:
            recorder = Recording(folder, limit=800, files=2)
            recorder.set_enabled(True)
            for _ in range(20):
                recorder.write({'at': 1})
            self.assertEqual(recorder.state()['rows'], 20)
            recorder.close()
            paths = list(Path(folder).glob('telemetry-*.jsonl'))
            self.assertLessEqual(len(paths), 2)
            for path in paths:
                self.assertLessEqual(path.stat().st_size, 800)
                for line in path.read_text().splitlines():
                    self.assertEqual(json.loads(line)['schema'], 1)

    def test_missing_gpu_busy_is_not_zero(self):
        self.assertIsNone(gpu_busy(['msGPUActive'], ['NA']))
        self.assertIsNone(gpu_busy(['msGPUActive'], ['nan']))
        self.assertEqual(gpu_busy(['msGPUActive'], ['8.5']), 8.5)
        self.assertEqual(gpu_busy(['msGPUActive'], ['0']), 0)

    def test_real_process_cpu(self):
        monitor = ProcessUsage()
        self.assertIsNone(monitor.read(os.getpid(), os.cpu_count())['cpu'])
        time.sleep(.02)
        result = monitor.read(os.getpid(), os.cpu_count())
        self.assertIsNotNone(result['cpu'])
        self.assertLessEqual(result['cpu'], 100)