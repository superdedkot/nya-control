"""Bounded PresentMon captures. No injection, automatic elevation or system changes."""
import csv
import codecs
import json
import logging
import ctypes as C
import re
from collections import defaultdict, deque
import os
from pathlib import Path
import subprocess
from threading import Event, Lock, Thread, Timer
import time

from .metrics import fps_value

ROOT = Path(__file__).resolve().parents[1]
BUILD = 'fps-diag-4-standard'


def output_lines(stream):
    """Decode redirected Windows console output, including UTF-16LE."""
    decoder = None
    pending = b''
    text = ''
    while True:
        chunk = stream.read1(4096)
        if not chunk:
            break
        if decoder is None:
            pending += chunk
            if len(pending) < 4:
                continue
            encoding = 'utf-16' if pending.startswith((b'\xff\xfe', b'\xfe\xff')) else (
                'utf-16-le' if pending[1:4:2] == b'\x00\x00' else 'utf-8-sig')
            decoder = codecs.getincrementaldecoder(encoding)(errors='replace')
            chunk, pending = pending, b''
        text += decoder.decode(chunk)
        while '\n' in text:
            line, text = text.split('\n', 1)
            yield line.rstrip('\r')
    if decoder:
        text += decoder.decode(b'', final=True)
    elif pending:
        text += pending.decode('utf-8', errors='replace')
    if text:
        yield text.rstrip('\r')


def readable_error(message):
    if 'already running' in message.lower():
        return 'Предыдущий сеанс счётчика кадров ещё занят. Выполняется повторное подключение.'
    if 'access denied' in message.lower():
        return ('Нет прав для измерения FPS. Windows запрещает сбор событий кадров. '
                'Для проверки закройте Astra и запустите её от имени администратора. '
                'Другой вариант — настроить пользователю группу «Пользователи журналов производительности» '
                '(Performance Log Users) и заново войти в Windows. Плагин сам права не изменяет.')
    return message


def session_name():
    # Stable per plugin process: restart only our session, never another tool's.
    return f'NyaControl-{os.getpid()}'


def cleanup_session(executable):
    try:
        result = subprocess.run([str(executable), '--session_name', session_name(),
                                 '--terminate_existing_session'], capture_output=True,
                                timeout=4, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            logging.getLogger(__name__).debug('Session cleanup returned %s', result.returncode)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logging.getLogger(__name__).warning('Session cleanup: %s', exc)


def owner_finished(pid):
    """Fail closed: access denied or a live/reused PID is never an orphan."""
    from .native import bind
    from ctypes import wintypes as W
    kernel = C.WinDLL('kernel32', use_last_error=True)
    open_process = bind(kernel, 'OpenProcess', W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
    close = bind(kernel, 'CloseHandle', W.BOOL, W.HANDLE)
    exit_code = bind(kernel, 'GetExitCodeProcess', W.BOOL, W.HANDLE, C.POINTER(W.DWORD))
    handle = open_process(0x1000, False, pid)
    if not handle:
        return C.get_last_error() == 87  # ERROR_INVALID_PARAMETER: PID absent
    try:
        code = W.DWORD()
        return bool(exit_code(handle, C.byref(code))) and code.value != 259
    finally:
        close(handle)


def orphan_sessions(text, is_finished=owner_finished):
    result = []
    for line in text.splitlines():
        match = re.match(r'^\s*(NyaControl-([1-9][0-9]*))\s+', line)
        if match and int(match[2]) != os.getpid() and is_finished(int(match[2])):
            result.append(match[1])
    return sorted(set(result))


def cleanup_orphans(executable):
    try:
        result = subprocess.run(['logman', 'query', '-ets'], capture_output=True,
                                timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            return
        # Session names are ASCII even when logman uses a localized code page.
        for name in orphan_sessions(result.stdout.decode('ascii', errors='replace')):
            stopped = subprocess.run([str(executable), '--session_name', name,
                                      '--terminate_existing_session'], capture_output=True,
                                     timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
            logging.getLogger(__name__).info('Orphan ETW cleanup %s: code %s', name, stopped.returncode)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logging.getLogger(__name__).warning('Orphan ETW cleanup unavailable: %s', exc)


def parse_frame(header, row, pid):
    data = dict(zip(normalize_header(header), row))
    try:
        interval = float(data['msbetweenpresents'])
        if int(data['processid']) == pid and 0 < interval < 10000:
            return data.get('swapchainaddress', ''), interval
    except (KeyError, ValueError):
        pass
    return None


def normalize_header(row):
    return [column.strip().lstrip('\ufeff').casefold() for column in row]


def gpu_busy(header, row):
    import math
    data = dict(zip(normalize_header(header), row))
    try:
        value = float(data['msgpuactive'])
        return value if math.isfinite(value) and value >= 0 else None
    except (KeyError, ValueError):
        return None


def is_frame_header(row):
    columns = normalize_header(row)
    return 'msbetweenpresents' in columns and 'processid' in columns


class FpsMonitor:
    def __init__(self):
        self.stop = Event()
        self.lock = Lock()
        self.target = None
        self.pid = None
        self.samples = defaultdict(lambda: deque(maxlen=2000))
        self.busy_samples = defaultdict(lambda: deque(maxlen=2000))
        self.error = ''
        self.permission_denied = False
        self.process = None
        self.frames = 0
        self.header_seen = False
        self.phase = 'Ожидание активного приложения'
        self.last_diagnostic = 0
        self.output_preview = []
        self.lines_read = 0
        self.started_at = None
        self.previous_capture = None
        self.worker = Thread(target=self.run, daemon=True, name='nya-fps')
        self.worker.start()

    def select(self, pid):
        process = None
        with self.lock:
            if self.target != pid:
                self.samples.clear()
                self.busy_samples.clear()
                self.frames = 0
                self.header_seen = False
                process = self.process
            self.target = pid
        if process and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            streams = {key: [v for at, v in rows if now-at < 2] for key, rows in self.samples.items()}
            key = max(streams, key=lambda k: len(streams[k]), default=None)
            stream = streams.get(key, [])
            busy = [v for at, v in self.busy_samples.get(key, []) if now-at < 2]
            value = fps_value(stream) if self.pid == self.target else None
            result = dict(value=value, pid=self.target, capturePid=self.pid,
                          permissionDenied=self.permission_denied,
                          frameMs=1000/value if value else None,
                          gpuBusyMs=sum(busy)/len(busy) if busy and value else None,
                          build=BUILD, source=str(ROOT), linesRead=self.lines_read,
                          outputPreview=list(self.output_preview), startedAt=self.started_at,
                          previousCapture=self.previous_capture,
                          frames=self.frames, headerSeen=self.header_seen, phase=self.phase,
                          status=self.error or ('Измерение частоты кадров приложения' if value is not None else
                          'Нет свежих событий кадров: приложение может не рисовать кадры или использовать другой процесс'))
            if now - self.last_diagnostic > 3:
                self.last_diagnostic = now
                try:
                    folder = Path(os.environ.get('LOCALAPPDATA', str(ROOT))) / 'NyaControl'
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / 'fps-diagnostic.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
                except OSError:
                    pass
            return result

    def run(self):
        executable = ROOT / 'tools' / 'PresentMon.exe'
        if executable.is_file():
            cleanup_orphans(executable)
        while not self.stop.is_set():
            with self.lock:
                pid = self.target
            if not executable.is_file():
                with self.lock:
                    self.error = 'PresentMon не установлен: см. README'
                self.stop.wait(1)
                continue
            if not pid:
                self.stop.wait(.25)
                continue
            args = [str(executable), '--process_id', str(pid), '--output_stdout', '--no_console_stats',
                    '--v1_metrics',
                    '--timed', '60', '--terminate_after_timed', '--session_name', session_name(),
                    '--stop_existing_session']
            process = None
            watchdog = None
            try:
                process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           creationflags=subprocess.CREATE_NO_WINDOW)
                self.process = process
                # Also bound a hung child that never closes stdout.
                watchdog = Timer(75, lambda child=process: child.terminate() if child.poll() is None else None)
                watchdog.daemon = True
                watchdog.start()
                with self.lock:
                    self.pid = pid
                    self.error = ''
                    self.phase = 'Сбор событий кадров'
                    self.header_seen = False
                    self.output_preview = []
                    self.lines_read = 0
                    self.started_at = time.time()
                logging.getLogger(__name__).info('PresentMon started for PID %s', pid)
                header = None
                notes = deque(maxlen=3)
                for line in output_lines(process.stdout):
                    if self.stop.is_set():
                        break
                    with self.lock:
                        self.lines_read += 1
                        if len(self.output_preview) < 4:
                            self.output_preview.append(line[:600])
                            logging.getLogger(__name__).info('PresentMon output %r', line[:600])
                    row = next(csv.reader([line]))
                    if 'etw events were lost' in line.lower():
                        with self.lock:
                            self.error = 'PresentMon теряет события Windows. Данные FPS могут отсутствовать или быть неполными.'
                    if is_frame_header(row):
                        header = normalize_header(row)
                        with self.lock:
                            self.header_seen = True
                        continue
                    if header is None:
                        if line.strip():
                            notes.append(line.strip()[:250])
                        continue
                    frame = parse_frame(header, row, pid)
                    if frame:
                        chain, interval = frame
                        with self.lock:
                            if self.target == pid:
                                self.permission_denied = False
                                self.frames += 1
                                self.samples[chain].append((time.monotonic(), interval))
                                busy = gpu_busy(header, row)
                                if busy is not None:
                                    self.busy_samples[chain].append((time.monotonic(), busy))
                code = process.wait(timeout=5)
                with self.lock:
                    changed = self.target != pid
                if code and not changed and not self.stop.is_set():
                    raise RuntimeError('PresentMon: ' + ('; '.join(notes) or f'код {code}'))
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                with self.lock:
                    self.error = readable_error(str(exc))
                    self.permission_denied = 'access denied' in str(exc).lower()
                    self.phase = 'Ошибка сборщика'
                logging.getLogger(__name__).warning('%s', readable_error(str(exc)))
                self.stop.wait(30 if 'access denied' in str(exc).lower() else 2)
            finally:
                with self.lock:
                    self.previous_capture = dict(pid=pid, frames=self.frames, lines=self.lines_read,
                                                 headerSeen=self.header_seen, preview=list(self.output_preview),
                                                 status=self.error, finishedAt=time.time())
                if watchdog:
                    watchdog.cancel()
                if process:
                    if process.poll() is None:
                        process.terminate()
                        process.wait(timeout=5)
                    if process.stdout:
                        process.stdout.close()
                # TerminateProcess does not stop ETW sessions. Explicitly release
                # our own named session before opening the next capture.
                cleanup_session(executable)
                self.process = None

    def close(self):
        self.stop.set()
        process = self.process
        if process and process.poll() is None:
            process.terminate()
        self.worker.join(timeout=10)