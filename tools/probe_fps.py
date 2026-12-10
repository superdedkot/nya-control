import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.fps import FpsMonitor
from src.system import Displays

monitor = FpsMonitor()
try:
    active = Displays().read()[1]
    monitor.select(active['pid'] if active else None)
    time.sleep(9)
    result = monitor.snapshot()
except Exception as exc:
    result = {'error': str(exc)}
finally:
    monitor.close()
(ROOT/'fps-probe.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')