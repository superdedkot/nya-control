"""Validated, persistent native overlay preferences (visibility is not persisted)."""
import json
import os
from pathlib import Path

METRICS = ('fps', 'frame', 'cpu', 'process', 'ram', 'cores', 'gpu', 'vram', 'clocks')
DEFAULTS = {key: key == 'fps' for key in METRICS}
DEFAULTS.update(opacity=90, locked=False)


def validate_options(options):
    if not isinstance(options, dict) or set(options) - set(DEFAULTS):
        raise ValueError('Неизвестные настройки виджета')
    result = dict(DEFAULTS)
    result.update(options)
    if any(type(result[key]) is not bool for key in (*METRICS, 'locked')):
        raise ValueError('Показатели должны быть включены или выключены')
    if not any(result[key] for key in METRICS):
        raise ValueError('Выберите хотя бы один показатель')
    if type(result['opacity']) is not int or not 40 <= result['opacity'] <= 100:
        raise ValueError('Непрозрачность: от 40 до 100%')
    return result


class OverlaySettings:
    def __init__(self, path=None):
        self.path = Path(path) if path else Path(os.environ['LOCALAPPDATA']) / 'NyaControl' / 'overlay.json'

    def load(self):
        try:
            return validate_options(json.loads(self.path.read_text(encoding='utf-8')))
        except (OSError, ValueError, TypeError):
            return dict(DEFAULTS)

    def save(self, options):
        options = validate_options(options)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(options), encoding='utf-8')
        temporary.replace(self.path)
        return options