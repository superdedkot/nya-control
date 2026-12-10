"""Read-only session inventory and bounded all-PID PresentMon diagnostic."""
import csv
import ctypes
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from collections import Counter
import argparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.fps import output_lines, normalize_header


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cleanup-orphan', type=int)
    args = parser.parse_args()
    report = dict(elevated=bool(ctypes.windll.shell32.IsUserAnAdmin()), captures=[])
    if args.cleanup_orphan:
        from ctypes import wintypes as W
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
        kernel.OpenProcess.restype = W.HANDLE
        kernel.CloseHandle.argtypes = [W.HANDLE]
        kernel.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
        kernel.GetExitCodeProcess.restype = W.BOOL
        handle = kernel.OpenProcess(0x1000, False, args.cleanup_orphan)
        if handle:
            exit_code = W.DWORD()
            success = kernel.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            kernel.CloseHandle(handle)
            if not success or exit_code.value == 259:
                raise RuntimeError('Refusing cleanup: owner PID is still active')
            report['ownerExitCode'] = exit_code.value
        elif ctypes.get_last_error() != 87:
            raise RuntimeError('Cannot confirm owner PID is absent')
        result = subprocess.run([str(ROOT/'tools/PresentMon.exe'), '--session_name',
                                 f'NyaControl-{args.cleanup_orphan}', '--terminate_existing_session'],
                                capture_output=True, timeout=5)
        report['orphanCleanup'] = dict(pid=args.cleanup_orphan, code=result.returncode,
                                      stderr=result.stderr.decode('utf-8', errors='replace'))
    inventory = subprocess.run(['logman', 'query', '-ets'], capture_output=True, timeout=10)
    (ROOT/'etw-sessions.txt').write_bytes(inventory.stdout+inventory.stderr)
    for mode, flags in [('standard', []), ('minimal', ['--no_track_gpu', '--no_track_display', '--no_track_input'])]:
        session = f'NyaAll-{os.getpid()}-{mode}'
        exe = str(ROOT/'tools/PresentMon-2.6.1-x64.exe')
        args = [exe, '--output_stdout', '--v1_metrics', '--no_console_stats', '--timed', '10',
                '--terminate_after_timed', '--session_name', session] + flags
        try:
            result = subprocess.run(args, capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
            header = None
            counts = Counter()
            for line in output_lines(io.BytesIO(result.stdout)):
                row = next(csv.reader([line]))
                fields = normalize_header(row)
                if 'processid' in fields and 'msbetweenpresents' in fields:
                    header = fields
                elif header:
                    record = dict(zip(header, row))
                    try:
                        counts[int(record['processid'])] += 1
                    except (KeyError, ValueError):
                        pass
            report['captures'].append(dict(mode=mode, code=result.returncode, pids=dict(counts),
                                           bytes=len(result.stdout), headerSeen=bool(header),
                                           stderr=result.stderr.decode('utf-8', errors='replace')[:2000]))
        except (OSError, subprocess.TimeoutExpired) as exc:
            report['captures'].append(dict(mode=mode, error=str(exc)))
        finally:
            subprocess.run([exe, '--session_name', session, '--terminate_existing_session'],
                           capture_output=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
    report['at'] = time.time()
    (ROOT/'etw-probe.json').write_text(json.dumps(report, indent=2), encoding='utf-8')


if __name__ == '__main__':
    try:
        main()
    except Exception:
        import traceback
        (ROOT/'etw-probe-error.log').write_text(traceback.format_exc(), encoding='utf-8')
        raise