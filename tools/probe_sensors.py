import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.sensors import Sensors
sensor = Sensors()
try:
    result = sensor.read()
finally:
    sensor.close()
(ROOT/'sensors-probe.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')