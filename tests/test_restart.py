import ctypes as C
from pathlib import Path
import os
import subprocess
import unittest
from unittest.mock import patch

from src import restart


@unittest.skipUnless(os.name == 'nt', 'Windows UAC')
class RestartTests(unittest.TestCase):
    def test_launcher_parses_without_running_it(self):
        parser = ('$tokens=$null; $errors=$null; '
                  '[void][System.Management.Automation.Language.Parser]::ParseInput('
                  '[Console]::In.ReadToEnd(),[ref]$tokens,[ref]$errors); '
                  'if ($errors) { $errors | Out-String; exit 1 }')
        shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        result = subprocess.run([str(shell), '-NoProfile', '-NonInteractive', '-Command', parser],
                                input=restart.launcher_script(123, 134000000000000000),
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_uac_request_outcomes(self):
        def system_directory(buffer, size):
            buffer.value = r'C:\Windows\System32'
            return len(buffer.value)

        for windows_error in [None, 1223, 5]:
            with self.subTest(windows_error=windows_error):
                def execute(pointer):
                    request = C.cast(pointer, C.POINTER(restart.ShellExecuteInfo)).contents
                    self.assertEqual(request.lpVerb, 'runas')
                    self.assertTrue(request.lpFile.endswith('powershell.exe'))
                    if windows_error is None:
                        return True
                    C.set_last_error(windows_error)
                    return False

                with patch.object(restart, 'host_identity', return_value=(123, 456)), \
                     patch.object(restart.C, 'WinDLL'), \
                     patch.object(restart, 'bind', side_effect=[system_directory, execute]):
                    if windows_error == 5:
                        with self.assertRaisesRegex(RuntimeError, '5'):
                            restart.restart_as_admin()
                    else:
                        self.assertEqual(restart.restart_as_admin(), {'accepted': windows_error is None})