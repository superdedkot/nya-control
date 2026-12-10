"""Compare unmodified PresentMon modes independently of Astra and focus changes."""
import argparse
import csv
import ctypes
import io
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.fps import output_lines, is_frame_header, parse_frame


def analyze(raw, pid):
    header = None
    frames = 0
    preview = []
    for line in output_lines(io.BytesIO(raw)):
        if len(preview) < 4:
            preview.append(line[:600])
        row = next(csv.reader([line]))
        if is_frame_header(row):
            header = row
        elif header and parse_frame(header, row, pid):
            frames += 1
    return dict(frames=frames, headerSeen=header is not None, preview=preview)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pid', type=int, required=True)
    parser.add_argument('--exe', default='PresentMon.exe')
    parser.add_argument('--report', default='presentmon-comparison.json')
    args = parser.parse_args()
    executable = ROOT/'tools'/args.exe
    report = dict(pid=args.pid, executable=str(executable), elevated=bool(ctypes.windll.shell32.IsUserAnAdmin()), captures=[])
    for name, flags in [('standard', []), ('minimal', ['--no_track_display', '--no_track_gpu', '--no_track_input'])]:
        session = f'NyaCompare-{__import__("os").getpid()}-{name}'
        command = [str(executable), '--process_id', str(args.pid),
                   '--output_stdout', '--no_console_stats', '--v1_metrics', '--timed', '12',
                   '--terminate_after_timed', '--session_name', session] + flags
        print(f'{name}: capturing PID {args.pid} for 12 seconds...', flush=True)
        try:
            result = subprocess.run(command, capture_output=True, timeout=22,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            raw = result.stdout
            (ROOT/f'presentmon-{name}.txt').write_bytes(raw)
            report['captures'].append(dict(mode=name, code=result.returncode, bytes=len(raw),
                                           stderr=result.stderr.decode('utf-8', errors='replace')[:2000],
                                           **analyze(raw, args.pid)))
        except (OSError, subprocess.TimeoutExpired) as exc:
            report['captures'].append(dict(mode=name, error=str(exc)))
        finally:
            subprocess.run([str(executable), '--session_name', session,
                            '--terminate_existing_session'], capture_output=True, timeout=5,
                           creationflags=subprocess.CREATE_NO_WINDOW)
    report['at'] = time.time()
    (ROOT/args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()