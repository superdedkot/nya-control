"""Run local checks with bounded subprocesses and UTF-8 output files."""
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(args, name, timeout=90):
    result = subprocess.run(args, cwd=ROOT, capture_output=True, timeout=timeout)
    text = result.stdout.decode('utf-8', errors='replace') + result.stderr.decode('utf-8', errors='replace')
    (ROOT / (name + '.log')).write_text(text, encoding='utf-8')
    return dict(code=result.returncode, log=name+'.log')


def main():
    from src.system import Hardware, Displays
    hardware = Hardware()
    try:
        hardware.read()
        time.sleep(1.2)
        data = hardware.read()
        monitors, active = Displays().read()
        summary = dict(cores=len({t['core'] for t in data['threads']}),
                       threads=len(data['threads']), monitors=monitors,
                       gpus=[dict(name=g['name'], usage=g['usage'], engines=len(g['engines'])) for g in data['cards']],
                       cpuStatus=data['cpuStatus'], gpuStatus=data['gpuStatus'])
        (ROOT / 'hardware-probe.json').write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    finally:
        hardware.close()
    results = dict(hardware=summary)
    for name, args in [
        ('unit-tests', [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v']),
        ('js-check', ['node', '--check', str(ROOT/'ui/app.js')]),
        ('ui-test', ['node', str(ROOT/'tools/test_ui.cjs')]),
        ('manifest-check', ['astra-plugin', 'check', str(ROOT), '--strict']),
        ('sdk-test', ['astra-plugin', 'test', str(ROOT)]),
    ]:
        try:
            results[name] = run(args, name)
        except Exception as exc:
            results[name] = dict(error=str(exc))
    (ROOT/'validation.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()