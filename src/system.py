"""Read-only Windows APIs: processor topology, PDH and foreground display."""
import ctypes as C
from ctypes import wintypes as W
import struct

from .native import GpuCounters, adapters, bind
from .metrics import gpu_rows, percentage
from .display_config import active_targets, monitor_list


class CpuCounters(GpuCounters):
    def __init__(self):
        super().__init__(r'\Processor Information(*)\% Processor Time')


class MemoryStatus(C.Structure):
    _fields_ = [('length', W.DWORD), ('load', W.DWORD)] + [
        (name, C.c_uint64) for name in ('total', 'available', 'pageTotal', 'pageAvailable',
                                      'virtualTotal', 'virtualAvailable', 'extendedAvailable')]


def ram_usage():
    status = MemoryStatus()
    status.length = C.sizeof(status)
    get = bind(C.WinDLL('kernel32', use_last_error=True), 'GlobalMemoryStatusEx', W.BOOL,
               C.POINTER(MemoryStatus))
    if not get(C.byref(status)):
        raise C.WinError(C.get_last_error())
    return dict(total=status.total, available=status.available, used=status.total-status.available,
                usage=100*(status.total-status.available)/status.total)


def memory_by_adapter(rows):
    import re
    result = {}
    for row in rows:
        match = re.search(r'luid_0x([0-9a-f]+)_0x([0-9a-f]+)', row['Name'], re.I)
        if match:
            high, low = (int(value, 16) for value in match.groups())
            key = f'{high:08x}:{low:08x}'
            result[key] = result.get(key, 0) + row['UtilizationPercentage']
    return result


def topology():
    kernel = C.WinDLL('kernel32', use_last_error=True)
    get = bind(kernel, 'GetLogicalProcessorInformationEx', W.BOOL, C.c_int, C.c_void_p, C.POINTER(W.DWORD))
    size = W.DWORD()
    get(0, None, C.byref(size))  # RelationProcessorCore
    if not size.value:
        raise C.WinError(C.get_last_error())
    buffer = C.create_string_buffer(size.value)
    if not get(0, buffer, C.byref(size)):
        raise C.WinError(C.get_last_error())
    data = buffer.raw[:size.value]
    result, offset, core = {}, 0, 0
    mask_size = C.sizeof(C.c_size_t)
    while offset + 32 <= len(data):
        relation, length = struct.unpack_from('<II', data, offset)
        if length < 32 or offset + length > len(data):
            raise RuntimeError('Invalid CPU topology record')
        if relation == 0:
            groups = struct.unpack_from('<H', data, offset + 30)[0]
            for index in range(groups):
                pos = offset + 32 + index * (mask_size + 8)
                mask = int.from_bytes(data[pos:pos + mask_size], 'little')
                group = struct.unpack_from('<H', data, pos + mask_size)[0]
                for thread, bit in enumerate(b for b in range(mask_size * 8) if mask & (1 << b)):
                    result[f'{group},{bit}'] = dict(core=core, thread=thread, group=group, logical=bit,
                                                  efficiencyClass=data[offset+9], smt=bool(data[offset+8] & 1))
            core += 1
        offset += length
    return result


class Rect(C.Structure):
    _fields_ = [('left', W.LONG), ('top', W.LONG), ('right', W.LONG), ('bottom', W.LONG)]


class MonitorInfo(C.Structure):
    _fields_ = [('size', W.DWORD), ('monitor', Rect), ('work', Rect), ('flags', W.DWORD), ('device', W.WCHAR * 32)]


class Displays:
    def __init__(self):
        user = C.WinDLL('user32', use_last_error=True)
        self.callback = C.WINFUNCTYPE(W.BOOL, W.HMONITOR, W.HDC, C.POINTER(Rect), W.LPARAM)
        self.enum = bind(user, 'EnumDisplayMonitors', W.BOOL, W.HDC, C.POINTER(Rect), self.callback, W.LPARAM)
        self.info = bind(user, 'GetMonitorInfoW', W.BOOL, W.HMONITOR, C.POINTER(MonitorInfo))
        self.foreground = bind(user, 'GetForegroundWindow', W.HWND)
        self.monitor = bind(user, 'MonitorFromWindow', W.HMONITOR, W.HWND, W.DWORD)
        self.pid = bind(user, 'GetWindowThreadProcessId', W.DWORD, W.HWND, C.POINTER(W.DWORD))
        self.title = bind(user, 'GetWindowTextW', C.c_int, W.HWND, W.LPWSTR, C.c_int)

    def describe(self, handle):
        info = MonitorInfo()
        info.size = C.sizeof(info)
        if not self.info(handle, C.byref(info)):
            raise C.WinError(C.get_last_error())
        r = info.monitor
        return dict(id=info.device, primary=bool(info.flags & 1), width=r.right-r.left, height=r.bottom-r.top)

    def read(self):
        monitors = []
        errors = []
        def visit(handle, dc, rect, param):
            try:
                monitors.append(self.describe(handle))
            except OSError as exc:
                errors.append(exc)
            return True
        if not self.enum(None, None, self.callback(visit), 0):
            raise C.WinError(C.get_last_error())
        if errors:
            raise errors[0]
        monitors = monitor_list(active_targets(), monitors)
        window = self.foreground()
        active = None
        if window:
            pid, text = W.DWORD(), C.create_unicode_buffer(1024)
            self.pid(window, C.byref(pid))
            self.title(window, text, len(text))
            handle = self.monitor(window, 0)
            active = dict(pid=pid.value, title=text.value, monitor=self.describe(handle)['id'] if handle else None)
        return monitors, active


class Hardware:
    def __init__(self):
        self.mapping = topology()
        self.cpu = CpuCounters()
        self.gpu = None
        self.memory_counters = {}
        try:
            self.adapter_info = adapters(details=True)
            self.labels = {key: value['name'] for key, value in self.adapter_info.items()}
        except (OSError, RuntimeError):
            self.adapter_info = {}
            self.labels = {}

    def read(self):
        cpu, cpu_status = self.cpu.read()
        threads = []
        for row in cpu:
            identity = row['Name']
            if identity in self.mapping:
                threads.append(dict(self.mapping[identity], id=identity, usage=percentage(row['UtilizationPercentage'])))
        threads.sort(key=lambda r: (r['core'], r['thread']))
        cards, gpu_status = [], None
        try:
            if self.gpu is None:
                self.gpu = GpuCounters()
            raw, gpu_status = self.gpu.read()
            cards = gpu_rows(raw, self.labels)
        except (OSError, RuntimeError) as exc:
            gpu_status = str(exc)
        memory_errors = []
        memory = {}
        for kind, counter in [('dedicatedUsed', 'Dedicated Usage'), ('sharedUsed', 'Shared Usage')]:
            try:
                if kind not in self.memory_counters:
                    self.memory_counters[kind] = GpuCounters(f'\\GPU Adapter Memory(*)\\{counter}')
                rows, status = self.memory_counters[kind].read()
                memory[kind] = memory_by_adapter(rows)
                if status:
                    memory_errors.append(status)
            except (OSError, RuntimeError) as exc:
                memory_errors.append(str(exc))
        for card in cards:
            high, low = (int(value, 16) for value in card['id'].split(':'))
            info = self.adapter_info.get((high, low), {})
            card['memory'] = {**info, **{kind: values.get(card['id']) for kind, values in memory.items()}}
        ram, ram_error = None, None
        try:
            ram = ram_usage()
        except OSError as exc:
            ram_error = str(exc)
        return dict(threads=threads, cpuStatus=cpu_status, cards=cards, gpuStatus=gpu_status,
                    ram=ram, ramStatus=ram_error, memoryStatus='; '.join(dict.fromkeys(memory_errors)))

    def close(self):
        self.cpu.close()
        if self.gpu:
            self.gpu.close()
        for counter in self.memory_counters.values():
            counter.close()