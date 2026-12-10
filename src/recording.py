"""Opt-in bounded JSONL telemetry, rotated without recording chat or file content."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from threading import Lock
import time


class Recording:
    def __init__(self, folder=None, limit=10*1024*1024, files=5):
        self.folder = Path(folder) if folder else Path(os.environ['LOCALAPPDATA'])/'NyaControl'/'recordings'
        self.limit, self.files = limit, files
        self.lock = Lock()
        self.enabled = False
        self.error = ''
        self.rows = 0
        self.path = None
        self.stream = None

    def state(self):
        with self.lock:
            return dict(enabled=self.enabled, error=self.error, rows=self.rows,
                        folder=str(self.folder), path=str(self.path) if self.path else None,
                        maxBytes=self.limit*self.files)

    def _open(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder/f'telemetry-{time.time_ns()}.jsonl'
        self.stream = self.path.open('x', encoding='utf-8', newline='\n')
        for old in sorted(self.folder.glob('telemetry-*.jsonl'))[:-self.files]:
            old.unlink()

    def set_enabled(self, enabled):
        with self.lock:
            if self.stream:
                self.stream.close()
                self.stream = None
            self.enabled = False
            self.error = ''
            if enabled:
                try:
                    self._open()
                    self.enabled = True
                except OSError as exc:
                    self.error = str(exc)
        return self.state()

    def write(self, data):
        with self.lock:
            if not self.enabled:
                return
            # Keep metrics, PID and status, but omit window titles and raw CSV previews.
            active = data.get('active') or {}
            fps = {key: value for key, value in data.get('fps', {}).items()
                   if key in ('value', 'pid', 'frameMs', 'gpuBusyMs', 'status', 'frames')}
            record = dict(schema=1, recordedAt=datetime.now(timezone.utc).isoformat(),
                          sampleAt=data.get('at'), activePid=active.get('pid'),
                          selected=data.get('selected'), fps=fps,
                          **{key: data.get(key) for key in ('cpu', 'process', 'threads', 'ram', 'cards', 'sensors', 'status')})
            try:
                line = json.dumps(record, ensure_ascii=False, allow_nan=False)+'\n'
                size = len(line.encode('utf-8'))
                if size > self.limit:
                    raise ValueError('Одна запись больше ограничения файла')
                if self.stream.tell()+size > self.limit:
                    self.stream.close()
                    self.stream = None
                    self._open()
                self.stream.write(line)
                self.stream.flush()
                self.rows += 1
            except (OSError, ValueError) as exc:
                self.error = str(exc)
                self.enabled = False
                if self.stream:
                    self.stream.close()
                    self.stream = None

    def close(self):
        self.set_enabled(False)