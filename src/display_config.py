"""Active display targets, including clones, and native source pixel modes."""
import ctypes as C
from ctypes import wintypes as W

from .native import bind


class Luid(C.Structure):
    _fields_ = [('low', W.DWORD), ('high', W.LONG)]


class Source(C.Structure):
    _fields_ = [('adapter', Luid), ('id', W.UINT), ('mode', W.UINT), ('flags', W.UINT)]


class Rational(C.Structure):
    _fields_ = [('numerator', W.UINT), ('denominator', W.UINT)]


class Target(C.Structure):
    _fields_ = [('adapter', Luid), ('id', W.UINT), ('mode', W.UINT),
                ('technology', W.UINT), ('rotation', W.UINT), ('scaling', W.UINT),
                ('refresh', Rational), ('scan', W.UINT), ('available', W.BOOL), ('flags', W.UINT)]


class Path(C.Structure):
    _fields_ = [('source', Source), ('target', Target), ('flags', W.UINT)]


class Mode(C.Structure):
    _fields_ = [('type', W.UINT), ('id', W.UINT), ('adapter', Luid), ('data', C.c_byte * 48)]


class Header(C.Structure):
    _fields_ = [('type', W.UINT), ('size', W.UINT), ('adapter', Luid), ('id', W.UINT)]


class SourceName(C.Structure):
    _fields_ = [('header', Header), ('name', W.WCHAR * 32)]


class TargetName(C.Structure):
    _fields_ = [('header', Header), ('flags', W.UINT), ('technology', W.UINT),
                ('manufacturer', W.WORD), ('product', W.WORD), ('connector', W.UINT),
                ('name', W.WCHAR * 64), ('path', W.WCHAR * 128)]


def active_targets():
    user = C.WinDLL('user32')
    sizes = bind(user, 'GetDisplayConfigBufferSizes', W.LONG, W.UINT, C.POINTER(W.UINT), C.POINTER(W.UINT))
    query = bind(user, 'QueryDisplayConfig', W.LONG, W.UINT, C.POINTER(W.UINT), C.POINTER(Path),
                 C.POINTER(W.UINT), C.POINTER(Mode), C.c_void_p)
    info = bind(user, 'DisplayConfigGetDeviceInfo', W.LONG, C.c_void_p)
    for _ in range(3):
        count, mode_count = W.UINT(), W.UINT()
        code = sizes(2, C.byref(count), C.byref(mode_count))
        if code:
            raise C.WinError(code)
        paths, modes = (Path * count.value)(), (Mode * mode_count.value)()
        code = query(2, C.byref(count), paths, C.byref(mode_count), modes, None)
        if code == 122:
            continue
        if code:
            raise C.WinError(code)
        result = []
        for path in paths[:count.value]:
            source, target = SourceName(), TargetName()
            source.header = Header(1, C.sizeof(source), path.source.adapter, path.source.id)
            target.header = Header(2, C.sizeof(target), path.target.adapter, path.target.id)
            if info(C.byref(source)) or info(C.byref(target)):
                continue
            width = height = None
            if path.source.mode < mode_count.value:
                mode = modes[path.source.mode]
                if mode.type == 1:
                    values = C.cast(mode.data, C.POINTER(W.UINT))
                    width, height = values[0], values[1]
            result.append(dict(source=source.name, name=target.name or 'Дисплей',
                               devicePath=target.path, targetId=path.target.id,
                               adapter=f'{path.target.adapter.high}:{path.target.adapter.low}',
                               width=width, height=height,
                               hz=round(path.target.refresh.numerator/path.target.refresh.denominator, 2)
                               if path.target.refresh.denominator else None))
        return result
    raise RuntimeError('Конфигурация дисплеев меняется; повторите запрос')


def monitor_list(targets, desktops):
    """Source keys track windows; target keys distinguish physical clone outputs."""
    import re
    desktop = {row['id']: row for row in desktops}
    seen = set()
    rows = []
    for target in targets:
        source = target['source']
        clone = source in seen
        seen.add(source)
        rows.append(dict(target, id=target['devicePath'], sourceId=source,
                         primary=desktop.get(source, {}).get('primary', False), clone=clone))
    # Keep physical outputs of each adapter together, with clone outputs last.
    def order(row):
        match = re.search(r'DISPLAY(\d+)$', row['source'])
        return (row['adapter'], row['clone'], int(match.group(1)) if match else 999, row['targetId'])
    rows.sort(key=order)
    for index, row in enumerate(rows, 1):
        row['number'] = index
    for row in rows:
        row['duplicates'] = [other['number'] for other in rows
                             if other['sourceId'] == row['sourceId'] and other is not row]
    return rows