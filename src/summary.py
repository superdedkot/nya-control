"""Bounded user-facing monitoring summary; no automatic bottleneck diagnosis."""
import time
from collections import defaultdict


def cpu_summary(threads):
    values = [t['usage'] for t in threads if t.get('usage') is not None]
    classes = sorted({t.get('efficiencyClass', 0) for t in threads})
    return dict(usage=sum(values)/len(values) if values else None,
                peak=max(values) if values else None,
                busy=sum(v >= 90 for v in values), total=len(values),
                heterogeneous=len(classes) > 1)


def number(value, suffix='%', digits=0):
    return f'{value:.{digits}f}{suffix}' if isinstance(value, (int, float)) else '—'


def gib(value):
    return number(value/1073741824, ' ГиБ', 1) if isinstance(value, (int, float)) else '—'


def overlay_lines(data, options=None):
    # No options retains the full diagnostic summary for existing callers.
    enabled = lambda key: options is None or options.get(key, False)
    if not any(enabled(key) for key in ('frame', 'cpu', 'process', 'ram', 'cores', 'gpu', 'vram', 'clocks')):
        return []
    stale = not data.get('at') or time.time()-data['at'] > 5
    if stale:
        return ['Нет свежих данных оборудования']
    cpu = data.get('cpu', {})
    sensors = data.get('sensors', {})
    temps = sensors.get('cpu', [])
    temperature = max((r['value'] for r in temps), default=None)
    rows = []
    if enabled('cpu'):
        rows.append(f"CPU {number(cpu.get('usage'))} · пик потока {number(cpu.get('peak'))} · {number(temperature, ' °C')}")
    fps = data.get('fps') or {}
    if enabled('frame'):
        rows.append(f"Кадр {number(fps.get('frameMs'), ' мс', 1)} · GPU Busy {number(fps.get('gpuBusyMs'), ' мс', 1)}")
    if enabled('process'):
        rows.append(f"CPU процесса {number((data.get('process') or {}).get('cpu'))}")
    ram = data.get('ram') or {}
    if enabled('ram'):
        rows.append(f"RAM {gib(ram.get('used'))} / {gib(ram.get('total'))}")
    groups = defaultdict(list)
    for thread in data.get('threads', []):
        groups[thread['core']].append(thread)
    for core, threads in sorted(groups.items()) if enabled('cores') else []:
        values = ' / '.join(f"T{t['thread']+1} {number(t.get('usage'))}" for t in threads)
        rows.append(f'Ядро {core+1}: {values}')
    for card in data.get('cards', []):
        memory = card.get('memory') or {}
        if memory.get('software') or (not card.get('engines') and memory.get('dedicatedUsed') is None):
            continue
        if enabled('gpu'):
            rows.append(f"{card['name']}: {number(card.get('usage'))} · {number(card.get('temperature'), ' °C')}")
        if enabled('vram'):
            rows.append(f"{card['name']} · VRAM {gib(memory.get('dedicatedUsed'))} / {gib(memory.get('dedicatedTotal'))}")
        metrics = card.get('telemetry') or {}
        if enabled('clocks'):
            rows.append(f"{card['name']} · GPU {number(metrics.get('graphicsMHz'), ' МГц')} · память {number(metrics.get('memoryMHz'), ' МГц')} · {number(metrics.get('powerWatts'), ' Вт', 1)}")
    if temperature is None and enabled('cpu'):
        rows.append('CPU °C: нет датчика · подробнее в Astra')
    return rows