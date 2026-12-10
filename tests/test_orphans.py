import os
import unittest
from unittest.mock import patch
from src.fps import orphan_sessions, cleanup_orphans


class OrphanTests(unittest.TestCase):
    def test_only_confirmed_dead_own_sessions(self):
        text = '\n'.join(['NyaControl-14032  Trace Running', 'NyaControl-999  Trace Running',
                          'Steam Event Tracing  Trace Running', 'NyaCompare-14032  Trace Running',
                          'OtherNyaControl-14032  Trace Running', 'NyaControl-0  Trace Running',
                          f'NyaControl-{os.getpid()}  Trace Running'])
        self.assertEqual(orphan_sessions(text, lambda pid: pid == 14032), ['NyaControl-14032'])

    def test_cleanup_never_stops_unverified_sessions(self):
        with patch('src.fps.subprocess.run') as run, patch('src.fps.orphan_sessions', return_value=['NyaControl-14032']):
            run.return_value.returncode = 0
            run.return_value.stdout = b'NyaControl-14032  Trace Running'
            cleanup_orphans('PresentMon.exe')
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args.args[0], ['PresentMon.exe', '--session_name',
                                                    'NyaControl-14032', '--terminate_existing_session'])

    def test_failed_inventory_does_not_stop_anything(self):
        with patch('src.fps.subprocess.run') as run:
            run.return_value.returncode = 5
            cleanup_orphans('PresentMon.exe')
            self.assertEqual(run.call_count, 1)