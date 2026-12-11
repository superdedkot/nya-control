"""Nya Control Astra entry point and independent background sampler."""
import asyncio
from copy import deepcopy
from dataclasses import replace
from threading import Event, Lock, Thread
import time

from astra_plugin_sdk import Field, Plugin, ui_call, ui_page
from astra_plugin_sdk.capability_types import DesktopWidget, UiContribution, WidgetFormat, WidgetSurface
from .fps import FpsMonitor
from .system import Displays, Hardware
from .overlay import Overlay
from .sensors import Sensors
from .summary import cpu_summary, overlay_lines
from .overlay_settings import METRICS
from .recording import Recording
from .process_usage import ProcessUsage
from .restart import restart_as_admin


class Collector:
    def __init__(self):
        self.stop = Event()
        self.lock = Lock()
        self.selected = None
        self.data = dict(threads=[], cards=[], monitors=[], active=None, status='Запуск сборщика…')
        self.fps = FpsMonitor()
        self.sensor_data = {}
        self.recording = Recording()
        self.overlay = Overlay(self.overlay_snapshot)
        self.sensor_worker = Thread(target=self.sensor_loop, daemon=True, name='nya-sensors')
        self.sensor_worker.start()
        self.worker = Thread(target=self.run, daemon=True, name='nya-hardware')
        self.worker.start()

    def run(self):
        hardware = None
        try:
            displays = Displays()
            process_usage = ProcessUsage()
            while not self.stop.is_set():
                started = time.monotonic()
                try:
                    monitors, active = displays.read()
                    with self.lock:
                        if monitors and self.selected not in {m['id'] for m in monitors}:
                            self.selected = next((m['id'] for m in monitors if m['primary']), monitors[0]['id'])
                        selected = self.selected
                    target = next((m for m in monitors if m['id'] == selected), None)
                    self.fps.select(active['pid'] if active and target and
                                    active['monitor'] == target.get('sourceId', target['id']) else None)
                    if hardware is None:
                        hardware = Hardware()
                    sample = hardware.read()
                    sample['cpu'] = cpu_summary(sample['threads'])
                    sample['process'] = process_usage.read(active['pid'] if active else None,
                                                           len(hardware.mapping))
                    sample.update(monitors=monitors, active=active, at=time.time(), status='')
                    with self.lock:
                        self.data = sample
                    self.recording.write(self.snapshot())
                except Exception as exc:
                    self.fps.select(None)
                    with self.lock:
                        self.data['status'] = str(exc)
                self.stop.wait(max(.1, 1-(time.monotonic()-started)))
        finally:
            if hardware:
                hardware.close()

    def snapshot(self):
        with self.lock:
            result = deepcopy(self.data)
            result['selected'] = self.selected
            result['sensors'] = deepcopy(self.sensor_data)
        for card in result.get('cards', []):
            card['temperature'] = result['sensors'].get('gpu', {}).get(card['name'])
            card['telemetry'] = result['sensors'].get('gpuMetrics', {}).get(card['name'], {})
        result['fps'] = self.fps.snapshot()
        result['overlay'] = self.overlay.state()
        result['recording'] = self.recording.state()
        return result

    def overlay_snapshot(self):
        with self.lock:
            data = deepcopy(self.data)
            data['sensors'] = deepcopy(self.sensor_data)
        for card in data.get('cards', []):
            card['temperature'] = data['sensors'].get('gpu', {}).get(card['name'])
            card['telemetry'] = data['sensors'].get('gpuMetrics', {}).get(card['name'], {})
        data['fps'] = self.fps.snapshot()
        data['value'] = data['fps']['value']
        return data

    def sensor_loop(self):
        sensors = Sensors()
        try:
            while not self.stop.is_set():
                data = sensors.read()
                with self.lock:
                    self.sensor_data = data
                self.stop.wait(2)
        finally:
            sensors.close()

    def select(self, monitor):
        with self.lock:
            if monitor not in [m['id'] for m in self.data['monitors']]:
                raise ValueError('Монитор отключён или не найден')
            self.selected = monitor
        self.fps.select(None)

    def close(self):
        self.overlay.close()
        self.stop.set()
        self.worker.join(timeout=5)
        self.sensor_worker.join(timeout=8)
        self.fps.close()
        self.recording.close()


PAGE_ICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
    'fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">'
    '<circle cx="12" cy="12" r="8"/>'
    '<path d="M12 2v5m0 10v5M2 12h5m10 0h5"/>'
    '<circle cx="12" cy="12" r="1.5" fill="currentColor" stroke="none"/>'
    '</svg>'
)


@ui_page('main', 'Nya Control', 'index.html', icon_svg=PAGE_ICON)
class NyaControl(Plugin):
    def __init__(self, collector=None):
        super().__init__()
        self.collector = collector
        self.restart_pending = False

    async def get_ui_contributions(self):
        pages = [replace(page, transparent=True) for page in await super().get_ui_contributions()]
        widget = UiContribution.widget('monitor', 'Nya Control', DesktopWidget(
            repeatable=True,
            formats=[
                WidgetFormat(id='compact', label='FPS', url='widget.html',
                             default_w=2, default_h=2, min_w=2, min_h=2,
                             min_pixel_width=120, min_pixel_height=90),
                WidgetFormat(id='list', label='Мониторинг', url='widget.html',
                             default_w=4, default_h=3, min_w=3, min_h=2,
                             min_pixel_width=200, min_pixel_height=120),
            ],
            surfaces=[WidgetSurface(id='details', label='Мониторинг Nya Control',
                                    url='widget.html', kind='modal', width=420, height=280)],
            config_fields=[
                Field.dropdown('layout', 'Какие показатели показывать', default='auto', options=[
                    ('auto', 'По формату карточки'), ('all', 'Все показатели'),
                    ('custom', 'Выбрать показатели'),
                ]),
                Field.toggle('fps', 'FPS', default=True),
                Field.toggle('frame', 'Время кадра и GPU Busy'),
                Field.toggle('cpu', 'CPU: нагрузка и температура', default=True),
                Field.toggle('process', 'CPU активного процесса'),
                Field.toggle('ram', 'Оперативная память', default=True),
                Field.toggle('cores', 'Все ядра и потоки'),
                Field.toggle('gpu', 'GPU: нагрузка и температура', default=True),
                Field.toggle('vram', 'Видеопамять'),
                Field.toggle('clocks', 'Частоты и мощность GPU'),
            ],
        ))
        return [*pages, replace(widget, icon_svg=PAGE_ICON)]

    @ui_call
    async def snapshot(self, **params):
        return self.collector.snapshot() if self.collector else {'status': 'Сборщик не запущен'}

    @ui_call
    async def widget_snapshot(self):
        data = self.collector.overlay_snapshot() if self.collector else {}
        fresh = bool(data.get('at')) and time.time() - data['at'] <= 5
        fps = data.get('fps') or {}
        return dict(fresh=fresh, fps=fps.get('value') if fresh else None,
                    permissionDenied=bool(fps.get('permissionDenied')),
                    groups={key: overlay_lines(data, {key: True})
                            for key in METRICS if fresh and key != 'fps'})

    @ui_call
    async def set_recording(self, enabled=None, **params):
        if not self.collector or type(enabled) is not bool:
            raise ValueError('Укажите, включена ли запись')
        return await asyncio.to_thread(self.collector.recording.set_enabled, enabled)

    @ui_call
    async def set_overlay(self, enabled=None, **params):
        if not self.collector or type(enabled) is not bool:
            raise ValueError('Укажите, включён ли виджет')
        return self.collector.overlay.set_enabled(enabled)

    @ui_call
    async def configure_overlay(self, options=None, **params):
        if not self.collector:
            raise RuntimeError('Сборщик не запущен')
        return await asyncio.to_thread(self.collector.overlay.configure, options)

    @ui_call
    async def style_overlay(self, palette=None, **params):
        if not self.collector:
            raise RuntimeError('Сборщик не запущен')
        return self.collector.overlay.set_palette(palette)

    @ui_call
    async def select_monitor(self, monitor=None, **params):
        if not self.collector:
            raise RuntimeError('Сборщик не запущен')
        self.collector.select(monitor)
        return {'selected': monitor}

    @ui_call
    async def restart_as_admin(self):
        if not self.collector or not self.collector.fps.snapshot()['permissionDenied']:
            raise RuntimeError('Astra можно перезапустить этой кнопкой только при отказе в доступе к FPS.')
        if self.restart_pending:
            raise RuntimeError('Запрос перезапуска уже выполняется.')
        self.restart_pending = True
        try:
            return await asyncio.to_thread(restart_as_admin)
        finally:
            self.restart_pending = False

    async def on_shutdown(self):
        if self.collector:
            await asyncio.to_thread(self.collector.close)


if __name__ == '__main__':
    collector = Collector()
    try:
        NyaControl(collector).run()
    finally:
        collector.close()