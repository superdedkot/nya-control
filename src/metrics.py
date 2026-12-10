"""Pure transformations; unavailable values are never reported as zero."""
import math
import re
from collections import defaultdict

ENGINE = re.compile(r'^pid_(\d+)_luid_0x([0-9a-f]+)_0x([0-9a-f]+)_phys_(\d+)_eng_(\d+)_engtype_(.+)$', re.I)

ENGINE_LABELS = {
    '3d': ('Игры и 3D-графика', 'Отрисовка игр, интерфейса и трёхмерных сцен.'),
    'copy': ('Передача данных', 'Копирование данных между памятью и блоками видеокарты.'),
    'compute': ('Вычисления', 'Обработка данных, нейросети и другие вычислительные задачи.'),
    'cudacompute': ('Вычисления CUDA', 'Вычисления NVIDIA, например нейросети и обработка данных.'),
    'cuda': ('Вычисления CUDA', 'Вычисления NVIDIA, например нейросети и обработка данных.'),
    'vr': ('Виртуальная реальность', 'Специализированный блок обработки графики виртуальной реальности.'),
    'legacyoverlay': ('Наложение изображения', 'Вывод дополнительных слоёв изображения поверх основного.'),
    'security': ('Защищённая обработка', 'Обработка защищённых данных и медиаконтента.'),
    'ofa': ('Анализ движения', 'Аппаратная оценка движения между кадрами.'),
    'videodecode': ('Воспроизведение видео', 'Аппаратное декодирование видео при просмотре.'),
    'videoencode': ('Запись и трансляция видео', 'Аппаратное сжатие видео при записи и стриминге.'),
    'videoprocessing': ('Обработка видео', 'Масштабирование и преобразование видеокадров.'),
}


def engine_label(kind):
    key = re.sub(r'[^a-z0-9]', '', kind.lower())
    if key.startswith('graphics'):
        key = '3d'
    if key.startswith('ofa'):
        key = 'ofa'
    if key.startswith('compute'):
        key = 'compute'
    return ENGINE_LABELS.get(key, ('Другой блок видеокарты', f'Техническое название Windows: {kind}.'))


def percentage(value):
    value = float(value)
    return min(100.0, max(0.0, value)) if math.isfinite(value) else None


def gpu_rows(items, labels):
    # Sum processes on the SAME hardware engine; never sum distinct engines.
    engines = defaultdict(float)
    for item in items:
        match = ENGINE.fullmatch(item['Name'])
        value = percentage(item['UtilizationPercentage'])
        if not match or value is None:
            continue
        _, high, low, physical, engine, kind = match.groups()
        engines[(int(high, 16), int(low, 16), physical, engine, kind)] += value
    cards = {f'{h:08x}:{l:08x}': dict(id=f'{h:08x}:{l:08x}', name=name, engines=[])
             for (h, l), name in labels.items()}
    for (high, low, physical, engine, kind), value in sorted(engines.items()):
        key = f'{high:08x}:{low:08x}'
        card = cards.setdefault(key, dict(id=key, name=f'GPU {key}', engines=[]))
        label, description = engine_label(kind)
        card['engines'].append(dict(name=f'{label} · блок {physical}/{engine}',
                                   description=description, usage=percentage(value)))
    for card in cards.values():
        card['usage'] = max((e['usage'] for e in card['engines']), default=None)
    return list(cards.values())


def fps_value(intervals):
    valid = [float(x) for x in intervals if math.isfinite(float(x)) and float(x) > 0]
    return 1000 * len(valid) / sum(valid) if valid else None