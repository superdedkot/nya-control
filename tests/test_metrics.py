import unittest
import io
from unittest.mock import patch
from src.metrics import fps_value, gpu_rows, percentage, engine_label
from src.system import memory_by_adapter, ram_usage
from src.fps import readable_error, parse_frame, cleanup_session, session_name, is_frame_header, output_lines


class MetricsTests(unittest.TestCase):
    def test_redirected_console_encodings(self):
        text = 'Application,ProcessID,msBetweenPresents\r\ngame.exe,42,10\r\n'
        for encoding in ['utf-8', 'utf-8-sig', 'utf-16', 'utf-16-le']:
            with self.subTest(encoding=encoding):
                lines = list(output_lines(io.BytesIO(text.encode(encoding))))
                self.assertTrue(is_frame_header(lines[0].split(',')))
                self.assertEqual(lines[1], 'game.exe,42,10')

    def test_actual_presentmon_231_v1_header(self):
        header = 'Application,ProcessID,SwapChainAddress,Runtime,SyncInterval,PresentFlags,Dropped,TimeInSeconds,msInPresentAPI,msBetweenPresents'.split(',')
        row = 'AtomicHeart.exe,15068,0x001,DXGI,0,0,0,1.0,0.1,16.6667'.split(',')
        self.assertTrue(is_frame_header(header))
        self.assertEqual(parse_frame(header, row, 15068), ('0x001', 16.6667))

    def test_header_accepts_bom_whitespace_and_case(self):
        header = ['\ufeff Application', ' ProcessID ', 'SwapChainAddress', 'MsBetweenPresents']
        self.assertTrue(is_frame_header(header))
        self.assertEqual(parse_frame(header, ['game.exe', '42', 'a', '10'], 42), ('a', 10))
        self.assertFalse(is_frame_header(['warning: no frames']))

    def test_cleanup_targets_only_our_etw_session(self):
        with patch('src.fps.subprocess.run') as run:
            cleanup_session('PresentMon.exe')
        args = run.call_args.args[0]
        self.assertEqual(args, ['PresentMon.exe', '--session_name', session_name(), '--terminate_existing_session'])
        self.assertEqual(run.call_args.kwargs['timeout'], 4)

    def test_session_conflict_translation(self):
        self.assertIn('Предыдущий сеанс', readable_error('trace session is already running'))

    def test_presentmon_csv_frame(self):
        header = ['Application', 'ProcessID', 'SwapChainAddress', 'MsBetweenPresents']
        self.assertEqual(parse_frame(header, ['game.exe', '42', '0x1', '16.5'], 42), ('0x1', 16.5))
        self.assertIsNone(parse_frame(header, ['game.exe', '43', '0x1', '16.5'], 42))
        self.assertIsNone(parse_frame(header, ['game.exe', '42', '0x1', '0'], 42))
    def test_engine_translation(self):
        self.assertEqual(engine_label('3D')[0], 'Игры и 3D-графика')
        self.assertEqual(engine_label('Graphics_1')[0], 'Игры и 3D-графика')
        self.assertEqual(engine_label('VideoDecode')[0], 'Воспроизведение видео')
        self.assertEqual(engine_label('Compute_0')[0], 'Вычисления')

    def test_gpu_memory_units_are_bytes_not_percent(self):
        result = memory_by_adapter([dict(Name='luid_0x00000000_0x00000001_phys_0', UtilizationPercentage=2**30)])
        self.assertEqual(result['00000000:00000001'], 2**30)

    def test_ram_real_api(self):
        data = ram_usage()
        self.assertEqual(data['used'] + data['available'], data['total'])
        self.assertGreater(data['total'], 0)

    def test_fps_error_is_actionable_russian(self):
        self.assertIn('Нет прав', readable_error('failed: access denied'))

    def test_fps_uses_elapsed_time_not_average_of_instantaneous_fps(self):
        self.assertAlmostEqual(fps_value([10, 30]), 50)

    def test_missing_frames_are_not_zero_fps(self):
        self.assertIsNone(fps_value([0, -1, float('nan')]))

    def test_percentage_bounds(self):
        self.assertEqual(percentage(120), 100)
        self.assertEqual(percentage(-1), 0)
        self.assertIsNone(percentage(float('inf')))

    def test_gpu_sums_processes_but_not_distinct_engines(self):
        def row(pid, engine, value):
            return dict(Name=f'pid_{pid}_luid_0x00000000_0x00000001_phys_0_eng_{engine}_engtype_3D', UtilizationPercentage=value)
        cards = gpu_rows([row(10, 0, 20), row(20, 0, 30), row(10, 1, 40)], {(0, 1): 'Test GPU'})
        self.assertEqual(cards[0]['usage'], 50)
        self.assertEqual(len(cards[0]['engines']), 2)

    def test_gpu_without_valid_counters_is_unknown(self):
        cards = gpu_rows([], {(0, 1): 'Test GPU'})
        self.assertIsNone(cards[0]['usage'])


if __name__ == '__main__':
    unittest.main()